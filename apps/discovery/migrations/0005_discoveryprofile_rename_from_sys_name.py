from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("discovery", "0004_discoveryprofile_auto_protocol"),
    ]

    operations = [
        migrations.AddField(
            model_name="discoveryprofile",
            name="rename_from_sys_name",
            field=models.BooleanField(
                default=False, verbose_name="Переименовывать оборудование по SNMP sysName"
            ),
        ),
    ]
