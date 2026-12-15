from django.shortcuts import get_object_or_404
from rest_framework import generics, status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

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
        requester_name = serializer.validated_data.get('requester_name') or self.request.user.nickname
        serializer.save(created_by=self.request.user, requester_name=requester_name)


class GoodsVerifyView(APIView):
    """Mark a goods item as verified."""

    permission_classes = (IsAuthenticated,)

    def post(self, request, pk):
        item = get_object_or_404(GoodsItem, pk=pk)
        item.is_verified = True
        item.verified_by = request.user
        item.save(update_fields=['is_verified', 'verified_by'])
        return Response(GoodsItemSerializer(item).data, status=status.HTTP_200_OK)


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
        serializer.save(created_by=self.request.user, user_name=user_name)


class TempUseCompleteView(APIView):
    """Mark a temporary use item as completed."""

    permission_classes = (IsAuthenticated,)

    def post(self, request, pk):
        item = get_object_or_404(TempUseItem, pk=pk)
        item.is_completed = True
        item.save(update_fields=['is_completed'])
        return Response(TempUseItemSerializer(item).data, status=status.HTTP_200_OK)
