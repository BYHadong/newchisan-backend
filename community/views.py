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
        receiver_user = serializer.validated_data.get('receiver_user')
        final_receiver = serializer.validated_data.get('receiver') or (
            receiver_user.nickname if receiver_user else ''
        )

        item = serializer.save(
            created_by=self.request.user,
            requester_name=requester_name,
            giver=giver,
            given_date=given_date,
            receiver=final_receiver,
            receiver_user=receiver_user,
            photo_assets=photo_assets,
        )
        logger.info(
            'Goods item created id=%s created_by=%s receiver_user_id=%s',
            item.id,
            self.request.user.id,
            item.receiver_user_id,
        )


class GoodsVerifyView(APIView):
    """Mark a goods item as verified."""

    permission_classes = (IsAuthenticated,)

    def post(self, request, pk):
        item = get_object_or_404(GoodsItem, pk=pk)
        user = request.user
        is_admin = user.role == User.Role.ADMIN
        if item.receiver_user_id is not None:
            is_receiver = item.receiver_user_id == user.id
        else:
            is_receiver = bool(item.receiver) and item.receiver == user.nickname

        if not (is_admin or is_receiver):
            logger.warning(
                'Unauthorized goods verification attempt goods_id=%s user_id=%s receiver_user_id=%s',
                item.id,
                user.id,
                item.receiver_user_id,
            )
            return Response(
                {'detail': '지정된 수령자만 수령 확인을 할 수 있습니다.'},
                status=status.HTTP_403_FORBIDDEN,
            )

        item.is_verified = True
        item.verified_by = user
        item.received_date = timezone.localtime().strftime('%Y.%m.%d')
        verification_photo = request.data.get('verification_photo_asset')
        update_fields = ['is_verified', 'verified_by', 'received_date']
        if verification_photo:
            item.verification_photo_asset = str(verification_photo)
            update_fields.append('verification_photo_asset')
        item.save(update_fields=update_fields)
        logger.info('Goods item verified id=%s verified_by=%s', item.id, user.id)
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
        )


class TempUseCompleteView(APIView):
    """Mark a temporary use item as completed."""

    permission_classes = (IsAuthenticated,)

    def post(self, request, pk):
        item = get_object_or_404(TempUseItem, pk=pk)
        item.is_completed = True
        item.save(update_fields=['is_completed'])
        logger.info('Temp use item completed id=%s user_id=%s', item.id, request.user.id)
        return Response(TempUseItemSerializer(item).data, status=status.HTTP_200_OK)

    def patch(self, request, pk):
        return self.post(request, pk)
