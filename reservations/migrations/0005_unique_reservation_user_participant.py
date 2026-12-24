from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('reservations', '0004_backfill_and_dedupe_participants'),
    ]

    operations = [
        migrations.AddConstraint(
            model_name='reservationparticipant',
            constraint=models.UniqueConstraint(
                condition=models.Q(('user__isnull', False)),
                fields=('reservation', 'user'),
                name='uniq_reservation_user_participant',
            ),
        ),
    ]
