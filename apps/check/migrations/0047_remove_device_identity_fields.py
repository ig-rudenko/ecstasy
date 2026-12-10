from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("check", "0046_backfill_device_types")]

    operations = [
        migrations.RemoveField(model_name="devices", name="model"),
        migrations.RemoveField(model_name="devices", name="vendor"),
    ]
