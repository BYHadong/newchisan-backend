import datetime

from django.db import migrations, models


def backfill_temp_use_all_day_times(apps, schema_editor):
    TempUseItem = apps.get_model('community', 'TempUseItem')
    default_start = datetime.time(0, 0)
    default_end = datetime.time(23, 30)

    for item in TempUseItem.objects.filter(
        models.Q(start_time__isnull=True)
        | models.Q(end_time__isnull=True)
        | models.Q(time_label__icontains='하루')
    ):
        changed_fields = []
        if item.start_time is None:
            item.start_time = default_start
            changed_fields.append('start_time')
        if item.end_time is None or item.end_time <= item.start_time:
            if item.start_time >= default_end:
                item.start_time = default_start
                if 'start_time' not in changed_fields:
                    changed_fields.append('start_time')
            item.end_time = default_end
            changed_fields.append('end_time')
        if item.time_label and '하루' in item.time_label:
            item.time_label = ''
            changed_fields.append('time_label')
        if changed_fields:
            item.save(update_fields=changed_fields)


class Migration(migrations.Migration):

    dependencies = [
        ('community', '0006_backfill_goods_receivers'),
    ]

    operations = [
        migrations.RunPython(backfill_temp_use_all_day_times, migrations.RunPython.noop),
    ]
