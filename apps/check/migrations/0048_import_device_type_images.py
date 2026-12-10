from collections import defaultdict
from pathlib import Path

from django.core.files import File
from django.db import migrations


def import_device_type_images(apps, schema_editor):
    """Перенести встроенные PNG в библиотеку и привязать совпадающие типы."""
    source = Path(__file__).resolve().parents[3] / "frontend_v" / "public" / "img" / "devices"
    db_alias = schema_editor.connection.alias
    types = apps.get_model("check", "DeviceType").objects.using(db_alias)
    image_model = apps.get_model("check", "DeviceTypeImage")
    images = image_model.objects.using(db_alias)
    links = apps.get_model("check", "DeviceTypeImageLink").objects.using(db_alias)
    storage = image_model._meta.get_field("image").storage

    type_ids = defaultdict(list)
    for pk, vendor, model in types.values_list("pk", "vendor", "model").iterator():
        type_ids[(vendor.casefold(), model.replace("/", "-").casefold())].append(pk)

    for path in sorted(source.glob("*/*.png")):
        model, position = path.stem.rsplit("_", 1)
        vendor = path.parent.name
        media_name = f"device_type_images/legacy/{vendor}/{path.name}"
        if not storage.exists(media_name):
            with path.open("rb") as file:
                media_name = storage.save(media_name, File(file))
        image, _ = images.get_or_create(image=media_name)
        for type_id in type_ids[(vendor.casefold(), model.strip().casefold())]:
            links.get_or_create(
                device_type_id=type_id, image_id=image.pk, defaults={"position": int(position)}
            )


class Migration(migrations.Migration):
    dependencies = [("check", "0047_remove_device_identity_fields")]

    operations = [migrations.RunPython(import_device_type_images, migrations.RunPython.noop)]
