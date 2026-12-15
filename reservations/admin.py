from django.contrib import admin

from .models import GuestInviteLink, Reservation, ReservationParticipant


@admin.register(Reservation)
class ReservationAdmin(admin.ModelAdmin):
    list_display = ('id', 'title', 'host', 'start_at', 'end_at', 'max_participants', 'status')
    list_filter = ('status', 'start_at')
    search_fields = ('id', 'title', 'host__nickname', 'host__email')


@admin.register(ReservationParticipant)
class ReservationParticipantAdmin(admin.ModelAdmin):
    list_display = (
        'id',
        'reservation',
        'participant_type',
        'user',
        'guest_nickname',
        'is_host',
        'invited_by',
    )
    list_filter = ('participant_type', 'is_host')
    search_fields = ('reservation__title', 'user__nickname', 'guest_nickname')


@admin.register(GuestInviteLink)
class GuestInviteLinkAdmin(admin.ModelAdmin):
    list_display = ('id', 'reservation', 'token', 'created_by', 'is_active', 'expires_at')
    list_filter = ('is_active',)
    search_fields = ('token', 'reservation__title', 'created_by__nickname')
