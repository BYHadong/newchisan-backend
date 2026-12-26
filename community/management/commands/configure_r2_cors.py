import logging

from django.core.management.base import BaseCommand, CommandError

from community.storage import configure_r2_bucket_cors, is_r2_configured

logger = logging.getLogger('community')


class Command(BaseCommand):
    help = 'Configure public GET/HEAD CORS policy on the Cloudflare R2 media bucket.'

    def handle(self, *args, **options):
        if not is_r2_configured():
            raise CommandError('Cloudflare R2 environment variables are not configured.')
        result = configure_r2_bucket_cors()
        logger.info(
            'configure_r2_cors completed bucket=%s rules=%s',
            result['bucket'],
            result['rules'],
            extra={'function_name': 'configure_r2_cors.handle'},
        )
        self.stdout.write(
            self.style.SUCCESS(
                f"Configured CORS on R2 bucket={result['bucket']} rules={result['rules']}"
            )
        )
