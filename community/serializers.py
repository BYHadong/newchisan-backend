from datetime import date, datetime, time
import logging
from zoneinfo import ZoneInfo

from django.utils import timezone
from rest_framework import serializers

from accounts.models import User

from .models import GoodsItem, Notice, TempUseItem

logger = logging.getLogger('community')

KST = ZoneInfo('Asia/Seoul')
WEEKDAYS_KO = ['월', '화', '수', '목', '금', '토', '일']


def _format_temp_use_duration(start_time: time, end_time: time) -> str:
    total_minutes = max(
        0, (end_time.hour * 60 + end_time.minute) - (start_time.hour * 60 + start_time.minute)
    )
    hours, minutes = divmod(total_minutes, 60)
    if hours and minutes:
        return f'{hours}시간 {minutes}분'
    if hours:
        return f'{hours}시간'
    return f'{minutes}분'


class GoodsItemSerializer(serializers.ModelSerializer):
    """Serializer for GoodsItem (supports multiple receivers)."""

    is_received = serializers.BooleanField(source='is_verified', read_only=True)
    created_by_id = serializers.IntegerField(source='created_by.id', read_only=True, allow_null=True)
    receiver_user_id = serializers.IntegerField(required=False, allow_null=True, write_only=True)
    receiver_user_ids = serializers.ListField(
        child=serializers.IntegerField(), required=False, allow_empty=True, write_only=True
    )
    receiver = serializers.CharField(required=False, allow_blank=True, max_length=300)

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
            'receiver_user_ids',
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

    def to_representation(self, instance):
        data = super().to_representation(instance)
        receivers = list(instance.receivers.all().order_by('id'))
        if not receivers and instance.receiver_user_id:
            receivers = [instance.receiver_user]
        data['receivers'] = [{'id': u.id, 'nickname': u.nickname} for u in receivers]
        data['receiver_user_ids'] = [u.id for u in receivers]
        data['receiver_user_id'] = receivers[0].id if receivers else None
        if receivers:
            data['receiver'] = ', '.join(u.nickname for u in receivers)
        return data

    def _resolve_receivers(self, attrs):
        """Return list of User objects, or None when no receiver input was supplied."""
        if 'receiver_user_ids' in attrs:
            ids = list(dict.fromkeys(attrs['receiver_user_ids']))
            users = {u.id: u for u in User.objects.filter(id__in=ids, is_active=True)}
            if len(users) != len(ids):
                raise serializers.ValidationError(
                    {'receiver_user_ids': '유효한 수령자 회원을 선택해주세요.'}
                )
            return [users[i] for i in ids]
        if attrs.get('receiver_user_id') is not None:
            user = User.objects.filter(id=attrs['receiver_user_id'], is_active=True).first()
            if user is None:
                raise serializers.ValidationError(
                    {'receiver_user_id': '유효한 수령자 회원을 선택해주세요.'}
                )
            return [user]
        raw = (attrs.get('receiver') or '').strip()
        if raw:
            names = [n.strip().lstrip('@').strip() for n in raw.split(',')]
            users = []
            for name in filter(None, names):
                user = User.objects.filter(nickname__iexact=name, is_active=True).first()
                if user is None:
                    raise serializers.ValidationError(
                        {'receiver': '존재하지 않는 회원입니다. 회원 검색으로 수령자를 선택해주세요.'}
                    )
                if user not in users:
                    users.append(user)
            return users
        return None

    def validate(self, attrs):
        users = self._resolve_receivers(attrs)
        if users is None and self.instance is None:
            raise serializers.ValidationError({'receiver': '수령자를 선택해주세요.'})
        if users is not None:
            if not users:
                raise serializers.ValidationError({'receiver': '수령자를 선택해주세요.'})
            request = self.context.get('request')
            me = getattr(request, 'user', None)
            if me is not None and getattr(me, 'id', None) and any(u.id == me.id for u in users):
                raise serializers.ValidationError(
                    {'receiver_user_ids': '자기 자신은 수령자로 지정할 수 없습니다.'}
                )
        for key in ('receiver_user_ids', 'receiver_user_id'):
            attrs.pop(key, None)
        attrs['_receiver_users'] = users
        return attrs

    def _apply_receivers(self, item, users):
        if users is None:
            return
        item.receivers.set(users)
        item.receiver_user = users[0]
        item.receiver = ', '.join(u.nickname for u in users)
        item.save(update_fields=['receiver_user', 'receiver'])

    def create(self, validated_data):
        users = validated_data.pop('_receiver_users', None)
        validated_data.pop('receiver', None)
        item = super().create(validated_data)
        self._apply_receivers(item, users)
        return item

    def update(self, instance, validated_data):
        users = validated_data.pop('_receiver_users', None)
        validated_data.pop('receiver', None)
        old_ids = None
        if users is not None:
            old_ids = sorted(instance.receivers.values_list('id', flat=True))
            if not old_ids and instance.receiver_user_id is not None:
                old_ids = [instance.receiver_user_id]
        item = super().update(instance, validated_data)
        self._apply_receivers(item, users)
        if users is not None:
            new_ids = sorted(u.id for u in users)
            if old_ids != new_ids and (
                item.is_verified
                or item.received_date != '미수령'
                or item.verified_by_id is not None
                or bool(item.verification_photo_asset)
            ):
                item.is_verified = False
                item.verified_by = None
                item.received_date = '미수령'
                item.verification_photo_asset = None
                item.save(
                    update_fields=[
                        'is_verified',
                        'verified_by',
                        'received_date',
                        'verification_photo_asset',
                    ]
                )
                actor_id = getattr(getattr(self.context.get('request'), 'user', None), 'id', None)
                logger.info(
                    'Goods receipt status reset to pending reason=receiver_list_changed id=%s actor_id=%s old_receivers=%s new_receivers=%s',
                    item.id,
                    actor_id,
                    old_ids,
                    new_ids,
                    extra={'function_name': 'GoodsItemSerializer.update'},
                )
        return item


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
    created_by_id = serializers.IntegerField(source='created_by.id', read_only=True, allow_null=True)
    status = serializers.SerializerMethodField()
    status_label = serializers.SerializerMethodField()
    effective_is_completed = serializers.SerializerMethodField()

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
            'created_by_id',
            'is_completed',
            'status',
            'status_label',
            'effective_is_completed',
            'created_at',
        )
        read_only_fields = (
            'id',
            'created_by_id',
            'is_completed',
            'status',
            'status_label',
            'effective_is_completed',
            'created_at',
        )

    def validate(self, attrs):
        start_time = attrs.get('start_time', getattr(self.instance, 'start_time', None))
        end_time = attrs.get('end_time', getattr(self.instance, 'end_time', None))

        if self.instance is None:
            now_kst = timezone.localtime(timezone.now(), KST)
            now_floor = now_kst.replace(second=0, microsecond=0)
            use_date = attrs.get('use_date') or now_kst.date()
            if use_date < now_kst.date():
                raise serializers.ValidationError('과거 날짜에는 임시 사용을 등록할 수 없습니다.')
            if use_date == now_kst.date() and start_time is not None:
                start_dt = datetime.combine(use_date, start_time, tzinfo=KST)
                if start_dt < now_floor:
                    raise serializers.ValidationError('과거 시각에는 임시 사용을 등록할 수 없습니다.')

        if self.instance is None and (start_time is None or end_time is None):
            raise serializers.ValidationError(
                {'detail': '시작 시각과 종료 시각을 모두 입력해주세요.'}
            )
        if start_time is not None and end_time is not None and end_time <= start_time:
            raise serializers.ValidationError('종료 시각은 시작 시각보다 늦어야 합니다.')
        return attrs

    def to_internal_value(self, data):
        mutable = dict(data)
        self._explicit_title = bool((mutable.get('title') or '').strip())
        if not self._explicit_title:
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

    def update(self, instance, validated_data):
        if 'detail_purpose' in validated_data and not getattr(self, '_explicit_title', False):
            detail = (validated_data.get('detail_purpose') or '').strip()
            if detail:
                validated_data['title'] = detail[:22] + ('...' if len(detail) > 22 else '')
        schedule_changed = any(
            k in validated_data for k in ('use_date', 'start_time', 'end_time')
        )
        was_completed = instance.is_completed
        item = super().update(instance, validated_data)
        if was_completed and schedule_changed:
            now = timezone.localtime(timezone.now(), KST)
            d = self._effective_date(item)
            end_t = item.end_time or time(23, 30)
            end_dt = datetime.combine(d, end_t, tzinfo=KST)
            if end_dt > now:
                item.is_completed = False
                item.save(update_fields=['is_completed'])
                actor_id = getattr(getattr(self.context.get('request'), 'user', None), 'id', None)
                logger.info(
                    'Temp use completion reset reason=rescheduled_to_future id=%s actor_id=%s use_date=%s end_time=%s',
                    item.id,
                    actor_id,
                    d,
                    end_t,
                    extra={'function_name': 'TempUseItemSerializer.update'},
                )
        return item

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
        st = obj.start_time or time(0, 0)
        et = obj.end_time or time(23, 30)
        dur = _format_temp_use_duration(st, et)
        return f'{d.month}월 {d.day}일 ({wd}) · {st:%H:%M} ~ {et:%H:%M} ({dur})'

    def get_full_date_label(self, obj) -> str:
        d = self._effective_date(obj)
        wd = WEEKDAYS_KO[d.weekday()]
        return f'{d.year}년 {d.month}월 {d.day}일 ({wd})'

    def _compute_effective_status(self, obj) -> tuple[str, str, bool]:
        if obj.is_completed:
            return ('COMPLETED', '사용 완료', True)
        now = timezone.localtime(timezone.now(), KST)
        d = self._effective_date(obj)
        start_t = obj.start_time or time(0, 0)
        end_t = obj.end_time or time(23, 30)
        start_dt = datetime.combine(d, start_t, tzinfo=KST)
        end_dt = datetime.combine(d, end_t, tzinfo=KST)
        if end_dt <= now:
            return ('COMPLETED', '사용 완료', True)
        if start_dt <= now < end_dt:
            return ('IN_PROGRESS', '사용 중', False)
        return ('UPCOMING', '예정', False)

    def get_status(self, obj) -> str:
        return self._compute_effective_status(obj)[0]

    def get_status_label(self, obj) -> str:
        return self._compute_effective_status(obj)[1]

    def get_effective_is_completed(self, obj) -> bool:
        return self._compute_effective_status(obj)[2]


