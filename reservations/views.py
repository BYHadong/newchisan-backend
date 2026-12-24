import logging

from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import generics, status
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsMembershipOrAdmin

from .models import GuestInviteLink, Reservation, ReservationParticipant
from .permissions import IsHostOrAdmin
from .serializers import ReservationSerializer, ReservationWriteSerializer

logger = logging.getLogger('reservations')


def _check_overlap(start_at, end_at, exclude_id=None):
    qs = Reservation.objects.select_for_update().filter(
        status=Reservation.Status.CONFIRMED,
        start_at__lt=end_at,
        end_at__gt=start_at,
    )
    if exclude_id is not None:
        qs = qs.exclude(pk=exclude_id)
    if qs.exists():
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
        qs = (
            Reservation.objects.filter(status=Reservation.Status.CONFIRMED)
            .select_related('host')
            .prefetch_related('participants__user', 'participants__invited_by', 'invite_links')
            .order_by('start_at')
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
            _check_overlap(start_at, end_at)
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
        logger.info('Reservation created id=%s host_id=%s', reservation.id, request.user.id)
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
        serializer = ReservationWriteSerializer(instance, data=request.data, partial=partial)
        serializer.is_valid(raise_exception=True)

        start_at = serializer.validated_data.get('start_at', instance.start_at)
        end_at = serializer.validated_data.get('end_at', instance.end_at)
        new_status = serializer.validated_data.get('status', instance.status)

        with transaction.atomic():
            if new_status == Reservation.Status.CONFIRMED:
                _check_overlap(start_at, end_at, exclude_id=instance.pk)
            reservation = serializer.save()

        return Response(ReservationSerializer(reservation).data, status=status.HTTP_200_OK)


class ReservationJoinView(APIView):
    """Authenticated user joins a reservation as a MEMBER participant."""

    permission_classes = (IsAuthenticated,)

    def post(self, request, pk):
        reservation = get_object_or_404(Reservation, pk=pk)
        if reservation.status != Reservation.Status.CONFIRMED:
            return Response(
                {'detail': '취소된 예약에는 참가할 수 없습니다.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if reservation.participants.filter(user=request.user).exists():
            return Response(
                {'detail': '이미 참가 중인 예약입니다.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if reservation.participants.count() >= reservation.max_participants:
            return Response(
                {'detail': '모집 인원이 마감되었습니다.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        ReservationParticipant.objects.create(
            reservation=reservation,
            participant_type=ReservationParticipant.ParticipantType.MEMBER,
            user=request.user,
            is_host=False,
        )
        logger.info('User joined reservation id=%s user_id=%s', reservation.id, request.user.id)
        return Response(ReservationSerializer(reservation).data, status=status.HTTP_200_OK)


class ReservationLeaveView(APIView):
    """Authenticated non-host participant leaves a reservation."""

    permission_classes = (IsAuthenticated,)

    def post(self, request, pk):
        reservation = get_object_or_404(Reservation, pk=pk)
        participant = reservation.participants.filter(user=request.user).first()
        if not participant:
            return Response(
                {'detail': '참가 중인 예약이 아닙니다.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if participant.is_host:
            return Response(
                {'detail': '호스트는 예약에서 나갈 수 없습니다.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        participant.delete()
        return Response(ReservationSerializer(reservation).data, status=status.HTTP_200_OK)

    def delete(self, request, pk):
        return self.post(request, pk)


class ReservationInviteCreateView(APIView):
    """Create (or return) a guest invite link for a reservation."""

    permission_classes = (IsAuthenticated,)

    def post(self, request, pk):
        reservation = get_object_or_404(Reservation, pk=pk)
        is_member_participant = reservation.participants.filter(
            user=request.user,
            participant_type=ReservationParticipant.ParticipantType.MEMBER,
        ).exists()
        if request.user.role not in ('ADMIN', 'MEMBERSHIP') and not is_member_participant:
            return Response(
                {'detail': '초대 링크를 생성할 권한이 없습니다.'},
                status=status.HTTP_403_FORBIDDEN,
            )

        link = GuestInviteLink.objects.create(
            reservation=reservation,
            created_by=request.user,
        )
        return Response(
            {
                'token': link.token,
                'invite_path': f'/invite/{link.token}',
                'inviter_name': request.user.nickname,
            },
            status=status.HTTP_201_CREATED,
        )


def _get_active_invite_link(token):
    link = get_object_or_404(
        GuestInviteLink.objects.select_related('reservation', 'created_by'),
        token=token,
        is_active=True,
    )
    if link.expires_at and link.expires_at <= timezone.now():
        return None
    return link


class InviteDetailView(APIView):
    """Publicly inspect an invite link and its reservation."""

    permission_classes = (AllowAny,)

    def get(self, request, token):
        link = _get_active_invite_link(token)
        if not link:
            return Response(
                {'detail': '만료되었거나 유효하지 않은 초대 링크입니다.'},
                status=status.HTTP_404_NOT_FOUND,
            )
        return Response(
            {
                'token': link.token,
                'inviter_name': link.created_by.nickname,
                'is_active': link.is_active,
                'reservation': ReservationSerializer(link.reservation).data,
            },
            status=status.HTTP_200_OK,
        )


class InviteJoinView(APIView):
    """Publicly join a reservation as a GUEST using an invite token."""

    permission_classes = (AllowAny,)

    def post(self, request, token):
        link = _get_active_invite_link(token)
        if not link:
            return Response(
                {'detail': '만료되었거나 유효하지 않은 초대 링크입니다.'},
                status=status.HTTP_404_NOT_FOUND,
            )
        nickname = (
            request.data.get('nickname') or request.data.get('guest_nickname') or ''
        ).strip()
        if not nickname:
            return Response(
                {'detail': '닉네임을 입력해주세요.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        reservation = link.reservation
        if reservation.status != Reservation.Status.CONFIRMED:
            return Response(
                {'detail': '취소된 예약에는 참가할 수 없습니다.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if reservation.participants.count() >= reservation.max_participants:
            return Response(
                {'detail': '모집 인원이 마감되었습니다.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        ReservationParticipant.objects.create(
            reservation=reservation,
            participant_type=ReservationParticipant.ParticipantType.GUEST,
            guest_nickname=nickname,
            invited_by=link.created_by,
        )
        return Response(
            {
                'detail': '게스트 참가 신청이 완료되었습니다.',
                'inviter_name': link.created_by.nickname,
                'reservation': ReservationSerializer(reservation).data,
            },
            status=status.HTTP_201_CREATED,
        )
