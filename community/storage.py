import logging
from pathlib import Path
from urllib.parse import urlparse

from django.conf import settings

logger = logging.getLogger('community')


def is_r2_configured() -> bool:
    return bool(
        getattr(settings, 'R2_BUCKET_NAME', '').strip()
        and getattr(settings, 'R2_ACCOUNT_ID', '').strip()
        and getattr(settings, 'R2_ACCESS_KEY_ID', '').strip()
        and getattr(settings, 'R2_SECRET_ACCESS_KEY', '').strip()
    )


def get_r2_client():
    import boto3
    from botocore.config import Config

    account_id = settings.R2_ACCOUNT_ID.strip()
    return boto3.client(
        's3',
        endpoint_url=f'https://{account_id}.r2.cloudflarestorage.com',
        aws_access_key_id=settings.R2_ACCESS_KEY_ID.strip(),
        aws_secret_access_key=settings.R2_SECRET_ACCESS_KEY.strip(),
        region_name='auto',
        config=Config(signature_version='s3v4'),
    )


def build_r2_public_url(object_key: str) -> str:
    base = settings.R2_PUBLIC_BASE_URL.strip().rstrip('/')
    key = object_key.lstrip('/')
    return f'{base}/{key}'


DEFAULT_R2_CORS_RULES = [
    {
        'AllowedOrigins': ['*'],
        'AllowedMethods': ['GET', 'HEAD'],
        'AllowedHeaders': ['*'],
        'ExposeHeaders': ['ETag', 'Content-Length', 'Content-Type'],
        'MaxAgeSeconds': 86400,
    }
]


def configure_r2_bucket_cors(cors_rules: list[dict] | None = None) -> dict:
    """Apply CORS policy to the configured Cloudflare R2 bucket."""
    if not is_r2_configured():
        raise RuntimeError('Cloudflare R2 settings are not configured.')
    bucket = settings.R2_BUCKET_NAME.strip()
    rules = cors_rules if cors_rules is not None else DEFAULT_R2_CORS_RULES
    client = get_r2_client()
    client.put_bucket_cors(
        Bucket=bucket,
        CORSConfiguration={'CORSRules': rules},
    )
    logger.info(
        'Configured R2 bucket CORS bucket=%s rules=%s',
        bucket,
        len(rules),
        extra={'function_name': 'community.storage.configure_r2_bucket_cors'},
    )
    return {'bucket': bucket, 'rules': len(rules)}


def upload_webp_bytes(object_key: str, webp_bytes: bytes, request=None) -> str:
    """Upload WebP bytes to R2 (preferred), GCS (legacy fallback), or local MEDIA_ROOT."""
    clean_key = object_key.lstrip('/')
    if is_r2_configured():
        client = get_r2_client()
        client.put_object(
            Bucket=settings.R2_BUCKET_NAME.strip(),
            Key=clean_key,
            Body=webp_bytes,
            ContentType='image/webp',
            CacheControl='public, max-age=31536000, immutable',
        )
        return build_r2_public_url(clean_key)

    gcs_bucket = getattr(settings, 'GCS_BUCKET_NAME', '').strip()
    if gcs_bucket:
        from google.cloud import storage

        client = storage.Client()
        bucket = client.bucket(gcs_bucket)
        blob = bucket.blob(clean_key)
        blob.cache_control = 'public, max-age=31536000, immutable'
        blob.upload_from_string(webp_bytes, content_type='image/webp')
        return f'https://storage.googleapis.com/{gcs_bucket}/{clean_key}'

    target_path = Path(settings.MEDIA_ROOT) / clean_key
    target_path.parent.mkdir(parents=True, exist_ok=True)
    target_path.write_bytes(webp_bytes)
    rel = f'{settings.MEDIA_URL}{clean_key}'
    return request.build_absolute_uri(rel) if request is not None else rel