class NoticeSerializer(serializers.ModelSerializer):
    """Serializer for party room Notice items."""

    category_label = serializers.CharField(source='get_category_display', read_only=True)
    author_id = serializers.IntegerField(source='author.id', read_only=True, allow_null=True)
    author_name = serializers.SerializerMethodField()

    class Meta:
        model = Notice
        fields = (
            'id',
            'title',
            'content',
            'category',
            'category_label',
            'is_pinned',
            'photo_assets',
            'author_id',
            'author_name',
            'created_at',
            'updated_at',
        )
        read_only_fields = (
            'id',
            'category_label',
            'author_id',
            'author_name',
            'created_at',
            'updated_at',
        )

    def _clean_text(self, value: str) -> str:
        return value.replace('\u200b', '').replace('\u200c', '').replace('\u200d', '').strip()

    def validate_title(self, value: str) -> str:
        cleaned = self._clean_text(value)
        if not cleaned:
            raise serializers.ValidationError('제목을 입력해주세요.')
        return cleaned

    def validate_content(self, value: str) -> str:
        cleaned = self._clean_text(value)
        if not cleaned:
            raise serializers.ValidationError('내용을 입력해주세요.')
        return value.strip()

    def validate_photo_assets(self, value):
        if not isinstance(value, list):
            raise serializers.ValidationError('첨부 이미지는 목록 형식이어야 합니다.')
        cleaned = [str(item).strip() for item in value if str(item).strip()]
        if len(cleaned) > 5:
            raise serializers.ValidationError('공지 첨부 이미지는 최대 5장까지 등록할 수 있습니다.')
        return cleaned

    def get_author_name(self, obj) -> str:
        if obj.author_id and obj.author and obj.author.nickname:
            return obj.author.nickname
        return '운영자'
