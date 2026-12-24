from datetime import date

from django.utils import timezone
from rest_framework import serializers

from .models import GoodsItem, TempUseItem

WEEKDAYS_KO = ['월', '화', '수', '목', '금', '토', '일']


class GoodsItemSerializer(serializers.ModelSerializer):
    """Serializer for GoodsItem."""

    is_received = serializers.BooleanField(source='is_verified', read_only=True)
    receiver_user_id = serializers.IntegerField(required=False, allow_null=True)

    class Meta:
        model = GoodsItem
        fields = (
            'id',
            'name',
            'requester_name',
            'meeting_tag',
            'giver',
            'given_date',
            'receiver',
            'receiver_user_id',
            'received_date',
            'description',
            'photo_assets',
            'verification_photo_asset',
            'is_verified',
            'is_received',
            'created_at',
        )
        read_only_fields = ('id', 'is_verified', 'is_received', 'created_at')


class TempUseItemSerializer(serializers.ModelSerializer):
    """Serializer for TempUseItem."""

    title = serializers.CharField(required=False, allow_blank=True)
    date = serializers.SerializerMethodField()
    date_label = serializers.SerializerMethodField()
    full_date_label = serializers.SerializerMethodField()
    purpose = serializers.CharField(source='title', read_only=True)
    requester = serializers.CharField(source='user_name', read_only=True)

    class Meta:
        model = TempUseItem
        fields = (
            'id',
            'title',
            'user_name',
            'time_label',
            'use_date',
            'detail_purpose',
            'date',
            'date_label',
            'full_date_label',
            'purpose',
            'requester',
            'is_completed',
            'created_at',
        )
        read_only_fields = ('id', 'is_completed', 'created_at')

    def to_internal_value(self, data):
        mutable = dict(data)
        if not mutable.get('title'):
            detail = (
                mutable.get('detail_purpose')
                or mutable.get('description')
                or mutable.get('item_name')
                or ''
            ).strip()
            if detail:
                mutable['title'] = detail[:22] + ('...' if len(detail) > 22 else '')
                mutable.setdefault('detail_purpose', detail)
        if not mutable.get('user_name') and mutable.get('owner_name'):
            mutable['user_name'] = mutable['owner_name']
        if not mutable.get('time_label') and mutable.get('date_range'):
            mutable['time_label'] = mutable['date_range']
        if not mutable.get('use_date') and mutable.get('date'):
            mutable['use_date'] = mutable['date']
        return super().to_internal_value(mutable)

    def _effective_date(self, obj) -> date:
        if obj.use_date:
            return obj.use_date
        if obj.created_at:
            return timezone.localtime(obj.created_at).date()
        return timezone.localdate()

    def get_date(self, obj) -> str:
        return self._effective_date(obj).isoformat()

    def get_date_label(self, obj) -> str:
        if obj.time_label:
            return obj.time_label
        d = self._effective_date(obj)
        wd = WEEKDAYS_KO[d.weekday()]
        return f'{d.month}월 {d.day}일 ({wd}) · 하루'

    def get_full_date_label(self, obj) -> str:
        d = self._effective_date(obj)
        wd = WEEKDAYS_KO[d.weekday()]
        return f'{d.year}년 {d.month}월 {d.day}일 ({wd})'
