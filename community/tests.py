from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from accounts.models import User


class CommunityAPITestCase(APITestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email='user@example.com',
            nickname='하늘',
            password='password123!',
            role=User.Role.GENERAL,
        )

    def test_goods_and_temp_use_flow(self):
        self.client.force_authenticate(user=self.user)

        g_res = self.client.post(
            reverse('goods-list-create'),
            {'name': '물티슈'},
            format='json',
        )
        self.assertEqual(g_res.status_code, status.HTTP_201_CREATED)
        goods_id = g_res.data['id']

        v_res = self.client.post(reverse('goods-verify', kwargs={'pk': goods_id}))
        self.assertEqual(v_res.status_code, status.HTTP_200_OK)
        self.assertTrue(v_res.data['is_verified'])

        t_res = self.client.post(
            reverse('temp-use-list-create'),
            {'title': '스피커', 'time_label': '14:00-16:00'},
            format='json',
        )
        self.assertEqual(t_res.status_code, status.HTTP_201_CREATED)
        temp_id = t_res.data['id']

        c_res = self.client.post(reverse('temp-use-complete', kwargs={'pk': temp_id}))
        self.assertEqual(c_res.status_code, status.HTTP_200_OK)
        self.assertTrue(c_res.data['is_completed'])
