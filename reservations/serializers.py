from django.utils import timezone
from rest_framework import serializers

from .models import GuestInviteLink, Reservation, ReservationParticipant

WEEKDAYS_KO = ['월', '화', '수', '목', '금', '토', '일']


def _format_duration_ko(start_at, end_at) -> str:
    total_minutes = max(0, int((end_at - start_at).total_seconds() // 60))
    hours, minutes = divmod(total_minutes, 60)
    if hours and minutes:
        return f'{hours}시간 {minutes}분'
    if hours:
        return f'{hours}시간'
    if minutes:
        return f'{minutes}분'
    return '0분'


def _format_time_range_with_duration(local_start, local_end) -> str:
    duration = _format_duration_ko(local_start, local_end)
    start_hm = f'{local_start:%H:%M}'
    end_hm = f'{local_end:%H:%M}'
    day_diff = (local_end.date() - local_start.date()).days
    if day_diff <= 0:
        range_str = f'{start_hm} ~ {end_hm}'
    elif day_diff == 1:
        range_str = f'{start_hm} ~ 익일 {end_hm}'
    else:
        range_str = f'{start_hm} ~ {local_end.month}월 {local_end.day}일 {end_hm}'
    return f'{range_str} ({duration})'


class ReservationParticipantSerializer(serializers.ModelSerializer):
    """Serializer for reservation participants (members and guests)."""

    user_id = serializers.IntegerField(source='user.id', read_only=True, allow_null=True)
    user_nickname = serializers.CharField(
        source='user.nickname', read_only=True, allow_null=True
    )
    is_membership = serializers.SerializerMethodField()
    invited_by_name = serializers.CharField(
        source='invited_by.nickname', read_only=True, allow_null=True
    )
    nickname = serializers.SerializerMethodField()
    is_guest = serializers.SerializerMethodField()

    class Meta:
        model = ReservationParticipant
        fields = (
            'id',
            'participant_type',
            'user_id',
            'user_nickname',
            'guest_nickname',
            'nickname',
            'is_guest',
            'is_membership',
            'is_host',
            'invited_by_name',
        )

    def get_nickname(self, obj) -> str:
        return obj.display_nickname or '(이름 없음)'

    def get_is_guest(self, obj) -> bool:
        return obj.participant_type == ReservationParticipant.ParticipantType.GUEST

    def get_is_membership(self, obj) -> bool:
        if obj.user_id and obj.user:
            return obj.user.role in ('ADMIN', 'MEMBERSHIP')
        return False


class ReservationSerializer(serializers.ModelSerializer):
    """Serializer for Reservation matching the shared REST API contract."""

    host_id = serializers.IntegerField(source='host.id', read_only=True)
    host_name = serializers.SerializerMethodField()
    date_label = serializers.SerializerMethodField()
    full_date_time_label = serializers.SerializerMethodField()
    status = serializers.SerializerMethodField()
    reservation_status = serializers.CharField(source='status', read_only=True)
    invite_token = serializers.SerializerMethodField()
    participants = ReservationParticipantSerializer(many=True, read_only=True)

    class Meta:
        model = Reservation
        fields = (
            'id',
            'title',
            'description',
            'notice',
            'start_at',
            'end_at',
            'date_label',
            'full_date_time_label',
            'host_id',
            'host_name',
            'max_participants',
            'is_recruitment_closed',
            'status',
            'reservation_status',
            'image_asset',
            'invite_token',
            'participants',
        )
        read_only_fields = ('id', 'host_id', 'host_name', 'is_recruitment_closed')

    def get_host_name(self, obj) -> str:
        if obj.host_id and obj.host and obj.host.nickname:
            return obj.host.nickname
        host_p = next((p for p in obj.participants.all() if p.is_host), None)
        return (host_p.display_nickname if host_p else '') or '(이름 없음)'

    def get_date_label(self, obj) -> str:
        local_start = timezone.localtime(obj.start_at)
        local_end = timezone.localtime(obj.end_at)
        weekday = WEEKDAYS_KO[local_start.weekday()]
        time_part = _format_time_range_with_duration(local_start, local_end)
        return f'{local_start.month}월 {local_start.day}일 ({weekday}) · {time_part}'

    def get_full_date_time_label(self, obj) -> str:
        local_start = timezone.localtime(obj.start_at)
        local_end = timezone.localtime(obj.end_at)
        weekday = WEEKDAYS_KO[local_start.weekday()]
        time_part = _format_time_range_with_duration(local_start, local_end)
        return (
            f'{local_start.year}년 {local_start.month}월 {local_start.day}일 ({weekday})'
            f' · {time_part}'
        )

    def get_status(self, obj) -> str:
        if obj.status == Reservation.Status.CANCELLED:
            return '취소됨'
        if obj.is_recruitment_closed or obj.participants.count() >= obj.max_participants:
            return '모집 마감'
        return '모집 중'

    def get_invite_token(self, obj) -> str | None:
        link = obj.invite_links.filter(is_active=True).order_by('-created_at').first()
        return link.token if link else None


class ReservationWriteSerializer(serializers.ModelSerializer):
    """Serializer for creating/updating a Reservation."""

    class Meta:
        model = Reservation
        fields = (
            'title',
            'description',
            'notice',
            'start_at',
            'end_at',
            'max_participants',
            'image_asset',
            'status',
            'is_recruitment_closed',
        )
        extra_kwargs = {
            'status': {'required': False},
            'is_recruitment_closed': {'required': False},
        }

    def validate(self, attrs):
        start_at = attrs.get('start_at', getattr(self.instance, 'start_at', None))
        end_at = attrs.get('end_at', getattr(self.instance, 'end_at', None))
        if self.instance is None and start_at is not None:
            now_floor = timezone.localtime(timezone.now()).replace(second=0, microsecond=0)
            if timezone.localtime(start_at) < now_floor:
                raise serializers.ValidationError(
                    '과거 날짜 및 시간에는 예약을 생성할 수 없습니다.'
                )
        if start_at and end_at and end_at <= start_at:
            raise serializers.ValidationError('종료 시간은 시작 시간보다 늦어야 합니다.')
        return attrs