def extract_object_key_from_url(url: str | None) -> tuple[str | None, str | None]:
    """Return (backend_type, object_key) for managed URLs, else (None, None)."""
    if not url:
        return None, None
    raw = str(url).strip()
    if not raw or raw.startswith('data:') or raw.startswith('assets/'):
        return None, None

    r2_base = getattr(settings, 'R2_PUBLIC_BASE_URL', '').strip().rstrip('/')
    if r2_base and raw.startswith(r2_base + '/'):
        key = raw[len(r2_base) + 1:].split('?', 1)[0].lstrip('/')
        if key:
            return 'r2', key

    gcs_bucket = getattr(settings, 'GCS_BUCKET_NAME', '').strip()
    if gcs_bucket:
        gcs_prefix = f'https://storage.googleapis.com/{gcs_bucket}/'
        if raw.startswith(gcs_prefix):
            key = raw[len(gcs_prefix):].split('?', 1)[0].lstrip('/')
            if key:
                return 'gcs', key

    media_url = getattr(settings, 'MEDIA_URL', '/media/')
    parsed = urlparse(raw)
    path = parsed.path if parsed.scheme else raw
    if media_url and path.startswith(media_url):
        key = path[len(media_url):].lstrip('/')
        if key:
            return 'local', key

    return None, None


def delete_media_by_url(url: str | None) -> bool:
    """Best-effort delete for a managed media URL. Never raises."""
    backend_type, key = extract_object_key_from_url(url)
    if not backend_type or not key:
        return False
    return delete_media_by_key(key, backend_type=backend_type)


def delete_media_by_key(object_key: str, backend_type: str | None = None) -> bool:
    """Best-effort delete for a storage key. Never raises."""
    clean_key = object_key.lstrip('/')
    resolved = backend_type or (
        'r2' if is_r2_configured() else ('gcs' if getattr(settings, 'GCS_BUCKET_NAME', '').strip() else 'local')
    )
    fn = {'function_name': 'community.storage.delete_media_by_key'}
    try:
        if resolved == 'r2' and is_r2_configured():
            get_r2_client().delete_object(
                Bucket=settings.R2_BUCKET_NAME.strip(),
                Key=clean_key,
            )
            logger.info('Deleted media object backend=r2 key=%s', clean_key, extra=fn)
            return True
        if resolved == 'gcs' and getattr(settings, 'GCS_BUCKET_NAME', '').strip():
            from google.cloud import storage

            client = storage.Client()
            blob = client.bucket(settings.GCS_BUCKET_NAME.strip()).blob(clean_key)
            if blob.exists():
                blob.delete()
            logger.info('Deleted media object backend=gcs key=%s', clean_key, extra=fn)
            return True
        if resolved == 'local':
            target = Path(settings.MEDIA_ROOT) / clean_key
            if target.exists() and target.is_file():
                target.unlink()
                logger.info('Deleted media object backend=local key=%s', clean_key, extra=fn)
                return True
        return False
    except Exception as exc:
        logger.warning(
            'Media delete failed backend=%s key=%s err=%s',
            resolved,
            clean_key,
            type(exc).__name__,
            extra=fn,
        )
        return False


def list_storage_keys(prefix: str = 'uploads/') -> list[tuple[str, str]]:
    """List (backend_type, object_key) tuples under prefix."""
    keys: list[tuple[str, str]] = []
    if is_r2_configured():
        client = get_r2_client()
        bucket = settings.R2_BUCKET_NAME.strip()
        continuation = None
        while True:
            params = {'Bucket': bucket, 'Prefix': prefix}
            if continuation:
                params['ContinuationToken'] = continuation
            resp = client.list_objects_v2(**params)
            for obj in resp.get('Contents', []) or []:
                k = obj.get('Key')
                if k:
                    keys.append(('r2', k))
            if not resp.get('IsTruncated'):
                break
            continuation = resp.get('NextContinuationToken')
        return keys

    gcs_bucket = getattr(settings, 'GCS_BUCKET_NAME', '').strip()
    if gcs_bucket:
        from google.cloud import storage

        client = storage.Client()
        for blob in client.list_blobs(gcs_bucket, prefix=prefix):
            if blob.name:
                keys.append(('gcs', blob.name))
        return keys

    media_root = Path(settings.MEDIA_ROOT)
    base_dir = media_root / prefix
    if base_dir.exists():
        for path in base_dir.rglob('*'):
            if path.is_file():
                keys.append(('local', path.relative_to(media_root).as_posix()))
    return keys
