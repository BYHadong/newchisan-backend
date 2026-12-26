import logging
from datetime import timedelta

from django.contrib.auth.hashers import check_password, make_password
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import generics, status
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsMembershipOrAdmin
from community.storage import delete_media_by_url

from .models import GuestInviteLink, Reservation, ReservationParticipant
from .permissions import IsHostOrAdmin
from .serializers import ReservationSerializer, ReservationWriteSerializer

logger = logging.getLogger('reservations')

EXPIRY_OPTIONS = {
    '5m': timedelta(minutes=5),
    '30m': timedelta(minutes=30),
    '1h': timedelta(hours=1),
    '7d': timedelta(days=7),
    '30d': timedelta(days=30),
}
DEFAULT_EXPIRES_IN = '7d'


def cleanup_past_event_invite_links(now=None) -> int:
    """Delete guest invite links whose reservation has already ended (`end_at <= now`)."""
    cutoff = now or timezone.now()
    deleted_count, _ = GuestInviteLink.objects.filter(reservation__end_at__lte=cutoff).delete()
    if deleted_count:
        logger.info(
            'Cleaned up past-event guest invite links count=%s',
            deleted_count,
            extra={'function_name': 'cleanup_past_event_invite_links'},
        )
    return deleted_count


def _check_overlap(start_at, end_at, exclude_id=None, function_name='reservations._check_overlap'):
    qs = Reservation.objects.select_for_update().filter(
        status=Reservation.Status.CONFIRMED,
        start_at__lt=end_at,
        end_at__gt=start_at,
    )
    if exclude_id is not None:
        qs = qs.exclude(pk=exclude_id)
    if qs.exists():
        logger.warning(
            'Reservation overlap rejected start_at=%s end_at=%s exclude_id=%s',
            start_at.isoformat(),
            end_at.isoformat(),
            exclude_id,
            extra={'function_name': function_name},
        )
        raise ValidationError({'detail': '해당 시간대에 이미 확정된 예약이 존재합니다.'})


class ReservationListCreateView(generics.ListCreateAPIView):
    """List confirmed reservations or create a new reservation."""

    def get_permissions(self):
        if self.request.method == 'POST':
            return [IsMembershipOrAdmin()]
        return [AllowAny()]

    def get_serializer_class(self):
        if self.request.method == 'POST':
            return ReservationWriteSerializer
        return ReservationSerializer

    def get_queryset(self):
        cleanup_past_event_invite_links()
        qs = (
            Reservation.objects.filter(status=Reservation.Status.CONFIRMED)
            .select_related('host')
            .prefetch_related('participants__user', 'participants__invited_by', 'invite_links')
            .order_by('-start_at')
        )
        year = self.request.query_params.get('year')
        month = self.request.query_params.get('month')
        if year and month:
            try:
                qs = qs.filter(start_at__year=int(year), start_at__month=int(month))
            except ValueError:
                pass
        return qs

    def create(self, request, *args, **kwargs):
        serializer = ReservationWriteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        start_at = serializer.validated_data['start_at']
        end_at = serializer.validated_data['end_at']

        with transaction.atomic():
            _check_overlap(start_at, end_at, function_name='ReservationListCreateView.create')
            reservation = serializer.save(host=request.user)
            ReservationParticipant.objects.create(
                reservation=reservation,
                participant_type=ReservationParticipant.ParticipantType.MEMBER,
                user=request.user,
                is_host=True,
            )
            GuestInviteLink.objects.create(
                reservation=reservation,
                created_by=request.user,
            )

        out = ReservationSerializer(reservation)
        logger.info(
            'Reservation created id=%s host_id=%s',
            reservation.id,
            request.user.id,
            extra={'function_name': 'ReservationListCreateView.create'},
        )
        return Response(out.data, status=status.HTTP_201_CREATED)


