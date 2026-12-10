from apps.check.models import DeviceType


def get_device_type(vendor: str | None, model: str | None) -> DeviceType | None:
    """Найти или создать тип для пары значений, полученных об оборудовании."""
    vendor = (vendor or "").strip() or "-"
    model = (model or "").strip() or "-"
    if vendor == model == "-":
        return None
    return DeviceType.objects.get_or_create(vendor=vendor, model=model)[0]
