from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import generics, status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import User

from .models import GoodsItem, TempUseItem
from .serializers import GoodsItemSerializer, TempUseItemSerializer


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
        photo_assets = serializer.validated_data.get('photo_assets') or ['assets/images/event_book.png']

        raw_receiver = (serializer.validated_data.get('receiver') or '').strip().lstrip('@').strip()
        receiver_user_id = serializer.validated_data.get('receiver_user_id')
        receiver_user = None
        if receiver_user_id:
            receiver_user = User.objects.filter(id=receiver_user_id, is_active=True).first()
        if receiver_user is None and raw_receiver:
            receiver_user = User.objects.filter(nickname__iexact=raw_receiver, is_active=True).first()
        final_receiver = receiver_user.nickname if receiver_user else raw_receiver

        serializer.save(
            created_by=self.request.user,
            requester_name=requester_name,
            giver=giver,
            given_date=given_date,
            receiver=final_receiver,
            receiver_user=receiver_user,
            photo_assets=photo_assets,
        )


class GoodsVerifyView(APIView):
    """Mark a goods item as verified."""

    permission_classes = (IsAuthenticated,)

    def post(self, request, pk):
        item = get_object_or_404(GoodsItem, pk=pk)
        item.is_verified = True
        item.verified_by = request.user
        item.received_date = timezone.localtime().strftime('%Y.%m.%d')
        verification_photo = request.data.get('verification_photo_asset')
        update_fields = ['is_verified', 'verified_by', 'received_date']
        if verification_photo:
            item.verification_photo_asset = str(verification_photo)
            update_fields.append('verification_photo_asset')
        item.save(update_fields=update_fields)
        return Response(GoodsItemSerializer(item).data, status=status.HTTP_200_OK)

    def patch(self, request, pk):
        return self.post(request, pk)


class TempUseListCreateView(generics.ListCreateAPIView):
    """List temporary use items or create a new one."""

    queryset = TempUseItem.objects.all()
    serializer_class = TempUseItemSerializer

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
        serializer.save(
            created_by=self.request.user,
            user_name=user_name,
            detail_purpose=detail_purpose,
        )


class TempUseCompleteView(APIView):
    """Mark a temporary use item as completed."""

    permission_classes = (IsAuthenticated,)

    def post(self, request, pk):
        item = get_object_or_404(TempUseItem, pk=pk)
        item.is_completed = True
        item.save(update_fields=['is_completed'])
        return Response(TempUseItemSerializer(item).data, status=status.HTTP_200_OK)

    def patch(self, request, pk):
        return self.post(request, pk)
