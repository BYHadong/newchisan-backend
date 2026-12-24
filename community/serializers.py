from datetime import date

from django.utils import timezone
from rest_framework import serializers

from accounts.models import User

from .models import GoodsItem, TempUseItem

WEEKDAYS_KO = ['월', '화', '수', '목', '금', '토', '일']


class GoodsItemSerializer(serializers.ModelSerializer):
    """Serializer for GoodsItem."""

    is_received = serializers.BooleanField(source='is_verified', read_only=True)
    created_by_id = serializers.IntegerField(source='created_by.id', read_only=True, allow_null=True)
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
            'created_by_id',
            'is_verified',
            'is_received',
            'created_at',
        )
        read_only_fields = ('id', 'created_by_id', 'is_verified', 'is_received', 'created_at')

    def validate(self, attrs):
        if self.instance is None:
            receiver_user_id = attrs.get('receiver_user_id')
            raw_receiver = (attrs.get('receiver') or '').strip().lstrip('@').strip()
            receiver_user = None
            if receiver_user_id is not None:
                receiver_user = User.objects.filter(id=receiver_user_id, is_active=True).first()
                if receiver_user is None:
                    raise serializers.ValidationError(
                        {'receiver_user_id': '유효한 수령자 회원을 선택해주세요.'}
                    )
            elif raw_receiver:
                receiver_user = User.objects.filter(
                    nickname__iexact=raw_receiver, is_active=True
                ).first()
                if receiver_user is None:
                    raise serializers.ValidationError(
                        {'receiver': '존재하지 않는 회원입니다. 회원 검색으로 수령자를 선택해주세요.'}
                    )
            else:
                raise serializers.ValidationError({'receiver': '수령자를 선택해주세요.'})

            attrs['receiver_user'] = receiver_user
            attrs['receiver_user_id'] = receiver_user.id
            attrs['receiver'] = receiver_user.nickname
        return attrs


class TempUseItemSerializer(serializers.ModelSerializer):
    """Serializer for TempUseItem."""

    title = serializers.CharField(required=False, allow_blank=True)
    start_time = serializers.TimeField(
        required=False,
        allow_null=True,
        format='%H:%M',
        input_formats=['%H:%M', '%H:%M:%S', 'iso-8601'],
    )
    end_time = serializers.TimeField(
        required=False,
        allow_null=True,
        format='%H:%M',
        input_formats=['%H:%M', '%H:%M:%S', 'iso-8601'],
    )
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
            'start_time',
            'end_time',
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

    def validate(self, attrs):
        start_time = attrs.get('start_time', getattr(self.instance, 'start_time', None))
        end_time = attrs.get('end_time', getattr(self.instance, 'end_time', None))

        if self.instance is None and (start_time is None or end_time is None):
            raise serializers.ValidationError(
                {'detail': '시작 시각과 종료 시각을 모두 입력해주세요.'}
            )
        if start_time is not None and end_time is not None and end_time <= start_time:
            raise serializers.ValidationError('종료 시각은 시작 시각보다 늦어야 합니다.')
        return attrs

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
        d = self._effective_date(obj)
        wd = WEEKDAYS_KO[d.weekday()]
        if obj.start_time and obj.end_time:
            return f'{d.month}월 {d.day}일 ({wd}) · {obj.start_time:%H:%M}–{obj.end_time:%H:%M}'
        if obj.time_label:
            return obj.time_label
        return f'{d.month}월 {d.day}일 ({wd}) · 하루'

    def get_full_date_label(self, obj) -> str:
        d = self._effective_date(obj)
        wd = WEEKDAYS_KO[d.weekday()]
        return f'{d.year}년 {d.month}월 {d.day}일 ({wd})'
