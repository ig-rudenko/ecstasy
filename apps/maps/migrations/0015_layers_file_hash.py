import hashlib

from django.db import migrations, models


def populate_file_hashes(apps, schema_editor):
    """Заполняет хеши файловых слоёв, существовавших до миграции."""
    layer_model = apps.get_model("maps", "Layers")
    layers = layer_model.objects.using(schema_editor.connection.alias)
    for layer in layers.exclude(from_file__isnull=True).exclude(from_file="").iterator():
        try:
            with layer.from_file.storage.open(layer.from_file.name, "rb") as file:
                digest = hashlib.file_digest(file, "sha256").hexdigest()
        except FileNotFoundError:
            continue
        layers.filter(pk=layer.pk).update(file_hash=digest)


class Migration(migrations.Migration):
    dependencies = [("maps", "0014_tilelayer_url_hash")]

    operations = [
        migrations.AddField(
            model_name="layers",
            name="file_hash",
            field=models.CharField(blank=True, default="", editable=False, max_length=64),
        ),
        migrations.RunPython(populate_file_hashes, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="maps",
            name="interactive",
            field=models.BooleanField(
                default=False,
                help_text="Автоматическое обновление состояния узлов Zabbix и содержимого слоёв из файлов GeoJSON",
                verbose_name="Карта будет интерактивной?",
            ),
        ),
    ]
