from django.core.cache import cache
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from .models import User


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

    def test_signup_login_me_refresh(self):
        res = self.client.post(
            reverse('auth-signup'),
            {'email': 'new@example.com', 'nickname': '신규', 'password': 'password123!'},
            format='json',
        )
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(res.data['role'], 'GENERAL')
        self.assertIn('access', res.data)
        self.assertIn('refresh', res.data)
        self.assertIn('user', res.data)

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

        self.client.credentials()
        ref_res = self.client.post(reverse('auth-refresh'), {'refresh': refresh}, format='json')
        self.assertEqual(ref_res.status_code, status.HTTP_200_OK)
        self.assertIn('access', ref_res.data)

    def test_admin_users_and_role_update(self):
        # GENERAL cannot access admin endpoints
        self.client.force_authenticate(user=self.general)
        res = self.client.get(reverse('admin-user-list'))
        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)

        # ADMIN can search and update role
        self.client.force_authenticate(user=self.admin)
        list_res = self.client.get(reverse('admin-user-list'), {'search': '일반'})
        self.assertEqual(list_res.status_code, status.HTTP_200_OK)
        self.assertEqual(len(list_res.data), 1)

        patch_res = self.client.patch(
            reverse('admin-user-role', kwargs={'pk': self.general.id}),
            {'role': 'MEMBERSHIP'},
            format='json',
        )
        self.assertEqual(patch_res.status_code, status.HTTP_200_OK)
        self.general.refresh_from_db()
        self.assertEqual(self.general.role, 'MEMBERSHIP')

    def test_nickname_validation_and_mentions_search(self):
        # Reject spaces in nickname
        bad_space = self.client.post(
            reverse('auth-signup'),
            {'email': 'space@example.com', 'nickname': '공백 있음', 'password': 'password123!'},
            format='json',
        )
        self.assertEqual(bad_space.status_code, status.HTTP_400_BAD_REQUEST)

        # Reject duplicate nickname (even with @ prefix)
        dup_nick = self.client.post(
            reverse('auth-signup'),
            {'email': 'dup@example.com', 'nickname': '@일반유저', 'password': 'password123!'},
            format='json',
        )
        self.assertEqual(dup_nick.status_code, status.HTTP_400_BAD_REQUEST)

        # Mentions search requires auth and hides email
        self.client.force_authenticate(user=self.general)
        m_res = self.client.get(reverse('user-mentions'), {'q': '@일반'})
        self.assertEqual(m_res.status_code, status.HTTP_200_OK)
        self.assertEqual(len(m_res.data), 1)
        self.assertEqual(m_res.data[0]['handle'], '@일반유저')
        self.assertNotIn('email', m_res.data[0])

        id_res = self.client.get(reverse('user-mentions'), {'q': f'#{self.general.id}'})
        self.assertEqual(id_res.status_code, status.HTTP_200_OK)
        self.assertTrue(any(row['id'] == self.general.id for row in id_res.data))

    def test_explicit_function_names_in_accounts_logs(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from zoneinfo import ZoneInfo
        from django.test import override_settings
        from django.utils import timezone

        kst = ZoneInfo('Asia/Seoul')
        with TemporaryDirectory() as tmp_dir:
            with override_settings(LOG_DIR=tmp_dir):
                self.client.post(
                    reverse('auth-signup'),
                    {'email': 'loguser@example.com', 'nickname': '로그유저', 'password': 'password123!'},
                    format='json',
                )
                self.client.post(
                    reverse('auth-login'),
                    {'email': 'loguser@example.com', 'password': 'password123!'},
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
                self.assertIn('"SignupView.post"', info_text)
                self.assertIn('"LoginView.post"', info_text)
                self.assertIn('"AdminUserRoleUpdateView.perform_update"', info_text)
                self.assertNotIn('password123!', info_text)
