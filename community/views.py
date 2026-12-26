import logging

from django.db.models import F
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import generics, status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import User

from .models import GoodsItem, TempUseItem
from .serializers import GoodsItemSerializer, TempUseItemSerializer
from .storage import delete_media_by_url

logger = logging.getLogger('community')


class GoodsListCreateView(generics.ListCreateAPIView):
    """List goods items or create a new goods request."""

    queryset = GoodsItem.objects.all()
    serializer_class = GoodsItemSerializer

    def get_permissions(self):
        if self.request.method == 'POST':
            return [IsAuthenticated()]
        return [AllowAny()]

    def perform_create(self, serializer):
        nickname = self.request.user.nickname
        requester_name = serializer.validated_data.get('requester_name') or nickname
        giver = serializer.validated_data.get('giver') or nickname
        given_date = serializer.validated_data.get('given_date') or timezone.localtime().strftime('%Y.%m.%d')
        photo_assets = serializer.validated_data.get('photo_assets') or []
        item = serializer.save(
            created_by=self.request.user,
            requester_name=requester_name,
            giver=giver,
            given_date=given_date,
            photo_assets=photo_assets,
        )
        logger.info(
            'Goods item created id=%s created_by=%s receiver_user_id=%s',
            item.id,
            self.request.user.id,
            item.receiver_user_id,
            extra={'function_name': 'GoodsListCreateView.perform_create'},
        )


class GoodsDetailView(generics.RetrieveUpdateDestroyAPIView):
    """Retrieve goods; only the author or ADMIN may edit/delete."""

    queryset = GoodsItem.objects.all()
    serializer_class = GoodsItemSerializer
    http_method_names = ['get', 'patch', 'delete', 'head', 'options']

    def get_permissions(self):
        if self.request.method in ('PATCH', 'DELETE'):
            return [IsAuthenticated()]
        return [AllowAny()]

    def _check_author(self, item):
        user = self.request.user
        if user.role == User.Role.ADMIN or item.created_by_id == user.id:
            return None
        logger.warning(
            'Unauthorized goods edit goods_id=%s user_id=%s',
            item.id,
            user.id,
            extra={'function_name': 'GoodsDetailView._check_author'},
        )
        return Response(
            {'detail': '등록자만 수정/삭제할 수 있습니다.'},
            status=status.HTTP_403_FORBIDDEN,
        )

    def update(self, request, *args, **kwargs):
        instance = self.get_object()
        denied = self._check_author(instance)
        if denied is not None:
            return denied
        old_urls = set(instance.photo_assets or [])
        if instance.verification_photo_asset:
            old_urls.add(instance.verification_photo_asset)
        kwargs['partial'] = True
        response = super().update(request, *args, **kwargs)
        instance.refresh_from_db()
        new_urls = set(instance.photo_assets or [])
        if instance.verification_photo_asset:
            new_urls.add(instance.verification_photo_asset)
        for removed_url in old_urls - new_urls:
            delete_media_by_url(removed_url)
        logger.info(
            'Goods item updated id=%s user_id=%s',
            kwargs.get('pk'),
            request.user.id,
            extra={'function_name': 'GoodsDetailView.update'},
        )
        return response

    def destroy(self, request, *args, **kwargs):
        item = self.get_object()
        denied = self._check_author(item)
        if denied is not None:
            return denied
        urls_to_delete = list(item.photo_assets or [])
        if item.verification_photo_asset:
            urls_to_delete.append(item.verification_photo_asset)
        item_id = item.id
        item.delete()
        for url in urls_to_delete:
            delete_media_by_url(url)
        logger.info(
            'Goods item deleted id=%s user_id=%s',
            item_id,
            request.user.id,
            extra={'function_name': 'GoodsDetailView.destroy'},
        )
        return Response(status=status.HTTP_204_NO_CONTENT)


