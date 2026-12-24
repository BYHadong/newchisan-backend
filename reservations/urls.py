from django.urls import path

from .views import (
    InviteCancelView,
    ReservationParticipantDeleteView,
    InviteDetailView,
    InviteJoinView,
    ReservationDetailView,
    ReservationInviteCreateView,
    ReservationJoinView,
    ReservationLeaveView,
    ReservationListCreateView,
)

urlpatterns = [
    path('reservations/', ReservationListCreateView.as_view(), name='reservation-list-create'),
    path('reservations/<str:pk>/', ReservationDetailView.as_view(), name='reservation-detail'),
    path('reservations/<str:pk>/join/', ReservationJoinView.as_view(), name='reservation-join'),
    path('reservations/<str:pk>/leave/', ReservationLeaveView.as_view(), name='reservation-leave'),
    path(
        'reservations/<str:pk>/invites/',
        ReservationInviteCreateView.as_view(),
        name='reservation-invite-create',
    ),
    path('invites/<str:token>/', InviteDetailView.as_view(), name='invite-detail'),
    path('invites/<str:token>/join/', InviteJoinView.as_view(), name='invite-join'),
    path('invites/<str:token>/cancel/', InviteCancelView.as_view(), name='invite-cancel'),
    path(
        'reservations/<str:pk>/participants/<int:participant_id>/',
        ReservationParticipantDeleteView.as_view(),
        name='reservation-participant-delete',
    ),
]
