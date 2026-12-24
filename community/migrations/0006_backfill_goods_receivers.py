from django.db import migrations


def backfill_receivers(apps, schema_editor):
    GoodsItem = apps.get_model('community', 'GoodsItem')
    for item in GoodsItem.objects.filter(receiver_user__isnull=False):
        item.receivers.add(item.receiver_user_id)


class Migration(migrations.Migration):

    dependencies = [
        ('community', '0005_goods_receivers'),
    ]

    operations = [
        migrations.RunPython(backfill_receivers, migrations.RunPython.noop),
    ]
