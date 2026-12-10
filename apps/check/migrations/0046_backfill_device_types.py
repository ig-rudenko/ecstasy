from django.db import migrations


def populate_device_types(apps, schema_editor):
    """Перенести вендора и модель каждого устройства в справочник."""
    db_alias = schema_editor.connection.alias
    devices = apps.get_model("check", "Devices").objects.using(db_alias)
    types = apps.get_model("check", "DeviceType").objects.using(db_alias)
    type_ids = {}
    batch = []
    for device in devices.only("pk", "vendor", "model").order_by("pk").iterator(chunk_size=1000):
        pair = ((device.vendor or "").strip() or "-", (device.model or "").strip() or "-")
        if pair == ("-", "-"):
            continue
        if pair not in type_ids:
            type_ids[pair] = types.get_or_create(vendor=pair[0], model=pair[1])[0].pk
        device.device_type_id = type_ids[pair]
        batch.append(device)
        if len(batch) == 1000:
            devices.bulk_update(batch, ["device_type"])
            batch.clear()
    devices.bulk_update(batch, ["device_type"])


def restore_device_fields(apps, schema_editor):
    """Заполнить прежние поля по текущей привязке при откате."""
    db_alias = schema_editor.connection.alias
    devices = apps.get_model("check", "Devices").objects.using(db_alias)
    batch = []
    for device in devices.select_related("device_type").order_by("pk").iterator(chunk_size=1000):
        vendor = device.device_type.vendor if device.device_type_id else "-"
        model = device.device_type.model if device.device_type_id else "-"
        device.vendor = vendor if vendor != "-" else None
        device.model = model if model != "-" else None
        batch.append(device)
        if len(batch) == 1000:
            devices.bulk_update(batch, ["vendor", "model"])
            batch.clear()
    devices.bulk_update(batch, ["vendor", "model"])


class Migration(migrations.Migration):
    dependencies = [("check", "0045_add_device_types")]

    operations = [migrations.RunPython(populate_device_types, restore_device_fields)]
