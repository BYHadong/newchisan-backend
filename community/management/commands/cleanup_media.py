from datetime import timedelta
import logging

from django.core.management.base import BaseCommand
from django.utils import timezone

from community.models import GoodsItem, Notice
from community.storage import (
    delete_media_by_key,
    delete_media_by_url,
    extract_object_key_from_url,
    list_storage_keys,
)
from reservations.models import Reservation

logger = logging.getLogger('community')


def collect_referenced_keys() -> set[str]:
    referenced: set[str] = set()
    for item in GoodsItem.objects.only('photo_assets', 'verification_photo_asset'):
        for url in (item.photo_assets or []):
            _, key = extract_object_key_from_url(url)
            if key:
                referenced.add(key)
        _, v_key = extract_object_key_from_url(item.verification_photo_asset)
        if v_key:
            referenced.add(v_key)
    for res in Reservation.objects.only('image_asset'):
        _, key = extract_object_key_from_url(res.image_asset)
        if key:
            referenced.add(key)
    for notice in Notice.objects.only('photo_assets'):
        for url in (notice.photo_assets or []):
            _, key = extract_object_key_from_url(url)
            if key:
                referenced.add(key)
    return referenced


class Command(BaseCommand):
    help = 'Inspect or clean up orphaned and aged media objects in R2/GCS/local storage.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='Only report candidate deletions without deleting anything.',
        )
        parser.add_argument(
            '--delete-orphans',
            action='store_true',
            help='Delete storage objects not referenced by any GoodsItem or Reservation.',
        )
        parser.add_argument(
            '--older-than-days',
            type=int,
            default=None,
            help='Optional: prune media on completed GoodsItem records older than N days.',
        )
        parser.add_argument(
            '--prefix',
            type=str,
            default='uploads/',
            help='Object key prefix to scan (default: uploads/).',
        )

    def handle(self, *args, **options):
        dry_run = options['dry_run'] or not options['delete_orphans']
        delete_orphans = options['delete_orphans'] and not options['dry_run']
        older_than_days = options['older_than_days']
        prefix = options['prefix']
        fn = {'function_name': 'cleanup_media.Command.handle'}

        referenced = collect_referenced_keys()
        stored = list_storage_keys(prefix=prefix)
        orphans = [(backend, key) for backend, key in stored if key not in referenced]

        deleted_count = 0
        for backend, key in orphans:
            if delete_orphans:
                if delete_media_by_key(key, backend_type=backend):
                    deleted_count += 1
            else:
                self.stdout.write(f'[DRY-RUN] orphan ({backend}): {key}')

        aged_candidates = []
        if older_than_days is not None and older_than_days > 0:
            cutoff = timezone.now() - timedelta(days=older_than_days)
            for item in GoodsItem.objects.filter(is_verified=True, created_at__lt=cutoff):
                for url in (item.photo_assets or []):
                    aged_candidates.append((item, 'photo_assets', url))
                if item.verification_photo_asset:
                    aged_candidates.append((item, 'verification_photo_asset', item.verification_photo_asset))

            if delete_orphans:
                for item, field_name, url in aged_candidates:
                    if delete_media_by_url(url):
                        deleted_count += 1
                    if field_name == 'verification_photo_asset':
                        item.verification_photo_asset = None
                        item.save(update_fields=['verification_photo_asset'])
            else:
                for item, field_name, url in aged_candidates:
                    self.stdout.write(f'[DRY-RUN] aged goods={item.id} field={field_name}: {url}')

        mode = 'DELETE' if delete_orphans else 'DRY-RUN'
        summary = (
            f'cleanup_media mode={mode} scanned={len(stored)} referenced={len(referenced)} '
            f'orphans={len(orphans)} aged={len(aged_candidates)} deleted={deleted_count}'
        )
        logger.info(summary, extra=fn)
        self.stdout.write(summary)
