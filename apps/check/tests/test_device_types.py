from types import SimpleNamespace

from django.test import TestCase
from tablib import Dataset

from apps.check.export_resources import DevicesResource
from apps.check.models import AuthGroup, DeviceGroup, Devices, DeviceType
from apps.check.services.device.interfaces_collector import DeviceDBSynchronizer
from devicemanager.zabbix_info_dataclasses import ZabbixInventory


class DeviceTypeSynchronizationTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        """Создать два устройства до первого опроса."""
        group = DeviceGroup.objects.create(name="Network")
        auth_group = AuthGroup.objects.create(name="Access", login="admin", password="test")
        cls.first = Devices.objects.create(ip="192.0.2.1", name="First", group=group, auth_group=auth_group)
        cls.second = Devices.objects.create(ip="192.0.2.2", name="Second", group=group, auth_group=auth_group)

    def sync(self, device, **system_info):
        """Имитировать опрос при наличии старых сведений в Zabbix."""
        inventory = ZabbixInventory(vendor="Old vendor", model="Old model")
        collector = SimpleNamespace(system_info=system_info, zabbix_info=SimpleNamespace(inventory=inventory))
        DeviceDBSynchronizer(device, collector, with_vlans=False).sync_device_info_to_db()
        device.refresh_from_db()

    def test_type_comes_from_the_device_and_is_shared(self):
        """Устройства с одной очищенной парой используют общий тип."""
        self.sync(self.first, vendor=" Huawei ", model=" MA5600 ")
        self.sync(self.second, vendor="Huawei", model="MA5600")
        self.assertEqual((self.first.vendor, self.first.model), ("Huawei", "MA5600"))
        self.assertEqual(self.first.device_type_id, self.second.device_type_id)

        self.sync(self.second, vendor="Huawei", model="MA5600T")
        self.assertNotEqual(self.first.device_type_id, self.second.device_type_id)
        self.assertEqual(self.second.model, "MA5600T")

    def test_incomplete_poll_keeps_known_model(self):
        """Неполный ответ сохраняет сведения о ранее определённой модели."""
        self.sync(self.first)
        self.assertIsNone(self.first.device_type_id)
        self.sync(self.first, vendor="Huawei")
        self.assertEqual((self.first.vendor, self.first.model), ("Huawei", "-"))

        self.sync(self.first, vendor="Huawei", model="MA5600")
        self.sync(self.first, vendor="Huawei")
        self.assertEqual(self.first.model, "MA5600")

    def test_import_preserves_vendor_and_model_columns(self):
        """Сохранить текстовые и числовые значения из прежних колонок импорта."""
        resource = DevicesResource()
        data = Dataset((self.first.ip, " Vendor ", 5600), headers=("ip", "vendor", "model"))
        resource.import_data(data, dry_run=True, raise_errors=True)
        self.assertFalse(DeviceType.objects.filter(vendor="Vendor").exists())

        resource.import_data(data, raise_errors=True)
        self.first.refresh_from_db()

        self.assertEqual((self.first.vendor, self.first.model), ("Vendor", "5600"))
        self.assertEqual(resource.export(Devices.objects.filter(pk=self.first.pk)).dict[0]["model"], "5600")
