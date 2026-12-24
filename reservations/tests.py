from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from django.urls import reverse
from django.utils import timezone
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
            {'nickname': '외부게스트', 'pin': '1234'},
            format='json',
        )
        self.assertEqual(join_res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(join_res.data['inviter_name'], '하늘')
        self.assertEqual(len(join_res.data['reservation']['participants']), 2)
        self.assertEqual(len(join_res.data['participants']), 2)

    def test_guest_pin_validation_cancel_and_host_removal(self):
        join_url = reverse('invite-join', kwargs={'token': self.invite_link.token})
        cancel_url = reverse('invite-cancel', kwargs={'token': self.invite_link.token})

        for bad_pin in ('', '12', '12345', 'abcd'):
            res = self.client.post(join_url, {'nickname': '게스트', 'pin': bad_pin}, format='json')
            self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)

        ok = self.client.post(join_url, {'nickname': '게스트', 'pin': '4321'}, format='json')
        self.assertEqual(ok.status_code, status.HTTP_201_CREATED)
        guest = ReservationParticipant.objects.get(pk=ok.data['participant_id'])
        self.assertNotEqual(guest.guest_pin_hash, '4321')

        dup = self.client.post(join_url, {'nickname': '게스트', 'pin': '1111'}, format='json')
        self.assertEqual(dup.status_code, status.HTTP_400_BAD_REQUEST)

        wrong = self.client.post(cancel_url, {'nickname': '게스트', 'pin': '0000'}, format='json')
        self.assertEqual(wrong.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(wrong.data['detail'], '닉네임 또는 PIN이 올바르지 않습니다.')

        good = self.client.post(cancel_url, {'nickname': '게스트', 'pin': '4321'}, format='json')
        self.assertEqual(good.status_code, status.HTTP_200_OK)
        self.assertEqual(len(good.data['participants']), 1)

        # Host removes a guest from authenticated detail; GENERAL cannot.
        again = self.client.post(join_url, {'nickname': '게스트2', 'pin': '1357'}, format='json')
        pid = again.data['participant_id']
        del_url = reverse(
            'reservation-participant-delete',
            kwargs={'pk': self.reservation.id, 'participant_id': pid},
        )
        self.client.force_authenticate(user=self.general)
        self.assertEqual(self.client.delete(del_url).status_code, status.HTTP_403_FORBIDDEN)
        self.client.force_authenticate(user=self.member)
        self.assertEqual(self.client.delete(del_url).status_code, status.HTTP_200_OK)
        self.assertFalse(ReservationParticipant.objects.filter(pk=pid).exists())

    def test_expired_invite_returns_410_and_invite_expiry_options(self):
        self.invite_link.expires_at = timezone.now() - timedelta(minutes=1)
        self.invite_link.save()
        kwargs = {'token': self.invite_link.token}
        res = self.client.get(reverse('invite-detail', kwargs=kwargs))
        self.assertEqual(res.status_code, status.HTTP_410_GONE)
        self.assertEqual(res.data['detail'], '만료된 초대 링크입니다.')
        for name in ('invite-join', 'invite-cancel'):
            r = self.client.post(
                reverse(name, kwargs=kwargs), {'nickname': 'x', 'pin': '1234'}, format='json'
            )
            self.assertEqual(r.status_code, status.HTTP_410_GONE)

        self.client.force_authenticate(user=self.member)
        inv_url = reverse('reservation-invite-create', kwargs={'pk': self.reservation.id})
        default = self.client.post(inv_url)
        self.assertEqual(default.status_code, status.HTTP_201_CREATED)
        self.assertFalse(default.data['is_expired'])
        five = self.client.post(inv_url, {'expires_in': '5m'}, format='json')
        self.assertEqual(five.status_code, status.HTTP_201_CREATED)
        delta = five.data['expires_at'] - timezone.now()
        self.assertTrue(timedelta(minutes=4) < delta <= timedelta(minutes=5))
        bad = self.client.post(inv_url, {'expires_in': '2d'}, format='json')
        self.assertEqual(bad.status_code, status.HTTP_400_BAD_REQUEST)

    def test_join_cancel_rejoin_and_nicknames(self):
        self.client.force_authenticate(user=self.general)
        join_url = reverse('reservation-join', kwargs={'pk': self.reservation.id})
        leave_url = reverse('reservation-leave', kwargs={'pk': self.reservation.id})
        first = self.client.post(join_url)
        self.assertEqual(first.status_code, status.HTTP_200_OK)
        self.assertEqual(self.client.post(join_url).status_code, status.HTTP_409_CONFLICT)
        self.assertEqual(self.client.post(leave_url).status_code, status.HTTP_200_OK)
        again = self.client.post(join_url)
        self.assertEqual(again.status_code, status.HTTP_200_OK)
        nicknames = [p['nickname'] for p in again.data['participants']]
        self.assertEqual(nicknames, ['하늘', '지호'])
        self.assertEqual(again.data['host_name'], '하늘')
        self.assertEqual(
            ReservationParticipant.objects.filter(
                reservation=self.reservation, user=self.general
            ).count(),
            1,
        )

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
