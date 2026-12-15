from rest_framework import serializers

from .models import GoodsItem, TempUseItem


class GoodsItemSerializer(serializers.ModelSerializer):
    """Serializer for GoodsItem."""

    class Meta:
        model = GoodsItem
        fields = (
            'id',
            'name',
            'requester_name',
            'is_verified',
            'created_at',
        )
        read_only_fields = ('id', 'is_verified', 'created_at')


class TempUseItemSerializer(serializers.ModelSerializer):
    """Serializer for TempUseItem."""

    class Meta:
        model = TempUseItem
        fields = (
            'id',
            'title',
            'user_name',
            'time_label',
            'is_completed',
            'created_at',
        )
        read_only_fields = ('id', 'is_completed', 'created_at')
