from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('reservations', '0002_alter_reservation_image_asset'),
    ]

    operations = [
        migrations.AddField(
            model_name='reservationparticipant',
            name='guest_pin_hash',
            field=models.CharField(blank=True, default='', max_length=128),
        ),
    ]