class GoodsVerifyView(APIView):
    """Mark a goods item as verified."""

    permission_classes = (IsAuthenticated,)

    def post(self, request, pk):
        item = get_object_or_404(GoodsItem, pk=pk)
        user = request.user
        is_admin = user.role == User.Role.ADMIN
        if item.receivers.exists() or item.receiver_user_id is not None:
            is_receiver = (
                item.receivers.filter(id=user.id).exists() or item.receiver_user_id == user.id
            )
        else:
            is_receiver = bool(item.receiver) and item.receiver == user.nickname

        if not (is_admin or is_receiver):
            logger.warning(
                'Unauthorized goods verification attempt goods_id=%s user_id=%s receiver_user_id=%s',
                item.id,
                user.id,
                item.receiver_user_id,
                extra={'function_name': 'GoodsVerifyView.post'},
            )
            return Response(
                {'detail': '지정된 수령자만 수령 확인을 할 수 있습니다.'},
                status=status.HTTP_403_FORBIDDEN,
            )

        item.is_verified = True
        item.verified_by = user
        item.received_date = timezone.localtime().strftime('%Y.%m.%d')
        verification_photo = request.data.get('verification_photo_asset')
        old_verification_photo = item.verification_photo_asset
        update_fields = ['is_verified', 'verified_by', 'received_date']
        if verification_photo:
            item.verification_photo_asset = str(verification_photo)
            update_fields.append('verification_photo_asset')
        item.save(update_fields=update_fields)
        if (
            verification_photo
            and old_verification_photo
            and old_verification_photo != str(verification_photo)
        ):
            delete_media_by_url(old_verification_photo)
        logger.info(
            'Goods item verified id=%s verified_by=%s',
            item.id,
            user.id,
            extra={'function_name': 'GoodsVerifyView.post'},
        )
        return Response(GoodsItemSerializer(item).data, status=status.HTTP_200_OK)

    def patch(self, request, pk):
        return self.post(request, pk)


class TempUseListCreateView(generics.ListCreateAPIView):
    """List temporary use items or create a new one."""

    serializer_class = TempUseItemSerializer

    def get_queryset(self):
        return TempUseItem.objects.order_by(
            F('use_date').asc(nulls_last=True),
            F('start_time').asc(nulls_last=True),
            'id',
        )

    def get_permissions(self):
        if self.request.method == 'POST':
            return [IsAuthenticated()]
        return [AllowAny()]

    def perform_create(self, serializer):
        user_name = serializer.validated_data.get('user_name') or self.request.user.nickname
        detail_purpose = (
            serializer.validated_data.get('detail_purpose')
            or serializer.validated_data.get('title')
            or ''
        )
        item = serializer.save(
            created_by=self.request.user,
            user_name=user_name,
            detail_purpose=detail_purpose,
        )
        logger.info(
            'Temp use item created id=%s created_by=%s use_date=%s start_time=%s end_time=%s',
            item.id,
            self.request.user.id,
            item.use_date,
            item.start_time,
            item.end_time,
            extra={'function_name': 'TempUseListCreateView.perform_create'},
        )


class TempUseDetailView(generics.RetrieveUpdateDestroyAPIView):
    """Retrieve a temporary use item; only the author or ADMIN may edit/delete."""

    queryset = TempUseItem.objects.all()
    serializer_class = TempUseItemSerializer
    http_method_names = ['get', 'patch', 'delete', 'head', 'options']

    def get_permissions(self):
        if self.request.method in ('PATCH', 'DELETE'):
            return [IsAuthenticated()]
        return [AllowAny()]

    def _check_author(self, item):
        user = self.request.user
        is_allowed = (
            user.role == User.Role.ADMIN
            or item.created_by_id == user.id
            or (
                item.created_by_id is None
                and bool(item.user_name)
                and item.user_name == user.nickname
            )
        )
        if is_allowed:
            return None
        logger.warning(
            'Unauthorized temp use edit temp_use_id=%s user_id=%s',
            item.id,
            user.id,
            extra={'function_name': 'TempUseDetailView._check_author'},
        )
        return Response(
            {'detail': '등록자만 수정/삭제할 수 있습니다.'},
            status=status.HTTP_403_FORBIDDEN,
        )

    def update(self, request, *args, **kwargs):
        item = self.get_object()
        denied = self._check_author(item)
        if denied is not None:
            return denied
        kwargs['partial'] = True
        response = super().update(request, *args, **kwargs)
        logger.info(
            'Temp use item updated id=%s user_id=%s',
            item.id,
            request.user.id,
            extra={'function_name': 'TempUseDetailView.update'},
        )
        return response

    def destroy(self, request, *args, **kwargs):
        item = self.get_object()
        denied = self._check_author(item)
        if denied is not None:
            return denied
        item_id = item.id
        item.delete()
        logger.info(
            'Temp use item deleted id=%s user_id=%s',
            item_id,
            request.user.id,
            extra={'function_name': 'TempUseDetailView.destroy'},
        )
        return Response(status=status.HTTP_204_NO_CONTENT)


class TempUseCompleteView(APIView):
    """Mark a temporary use item as completed."""

    permission_classes = (IsAuthenticated,)

    def post(self, request, pk):
        item = get_object_or_404(TempUseItem, pk=pk)
        item.is_completed = True
        item.save(update_fields=['is_completed'])
        logger.info(
            'Temp use item completed id=%s user_id=%s',
            item.id,
            request.user.id,
            extra={'function_name': 'TempUseCompleteView.post'},
        )
        return Response(TempUseItemSerializer(item).data, status=status.HTTP_200_OK)

    def patch(self, request, pk):
        return self.post(request, pk)
