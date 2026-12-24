from django.db import migrations


def backfill_and_dedupe(apps, schema_editor):
    Participant = apps.get_model('reservations', 'ReservationParticipant')
    Reservation = apps.get_model('reservations', 'Reservation')

    # Host rows that lost their user link: restore from reservation.host.
    for p in Participant.objects.filter(is_host=True, user__isnull=True):
        reservation = Reservation.objects.filter(pk=p.reservation_id).first()
        if reservation is not None:
            p.user_id = reservation.host_id
            p.save(update_fields=['user'])

    # Remove duplicate (reservation, user) rows, keeping the oldest (prefer host).
    seen = {}
    for p in Participant.objects.filter(user__isnull=False).order_by('id'):
        key = (p.reservation_id, p.user_id)
        if key in seen:
            keeper = seen[key]
            if p.is_host and not keeper.is_host:
                keeper.is_host = True
                keeper.save(update_fields=['is_host'])
            p.delete()
        else:
            seen[key] = p

    # Guest rows with blank nicknames get a readable placeholder.
    for p in Participant.objects.filter(user__isnull=True, guest_nickname=''):
        p.guest_nickname = f'게스트{p.id}'
        p.save(update_fields=['guest_nickname'])


class Migration(migrations.Migration):

    dependencies = [
        ('reservations', '0003_participant_guest_pin_hash'),
    ]

    operations = [
        migrations.RunPython(backfill_and_dedupe, migrations.RunPython.noop),
    ]
