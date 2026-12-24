from datetime import datetime
from zoneinfo import ZoneInfo

from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from accounts.models import User

from .models import GuestInviteLink, Reservation, ReservationParticipant

KST = ZoneInfo('Asia/Seoul')


class ReservationsAPITestCase(APITestCase):
    def setUp(self):
        self.admin = User.objects.create_user(
            email='admin@example.com',
            nickname='지민',
            password='password123!',
            role=User.Role.ADMIN,
        )
        self.member = User.objects.create_user(
            email='member@example.com',
            nickname='하늘',
            password='password123!',
            role=User.Role.MEMBERSHIP,
        )
        self.general = User.objects.create_user(
            email='general@example.com',
            nickname='지호',
            password='password123!',
            role=User.Role.GENERAL,
        )
        self.base_start = datetime(2026, 12, 1, 14, 0, tzinfo=KST)
        self.base_end = datetime(2026, 12, 1, 16, 0, tzinfo=KST)
        self.reservation = Reservation.objects.create(
            id='base-res-1201',
            title='기본 모임',
            notice='음료는 각자 지참해주세요.',
            start_at=self.base_start,
            end_at=self.base_end,
            host=self.member,
            max_participants=4,
            status=Reservation.Status.CONFIRMED,
        )
        ReservationParticipant.objects.create(
            reservation=self.reservation,
            participant_type=ReservationParticipant.ParticipantType.MEMBER,
            user=self.member,
            is_host=True,
        )
        self.invite_link = GuestInviteLink.objects.create(
            reservation=self.reservation,
            created_by=self.member,
            token='test-invite-token',
        )

    def test_general_cannot_create_reservation(self):
        self.client.force_authenticate(user=self.general)
        res = self.client.post(
            reverse('reservation-list-create'),
            {
                'title': '일반유저 예약',
                'start_at': datetime(2026, 12, 2, 14, 0, tzinfo=KST).isoformat(),
                'end_at': datetime(2026, 12, 2, 16, 0, tzinfo=KST).isoformat(),
            },
            format='json',
        )
        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)

    def test_overlap_rules(self):
        self.client.force_authenticate(user=self.member)
        url = reverse('reservation-list-create')

        # Exact overlap -> 400
        res = self.client.post(
            url,
            {
                'title': '정확히 겹침',
                'start_at': self.base_start.isoformat(),
                'end_at': self.base_end.isoformat(),
            },
            format='json',
        )
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)

        # Partial overlap -> 400
        res = self.client.post(
            url,
            {
                'title': '부분 겹침',
                'start_at': datetime(2026, 12, 1, 15, 0, tzinfo=KST).isoformat(),
                'end_at': datetime(2026, 12, 1, 17, 0, tzinfo=KST).isoformat(),
            },
            format='json',
        )
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)

        # Enclosed overlap -> 400
        res = self.client.post(
            url,
            {
                'title': '포함 겹침',
                'start_at': datetime(2026, 12, 1, 14, 30, tzinfo=KST).isoformat(),
                'end_at': datetime(2026, 12, 1, 15, 30, tzinfo=KST).isoformat(),
            },
            format='json',
        )
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)

        # Boundary non-overlap (16:00 - 18:00) -> 201
        res = self.client.post(
            url,
            {
                'title': '경계 비겹침',
                'start_at': datetime(2026, 12, 1, 16, 0, tzinfo=KST).isoformat(),
                'end_at': datetime(2026, 12, 1, 18, 0, tzinfo=KST).isoformat(),
            },
            format='json',
        )
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)

        # Cancelled reservation does not block
        Reservation.objects.create(
            id='cancelled-1203',
            title='취소된 예약',
            start_at=datetime(2026, 12, 3, 14, 0, tzinfo=KST),
            end_at=datetime(2026, 12, 3, 16, 0, tzinfo=KST),
            host=self.member,
            status=Reservation.Status.CANCELLED,
        )
        res = self.client.post(
            url,
            {
                'title': '취소 시간대 예약',
                'start_at': datetime(2026, 12, 3, 14, 0, tzinfo=KST).isoformat(),
                'end_at': datetime(2026, 12, 3, 16, 0, tzinfo=KST).isoformat(),
            },
            format='json',
        )
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)

    def test_join_leave_and_invite_permissions(self):
        # Non-participating GENERAL cannot create invite -> 403
        self.client.force_authenticate(user=self.general)
        inv_url = reverse('reservation-invite-create', kwargs={'pk': self.reservation.id})
        res = self.client.post(inv_url)
        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)

        # GENERAL joins -> 200
        join_res = self.client.post(reverse('reservation-join', kwargs={'pk': self.reservation.id}))
        self.assertEqual(join_res.status_code, status.HTTP_200_OK)
        self.assertEqual(len(join_res.data['participants']), 2)

        # Participating GENERAL can now create invite -> 201
        res = self.client.post(inv_url)
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        self.assertIn('token', res.data)

        # GENERAL leaves -> 200
        leave_res = self.client.post(reverse('reservation-leave', kwargs={'pk': self.reservation.id}))
        self.assertEqual(leave_res.status_code, status.HTTP_200_OK)
        self.assertEqual(len(leave_res.data['participants']), 1)

        # Host cannot leave -> 400
        self.client.force_authenticate(user=self.member)
        host_leave = self.client.post(reverse('reservation-leave', kwargs={'pk': self.reservation.id}))
        self.assertEqual(host_leave.status_code, status.HTTP_400_BAD_REQUEST)

    def test_public_guest_invite_and_join(self):
        self.client.credentials()
        detail_res = self.client.get(
            reverse('invite-detail', kwargs={'token': self.invite_link.token})
        )
        self.assertEqual(detail_res.status_code, status.HTTP_200_OK)
        self.assertEqual(detail_res.data['inviter_name'], '하늘')

        join_res = self.client.post(
            reverse('invite-join', kwargs={'token': self.invite_link.token}),
            {'nickname': '외부게스트'},
            format='json',
        )
        self.assertEqual(join_res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(join_res.data['inviter_name'], '하늘')
        self.assertEqual(len(join_res.data['reservation']['participants']), 2)

    def test_host_membership_can_update_and_delete_own_reservation(self):
        detail_url = reverse('reservation-detail', kwargs={'pk': self.reservation.id})

        # Host (MEMBERSHIP) can PATCH own reservation
        self.client.force_authenticate(user=self.member)
        patch_res = self.client.patch(detail_url, {'title': '수정된 모임'}, format='json')
        self.assertEqual(patch_res.status_code, status.HTTP_200_OK)
        self.assertEqual(patch_res.data['title'], '수정된 모임')

        # Another MEMBERSHIP user cannot PATCH or DELETE someone else's reservation
        other_member = User.objects.create_user(
            email='other_member@example.com',
            nickname='다른멤버',
            password='password123!',
            role=User.Role.MEMBERSHIP,
        )
        self.client.force_authenticate(user=other_member)
        self.assertEqual(
            self.client.patch(detail_url, {'title': '남의 모임 수정'}, format='json').status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.assertEqual(self.client.delete(detail_url).status_code, status.HTTP_403_FORBIDDEN)

        # Host (MEMBERSHIP) can DELETE own reservation
        self.client.force_authenticate(user=self.member)
        del_res = self.client.delete(detail_url)
        self.assertEqual(del_res.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(Reservation.objects.filter(pk=self.reservation.id).exists())

    def test_notice_loaded_on_list_and_detail(self):
        list_res = self.client.get(reverse('reservation-list-create'))
        self.assertEqual(list_res.status_code, status.HTTP_200_OK)
        self.assertEqual(list_res.data[0]['notice'], '음료는 각자 지참해주세요.')

        detail_res = self.client.get(
            reverse('reservation-detail', kwargs={'pk': self.reservation.id})
        )
        self.assertEqual(detail_res.status_code, status.HTTP_200_OK)
        self.assertEqual(detail_res.data['notice'], '음료는 각자 지참해주세요.')
