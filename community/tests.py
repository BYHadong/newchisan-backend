from io import BytesIO

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse
from PIL import Image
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
            {'title': '스피커', 'time_label': '14:00-16:00'},
            format='json',
        )
        self.assertEqual(t_res.status_code, status.HTTP_201_CREATED)
        temp_id = t_res.data['id']

        c_res = self.client.post(reverse('temp-use-complete', kwargs={'pk': temp_id}))
        self.assertEqual(c_res.status_code, status.HTTP_200_OK)
        self.assertTrue(c_res.data['is_completed'])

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
            {'name': '포토카드', 'receiver': '@하늘'},
            format='json',
        )
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(res.data['receiver'], '하늘')
        self.assertEqual(res.data['receiver_user_id'], self.user.id)
