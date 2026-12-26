from datetime import date, datetime, time, timedelta
from io import BytesIO
import logging
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from zoneinfo import ZoneInfo

from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image
from rest_framework import status
from rest_framework.test import APITestCase

from accounts.models import User

from .models import GoodsItem, Notice, TempUseItem

KST = ZoneInfo('Asia/Seoul')


class CommunityAPITestCase(APITestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user(
            email='user@example.com',
            nickname='하늘',
            password='password123!',
            role=User.Role.GENERAL,
        )
        self.other = User.objects.create_user(
            email='other@example.com',
            nickname='지호',
            password='password123!',
            role=User.Role.GENERAL,
        )
        self.admin = User.objects.create_user(
            email='admin@example.com',
            nickname='지민',
            password='password123!',
            role=User.Role.ADMIN,
        )

    def test_goods_and_temp_use_flow(self):
        self.client.force_authenticate(user=self.user)

        g_res = self.client.post(
            reverse('goods-list-create'),
            {'name': '물티슈', 'receiver_user_ids': [self.other.id]},
            format='json',
        )
        self.assertEqual(g_res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(g_res.data['created_by_id'], self.user.id)
        self.assertEqual(g_res.data['receiver_user_id'], self.other.id)
        goods_id = g_res.data['id']
        self.client.force_authenticate(user=self.other)

        v_res = self.client.patch(
            reverse('goods-verify', kwargs={'pk': goods_id}),
            {'verification_photo_asset': 'https://storage.googleapis.com/demo/proof.webp'},
            format='json',
        )
        self.assertEqual(v_res.status_code, status.HTTP_200_OK)
        self.assertTrue(v_res.data['is_verified'])
        self.assertEqual(
            v_res.data['verification_photo_asset'],
            'https://storage.googleapis.com/demo/proof.webp',
        )

        t_res = self.client.post(
            reverse('temp-use-list-create'),
            {
                'title': '스피커',
                'use_date': '2027-11-19',
                'start_time': '14:00',
                'end_time': '16:00',
            },
            format='json',
        )
        self.assertEqual(t_res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(t_res.data['created_by_id'], self.other.id)
        self.assertEqual(t_res.data['date_label'], '11월 19일 (금) · 14:00 ~ 16:00 (2시간)')
        temp_id = t_res.data['id']

        c_res = self.client.post(reverse('temp-use-complete', kwargs={'pk': temp_id}))
        self.assertEqual(c_res.status_code, status.HTTP_200_OK)
        self.assertTrue(c_res.data['is_completed'])

    def test_goods_requires_valid_receiver(self):
        self.client.force_authenticate(user=self.user)

        missing = self.client.post(
            reverse('goods-list-create'),
            {'name': '포토카드'},
            format='json',
        )
        self.assertEqual(missing.status_code, status.HTTP_400_BAD_REQUEST)

        unknown_nick = self.client.post(
            reverse('goods-list-create'),
            {'name': '포토카드', 'receiver': '@없는사람'},
            format='json',
        )
        self.assertEqual(unknown_nick.status_code, status.HTTP_400_BAD_REQUEST)

        unknown_id = self.client.post(
            reverse('goods-list-create'),
            {'name': '포토카드', 'receiver_user_id': 999999},
            format='json',
        )
        self.assertEqual(unknown_id.status_code, status.HTTP_400_BAD_REQUEST)

    def test_goods_verify_permission_receiver_or_admin(self):
        item = GoodsItem.objects.create(
            name='키링',
            receiver='지호',
            receiver_user=self.other,
            created_by=self.user,
        )

        # Non-receiver (creator) -> 403
        self.client.force_authenticate(user=self.user)
        forbidden = self.client.post(reverse('goods-verify', kwargs={'pk': item.id}))
        self.assertEqual(forbidden.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(forbidden.data['detail'], '지정된 수령자만 수령 확인을 할 수 있습니다.')

        # Tagged receiver -> 200
        self.client.force_authenticate(user=self.other)
        ok = self.client.post(reverse('goods-verify', kwargs={'pk': item.id}))
        self.assertEqual(ok.status_code, status.HTTP_200_OK)
        self.assertTrue(ok.data['is_verified'])

        # Legacy row (receiver_user is null) fallback to nickname + ADMIN override
        legacy = GoodsItem.objects.create(
            name='스티커',
            receiver='지호',
            receiver_user=None,
            created_by=self.user,
        )
        self.client.force_authenticate(user=self.user)
        legacy_forbidden = self.client.post(reverse('goods-verify', kwargs={'pk': legacy.id}))
        self.assertEqual(legacy_forbidden.status_code, status.HTTP_403_FORBIDDEN)

        self.client.force_authenticate(user=self.admin)
        admin_ok = self.client.post(reverse('goods-verify', kwargs={'pk': legacy.id}))
        self.assertEqual(admin_ok.status_code, status.HTTP_200_OK)

    def test_temp_use_time_validation_and_sorting(self):
        self.client.force_authenticate(user=self.user)

        missing_times = self.client.post(
            reverse('temp-use-list-create'),
            {'title': '모니터', 'use_date': '2027-11-19'},
            format='json',
        )
        self.assertEqual(missing_times.status_code, status.HTTP_400_BAD_REQUEST)

        bad_range = self.client.post(
            reverse('temp-use-list-create'),
            {
                'title': '모니터',
                'use_date': '2027-11-19',
                'start_time': '16:00',
                'end_time': '14:00',
            },
            format='json',
        )
        self.assertEqual(bad_range.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('종료 시각은 시작 시각보다 늦어야 합니다.', str(bad_range.data))

        t_later_day = TempUseItem.objects.create(
            title='둘째날',
            use_date=date(2026, 11, 21),
            start_time=time(10, 0),
            end_time=time(12, 0),
            created_by=self.user,
        )
        t_first_null_time = TempUseItem.objects.create(
            title='첫날 시간없음',
            use_date=date(2026, 11, 20),
            created_by=self.user,
        )
        t_first_early = TempUseItem.objects.create(
            title='첫날 오전',
            use_date=date(2026, 11, 20),
            start_time=time(9, 0),
            end_time=time(11, 0),
            created_by=self.user,
        )
        t_no_date = TempUseItem.objects.create(
            title='날짜없음',
            created_by=self.user,
        )

        res = self.client.get(reverse('temp-use-list-create'))
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        ids = [row['id'] for row in res.data]
        self.assertEqual(
            ids,
            [t_first_early.id, t_first_null_time.id, t_later_day.id, t_no_date.id],
        )

    def test_daily_level_split_logging(self):
        with TemporaryDirectory() as tmp_dir:
            with override_settings(LOG_DIR=tmp_dir):
                today_str = timezone.localtime(timezone.now(), KST).strftime('%Y_%m_%d')
                test_logger = logging.getLogger('community')

                def _emit_info():
                    test_logger.info('Sample info flow event')

                def _emit_warning():
                    test_logger.warning('Sample warning event')

                def _emit_error():
                    test_logger.error('Sample error event')

                _emit_info()
                info_path = Path(tmp_dir) / f'{today_str}_info.log'
                warning_path = Path(tmp_dir) / f'{today_str}_warning.log'
                error_path = Path(tmp_dir) / f'{today_str}_error.log'

                self.assertTrue(info_path.exists())
                self.assertFalse(warning_path.exists())
                self.assertFalse(error_path.exists())

                info_line = info_path.read_text(encoding='utf-8').strip().splitlines()[-1]
                self.assertRegex(
                    info_line,
                    r'^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d{4} >> "tests\._emit_info" >> "Sample info flow event"$',
                )

                _emit_warning()
                self.assertTrue(warning_path.exists())
                self.assertFalse(error_path.exists())
                warn_line = warning_path.read_text(encoding='utf-8').strip().splitlines()[-1]
                self.assertRegex(
                    warn_line,
                    r'^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d{4} >> "tests\._emit_warning" >> "Sample warning event"$',
                )

                _emit_error()
                self.assertTrue(error_path.exists())
                err_line = error_path.read_text(encoding='utf-8').strip().splitlines()[-1]
                self.assertRegex(
                    err_line,
                    r'^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d{4} >> "tests\._emit_error" >> "Sample error event"$',
                )

    @override_settings(GCS_BUCKET_NAME='')
    def test_image_upload_converts_to_webp_and_rejects_invalid(self):
        self.client.force_authenticate(user=self.user)

        buf = BytesIO()
        Image.new('RGB', (64, 64), color=(255, 100, 120)).save(buf, format='PNG')
        upload = SimpleUploadedFile('sample.png', buf.getvalue(), content_type='image/png')

        res = self.client.post(reverse('upload-image'), {'file': upload}, format='multipart')
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(res.data['content_type'], 'image/webp')
        self.assertTrue(res.data['url'].endswith('.webp'))

        bad = SimpleUploadedFile('bad.txt', b'not an image', content_type='text/plain')
        bad_res = self.client.post(reverse('upload-image'), {'file': bad}, format='multipart')
        self.assertEqual(bad_res.status_code, status.HTTP_400_BAD_REQUEST)

    def test_goods_resolves_at_mention_receiver_user(self):
        self.client.force_authenticate(user=self.user)
        res = self.client.post(
            reverse('goods-list-create'),
            {'name': '포토카드', 'receiver': '@지호'},
            format='json',
        )
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(res.data['receiver'], '지호')
        self.assertEqual(res.data['receiver_user_id'], self.other.id)

    def test_goods_multiple_receivers_self_tag_and_author_edit_delete(self):
        self.client.force_authenticate(user=self.user)
        url = reverse('goods-list-create')

        selfie = self.client.post(
            url, {'name': '굿즈', 'receiver_user_ids': [self.user.id]}, format='json'
        )
        self.assertEqual(selfie.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('자기 자신은 수령자로 지정할 수 없습니다.', str(selfie.data))
        mixed = self.client.post(
            url, {'name': '굿즈', 'receiver_user_ids': [self.other.id, self.user.id]}, format='json'
        )
        self.assertEqual(mixed.status_code, status.HTTP_400_BAD_REQUEST)

        res = self.client.post(
            url, {'name': '굿즈', 'receiver_user_ids': [self.other.id, self.admin.id]}, format='json'
        )
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(res.data['receiver_user_ids'], [self.other.id, self.admin.id])
        self.assertEqual([r['nickname'] for r in res.data['receivers']], ['지호', '지민'])
        self.assertEqual(res.data['receiver'], '지호, 지민')
        gid = res.data['id']

        # Any tagged receiver can verify
        self.client.force_authenticate(user=self.admin)
        self.assertEqual(
            self.client.post(reverse('goods-verify', kwargs={'pk': gid})).status_code,
            status.HTTP_200_OK,
        )

        detail = reverse('goods-detail', kwargs={'pk': gid})
        # Non-author non-admin cannot edit/delete
        self.client.force_authenticate(user=self.other)
        denied = self.client.patch(detail, {'name': '해킹'}, format='json')
        self.assertEqual(denied.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(self.client.delete(detail).status_code, status.HTTP_403_FORBIDDEN)

        # Author edits name and receivers
        self.client.force_authenticate(user=self.user)
        edited = self.client.patch(
            detail, {'name': '새이름', 'receiver_user_ids': [self.other.id]}, format='json'
        )
        self.assertEqual(edited.status_code, status.HTTP_200_OK)
        self.assertEqual(edited.data['name'], '새이름')
        self.assertEqual(edited.data['receiver_user_ids'], [self.other.id])
        self.assertEqual(self.client.delete(detail).status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(GoodsItem.objects.filter(pk=gid).exists())

        # ADMIN can delete someone else's item
        other_item = GoodsItem.objects.create(name='x', created_by=self.other)
        self.client.force_authenticate(user=self.admin)
        self.assertEqual(
            self.client.delete(reverse('goods-detail', kwargs={'pk': other_item.id})).status_code,
            status.HTTP_204_NO_CONTENT,
        )

    def test_goods_receipt_auto_reset_on_receiver_change(self):
        self.client.force_authenticate(user=self.user)
        created = self.client.post(
            reverse('goods-list-create'),
            {'name': '응원봉', 'receiver_user_ids': [self.other.id]},
            format='json',
        )
        self.assertEqual(created.status_code, status.HTTP_201_CREATED)
        gid = created.data['id']

        self.client.force_authenticate(user=self.other)
        verified = self.client.post(
            reverse('goods-verify', kwargs={'pk': gid}),
            {'verification_photo_asset': 'https://storage.googleapis.com/demo/proof.webp'},
            format='json',
        )
        self.assertEqual(verified.status_code, status.HTTP_200_OK)
        self.assertTrue(verified.data['is_verified'])

        detail = reverse('goods-detail', kwargs={'pk': gid})
        self.client.force_authenticate(user=self.user)
        # Updating name only or keeping identical receivers preserves verified state
        same = self.client.patch(
            detail,
            {'name': '응원봉 v2', 'receiver_user_ids': [self.other.id]},
            format='json',
        )
        self.assertEqual(same.status_code, status.HTTP_200_OK)
        self.assertTrue(same.data['is_verified'])

        # Changing receiver list resets receipt status and logs audit event
        with TemporaryDirectory() as tmp_dir:
            with override_settings(LOG_DIR=tmp_dir):
                changed = self.client.patch(
                    detail,
                    {'receiver_user_ids': [self.admin.id]},
                    format='json',
                )
                self.assertEqual(changed.status_code, status.HTTP_200_OK)
                self.assertFalse(changed.data['is_verified'])
                self.assertFalse(changed.data['is_received'])
                self.assertEqual(changed.data['received_date'], '미수령')
                self.assertIsNone(changed.data['verification_photo_asset'])

                item = GoodsItem.objects.get(pk=gid)
                self.assertIsNone(item.verified_by_id)

                today_str = timezone.localtime(timezone.now(), KST).strftime('%Y_%m_%d')
                info_log = (Path(tmp_dir) / f'{today_str}_info.log').read_text(encoding='utf-8')
                self.assertIn(
                    'Goods receipt status reset to pending reason=receiver_list_changed',
                    info_log,
                )

    def test_temp_use_edit_delete_and_permissions(self):
        self.client.force_authenticate(user=self.user)
        created = self.client.post(
            reverse('temp-use-list-create'),
            {
                'detail_purpose': '빔프로젝터 장비 테스트',
                'use_date': '2027-11-19',
                'start_time': '14:00',
                'end_time': '16:00',
            },
            format='json',
        )
        self.assertEqual(created.status_code, status.HTTP_201_CREATED)
        self.assertEqual(created.data['created_by_id'], self.user.id)
        tid = created.data['id']
        detail = reverse('temp-use-detail', kwargs={'pk': tid})

        # Non-author cannot edit or delete -> 403
        self.client.force_authenticate(user=self.other)
        denied = self.client.patch(detail, {'detail_purpose': '타인 수정'}, format='json')
        self.assertEqual(denied.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(denied.data['detail'], '등록자만 수정/삭제할 수 있습니다.')
        self.assertEqual(self.client.delete(detail).status_code, status.HTTP_403_FORBIDDEN)

        # Author validation on invalid time range -> 400
        self.client.force_authenticate(user=self.user)
        bad_time = self.client.patch(
            detail, {'start_time': '17:00', 'end_time': '15:00'}, format='json'
        )
        self.assertEqual(bad_time.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('종료 시각은 시작 시각보다 늦어야 합니다.', str(bad_time.data))

        # Author updates detail_purpose (syncing title) and times
        long_purpose = '촬영 조명 및 삼각대 장비 세팅 사전 리허설 테스트'
        updated = self.client.patch(
            detail,
            {
                'detail_purpose': long_purpose,
                'start_time': '15:00',
                'end_time': '17:30',
            },
            format='json',
        )
        self.assertEqual(updated.status_code, status.HTTP_200_OK)
        self.assertEqual(updated.data['title'], long_purpose[:22] + '...')
        self.assertEqual(updated.data['date_label'], '11월 19일 (금) · 15:00 ~ 17:30 (2시간 30분)')

        # Legacy row (created_by=None) allows matching user_name and ADMIN delete
        legacy = TempUseItem.objects.create(
            title='레거시',
            user_name='지호',
            use_date=date(2026, 11, 22),
            start_time=time(10, 0),
            end_time=time(12, 0),
            created_by=None,
        )
        legacy_url = reverse('temp-use-detail', kwargs={'pk': legacy.id})
        self.client.force_authenticate(user=self.other)
        self.assertEqual(
            self.client.patch(legacy_url, {'detail_purpose': '지호 수정'}, format='json').status_code,
            status.HTTP_200_OK,
        )
        self.client.force_authenticate(user=self.admin)
        self.assertEqual(self.client.delete(legacy_url).status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(TempUseItem.objects.filter(pk=legacy.id).exists())

    def test_temp_use_legacy_all_day_format_and_backfill(self):
        from importlib import import_module
        from django.apps import apps

        legacy = TempUseItem.objects.create(
            title='밥먹으러감',
            user_name='하늘',
            time_label='12월 23일 (수) · 하루',
            use_date=date(2026, 12, 23),
            start_time=None,
            end_time=None,
            created_by=self.user,
        )
        # Even before backfill, serializer formats null times as 00:00 ~ 23:30 (23시간 30분)
        pre_res = self.client.get(reverse('temp-use-detail', kwargs={'pk': legacy.id}))
        self.assertEqual(pre_res.status_code, status.HTTP_200_OK)
        self.assertEqual(
            pre_res.data['date_label'], '12월 23일 (수) · 00:00 ~ 23:30 (23시간 30분)'
        )
        self.assertNotIn('하루', pre_res.data['date_label'])

        # Running migration 0007 backfills DB columns to 00:00 / 23:30 and clears '하루' time_label
        mig = import_module('community.migrations.0007_backfill_temp_use_all_day_times')
        mig.backfill_temp_use_all_day_times(apps, None)
        legacy.refresh_from_db()
        self.assertEqual(legacy.start_time, time(0, 0))
        self.assertEqual(legacy.end_time, time(23, 30))
        self.assertEqual(legacy.time_label, '')

        post_res = self.client.get(reverse('temp-use-detail', kwargs={'pk': legacy.id}))
        self.assertEqual(post_res.data['start_time'], '00:00')
        self.assertEqual(post_res.data['end_time'], '23:30')
        self.assertEqual(
            post_res.data['date_label'], '12월 23일 (수) · 00:00 ~ 23:30 (23시간 30분)'
        )

    def test_temp_use_auto_status_upcoming_in_progress_completed(self):
        now_kst = timezone.localtime(timezone.now(), KST)
        today = now_kst.date()
        past_day = today - timedelta(days=2)
        future_day = today + timedelta(days=2)

        past_item = TempUseItem.objects.create(
            title='과거 사용',
            user_name='하늘',
            use_date=past_day,
            start_time=time(10, 0),
            end_time=time(12, 0),
            is_completed=False,
            created_by=self.user,
        )
        active_item = TempUseItem.objects.create(
            title='진행 중 사용',
            user_name='하늘',
            use_date=today,
            start_time=time(0, 0),
            end_time=time(23, 59, 59),
            is_completed=False,
            created_by=self.user,
        )
        upcoming_item = TempUseItem.objects.create(
            title='예정 사용',
            user_name='하늘',
            use_date=future_day,
            start_time=time(14, 0),
            end_time=time(16, 0),
            is_completed=False,
            created_by=self.user,
        )
        manual_done_future = TempUseItem.objects.create(
            title='수동 완료 예정건',
            user_name='하늘',
            use_date=future_day,
            start_time=time(18, 0),
            end_time=time(20, 0),
            is_completed=True,
            created_by=self.user,
        )

        res = self.client.get(reverse('temp-use-list-create'))
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        by_id = {row['id']: row for row in res.data}

        self.assertEqual(by_id[past_item.id]['status'], 'COMPLETED')
        self.assertEqual(by_id[past_item.id]['status_label'], '사용 완료')
        self.assertTrue(by_id[past_item.id]['effective_is_completed'])

        self.assertEqual(by_id[active_item.id]['status'], 'IN_PROGRESS')
        self.assertEqual(by_id[active_item.id]['status_label'], '사용 중')
        self.assertFalse(by_id[active_item.id]['effective_is_completed'])

        self.assertEqual(by_id[upcoming_item.id]['status'], 'UPCOMING')
        self.assertEqual(by_id[upcoming_item.id]['status_label'], '예정')
        self.assertFalse(by_id[upcoming_item.id]['effective_is_completed'])

        self.assertEqual(by_id[manual_done_future.id]['status'], 'COMPLETED')
        self.assertEqual(by_id[manual_done_future.id]['status_label'], '사용 완료')
        self.assertTrue(by_id[manual_done_future.id]['effective_is_completed'])

        # Editing upcoming_item to a past date immediately transitions response status to COMPLETED
        self.client.force_authenticate(user=self.user)
        patched = self.client.patch(
            reverse('temp-use-detail', kwargs={'pk': upcoming_item.id}),
            {'use_date': past_day.isoformat()},
            format='json',
        )
        self.assertEqual(patched.status_code, status.HTTP_200_OK)
        self.assertEqual(patched.data['status'], 'COMPLETED')
        self.assertEqual(patched.data['status_label'], '사용 완료')
        self.assertTrue(patched.data['effective_is_completed'])

        # Editing a completed item to a future date resets is_completed to False and returns UPCOMING
        reopened = self.client.patch(
            reverse('temp-use-detail', kwargs={'pk': manual_done_future.id}),
            {'use_date': (future_day + timedelta(days=1)).isoformat()},
            format='json',
        )
        self.assertEqual(reopened.status_code, status.HTTP_200_OK)
        self.assertFalse(reopened.data['is_completed'])
        self.assertEqual(reopened.data['status'], 'UPCOMING')
        self.assertEqual(reopened.data['status_label'], '예정')
        self.assertFalse(reopened.data['effective_is_completed'])

    @override_settings(GCS_BUCKET_NAME='')
    def test_image_upload_logging_and_zero_byte_rejection(self):
        from unittest.mock import patch

        self.client.force_authenticate(user=self.user)
        url = reverse('upload-image')

        with TemporaryDirectory() as tmp_dir:
            with override_settings(LOG_DIR=tmp_dir):
                # Missing file -> 400 + warning
                missing_res = self.client.post(url, {}, format='multipart')
                self.assertEqual(missing_res.status_code, status.HTTP_400_BAD_REQUEST)

                # 0-byte file -> 400 + warning
                empty = SimpleUploadedFile('empty.png', b'', content_type='image/png')
                empty_res = self.client.post(url, {'file': empty}, format='multipart')
                self.assertEqual(empty_res.status_code, status.HTTP_400_BAD_REQUEST)

                # Invalid image -> 400 + warning
                bad = SimpleUploadedFile('bad.png', b'not-an-image', content_type='image/png')
                bad_res = self.client.post(url, {'file': bad}, format='multipart')
                self.assertEqual(bad_res.status_code, status.HTTP_400_BAD_REQUEST)

                # Valid image -> 201 + info with elapsed_ms
                buf = BytesIO()
                Image.new('RGB', (32, 32), color=(10, 200, 100)).save(buf, format='PNG')
                ok = SimpleUploadedFile('ok.png', buf.getvalue(), content_type='image/png')
                ok_res = self.client.post(url, {'file': ok}, format='multipart')
                self.assertEqual(ok_res.status_code, status.HTTP_201_CREATED)

                # Storage failure -> 500 + error
                buf2 = BytesIO()
                Image.new('RGB', (32, 32), color=(200, 10, 100)).save(buf2, format='PNG')
                ok2 = SimpleUploadedFile('ok2.png', buf2.getvalue(), content_type='image/png')
                with patch('pathlib.Path.write_bytes', side_effect=OSError('disk full')):
                    fail_res = self.client.post(url, {'file': ok2}, format='multipart')
                self.assertEqual(fail_res.status_code, status.HTTP_500_INTERNAL_SERVER_ERROR)

                today_str = timezone.localtime(timezone.now(), KST).strftime('%Y_%m_%d')
                warn_lines = (Path(tmp_dir) / f'{today_str}_warning.log').read_text(encoding='utf-8').splitlines()
                info_lines = (Path(tmp_dir) / f'{today_str}_info.log').read_text(encoding='utf-8').splitlines()
                err_lines = (Path(tmp_dir) / f'{today_str}_error.log').read_text(encoding='utf-8').splitlines()

                self.assertTrue(any('"ImageUploadView.post"' in l and 'reason=missing_file' in l for l in warn_lines))
                self.assertTrue(any('"ImageUploadView.post"' in l and 'reason=empty_file' in l for l in warn_lines))
                self.assertTrue(any('"ImageUploadView.post"' in l and 'reason=invalid_image' in l for l in warn_lines))
                self.assertTrue(any('"ImageUploadView.post"' in l and 'elapsed_ms=' in l for l in info_lines))
                self.assertTrue(any('"ImageUploadView.post"' in l and 'storage failure' in l for l in err_lines))

    def test_r2_storage_helper_and_cleanup_media_command(self):
        from io import StringIO
        from unittest.mock import MagicMock, patch
        from django.core.management import call_command
        from .storage import (
            delete_media_by_url,
            extract_object_key_from_url,
            list_storage_keys,
            upload_webp_bytes,
        )

        r2_settings = dict(
            R2_ACCOUNT_ID='acct123',
            R2_ACCESS_KEY_ID='key123',
            R2_SECRET_ACCESS_KEY='sec123',
            R2_BUCKET_NAME='newchisan-media',
            R2_PUBLIC_BASE_URL='https://pub-demo.r2.dev',
            GCS_BUCKET_NAME='',
        )
        fake_client = MagicMock()
        fake_client.list_objects_v2.return_value = {
            'Contents': [
                {'Key': 'uploads/2026/12/keep.webp'},
                {'Key': 'uploads/2026/12/orphan.webp'},
            ],
            'IsTruncated': False,
        }
        with override_settings(**r2_settings):
            with patch('community.storage.get_r2_client', return_value=fake_client):
                url = upload_webp_bytes('uploads/2026/12/keep.webp', b'RIFFtest')
                self.assertEqual(url, 'https://pub-demo.r2.dev/uploads/2026/12/keep.webp')
                fake_client.put_object.assert_called_once()
                self.assertEqual(
                    extract_object_key_from_url(url),
                    ('r2', 'uploads/2026/12/keep.webp'),
                )
                self.assertEqual(
                    list_storage_keys('uploads/'),
                    [
                        ('r2', 'uploads/2026/12/keep.webp'),
                        ('r2', 'uploads/2026/12/orphan.webp'),
                    ],
                )
                GoodsItem.objects.create(
                    name='유지 굿즈',
                    giver='하늘',
                    receiver='지호',
                    created_by=self.user,
                    photo_assets=[url],
                )
                out_dry = StringIO()
                call_command('cleanup_media', '--dry-run', stdout=out_dry)
                self.assertIn('orphans=1', out_dry.getvalue())
                self.assertIn('deleted=0', out_dry.getvalue())
                fake_client.delete_object.assert_not_called()

                out_del = StringIO()
                call_command('cleanup_media', '--delete-orphans', stdout=out_del)
                self.assertIn('deleted=1', out_del.getvalue())
                fake_client.delete_object.assert_called_once_with(
                    Bucket='newchisan-media', Key='uploads/2026/12/orphan.webp'
                )

                # Failure isolation: delete errors never raise
                fake_client.delete_object.side_effect = RuntimeError('r2 down')
                self.assertFalse(delete_media_by_url(url))

    def test_goods_delete_and_replace_clean_up_local_media(self):
        with TemporaryDirectory() as tmp_media:
            with override_settings(
                MEDIA_ROOT=tmp_media,
                MEDIA_URL='/media/',
                R2_BUCKET_NAME='',
                GCS_BUCKET_NAME='',
            ):
                p1 = Path(tmp_media) / 'uploads' / '2026' / '12' / 'old.webp'
                p2 = Path(tmp_media) / 'uploads' / '2026' / '12' / 'new.webp'
                p1.parent.mkdir(parents=True, exist_ok=True)
                p1.write_bytes(b'old')
                p2.write_bytes(b'new')

                self.client.force_authenticate(user=self.user)
                create_res = self.client.post(
                    reverse('goods-list-create'),
                    {
                        'name': '사진 굿즈',
                        'receiver_user_ids': [self.other.id],
                        'photo_assets': ['http://testserver/media/uploads/2026/12/old.webp'],
                    },
                    format='json',
                )
                self.assertEqual(create_res.status_code, status.HTTP_201_CREATED)
                gid = create_res.data['id']

                patch_res = self.client.patch(
                    reverse('goods-detail', kwargs={'pk': gid}),
                    {'photo_assets': ['http://testserver/media/uploads/2026/12/new.webp']},
                    format='json',
                )
                self.assertEqual(patch_res.status_code, status.HTTP_200_OK)
                self.assertFalse(p1.exists())
                self.assertTrue(p2.exists())

                del_res = self.client.delete(reverse('goods-detail', kwargs={'pk': gid}))
                self.assertEqual(del_res.status_code, status.HTTP_204_NO_CONTENT)
                self.assertFalse(p2.exists())

    def test_temp_use_blocks_past_date_and_time_on_create(self):
        self.client.force_authenticate(user=self.user)
        now_kst = timezone.localtime(timezone.now(), KST)
        yesterday = (now_kst.date() - timedelta(days=1)).isoformat()
        past_res = self.client.post(
            reverse('temp-use-list-create'),
            {
                'detail_purpose': '과거 날짜 등록 시도',
                'use_date': yesterday,
                'start_time': '10:00',
                'end_time': '12:00',
            },
            format='json',
        )
        self.assertEqual(past_res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('과거 날짜에는 임시 사용을 등록할 수 없습니다.', str(past_res.data))

        if now_kst.hour >= 1:
            past_start = (now_kst - timedelta(minutes=30)).strftime('%H:%M')
            past_end = (now_kst + timedelta(minutes=30)).strftime('%H:%M')
            if past_end > past_start:
                past_time_res = self.client.post(
                    reverse('temp-use-list-create'),
                    {
                        'detail_purpose': '오늘 과거 시각 시도',
                        'use_date': now_kst.date().isoformat(),
                        'start_time': past_start,
                        'end_time': past_end,
                    },
                    format='json',
                )
                self.assertEqual(past_time_res.status_code, status.HTTP_400_BAD_REQUEST)
                self.assertIn('과거 시각에는 임시 사용을 등록할 수 없습니다.', str(past_time_res.data))

    def test_configure_r2_cors_command_calls_put_bucket_cors(self):
        from io import StringIO
        from unittest.mock import MagicMock, patch
        from django.core.management import call_command

        r2_settings = dict(
            R2_ACCOUNT_ID='acct123',
            R2_ACCESS_KEY_ID='key123',
            R2_SECRET_ACCESS_KEY='sec123',
            R2_BUCKET_NAME='newchisan-media',
            R2_PUBLIC_BASE_URL='https://pub-demo.r2.dev',
        )
        fake_client = MagicMock()
        with override_settings(**r2_settings):
            with patch('community.storage.get_r2_client', return_value=fake_client):
                out = StringIO()
                call_command('configure_r2_cors', stdout=out)
                fake_client.put_bucket_cors.assert_called_once()
                call_kwargs = fake_client.put_bucket_cors.call_args.kwargs
                self.assertEqual(call_kwargs['Bucket'], 'newchisan-media')
                self.assertIn('GET', call_kwargs['CORSConfiguration']['CORSRules'][0]['AllowedMethods'])
                self.assertIn('Configured CORS on R2 bucket=newchisan-media', out.getvalue())

    def test_notice_crud_permissions_and_structured_logging(self):
        from config.logging import LOG_LINE_REGEX

        member = User.objects.create_user(
            email='member@example.com',
            nickname='하늘멤버',
            password='password123!',
            role=User.Role.MEMBERSHIP,
        )
        list_url = reverse('notice-list-create')

        with TemporaryDirectory() as tmp_dir, TemporaryDirectory() as tmp_media:
            with override_settings(
                LOG_DIR=tmp_dir,
                MEDIA_ROOT=tmp_media,
                MEDIA_URL='/media/',
                R2_BUCKET_NAME='',
                GCS_BUCKET_NAME='',
            ):
                today_str = timezone.localtime(timezone.now(), KST).strftime('%Y_%m_%d')
                info_path = Path(tmp_dir) / f'{today_str}_info.log'
                warn_path = Path(tmp_dir) / f'{today_str}_warning.log'

                # Anonymous can list/read, cannot write (401)
                self.client.credentials()
                self.assertEqual(self.client.get(list_url).status_code, status.HTTP_200_OK)
                self.assertFalse(warn_path.exists())
                self.assertEqual(
                    self.client.post(
                        list_url, {'title': '익명 공지', 'content': '차단'}, format='json'
                    ).status_code,
                    status.HTTP_401_UNAUTHORIZED,
                )

                # GENERAL & MEMBERSHIP rejected with 403 + warning log
                for actor in (self.user, member):
                    self.client.force_authenticate(user=actor)
                    denied = self.client.post(
                        list_url,
                        {'title': '권한 없음', 'content': '내용'},
                        format='json',
                    )
                    self.assertEqual(denied.status_code, status.HTTP_403_FORBIDDEN)

                self.assertTrue(warn_path.exists())
                warn_lines = warn_path.read_text(encoding='utf-8').splitlines()
                self.assertTrue(
                    any('Unauthorized notice write' in l and '"NoticeListCreateView.check_permissions"' in l for l in warn_lines)
                )
                for line in warn_lines:
                    self.assertRegex(line, LOG_LINE_REGEX)

                # ADMIN creates notice with whitespace validation check
                self.client.force_authenticate(user=self.admin)
                self.assertEqual(
                    self.client.post(
                        list_url, {'title': '   \u200b  ', 'content': '정상'}, format='json'
                    ).status_code,
                    status.HTTP_400_BAD_REQUEST,
                )
                self.assertEqual(
                    self.client.post(
                        list_url, {'title': '정상', 'content': '   \u200b  '}, format='json'
                    ).status_code,
                    status.HTTP_400_BAD_REQUEST,
                )

                p1 = Path(tmp_media) / 'uploads' / '2026' / '12' / 'notice1.webp'
                p2 = Path(tmp_media) / 'uploads' / '2026' / '12' / 'notice2.webp'
                p1.parent.mkdir(parents=True, exist_ok=True)
                p1.write_bytes(b'n1')
                p2.write_bytes(b'n2')

                created = self.client.post(
                    list_url,
                    {
                        'title': '시설 점검 안내',
                        'content': '에어컨 필터 청소 예정입니다.',
                        'category': Notice.Category.FACILITY,
                        'is_pinned': True,
                        'photo_assets': ['http://testserver/media/uploads/2026/12/notice1.webp'],
                    },
                    format='json',
                )
                self.assertEqual(created.status_code, status.HTTP_201_CREATED)
                self.assertEqual(created.data['category_label'], '시설/장비')
                self.assertEqual(created.data['author_name'], '지민')
                nid = created.data['id']
                detail_url = reverse('notice-detail', kwargs={'pk': nid})

                # Non-admin cannot PATCH/DELETE
                self.client.force_authenticate(user=member)
                self.assertEqual(
                    self.client.patch(detail_url, {'title': '해킹'}, format='json').status_code,
                    status.HTTP_403_FORBIDDEN,
                )
                self.assertEqual(self.client.delete(detail_url).status_code, status.HTTP_403_FORBIDDEN)

                # ADMIN updates image (old media deleted) & unpins
                self.client.force_authenticate(user=self.admin)
                updated = self.client.patch(
                    detail_url,
                    {
                        'title': '시설 점검 안내 (수정)',
                        'is_pinned': False,
                        'photo_assets': ['http://testserver/media/uploads/2026/12/notice2.webp'],
                    },
                    format='json',
                )
                self.assertEqual(updated.status_code, status.HTTP_200_OK)
                self.assertFalse(updated.data['is_pinned'])
                self.assertFalse(p1.exists())
                self.assertTrue(p2.exists())

                # ADMIN deletes notice (remaining media deleted)
                self.assertEqual(self.client.delete(detail_url).status_code, status.HTTP_204_NO_CONTENT)
                self.assertFalse(p2.exists())
                self.assertFalse(Notice.objects.filter(pk=nid).exists())

                info_lines = info_path.read_text(encoding='utf-8').splitlines()
                self.assertTrue(any('"NoticeListCreateView.perform_create"' in l for l in info_lines))
                self.assertTrue(any('"NoticeDetailView.update"' in l for l in info_lines))
                self.assertTrue(any('"NoticeDetailView.destroy"' in l for l in info_lines))
                for line in info_lines:
                    self.assertRegex(line, LOG_LINE_REGEX)

    def test_notice_filtering_search_and_sorting(self):
        n_old = Notice.objects.create(
            title='오래된 이용 수칙',
            content='쓰레기는 분리수거 해주세요.',
            category=Notice.Category.RULES,
            is_pinned=False,
            author=self.admin,
        )
        n_new = Notice.objects.create(
            title='최신 예약 안내',
            content='다음 달 일정이 열렸습니다.',
            category=Notice.Category.RESERVATION,
            is_pinned=False,
            author=self.user,
        )
        n_pinned = Notice.objects.create(
            title='중요 고정 공지',
            content='필독 사항입니다.',
            category=Notice.Category.GENERAL,
            is_pinned=True,
            author=self.admin,
        )

        list_url = reverse('notice-list-create')
        self.client.credentials()

        # Default latest keeps pinned first
        res_latest = self.client.get(list_url)
        self.assertEqual([r['id'] for r in res_latest.data], [n_pinned.id, n_new.id, n_old.id])

        # Oldest still keeps pinned first
        res_oldest = self.client.get(f'{list_url}?sort=oldest')
        self.assertEqual([r['id'] for r in res_oldest.data], [n_pinned.id, n_old.id, n_new.id])

        # Category filter
        res_rules = self.client.get(f'{list_url}?category=RULES')
        self.assertEqual([r['id'] for r in res_rules.data], [n_old.id])

        # Pinned filter
        res_pinned = self.client.get(f'{list_url}?pinned=true')
        self.assertEqual([r['id'] for r in res_pinned.data], [n_pinned.id])

        # Search by content & author nickname
        res_q_content = self.client.get(f'{list_url}?q=분리수거')
        self.assertEqual([r['id'] for r in res_q_content.data], [n_old.id])
        res_q_author = self.client.get(f'{list_url}?q=하늘')
        self.assertEqual([r['id'] for r in res_q_author.data], [n_new.id])

        # Unknown category returns empty list
        res_unknown = self.client.get(f'{list_url}?category=NOPE')
        self.assertEqual(res_unknown.data, [])
