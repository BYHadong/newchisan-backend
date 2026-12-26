from datetime import datetime, timedelta
from io import StringIO
from zoneinfo import ZoneInfo

from django.core.cache import cache
from django.core.management import call_command
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from accounts.models import User

from .models import GuestInviteLink, Reservation, ReservationParticipant

KST = ZoneInfo('Asia/Seoul')


class ReservationsAPITestCase(APITestCase):
    def setUp(self):
        cache.clear()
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
        self.base_start = datetime(2027, 12, 1, 14, 0, tzinfo=KST)
        self.base_end = datetime(2027, 12, 1, 16, 0, tzinfo=KST)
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
                'start_at': datetime(2027, 12, 2, 14, 0, tzinfo=KST).isoformat(),
                'end_at': datetime(2027, 12, 2, 16, 0, tzinfo=KST).isoformat(),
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
                'start_at': datetime(2027, 12, 1, 15, 0, tzinfo=KST).isoformat(),
                'end_at': datetime(2027, 12, 1, 17, 0, tzinfo=KST).isoformat(),
            },
            format='json',
        )
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)

        # Enclosed overlap -> 400
        res = self.client.post(
            url,
            {
                'title': '포함 겹침',
                'start_at': datetime(2027, 12, 1, 14, 30, tzinfo=KST).isoformat(),
                'end_at': datetime(2027, 12, 1, 15, 30, tzinfo=KST).isoformat(),
            },
            format='json',
        )
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)

        # Boundary non-overlap (16:00 - 18:00) -> 201
        res = self.client.post(
            url,
            {
                'title': '경계 비겹침',
                'start_at': datetime(2027, 12, 1, 16, 0, tzinfo=KST).isoformat(),
                'end_at': datetime(2027, 12, 1, 18, 0, tzinfo=KST).isoformat(),
            },
            format='json',
        )
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)

        # Cancelled reservation does not block
        Reservation.objects.create(
            id='cancelled-1203',
            title='취소된 예약',
            start_at=datetime(2027, 12, 3, 14, 0, tzinfo=KST),
            end_at=datetime(2027, 12, 3, 16, 0, tzinfo=KST),
            host=self.member,
            status=Reservation.Status.CANCELLED,
        )
        res = self.client.post(
            url,
            {
                'title': '취소 시간대 예약',
                'start_at': datetime(2027, 12, 3, 14, 0, tzinfo=KST).isoformat(),
                'end_at': datetime(2027, 12, 3, 16, 0, tzinfo=KST).isoformat(),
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
        kwargs = {'token': self.invite_link.token}
        # Register a guest before link expires
        joined = self.client.post(
            reverse('invite-join', kwargs=kwargs),
            {'nickname': '기존게스트', 'pin': '9876'},
            format='json',
        )
        self.assertEqual(joined.status_code, status.HTTP_201_CREATED)

        # Expire the link while reservation is still in the future
        self.invite_link.expires_at = timezone.now() - timedelta(minutes=1)
        self.invite_link.save()

        # Landing GET still returns 200 with is_expired=True, can_register=False, and participants
        res = self.client.get(reverse('invite-detail', kwargs=kwargs))
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertTrue(res.data['is_expired'])
        self.assertFalse(res.data['can_register'])
        self.assertEqual([p['nickname'] for p in res.data['participants']], ['하늘', '기존게스트'])

        # New guest join on expired link returns 410 GONE
        r_join = self.client.post(
            reverse('invite-join', kwargs=kwargs),
            {'nickname': '신규게스트', 'pin': '1234'},
            format='json',
        )
        self.assertEqual(r_join.status_code, status.HTTP_410_GONE)
        self.assertEqual(r_join.data['detail'], '만료된 초대 링크입니다.')

        # Existing guest can still cancel with valid nickname + PIN before event ends
        r_wrong = self.client.post(
            reverse('invite-cancel', kwargs=kwargs),
            {'nickname': '기존게스트', 'pin': '0000'},
            format='json',
        )
        self.assertEqual(r_wrong.status_code, status.HTTP_403_FORBIDDEN)
        r_cancel = self.client.post(
            reverse('invite-cancel', kwargs=kwargs),
            {'nickname': '기존게스트', 'pin': '9876'},
            format='json',
        )
        self.assertEqual(r_cancel.status_code, status.HTTP_200_OK)
        self.assertEqual([p['nickname'] for p in r_cancel.data['participants']], ['하늘'])

        self.client.force_authenticate(user=self.member)
        inv_url = reverse('reservation-invite-create', kwargs={'pk': self.reservation.id})
        default = self.client.post(inv_url)
        self.assertEqual(default.status_code, status.HTTP_201_CREATED)
        self.assertFalse(default.data['is_expired'])
        self.assertTrue(default.data['can_register'])
        five = self.client.post(inv_url, {'expires_in': '5m'}, format='json')
        self.assertEqual(five.status_code, status.HTTP_201_CREATED)
        delta = five.data['expires_at'] - timezone.now()
        self.assertTrue(timedelta(minutes=4) < delta <= timedelta(minutes=5))
        bad = self.client.post(inv_url, {'expires_in': '2d'}, format='json')
        self.assertEqual(bad.status_code, status.HTTP_400_BAD_REQUEST)

    def test_past_event_invite_deletion_and_cleanup_command(self):
        past_res = Reservation.objects.create(
            id='past-res-01',
            title='종료된 모임',
            start_at=timezone.now() - timedelta(hours=3),
            end_at=timezone.now() - timedelta(hours=1),
            host=self.member,
            status=Reservation.Status.CONFIRMED,
        )
        self.client.force_authenticate(user=self.member)
        create_past = self.client.post(
            reverse('reservation-invite-create', kwargs={'pk': past_res.id})
        )
        self.assertEqual(create_past.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(
            create_past.data['detail'], '이미 종료된 모임의 초대 링크는 생성할 수 없습니다.'
        )

        GuestInviteLink.objects.create(
            reservation=past_res,
            created_by=self.member,
            token='past-token-auto',
        )
        self.client.credentials()
        detail_past = self.client.get(
            reverse('invite-detail', kwargs={'token': 'past-token-auto'})
        )
        self.assertEqual(detail_past.status_code, status.HTTP_404_NOT_FOUND)
        self.assertFalse(GuestInviteLink.objects.filter(token='past-token-auto').exists())

        GuestInviteLink.objects.create(
            reservation=past_res,
            created_by=self.member,
            token='past-token-cmd',
        )
        out = StringIO()
        call_command('cleanup_expired_invites', stdout=out)
        self.assertFalse(GuestInviteLink.objects.filter(token='past-token-cmd').exists())
        self.assertTrue(GuestInviteLink.objects.filter(token=self.invite_link.token).exists())

    def test_reservation_time_range_and_duration_labels(self):
        detail_res = self.client.get(
            reverse('reservation-detail', kwargs={'pk': self.reservation.id})
        )
        self.assertEqual(detail_res.status_code, status.HTTP_200_OK)
        self.assertEqual(detail_res.data['date_label'], '12월 1일 (수) · 14:00 ~ 16:00 (2시간)')
        self.assertEqual(
            detail_res.data['full_date_time_label'],
            '2027년 12월 1일 (수) · 14:00 ~ 16:00 (2시간)',
        )

        overnight = Reservation.objects.create(
            id='overnight-1231',
            title='연말 카운트다운',
            start_at=datetime(2027, 12, 31, 20, 0, tzinfo=KST),
            end_at=datetime(2028, 1, 1, 0, 0, tzinfo=KST),
            host=self.member,
            status=Reservation.Status.CONFIRMED,
        )
        ov_res = self.client.get(reverse('reservation-detail', kwargs={'pk': overnight.id}))
        self.assertEqual(
            ov_res.data['date_label'], '12월 31일 (금) · 20:00 ~ 익일 00:00 (4시간)'
        )
        self.assertEqual(
            ov_res.data['full_date_time_label'],
            '2027년 12월 31일 (금) · 20:00 ~ 익일 00:00 (4시간)',
        )

        half_hour = Reservation.objects.create(
            id='half-hour-1205',
            title='짧은 티타임',
            start_at=datetime(2027, 12, 5, 14, 0, tzinfo=KST),
            end_at=datetime(2027, 12, 5, 16, 30, tzinfo=KST),
            host=self.member,
            status=Reservation.Status.CONFIRMED,
        )
        hh_res = self.client.get(reverse('reservation-detail', kwargs={'pk': half_hour.id}))
        self.assertEqual(
            hh_res.data['date_label'], '12월 5일 (일) · 14:00 ~ 16:30 (2시간 30분)'
        )

        multiday = Reservation.objects.create(
            id='multiday-1210',
            title='주말 합숙 해커톤',
            start_at=datetime(2027, 12, 10, 14, 0, tzinfo=KST),
            end_at=datetime(2027, 12, 12, 16, 0, tzinfo=KST),
            host=self.member,
            status=Reservation.Status.CONFIRMED,
        )
        md_res = self.client.get(reverse('reservation-detail', kwargs={'pk': multiday.id}))
        self.assertEqual(
            md_res.data['date_label'], '12월 10일 (금) · 14:00 ~ 12월 12일 16:00 (50시간)'
        )

    def test_recruitment_closed_toggle_and_join_blocking(self):
        detail_url = reverse('reservation-detail', kwargs={'pk': self.reservation.id})
        join_url = reverse('reservation-join', kwargs={'pk': self.reservation.id})
        leave_url = reverse('reservation-leave', kwargs={'pk': self.reservation.id})
        inv_detail_url = reverse('invite-detail', kwargs={'token': self.invite_link.token})
        inv_join_url = reverse('invite-join', kwargs={'token': self.invite_link.token})

        # Existing member joins while open
        self.client.force_authenticate(user=self.general)
        self.assertEqual(self.client.post(join_url).status_code, status.HTTP_200_OK)

        # Non-host cannot toggle recruitment closed
        self.assertEqual(
            self.client.patch(
                detail_url, {'is_recruitment_closed': True}, format='json'
            ).status_code,
            status.HTTP_403_FORBIDDEN,
        )

        # Host closes recruitment
        self.client.force_authenticate(user=self.member)
        closed_res = self.client.patch(
            detail_url, {'is_recruitment_closed': True}, format='json'
        )
        self.assertEqual(closed_res.status_code, status.HTTP_200_OK)
        self.assertTrue(closed_res.data['is_recruitment_closed'])
        self.assertEqual(closed_res.data['status'], '모집 마감')

        # New member cannot join -> 400
        late_user = User.objects.create_user(
            email='late@example.com',
            nickname='늦은유저',
            password='password123!',
            role=User.Role.GENERAL,
        )
        self.client.force_authenticate(user=late_user)
        blocked_join = self.client.post(join_url)
        self.assertEqual(blocked_join.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(blocked_join.data['detail'], '모집이 마감된 예약입니다.')

        # Guest invite landing reports can_register=False & is_recruitment_closed=True, and join -> 400
        self.client.credentials()
        inv_res = self.client.get(inv_detail_url)
        self.assertEqual(inv_res.status_code, status.HTTP_200_OK)
        self.assertTrue(inv_res.data['is_recruitment_closed'])
        self.assertFalse(inv_res.data['can_register'])

        blocked_guest = self.client.post(
            inv_join_url, {'nickname': '새게스트', 'pin': '1234'}, format='json'
        )
        self.assertEqual(blocked_guest.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(blocked_guest.data['detail'], '모집이 마감된 예약입니다.')

        # Already-joined participant can still cancel/leave while closed
        self.client.force_authenticate(user=self.general)
        left = self.client.post(leave_url)
        self.assertEqual(left.status_code, status.HTTP_200_OK)

        # ADMIN or host reopens recruitment -> status returns to 모집 중 and join succeeds
        self.client.force_authenticate(user=self.admin)
        reopened = self.client.patch(
            detail_url, {'is_recruitment_closed': False}, format='json'
        )
        self.assertEqual(reopened.status_code, status.HTTP_200_OK)
        self.assertFalse(reopened.data['is_recruitment_closed'])
        self.assertEqual(reopened.data['status'], '모집 중')

        self.client.force_authenticate(user=self.general)
        self.assertEqual(self.client.post(join_url).status_code, status.HTTP_200_OK)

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

    def test_explicit_function_name_warning_logs_and_no_raw_pin_leak(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from django.test import override_settings

        with TemporaryDirectory() as tmp_dir:
            with override_settings(LOG_DIR=tmp_dir):
                # 1. Overlap warning
                self.client.force_authenticate(user=self.member)
                self.client.post(
                    reverse('reservation-list-create'),
                    {
                        'title': '겹치는 모임',
                        'start_at': self.base_start.isoformat(),
                        'end_at': self.base_end.isoformat(),
                    },
                    format='json',
                )
                # 2. Host leave warning
                self.client.post(reverse('reservation-leave', kwargs={'pk': self.reservation.id}))
                # 3. Closed recruitment join warning
                self.reservation.is_recruitment_closed = True
                self.reservation.save(update_fields=['is_recruitment_closed'])
                self.client.force_authenticate(user=self.general)
                self.client.post(reverse('reservation-join', kwargs={'pk': self.reservation.id}))
                # 4. Invalid PIN format warning (must NOT leak raw PIN)
                self.client.credentials()
                self.client.post(
                    reverse('invite-join', kwargs={'token': self.invite_link.token}),
                    {'nickname': '테스터', 'pin': '99999'},
                    format='json',
                )
                # 5. Invalid cancel credentials warning (must NOT leak raw PIN)
                self.client.post(
                    reverse('invite-cancel', kwargs={'token': self.invite_link.token}),
                    {'nickname': '없는게스트', 'pin': '7777'},
                    format='json',
                )

                today_str = timezone.localtime(timezone.now(), KST).strftime('%Y_%m_%d')
                warn_text = (Path(tmp_dir) / f'{today_str}_warning.log').read_text(encoding='utf-8')
                self.assertIn('"ReservationListCreateView.create"', warn_text)
                self.assertIn('"ReservationLeaveView.post"', warn_text)
                self.assertIn('"ReservationJoinView.post"', warn_text)
                self.assertIn('"InviteJoinView.post"', warn_text)
                self.assertIn('"InviteCancelView.post"', warn_text)
                self.assertNotIn('99999', warn_text)
                self.assertNotIn('7777', warn_text)

    def test_create_past_reservation_blocked_but_patch_existing_allowed(self):
        self.client.force_authenticate(user=self.member)
        now_kst = timezone.localtime(timezone.now(), KST)
        past_start = now_kst - timedelta(hours=2)
        past_end = now_kst - timedelta(hours=1)
        res = self.client.post(
            reverse('reservation-list-create'),
            {
                'title': '과거 예약 시도',
                'start_at': past_start.isoformat(),
                'end_at': past_end.isoformat(),
            },
            format='json',
        )
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('과거 날짜 및 시간에는 예약을 생성할 수 없습니다.', str(res.data))

        past_existing = Reservation.objects.create(
            id='past-edit-ok',
            title='기존 과거 예약',
            start_at=past_start,
            end_at=past_end,
            host=self.member,
            status=Reservation.Status.CONFIRMED,
        )
        patch_res = self.client.patch(
            reverse('reservation-detail', kwargs={'pk': past_existing.id}),
            {'title': '기존 과거 예약 수정됨'},
            format='json',
        )
        self.assertEqual(patch_res.status_code, status.HTTP_200_OK)
        self.assertEqual(patch_res.data['title'], '기존 과거 예약 수정됨')

    def test_list_orders_newest_first(self):
        later = Reservation.objects.create(
            id='later-res-1205',
            title='더 최신 모임',
            start_at=datetime(2027, 12, 5, 14, 0, tzinfo=KST),
            end_at=datetime(2027, 12, 5, 16, 0, tzinfo=KST),
            host=self.member,
            status=Reservation.Status.CONFIRMED,
        )
        res = self.client.get(reverse('reservation-list-create'))
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        ids = [row['id'] for row in res.data]
        self.assertEqual(ids[:2], [later.id, self.reservation.id])
