from datetime import date, time
from io import BytesIO
import logging
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from zoneinfo import ZoneInfo

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image
from rest_framework import status
from rest_framework.test import APITestCase

from accounts.models import User

from .models import GoodsItem, TempUseItem

KST = ZoneInfo('Asia/Seoul')


class CommunityAPITestCase(APITestCase):
    def setUp(self):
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
                'use_date': '2026-11-20',
                'start_time': '14:00',
                'end_time': '16:00',
            },
            format='json',
        )
        self.assertEqual(t_res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(t_res.data['date_label'], '11월 20일 (금) · 14:00–16:00')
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
            {'title': '모니터', 'use_date': '2026-11-20'},
            format='json',
        )
        self.assertEqual(missing_times.status_code, status.HTTP_400_BAD_REQUEST)

        bad_range = self.client.post(
            reverse('temp-use-list-create'),
            {
                'title': '모니터',
                'use_date': '2026-11-20',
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
                today_str = timezone.localtime(timezone.now(), KST).strftime('%Y-%m-%d')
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
                    r'^\d{2}:\d{2}:\d{2}\.\d{4} >> _emit_info >> Sample info flow event$',
                )

                _emit_warning()
                self.assertTrue(warning_path.exists())
                self.assertFalse(error_path.exists())
                warn_line = warning_path.read_text(encoding='utf-8').strip().splitlines()[-1]
                self.assertRegex(
                    warn_line,
                    r'^\d{2}:\d{2}:\d{2}\.\d{4} >> _emit_warning >> Sample warning event$',
                )

                _emit_error()
                self.assertTrue(error_path.exists())
                err_line = error_path.read_text(encoding='utf-8').strip().splitlines()[-1]
                self.assertRegex(
                    err_line,
                    r'^\d{2}:\d{2}:\d{2}\.\d{4} >> _emit_error >> Sample error event$',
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
