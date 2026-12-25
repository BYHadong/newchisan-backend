import secrets
import uuid

from django.conf import settings
from django.db import models


def generate_reservation_id():
    return uuid.uuid4().hex[:12]


def generate_invite_token():
    return secrets.token_urlsafe(16)


class Reservation(models.Model):
    """Party room reservation."""

    class Status(models.TextChoices):
        CONFIRMED = 'CONFIRMED', '확정'
        CANCELLED = 'CANCELLED', '취소'

    id = models.CharField(
        primary_key=True,
        max_length=64,
        default=generate_reservation_id,
        editable=False,
    )
    title = models.CharField(max_length=120)
    description = models.TextField(blank=True, default='')
    notice = models.TextField(blank=True, default='')
    start_at = models.DateTimeField()
    end_at = models.DateTimeField()
    host = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='hosted_reservations',
    )
    max_participants = models.PositiveIntegerField(default=8)
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.CONFIRMED,
    )
    is_recruitment_closed = models.BooleanField(default=False)
    image_asset = models.CharField(
        max_length=1000,
        blank=True,
        default='assets/images/event_book.png',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['start_at']

    def __str__(self):
        return f'{self.title} ({self.start_at:%Y-%m-%d %H:%M})'


class ReservationParticipant(models.Model):
    """Participant in a reservation (member or guest)."""

    class ParticipantType(models.TextChoices):
        MEMBER = 'MEMBER', '회원'
        GUEST = 'GUEST', '게스트'

    reservation = models.ForeignKey(
        Reservation,
        on_delete=models.CASCADE,
        related_name='participants',
    )
    participant_type = models.CharField(
        max_length=20,
        choices=ParticipantType.choices,
        default=ParticipantType.MEMBER,
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name='reservation_participations',
    )
    guest_nickname = models.CharField(max_length=50, blank=True, default='')
    guest_pin_hash = models.CharField(max_length=128, blank=True, default='')
    is_host = models.BooleanField(default=False)
    invited_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='invited_participants',
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['id']
        constraints = [
            models.UniqueConstraint(
                fields=['reservation', 'user'],
                condition=models.Q(user__isnull=False),
                name='uniq_reservation_user_participant',
            ),
        ]

    @property
    def display_nickname(self) -> str:
        if self.user_id and self.user and self.user.nickname:
            return self.user.nickname
        return self.guest_nickname or ''

    def __str__(self):
        name = self.user.nickname if self.user else self.guest_nickname
        return f'{self.reservation_id}: {name} ({self.participant_type})'


class GuestInviteLink(models.Model):
    """Shareable invite link for guest registration."""

    reservation = models.ForeignKey(
        Reservation,
        on_delete=models.CASCADE,
        related_name='invite_links',
    )
    token = models.CharField(
        max_length=64,
        unique=True,
        default=generate_invite_token,
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='created_invite_links',
    )
    is_active = models.BooleanField(default=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.reservation_id} -> {self.token}'
