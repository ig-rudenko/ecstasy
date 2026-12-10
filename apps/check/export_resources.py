from import_export import fields, resources
from import_export.widgets import CharWidget, ForeignKeyWidget

from .models import AuthGroup, DeviceGroup, Devices
from .services.device.device_types import get_device_type


class DevicesResource(resources.ModelResource):
    vendor = fields.Field(column_name="vendor", attribute="vendor", widget=CharWidget(), readonly=True)
    model = fields.Field(column_name="model", attribute="model", widget=CharWidget(), readonly=True)
    auth_group = fields.Field(
        column_name="auth_group",
        attribute="auth_group",
        widget=ForeignKeyWidget(AuthGroup, "name"),
    )
    group = fields.Field(
        column_name="group",
        attribute="group",
        widget=ForeignKeyWidget(DeviceGroup, "name"),
    )

    def before_save_instance(self, instance, row, **kwargs):
        """Сохранить тип оборудования из совместимых колонок импорта."""
        if "vendor" in row or "model" in row:
            vendor = self.fields["vendor"].clean(row) if "vendor" in row else instance.vendor
            model = self.fields["model"].clean(row) if "model" in row else instance.model
            instance.device_type = get_device_type(vendor, model)
        super().before_save_instance(instance, row, **kwargs)

    class Meta:
        model = Devices
        import_id_fields = ("ip",)
        fields = (
            "ip",
            "name",
            "active",
            "vendor",
            "model",
            "serial_number",
            "os_version",
            "snmp_community",
            "auth_group",
            "group",
            "connection_pool_size",
            "port_scan_protocol",
            "cmd_protocol",
            "latitude",
            "longitude",
            "telnet_port",
            "ssh_port",
            "snmp_port",
        )
        export_order = (
            "ip",
            "name",
            "active",
            "vendor",
            "model",
            "serial_number",
            "os_version",
            "snmp_community",
            "auth_group",
            "group",
            "connection_pool_size",
            "port_scan_protocol",
            "cmd_protocol",
            "latitude",
            "longitude",
            "telnet_port",
            "ssh_port",
            "snmp_port",
        )