class ReservationDetailView(generics.RetrieveUpdateDestroyAPIView):
    """Retrieve, update, or delete a reservation."""

    queryset = Reservation.objects.select_related('host').prefetch_related(
        'participants__user', 'participants__invited_by', 'invite_links'
    )

    def get_permissions(self):
        if self.request.method in ('PATCH', 'PUT', 'DELETE'):
            return [IsHostOrAdmin()]
        return [AllowAny()]

    def get_serializer_class(self):
        if self.request.method in ('PATCH', 'PUT'):
            return ReservationWriteSerializer
        return ReservationSerializer

    def update(self, request, *args, **kwargs):
        partial = kwargs.pop('partial', False)
        instance = self.get_object()
        old_image = instance.image_asset
        serializer = ReservationWriteSerializer(instance, data=request.data, partial=partial)
        serializer.is_valid(raise_exception=True)

        start_at = serializer.validated_data.get('start_at', instance.start_at)
        end_at = serializer.validated_data.get('end_at', instance.end_at)
        new_status = serializer.validated_data.get('status', instance.status)

        with transaction.atomic():
            if new_status == Reservation.Status.CONFIRMED:
                _check_overlap(
                    start_at,
                    end_at,
                    exclude_id=instance.pk,
                    function_name='ReservationDetailView.update',
                )
            reservation = serializer.save()

        if old_image and old_image != reservation.image_asset:
            delete_media_by_url(old_image)

        logger.info(
            'Reservation updated id=%s user_id=%s status=%s is_recruitment_closed=%s',
            reservation.id,
            request.user.id,
            reservation.status,
            reservation.is_recruitment_closed,
            extra={'function_name': 'ReservationDetailView.update'},
        )
        return Response(ReservationSerializer(reservation).data, status=status.HTTP_200_OK)

    def destroy(self, request, *args, **kwargs):
        instance = self.get_object()
        old_image = instance.image_asset
        reservation_id = instance.id
        instance.delete()
        if old_image:
            delete_media_by_url(old_image)
        logger.info(
            'Reservation deleted id=%s user_id=%s',
            reservation_id,
            request.user.id,
            extra={'function_name': 'ReservationDetailView.destroy'},
        )
        return Response(status=status.HTTP_204_NO_CONTENT)


