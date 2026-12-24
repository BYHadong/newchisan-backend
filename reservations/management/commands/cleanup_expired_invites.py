from django.core.management.base import BaseCommand

from reservations.views import cleanup_past_event_invite_links


class Command(BaseCommand):
    help = 'Delete guest invite links whose reservation has already ended.'

    def handle(self, *args, **options):
        deleted = cleanup_past_event_invite_links()
        self.stdout.write(self.style.SUCCESS(f'Deleted {deleted} past-event invite link(s).'))
