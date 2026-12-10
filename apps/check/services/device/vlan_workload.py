from django.core.cache import cache
from django.db.models import QuerySet
from rest_framework.serializers import BaseSerializer

from apps.check.api.serializers import DevicesSerializer
from apps.check.models import Profile
from apps.gathering.models import Vlan
from apps.net_tools.models import DevicesInfo


class DevicesVlanWorkloadCollector:
    cache_key = "all_devices_vlans_workload_api_view"
    cache_seconds = 60 * 10

    @staticmethod
    def get_vlans_load(device) -> dict:
        """
        ## Возвращает список VLAN и нагрузку на порты.
        :param device: Данные об устройстве.
        :return: Список VLAN и их загрузки по портам.
        """
        vlans = list(Vlan.objects.filter(device_id=device["dev__id"]).prefetch_related("ports"))

        vlan_ports_data = []
        for vlan in vlans:
            vlan_ports_data.append(
                {
                    "vlan": vlan.vlan,
                    "vlan_desc": vlan.desc,
                    "ports": [
                        {"port": port.port, "desc_port": port.desc or "No description"}
                        for port in vlan.ports.all()
                    ],
                }
            )

        return {"vlan_count": len(vlans), "vlans": vlan_ports_data}

    @staticmethod
    def get_serializer_class() -> type[BaseSerializer]:
        return DevicesSerializer

    def get_vlans_load_for_user(self, user) -> dict:
        data = self.get_all_device_vlans_workload()
        try:
            groups_names = list(
                Profile.objects.get(user=user).devices_groups.all().values_list("name", flat=True)
            )
        except Profile.DoesNotExist:
            groups_names = []

        user_data = {
            "devices_count": data["devices_count"],
            "devices": [],
        }

        for device_info in data["devices"]:
            if device_info["group"] not in groups_names:
                user_data["devices_count"] -= 1
            else:
                user_data["devices"].append(device_info)
        return user_data

    def get_all_device_vlans_workload(self, from_cache=True):
        """Return cached VLAN workload data for all active devices."""
        cache_value = cache.get(self.cache_key)

        if not cache_value or not from_cache:
            queryset = self.get_queryset()
            devices = []
            for dev_info in queryset:
                vlans_load = self.get_vlans_load(dev_info)
                devices.append(
                    {
                        "vlans_count": vlans_load["vlan_count"],
                        "vlans": vlans_load["vlans"],
                        "ip": dev_info["dev__ip"],
                        "name": dev_info["dev__name"],
                        "vendor": dev_info["dev__device_type__vendor"],
                        "group": dev_info["dev__group__name"],
                        "model": dev_info["dev__device_type__model"],
                        "port_scan_protocol": dev_info["dev__port_scan_protocol"],
                    }
                )
            cache_value = {
                "devices_count": len(devices),
                "devices": devices,
            }
            cache.set(self.cache_key, cache_value, timeout=self.cache_seconds)

        return cache_value

    @staticmethod
    def get_queryset() -> QuerySet:
        """Return devices that have collected VLAN interface data."""
        return (
            DevicesInfo.objects.filter(vlans__isnull=False, dev__active=True)
            .select_related("dev", "dev__group")
            .order_by("dev__name")
            .values(
                "vlans",
                "dev__id",
                "dev__ip",
                "dev__name",
                "dev__device_type__vendor",
                "dev__group__name",
                "dev__device_type__model",
                "dev__port_scan_protocol",
            )
        )