class ReservationJoinView(APIView):
    """Authenticated user joins a reservation as a MEMBER participant."""

    permission_classes = (IsAuthenticated,)

    def post(self, request, pk):
        reservation = get_object_or_404(Reservation, pk=pk)
        fn = {'function_name': 'ReservationJoinView.post'}
        if reservation.status != Reservation.Status.CONFIRMED:
            logger.warning(
                'Join rejected reason=not_confirmed reservation_id=%s user_id=%s',
                reservation.id,
                request.user.id,
                extra=fn,
            )
            return Response(
                {'detail': '취소된 예약에는 참가할 수 없습니다.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if reservation.participants.filter(user=request.user).exists():
            logger.warning(
                'Join rejected reason=already_joined reservation_id=%s user_id=%s',
                reservation.id,
                request.user.id,
                extra=fn,
            )
            return Response(
                {'detail': '이미 참가 중인 예약입니다.'},
                status=status.HTTP_409_CONFLICT,
            )
        if reservation.is_recruitment_closed:
            logger.warning(
                'Join rejected reason=recruitment_closed reservation_id=%s user_id=%s',
                reservation.id,
                request.user.id,
                extra=fn,
            )
            return Response(
                {'detail': '모집이 마감된 예약입니다.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if reservation.participants.count() >= reservation.max_participants:
            logger.warning(
                'Join rejected reason=capacity_full reservation_id=%s user_id=%s',
                reservation.id,
                request.user.id,
                extra=fn,
            )
            return Response(
                {'detail': '모집 인원이 마감되었습니다.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            with transaction.atomic():
                ReservationParticipant.objects.create(
                    reservation=reservation,
                    participant_type=ReservationParticipant.ParticipantType.MEMBER,
                    user=request.user,
                    is_host=False,
                )
        except IntegrityError:
            logger.warning(
                'Join rejected reason=integrity_conflict reservation_id=%s user_id=%s',
                reservation.id,
                request.user.id,
                extra=fn,
            )
            return Response(
                {'detail': '이미 참가 중인 예약입니다.'},
                status=status.HTTP_409_CONFLICT,
            )
        logger.info(
            'User joined reservation id=%s user_id=%s',
            reservation.id,
            request.user.id,
            extra=fn,
        )
        return Response(ReservationSerializer(reservation).data, status=status.HTTP_200_OK)


class ReservationLeaveView(APIView):
    """Authenticated non-host participant leaves a reservation."""

    permission_classes = (IsAuthenticated,)

    def post(self, request, pk):
        reservation = get_object_or_404(Reservation, pk=pk)
        fn = {'function_name': 'ReservationLeaveView.post'}
        participant = reservation.participants.filter(user=request.user).first()
        if not participant:
            logger.warning(
                'Leave rejected reason=not_participating reservation_id=%s user_id=%s',
                reservation.id,
                request.user.id,
                extra=fn,
            )
            return Response(
                {'detail': '참가 중인 예약이 아닙니다.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if participant.is_host:
            logger.warning(
                'Leave rejected reason=host_cannot_leave reservation_id=%s user_id=%s',
                reservation.id,
                request.user.id,
                extra=fn,
            )
            return Response(
                {'detail': '호스트는 예약에서 나갈 수 없습니다.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        participant.delete()
        logger.info(
            'User left reservation id=%s user_id=%s',
            reservation.id,
            request.user.id,
            extra=fn,
        )
        return Response(ReservationSerializer(reservation).data, status=status.HTTP_200_OK)

    def delete(self, request, pk):
        return self.post(request, pk)


class ReservationInviteCreateView(APIView):
    """Create (or return) a guest invite link for a reservation."""

    permission_classes = (IsAuthenticated,)

    def post(self, request, pk):
        cleanup_past_event_invite_links()
        reservation = get_object_or_404(Reservation, pk=pk)
        fn = {'function_name': 'ReservationInviteCreateView.post'}
        if reservation.end_at <= timezone.now():
            logger.warning(
                'Invite create rejected reason=event_ended reservation_id=%s user_id=%s',
                reservation.id,
                request.user.id,
                extra=fn,
            )
            return Response(
                {'detail': '이미 종료된 모임의 초대 링크는 생성할 수 없습니다.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        is_member_participant = reservation.participants.filter(
            user=request.user,
            participant_type=ReservationParticipant.ParticipantType.MEMBER,
        ).exists()
        if request.user.role not in ('ADMIN', 'MEMBERSHIP') and not is_member_participant:
            logger.warning(
                'Invite create rejected reason=forbidden reservation_id=%s user_id=%s',
                reservation.id,
                request.user.id,
                extra=fn,
            )
            return Response(
                {'detail': '초대 링크를 생성할 권한이 없습니다.'},
                status=status.HTTP_403_FORBIDDEN,
            )

        expires_in = str(request.data.get('expires_in') or DEFAULT_EXPIRES_IN)
        delta = EXPIRY_OPTIONS.get(expires_in)
        if delta is None:
            logger.warning(
                'Invite create rejected reason=invalid_expiry reservation_id=%s user_id=%s expires_in=%s',
                reservation.id,
                request.user.id,
                expires_in,
                extra=fn,
            )
            return Response(
                {'detail': '만료 기간은 5m, 30m, 1h, 7d, 30d 중에서 선택해주세요.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        link = GuestInviteLink.objects.create(
            reservation=reservation,
            created_by=request.user,
            expires_at=timezone.now() + delta,
        )
        logger.info(
            'Guest invite created reservation_id=%s user_id=%s expires_in=%s',
            reservation.id,
            request.user.id,
            expires_in,
            extra=fn,
        )
        return Response(
            {
                'token': link.token,
                'invite_path': f'/invite/{link.token}',
                'inviter_name': request.user.nickname,
                'expires_at': link.expires_at,
                'is_expired': False,
                'can_register': True,
            },
            status=status.HTTP_201_CREATED,
        )


EXPIRED_DETAIL = '만료된 초대 링크입니다.'
INVALID_CREDENTIALS_DETAIL = '닉네임 또는 PIN이 올바르지 않습니다.'


def _is_expired(link) -> bool:
    return bool(link.expires_at and link.expires_at <= timezone.now())


def _get_invite_link(token):
    return get_object_or_404(
        GuestInviteLink.objects.select_related('reservation', 'created_by'),
        token=token,
        is_active=True,
    )


def _participants_payload(reservation):
    participants = reservation.participants.select_related('user').order_by('id')
    return [
        {
            'id': p.id,
            'nickname': p.display_nickname or '(이름 없음)',
            'participant_type': p.participant_type,
            'is_host': p.is_host,
            'is_guest': p.participant_type == ReservationParticipant.ParticipantType.GUEST,
        }
        for p in participants
    ]


def _expired_response():
    return Response({'detail': EXPIRED_DETAIL}, status=status.HTTP_410_GONE)


class InviteDetailView(APIView):
    """Publicly inspect an invite link, its reservation and participants."""

    permission_classes = (AllowAny,)

    def get(self, request, token):
        cleanup_past_event_invite_links()
        link = _get_invite_link(token)
        expired = _is_expired(link)
        reservation = link.reservation
        can_register = (
            (not expired)
            and (reservation.status == Reservation.Status.CONFIRMED)
            and (not reservation.is_recruitment_closed)
            and (reservation.participants.count() < reservation.max_participants)
        )
        return Response(
            {
                'token': link.token,
                'inviter_name': link.created_by.nickname,
                'is_active': link.is_active,
                'expires_at': link.expires_at,
                'is_expired': expired,
                'is_recruitment_closed': reservation.is_recruitment_closed,
                'can_register': can_register,
                'reservation': ReservationSerializer(reservation).data,
                'participants': _participants_payload(reservation),
            },
            status=status.HTTP_200_OK,
        )


class InviteJoinView(APIView):
    """Publicly join a reservation as a GUEST using an invite token + 4-digit PIN."""

    permission_classes = (AllowAny,)
    throttle_scope = 'invite'

    def post(self, request, token):
        cleanup_past_event_invite_links()
        link = _get_invite_link(token)
        fn = {'function_name': 'InviteJoinView.post'}
        if _is_expired(link):
            logger.warning(
                'Guest join rejected reason=link_expired reservation_id=%s',
                link.reservation_id,
                extra=fn,
            )
            return _expired_response()
        nickname = (
            request.data.get('nickname') or request.data.get('guest_nickname') or ''
        ).strip()
        pin = str(request.data.get('pin') or '').strip()
        if not nickname:
            logger.warning(
                'Guest join rejected reason=missing_nickname reservation_id=%s',
                link.reservation_id,
                extra=fn,
            )
            return Response(
                {'detail': '닉네임을 입력해주세요.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not (len(pin) == 4 and pin.isdigit() and pin.isascii()):
            logger.warning(
                'Guest join rejected reason=invalid_pin_format reservation_id=%s',
                link.reservation_id,
                extra=fn,
            )
            return Response(
                {'detail': 'PIN은 숫자 4자리로 입력해주세요.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        with transaction.atomic():
            reservation = Reservation.objects.select_for_update().get(pk=link.reservation_id)
            if reservation.status != Reservation.Status.CONFIRMED:
                logger.warning(
                    'Guest join rejected reason=not_confirmed reservation_id=%s',
                    reservation.id,
                    extra=fn,
                )
                return Response(
                    {'detail': '취소된 예약에는 참가할 수 없습니다.'},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if reservation.is_recruitment_closed:
                logger.warning(
                    'Guest join rejected reason=recruitment_closed reservation_id=%s',
                    reservation.id,
                    extra=fn,
                )
                return Response(
                    {'detail': '모집이 마감된 예약입니다.'},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if reservation.participants.count() >= reservation.max_participants:
                logger.warning(
                    'Guest join rejected reason=capacity_full reservation_id=%s',
                    reservation.id,
                    extra=fn,
                )
                return Response(
                    {'detail': '모집 인원이 마감되었습니다.'},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            taken = any(
                (p.display_nickname or '').lower() == nickname.lower()
                for p in reservation.participants.select_related('user')
            )
            if taken:
                logger.warning(
                    'Guest join rejected reason=duplicate_nickname reservation_id=%s',
                    reservation.id,
                    extra=fn,
                )
                return Response(
                    {'detail': '이미 사용 중인 닉네임입니다.'},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            participant = ReservationParticipant.objects.create(
                reservation=reservation,
                participant_type=ReservationParticipant.ParticipantType.GUEST,
                guest_nickname=nickname,
                guest_pin_hash=make_password(pin),
                invited_by=link.created_by,
            )
        logger.info(
            'Guest registered reservation_id=%s participant_id=%s',
            reservation.id,
            participant.id,
            extra=fn,
        )
        return Response(
            {
                'detail': '게스트 참가 신청이 완료되었습니다.',
                'inviter_name': link.created_by.nickname,
                'participant_id': participant.id,
                'reservation': ReservationSerializer(reservation).data,
                'participants': _participants_payload(reservation),
            },
            status=status.HTTP_201_CREATED,
        )


class InviteCancelView(APIView):
    """Guest cancels own registration with nickname + PIN (allowed until event ends)."""

    permission_classes = (AllowAny,)
    throttle_scope = 'invite'

    def post(self, request, token):
        cleanup_past_event_invite_links()
        link = _get_invite_link(token)
        nickname = (
            request.data.get('nickname') or request.data.get('guest_nickname') or ''
        ).strip()
        pin = str(request.data.get('pin') or '').strip()
        reservation = link.reservation
        participant = reservation.participants.filter(
            participant_type=ReservationParticipant.ParticipantType.GUEST,
            guest_nickname=nickname,
        ).first()
        if (
            not nickname
            or not pin
            or participant is None
            or not participant.guest_pin_hash
            or not check_password(pin, participant.guest_pin_hash)
        ):
            logger.warning(
                'Guest cancel rejected reason=invalid_credentials reservation_id=%s',
                reservation.id,
                extra={'function_name': 'InviteCancelView.post'},
            )
            return Response(
                {'detail': INVALID_CREDENTIALS_DETAIL},
                status=status.HTTP_403_FORBIDDEN,
            )
        participant.delete()
        logger.info(
            'Guest cancelled reservation_id=%s',
            reservation.id,
            extra={'function_name': 'InviteCancelView.post'},
        )
        return Response(
            {
                'detail': '등록이 취소되었습니다.',
                'participants': _participants_payload(reservation),
            },
            status=status.HTTP_200_OK,
        )


class ReservationParticipantDeleteView(APIView):
    """Host, ADMIN or the invite creator removes a guest participant."""

    permission_classes = (IsAuthenticated,)

    def delete(self, request, pk, participant_id):
        reservation = get_object_or_404(Reservation, pk=pk)
        participant = get_object_or_404(
            ReservationParticipant, pk=participant_id, reservation=reservation
        )
        user = request.user
        allowed = (
            user.role == 'ADMIN'
            or reservation.host_id == user.id
            or participant.invited_by_id == user.id
        )
        if not allowed or participant.is_host:
            logger.warning(
                'Participant remove rejected reason=forbidden reservation_id=%s participant_id=%s by=%s',
                reservation.id,
                participant_id,
                user.id,
                extra={'function_name': 'ReservationParticipantDeleteView.delete'},
            )
            return Response(
                {'detail': '참가자를 삭제할 권한이 없습니다.'},
                status=status.HTTP_403_FORBIDDEN,
            )
        participant.delete()
        logger.info(
            'Participant removed reservation_id=%s participant_id=%s by=%s',
            reservation.id,
            participant_id,
            user.id,
            extra={'function_name': 'ReservationParticipantDeleteView.delete'},
        )
        return Response(ReservationSerializer(reservation).data, status=status.HTTP_200_OK)
