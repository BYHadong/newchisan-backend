from io import BytesIO
import logging
from pathlib import Path
import time
import uuid

from django.conf import settings
from django.utils import timezone
from PIL import Image, ImageOps, UnidentifiedImageError
from rest_framework import status
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

logger = logging.getLogger('community')

MAX_UPLOAD_BYTES = 20 * 1024 * 1024
_FN_EXTRA = {'function_name': 'ImageUploadView.post'}


class ImageUploadView(APIView):
    """Upload, resize, and WebP-compress an image to GCS (or local media fallback)."""

    permission_classes = (IsAuthenticated,)
    parser_classes = (MultiPartParser, FormParser)

    def post(self, request):
        start_perf = time.perf_counter()
        user_id = getattr(request.user, 'id', None)
        uploaded = request.FILES.get('file')
        if not uploaded:
            logger.warning(
                'Image upload rejected reason=missing_file user_id=%s',
                user_id,
                extra=_FN_EXTRA,
            )
            return Response(
                {'detail': '업로드할 이미지 파일(file)을 첨부해 주세요.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if uploaded.size is not None and uploaded.size <= 0:
            logger.warning(
                'Image upload rejected reason=empty_file user_id=%s filename=%s size=%s',
                user_id,
                getattr(uploaded, 'name', ''),
                uploaded.size,
                extra=_FN_EXTRA,
            )
            return Response(
                {'detail': '빈 파일(0바이트)은 업로드할 수 없습니다.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if uploaded.size and uploaded.size > MAX_UPLOAD_BYTES:
            logger.warning(
                'Image upload rejected reason=oversize user_id=%s size=%s max_bytes=%s',
                user_id,
                uploaded.size,
                MAX_UPLOAD_BYTES,
                extra=_FN_EXTRA,
            )
            return Response(
                {'detail': '사진 1장당 최대 20MB까지 업로드할 수 있습니다.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            with Image.open(uploaded) as img:
                img = ImageOps.exif_transpose(img)
                if img.mode not in ('RGB', 'RGBA'):
                    target_mode = 'RGBA' if 'A' in img.getbands() else 'RGB'
                    img = img.convert(target_mode)
                img.thumbnail((1600, 1600), Image.Resampling.LANCZOS)
                buf = BytesIO()
                img.save(buf, format='WEBP', quality=82, method=4)
                webp_bytes = buf.getvalue()
        except (UnidentifiedImageError, OSError) as exc:
            logger.warning(
                'Image upload rejected reason=invalid_image user_id=%s size=%s err=%s',
                user_id,
                uploaded.size,
                type(exc).__name__,
                extra=_FN_EXTRA,
            )
            return Response(
                {'detail': '유효한 이미지 파일이 아닙니다.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        object_key = f'uploads/{timezone.now():%Y/%m}/{uuid.uuid4().hex}.webp'

        try:
            if settings.GCS_BUCKET_NAME:
                from google.cloud import storage

                client = storage.Client()
                bucket = client.bucket(settings.GCS_BUCKET_NAME)
                blob = bucket.blob(object_key)
                blob.cache_control = 'public, max-age=31536000, immutable'
                blob.upload_from_string(webp_bytes, content_type='image/webp')
                url = f'https://storage.googleapis.com/{settings.GCS_BUCKET_NAME}/{object_key}'
            else:
                target_path = Path(settings.MEDIA_ROOT) / object_key
                target_path.parent.mkdir(parents=True, exist_ok=True)
                target_path.write_bytes(webp_bytes)
                url = request.build_absolute_uri(f'{settings.MEDIA_URL}{object_key}')
        except Exception:
            elapsed_ms = (time.perf_counter() - start_perf) * 1000.0
            logger.error(
                'Image upload storage failure user_id=%s object_key=%s elapsed_ms=%.2f',
                user_id,
                object_key,
                elapsed_ms,
                exc_info=True,
                extra=_FN_EXTRA,
            )
            return Response(
                {'detail': '이미지 저장 중 오류가 발생했습니다.'},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        elapsed_ms = (time.perf_counter() - start_perf) * 1000.0
        logger.info(
            'Image uploaded user_id=%s object_key=%s orig_bytes=%s webp_bytes=%s elapsed_ms=%.2f',
            user_id,
            object_key,
            uploaded.size,
            len(webp_bytes),
            elapsed_ms,
            extra=_FN_EXTRA,
        )
        return Response(
            {
                'url': url,
                'content_type': 'image/webp',
                'size': len(webp_bytes),
            },
            status=status.HTTP_201_CREATED,
        )
