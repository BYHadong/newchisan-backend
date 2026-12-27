from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from zoneinfo import ZoneInfo

from django.core.cache import cache
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from config.logging import LOG_LINE_REGEX, redact_sensitive_data

from .models import SignupInviteCode, User


class AccountsAPITestCase(APITestCase):
    def setUp(self):
        cache.clear()
        self.admin = User.objects.create_user(
            email='admin@example.com',
            nickname='어드민',
            password='password123!',
            role=User.Role.ADMIN,
        )
        self.general = User.objects.create_user(
            email='general@example.com',
            nickname='일반유저',
            password='password123!',
            role=User.Role.GENERAL,
        )
        self.invite_code = SignupInviteCode.objects.create(
            code='NEWCHISAN',
            memo='기본 테스트 코드',
            expires_at=None,
            is_active=True,
            created_by=self.admin,
        )

    def test_signup_login_me_refresh(self):
        res = self.client.post(
            reverse('auth-signup'),
            {
                'email': 'new@example.com',
                'nickname': '신규',
                'password': 'password123!',
                'invite_code': 'newchisan',
            },
            format='json',
        )
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(res.data['role'], 'GENERAL')
        self.assertEqual(res.data['signup_code_used'], 'NEWCHISAN')
        self.assertIn('access', res.data)
        self.assertIn('refresh', res.data)
        self.assertIn('user', res.data)

        self.invite_code.refresh_from_db()
        self.assertEqual(self.invite_code.used_count, 1)

        # Same valid code can be reused unlimited times by additional users
        res2 = self.client.post(
            reverse('auth-signup'),
            {
                'email': 'new2@example.com',
                'nickname': '신규둘',
                'password': 'password123!',
                'invite_code': 'NEWCHISAN',
            },
            format='json',
        )
        self.assertEqual(res2.status_code, status.HTTP_201_CREATED)
        self.invite_code.refresh_from_db()
        self.assertEqual(self.invite_code.used_count, 2)

        login_res = self.client.post(
            reverse('auth-login'),
            {'email': 'new@example.com', 'password': 'password123!'},
            format='json',
        )
        self.assertEqual(login_res.status_code, status.HTTP_200_OK)
        access = login_res.data['access']
        refresh = login_res.data['refresh']

        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {access}')
        me_res = self.client.get(reverse('auth-me'))
        self.assertEqual(me_res.status_code, status.HTTP_200_OK)
        self.assertEqual(me_res.data['email'], 'new@example.com')
        self.assertEqual(me_res.data['signup_code_used'], 'NEWCHISAN')

        self.client.credentials()
        ref_res = self.client.post(reverse('auth-refresh'), {'refresh': refresh}, format='json')
        self.assertEqual(ref_res.status_code, status.HTTP_200_OK)
        self.assertIn('access', ref_res.data)

    def test_admin_users_role_and_suspension(self):
        # GENERAL cannot access admin endpoints
        self.client.force_authenticate(user=self.general)
        res = self.client.get(reverse('admin-user-list'))
        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)

        # ADMIN can search and update role
        self.client.force_authenticate(user=self.admin)
        list_res = self.client.get(reverse('admin-user-list'), {'search': '일반'})
        self.assertEqual(list_res.status_code, status.HTTP_200_OK)
        self.assertEqual(len(list_res.data), 1)
        self.assertTrue(list_res.data[0]['is_active'])

        patch_res = self.client.patch(
            reverse('admin-user-role', kwargs={'pk': self.general.id}),
            {'role': 'MEMBERSHIP'},
            format='json',
        )
        self.assertEqual(patch_res.status_code, status.HTTP_200_OK)
        self.general.refresh_from_db()
        self.assertEqual(self.general.role, 'MEMBERSHIP')

        # ADMIN cannot deactivate self
        self_suspend = self.client.patch(
            reverse('admin-user-detail', kwargs={'pk': self.admin.id}),
            {'is_active': False},
            format='json',
        )
        self.assertEqual(self_suspend.status_code, status.HTTP_400_BAD_REQUEST)
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.is_active)

        # ADMIN suspends general user -> login is blocked with clear Korean message
        suspend_res = self.client.patch(
            reverse('admin-user-detail', kwargs={'pk': self.general.id}),
            {'is_active': False},
            format='json',
        )
        self.assertEqual(suspend_res.status_code, status.HTTP_200_OK)
        self.general.refresh_from_db()
        self.assertFalse(self.general.is_active)

        self.client.force_authenticate(user=None)
        blocked_login = self.client.post(
            reverse('auth-login'),
            {'email': 'general@example.com', 'password': 'password123!'},
            format='json',
        )
        self.assertEqual(blocked_login.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('정지', str(blocked_login.data))

        # Reactivate restores login
        self.client.force_authenticate(user=self.admin)
        restore_res = self.client.patch(
            reverse('admin-user-detail', kwargs={'pk': self.general.id}),
            {'is_active': True},
            format='json',
        )
        self.assertEqual(restore_res.status_code, status.HTTP_200_OK)
        self.client.force_authenticate(user=None)
        ok_login = self.client.post(
            reverse('auth-login'),
            {'email': 'general@example.com', 'password': 'password123!'},
            format='json',
        )
        self.assertEqual(ok_login.status_code, status.HTTP_200_OK)

    def test_signup_code_validation_and_admin_crud(self):
        # Non-admin blocked
        self.client.force_authenticate(user=self.general)
        self.assertEqual(
            self.client.get(reverse('admin-signup-code-list')).status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.assertEqual(
            self.client.post(
                reverse('admin-signup-code-list'),
                {'auto_generate': True, 'duration_preset': '7d'},
                format='json',
            ).status_code,
            status.HTTP_403_FORBIDDEN,
        )

        # ADMIN creates custom 20-char code, auto-generated code, and duration presets
        self.client.force_authenticate(user=self.admin)
        list_url = reverse('admin-signup-code-list')

        custom_20 = 'A' * 20
        r_custom = self.client.post(
            list_url,
            {'code': custom_20, 'memo': '최대 길이 테스트', 'duration_preset': '7d'},
            format='json',
        )
        self.assertEqual(r_custom.status_code, status.HTTP_201_CREATED)
        self.assertEqual(r_custom.data['code'], custom_20)
        self.assertEqual(r_custom.data['remaining_days_label'], '7일 남음')

        # Auto-generate code with exact custom days
        r_auto = self.client.post(
            list_url,
            {'auto_generate': True, 'duration_days': 45, 'memo': '45일 랜덤'},
            format='json',
        )
        self.assertEqual(r_auto.status_code, status.HTTP_201_CREATED)
        self.assertLessEqual(len(r_auto.data['code']), 20)
        self.assertEqual(r_auto.data['remaining_days'], 45)
        auto_id = r_auto.data['id']

        # Reject >20 chars, internal spaces, case-insensitive duplicate, invalid duration_days
        self.assertEqual(
            self.client.post(
                list_url,
                {'code': 'B' * 21, 'duration_preset': '7d'},
                format='json',
            ).status_code,
            status.HTTP_400_BAD_REQUEST,
        )
        self.assertEqual(
            self.client.post(
                list_url,
                {'code': 'BAD CODE', 'duration_preset': '7d'},
                format='json',
            ).status_code,
            status.HTTP_400_BAD_REQUEST,
        )
        self.assertEqual(
            self.client.post(
                list_url,
                {'code': 'newchisan', 'duration_preset': '30d'},
                format='json',
            ).status_code,
            status.HTTP_400_BAD_REQUEST,
        )
        for bad_days in [0, -1, 3651, 'abc', True]:
            res_bad = self.client.post(
                list_url,
                {'auto_generate': True, 'duration_days': bad_days},
                format='json',
            )
            self.assertEqual(res_bad.status_code, status.HTTP_400_BAD_REQUEST, f'Failed for {bad_days!r}')

        # Presets 30d, 90d, unlimited
        for preset, expected_null in [('30d', False), ('90d', False), ('unlimited', True)]:
            rp = self.client.post(
                list_url,
                {'auto_generate': True, 'duration_preset': preset},
                format='json',
            )
            self.assertEqual(rp.status_code, status.HTTP_201_CREATED)
            self.assertEqual(rp.data['expires_at'] is None, expected_null)

        # Toggle inactive and delete
        detail_url = reverse('admin-signup-code-detail', kwargs={'pk': auto_id})
        r_patch = self.client.patch(detail_url, {'is_active': False, 'memo': '중지됨'}, format='json')
        self.assertEqual(r_patch.status_code, status.HTTP_200_OK)
        self.assertFalse(r_patch.data['is_usable'])

        r_del = self.client.delete(detail_url)
        self.assertEqual(r_del.status_code, status.HTTP_204_NO_CONTENT)

    def test_signup_rejects_missing_invalid_inactive_expired_codes(self):
        expired = SignupInviteCode.objects.create(
            code='EXPIRED1',
            expires_at=timezone.now() - timedelta(days=1),
            is_active=True,
        )
        inactive = SignupInviteCode.objects.create(
            code='DISABLED1',
            expires_at=None,
            is_active=False,
        )
        for idx, bad_code in enumerate([None, '', '   \u200b  ', 'NOTEXIST', expired.code, inactive.code, 'A' * 21]):
            payload = {
                'email': f'bad{idx}@example.com',
                'nickname': f'차단{idx}',
                'password': 'password123!',
            }
            if bad_code is not None:
                payload['invite_code'] = bad_code
            res = self.client.post(reverse('auth-signup'), payload, format='json')
            self.assertEqual(
                res.status_code,
                status.HTTP_400_BAD_REQUEST,
                f'Expected 400 for invite_code={bad_code!r}, got {res.status_code}',
            )

    def test_signup_rate_limit_blocks_brute_force(self):
        # Throttle rate for 'signup' is '7/minute' -> 8th request returns 429
        statuses = []
        for i in range(8):
            res = self.client.post(
                reverse('auth-signup'),
                {
                    'email': f'brute{i}@example.com',
                    'nickname': f'브루트{i}',
                    'password': 'password123!',
                    'invite_code': f'WRONG{i}',
                },
                format='json',
            )
            statuses.append(res.status_code)
        self.assertIn(status.HTTP_429_TOO_MANY_REQUESTS, statuses)

    def test_nickname_validation_and_mentions_search(self):
        bad_space = self.client.post(
            reverse('auth-signup'),
            {
                'email': 'space@example.com',
                'nickname': '공백 있음',
                'password': 'password123!',
                'invite_code': 'NEWCHISAN',
            },
            format='json',
        )
        self.assertEqual(bad_space.status_code, status.HTTP_400_BAD_REQUEST)

        dup_nick = self.client.post(
            reverse('auth-signup'),
            {
                'email': 'dup@example.com',
                'nickname': '@일반유저',
                'password': 'password123!',
                'invite_code': 'NEWCHISAN',
            },
            format='json',
        )
        self.assertEqual(dup_nick.status_code, status.HTTP_400_BAD_REQUEST)

        self.client.force_authenticate(user=self.general)
        m_res = self.client.get(reverse('user-mentions'), {'q': '@일반'})
        self.assertEqual(m_res.status_code, status.HTTP_200_OK)
        self.assertEqual(len(m_res.data), 1)
        self.assertEqual(m_res.data[0]['handle'], '@일반유저')
        self.assertNotIn('email', m_res.data[0])

        id_res = self.client.get(reverse('user-mentions'), {'q': f'#{self.general.id}'})
        self.assertEqual(id_res.status_code, status.HTTP_200_OK)
        self.assertTrue(any(row['id'] == self.general.id for row in id_res.data))

    def test_explicit_function_names_and_invite_code_redaction_in_logs(self):
        # Verify redact_sensitive_data scrubs invite_code and signup_code
        scrubbed = redact_sensitive_data('invite_code=SECRET123 signup_code="ALPHA99"')
        self.assertNotIn('SECRET123', scrubbed)
        self.assertNotIn('ALPHA99', scrubbed)

        kst = ZoneInfo('Asia/Seoul')
        with TemporaryDirectory() as tmp_dir:
            with override_settings(LOG_DIR=tmp_dir):
                self.client.post(
                    reverse('auth-signup'),
                    {
                        'email': 'loguser@example.com',
                        'nickname': '로그유저',
                        'password': 'password123!',
                        'invite_code': 'NEWCHISAN',
                    },
                    format='json',
                )
                self.client.post(
                    reverse('auth-login'),
                    {'email': 'loguser@example.com', 'password': 'password123!'},
                    format='json',
                )
                self.client.post(
                    reverse('auth-signup'),
                    {
                        'email': 'badlog@example.com',
                        'nickname': '실패유저',
                        'password': 'password123!',
                        'invite_code': 'SECRETBAD9',
                    },
                    format='json',
                )
                self.client.force_authenticate(user=self.admin)
                self.client.patch(
                    reverse('admin-user-role', kwargs={'pk': self.general.id}),
                    {'role': 'MEMBERSHIP'},
                    format='json',
                )
                today_str = timezone.localtime(timezone.now(), kst).strftime('%Y_%m_%d')
                info_text = (Path(tmp_dir) / f'{today_str}_info.log').read_text(encoding='utf-8')
                warn_text = (Path(tmp_dir) / f'{today_str}_warning.log').read_text(encoding='utf-8')
                for line in (info_text + '\n' + warn_text).splitlines():
                    if line.strip():
                        self.assertRegex(line, LOG_LINE_REGEX)
                self.assertIn('"SignupView.post"', info_text)
                self.assertIn('"LoginView.post"', info_text)
                self.assertIn('"AdminUserRoleUpdateView.perform_update"', info_text)
                self.assertNotIn('password123!', info_text)
                self.assertNotIn('SECRETBAD9', warn_text)

    def test_signup_code_target_role_grants_and_guards(self):
        list_url = reverse('admin-signup-code-list')
        signup_url = reverse('auth-signup')
        me_url = reverse('auth-me')

        # (a) Default target_role is GENERAL -> creates GENERAL user
        self.client.force_authenticate(user=self.admin)
        default_res = self.client.post(
            list_url,
            {'code': 'GENDEFAULT', 'duration_preset': '7d'},
            format='json',
        )
        self.assertEqual(default_res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(default_res.data['target_role'], 'GENERAL')
        self.assertEqual(default_res.data['target_role_label'], '일반')
        gen_code_id = default_res.data['id']

        self.client.force_authenticate(user=None)
        u_gen = self.client.post(
            signup_url,
            {
                'email': 'gen1@example.com',
                'nickname': '일반가입자',
                'password': 'password123!',
                'invite_code': 'GENDEFAULT',
            },
            format='json',
        )
        self.assertEqual(u_gen.status_code, status.HTTP_201_CREATED)
        self.assertEqual(u_gen.data['role'], 'GENERAL')
        self.assertEqual(u_gen.data['user']['role'], 'GENERAL')

        # (b) target_role='MEMBERSHIP' and lowercase 'membership' create MEMBERSHIP users (verified via signup & /api/auth/me/)
        self.client.force_authenticate(user=self.admin)
        mem_upper = self.client.post(
            list_url,
            {'code': 'VIPUPPER', 'target_role': 'MEMBERSHIP', 'duration_preset': '30d'},
            format='json',
        )
        self.assertEqual(mem_upper.status_code, status.HTTP_201_CREATED)
        self.assertEqual(mem_upper.data['target_role'], 'MEMBERSHIP')
        self.assertEqual(mem_upper.data['target_role_label'], '멤버십')

        mem_lower = self.client.post(
            list_url,
            {'code': 'VIPLOWER', 'target_role': '\u200bmembership', 'duration_preset': '30d'},
            format='json',
        )
        self.assertEqual(mem_lower.status_code, status.HTTP_201_CREATED)
        self.assertEqual(mem_lower.data['target_role'], 'MEMBERSHIP')
        self.assertEqual(mem_lower.data['target_role_label'], '멤버십')

        self.client.force_authenticate(user=None)
        for idx, code_str in enumerate(['VIPUPPER', 'viplower']):
            u_mem = self.client.post(
                signup_url,
                {
                    'email': f'vip{idx}@example.com',
                    'nickname': f'멤버십가입{idx}',
                    'password': 'password123!',
                    'invite_code': code_str,
                },
                format='json',
            )
            self.assertEqual(u_mem.status_code, status.HTTP_201_CREATED)
            self.assertEqual(u_mem.data['role'], 'MEMBERSHIP')
            self.assertEqual(u_mem.data['user']['role'], 'MEMBERSHIP')

            self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {u_mem.data['access']}")
            me_res = self.client.get(me_url)
            self.assertEqual(me_res.status_code, status.HTTP_200_OK)
            self.assertEqual(me_res.data['role'], 'MEMBERSHIP')
            self.client.credentials()

        # (c) target_role='ADMIN', 'GUEST', or invalid rejected with HTTP 400 on POST and PATCH
        self.client.force_authenticate(user=self.admin)
        gen_detail_url = reverse('admin-signup-code-detail', kwargs={'pk': gen_code_id})
        for bad_role in ['ADMIN', 'admin', 'GUEST', 'SUPERUSER']:
            bad_post = self.client.post(
                list_url,
                {'auto_generate': True, 'target_role': bad_role, 'duration_preset': '7d'},
                format='json',
            )
            self.assertEqual(bad_post.status_code, status.HTTP_400_BAD_REQUEST)
            self.assertIn('일반(GENERAL) 또는 멤버십(MEMBERSHIP)', str(bad_post.data))

            bad_patch = self.client.patch(
                gen_detail_url,
                {'target_role': bad_role},
                format='json',
            )
            self.assertEqual(bad_patch.status_code, status.HTTP_400_BAD_REQUEST)
            self.assertIn('일반(GENERAL) 또는 멤버십(MEMBERSHIP)', str(bad_patch.data))

        # (d) Client passing 'role': 'ADMIN' or 'MEMBERSHIP' with a GENERAL code still gets GENERAL
        cache.clear()
        self.client.force_authenticate(user=None)
        for idx, spoof_role in enumerate(['ADMIN', 'MEMBERSHIP']):
            spoof_res = self.client.post(
                signup_url,
                {
                    'email': f'spoof{idx}@example.com',
                    'nickname': f'위조시도{idx}',
                    'password': 'password123!',
                    'invite_code': 'GENDEFAULT',
                    'role': spoof_role,
                },
                format='json',
            )
            self.assertEqual(spoof_res.status_code, status.HTTP_201_CREATED)
            self.assertEqual(spoof_res.data['role'], 'GENERAL')
            self.assertEqual(
                User.objects.get(email=f'spoof{idx}@example.com').role,
                User.Role.GENERAL,
            )

        # (e) Admin PATCHing a code's target_role updates future signups without changing prior users' roles
        prior_user = User.objects.get(email='gen1@example.com')
        self.assertEqual(prior_user.role, User.Role.GENERAL)

        self.client.force_authenticate(user=self.admin)
        upgraded = self.client.patch(
            gen_detail_url,
            {'target_role': 'MEMBERSHIP'},
            format='json',
        )
        self.assertEqual(upgraded.status_code, status.HTTP_200_OK)
        self.assertEqual(upgraded.data['target_role'], 'MEMBERSHIP')
        self.assertEqual(upgraded.data['target_role_label'], '멤버십')

        # Partial update of memo alone preserves target_role='MEMBERSHIP'
        memo_only = self.client.patch(
            gen_detail_url,
            {'memo': '멤버십 전환 코드'},
            format='json',
        )
        self.assertEqual(memo_only.status_code, status.HTTP_200_OK)
        self.assertEqual(memo_only.data['target_role'], 'MEMBERSHIP')

        self.client.force_authenticate(user=None)
        future_signup = self.client.post(
            signup_url,
            {
                'email': 'future_vip@example.com',
                'nickname': '전환후가입',
                'password': 'password123!',
                'invite_code': 'GENDEFAULT',
            },
            format='json',
        )
        self.assertEqual(future_signup.status_code, status.HTTP_201_CREATED)
        self.assertEqual(future_signup.data['role'], 'MEMBERSHIP')

        prior_user.refresh_from_db()
        self.assertEqual(prior_user.role, User.Role.GENERAL)
