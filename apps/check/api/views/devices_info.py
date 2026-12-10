from django.core.cache import cache
from django.core.exceptions import ObjectDoesNotExist
from django.db.models import F
from django.http import Http404
from django.utils.decorators import method_decorator
from django.views.decorators.cache import cache_page
from django.views.decorators.vary import vary_on_cookie, vary_on_headers
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework.generics import ListCreateAPIView, RetrieveUpdateDestroyAPIView
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response

from apps.app_settings.models import LogsElasticStackSettings
from devicemanager.device import DeviceManager, zabbix_api
from ecstasy_project.error_handler import DeviceUnavailable
from ecstasy_project.types.api import UserAuthenticatedAPIView

from ... import models
from ...models import Devices
from ...services.device.extra import get_device_stats
from ...services.device.interfaces_collector import (
    DeviceInterfacesResult,
    InterfacesBuilder,
    get_device_interfaces,
)
from ...services.device.interfaces_workload import DevicesInterfacesWorkloadCollector
from ...services.device_coordinates import get_devices_coordinates
from ...services.filters import filter_devices_qs_by_user
from ...services.remote_terminal import get_device_console_url
from ...services.zabbix import get_zabbix_host_map_and_uptime
from ..decorators import except_connection_errors
from ..filters import DeviceFilter
from ..permissions import DevicesAdminPermission
from ..queries import DeviceInterfaceQuery, DeviceInterfaceQuerySerializer
from ..serializers import (
    DevicesDetailSerializer,
    DevicesDetailUpdateSerializer,
    DevicesSerializer,
    DeviceVlanSerializer,
)
from ..swagger.schemas import (
    device_info_api_doc,
    device_stats_api_doc,
    devices_interfaces_workload_list_api_doc,
    devices_list_api_doc,
    get_device_by_zabbix_serializer_api_doc,
    interfaces_list_api_doc,
    interfaces_workload_api_doc,
)
from .base import DeviceAPIView


class DevicesListCreateAPIView(UserAuthenticatedAPIView, ListCreateAPIView):
    """
    Этот класс представляет собой ListAPIView, который возвращает список всех устройств в базе данных.
    """

    serializer_class = DevicesSerializer
    filter_backends = [DjangoFilterBackend]
    filterset_class = DeviceFilter
    pagination_class = PageNumberPagination
    permission_classes = [DevicesAdminPermission]

    def get_queryset(self):
        """
        Возвращает queryset всех устройств, к которым у пользователя есть доступ
        через Profile.devices_groups или AccessGroup (users / user_groups),
        при этом исключаются устройства, явно запрещённые в AccessGroup.
        """
        devices = Devices.objects.select_related("group", "device_type")
        return filter_devices_qs_by_user(devices, self.current_user)


class DevicesDetailAPIView(DeviceAPIView, RetrieveUpdateDestroyAPIView):
    def get_serializer_class(self):
        if self.request.method == "GET":
            return DevicesDetailSerializer
        return DevicesDetailUpdateSerializer

    def get_queryset(self):
        return super().get_queryset().select_related("auth_group", "device_type")


@method_decorator(devices_list_api_doc, name="get")
@method_decorator(cache_page(60), name="dispatch")
@method_decorator(vary_on_headers("Authorization"), name="dispatch")
@method_decorator(vary_on_cookie, name="dispatch")
class AllDevicesListCreateAPIView(UserAuthenticatedAPIView):
    """
    Этот класс представляет собой ListAPIView, который возвращает список всех устройств в базе данных.
    """

    pagination_class = None
    serializer_class = DevicesSerializer
    filter_backends = [DjangoFilterBackend]
    filterset_class = DeviceFilter

    def get_queryset(self):
        """
        Возвращает queryset всех устройств, к которым у пользователя есть доступ
        через Profile.devices_groups или AccessGroup (users / user_groups),
        при этом исключаются устройства, явно запрещённые в AccessGroup.
        """
        return filter_devices_qs_by_user(Devices.objects.all(), self.current_user)

    def filter_queryset(self, queryset):
        queryset = super().filter_queryset(queryset)
        return_fields = self.get_return_fields()
        if "auth_group" in return_fields:
            return_fields.remove("auth_group")

        # Если запрашивается поле group, то нужно добавить связь с моделью Group
        if "group" in return_fields:
            queryset = queryset.select_related("group")
            return_fields.remove("group")
            return_fields.append("group__name")

        # Получаем список полей модели
        model_fields = [f.name for f in queryset.model._meta.fields] + ["group__name"]
        # Оставляем поля, которые есть в модели
        type_fields = {
            field: F(f"device_type__{field}") for field in ("vendor", "model") if field in return_fields
        }
        return queryset.values(*[f for f in return_fields if f in model_fields], **type_fields)

    def get_return_fields(self) -> list[str]:
        # Формируем список полей, которые могут быть возвращены в ответе.
        all_fields = self.serializer_class.Meta.fields.copy()
        return_fields = (
            self.request.GET.get("return_fields", "") or self.request.GET.get("return-fields", "")
        ).split(",")

        # Оставляем только поля, которые есть в списке all_fields.
        return_fields = list(set(return_fields) & set(all_fields))

        # Если не указано ни одного поля, то возвращаем все поля.
        if not return_fields:
            return_fields = all_fields

        # Если запрашивается поле console_url, то нужно добавить дополнительные поля.
        if "console_url" in return_fields:
            return_fields += ["cmd_protocol", "ip", "name"]

        return return_fields

    def get(self, request, *args, **kwargs):
        """
        Возвращаем список всех устройств, без пагинации
        """
        data = self.filter_queryset(self.get_queryset())
        return_fields = self.get_return_fields()

        for item in data:
            # Форматируем поле group
            if item.get("group__name"):
                item["group"] = item["group__name"]
                del item["group__name"]

            # Добавляем поле console_url
            if "console_url" in return_fields:
                item["console_url"] = get_device_console_url(
                    self.current_user.profile,
                    username=self.current_user.username,
                    ip=item["ip"],
                    name=item["name"],
                    cmd_protocol=item["cmd_protocol"],
                )

            # Оставляем только нужные поля
            for key in list(item.keys()):
                if key not in return_fields:
                    item.pop(key)

        return Response(data)


@method_decorator(devices_interfaces_workload_list_api_doc, name="get")
class AllDevicesInterfacesWorkLoadAPIView(UserAuthenticatedAPIView):
    pagination_class = None
    filter_backends = [DjangoFilterBackend]
    filterset_class = DeviceFilter

    def get_queryset(self):
        """
        Возвращает queryset всех устройств, к которым у пользователя есть доступ
        через Profile.devices_groups или AccessGroup (users / user_groups),
        при этом исключаются устройства, явно запрещённые в AccessGroup.
        """
        return filter_devices_qs_by_user(Devices.objects.all(), self.current_user)

    def get(self, request, *args, **kwargs):
        qs = self.filter_queryset(self.get_queryset())
        collector = DevicesInterfacesWorkloadCollector(qs)
        data = collector.get_interfaces_workload()
        return Response(data)


@method_decorator(interfaces_workload_api_doc, name="get")
class DeviceInterfacesWorkLoadAPIView(DeviceAPIView):
    def get_queryset(self):
        return super().get_queryset().select_related("devicesinfo")

    def get(self, request, *args, **kwargs):
        device = self.get_object()
        try:
            device_info = device.devicesinfo
        except ObjectDoesNotExist:
            device_info = {}
        result = DevicesInterfacesWorkloadCollector.get_interfaces_load(device=device_info)
        return Response(result)


@method_decorator(interfaces_list_api_doc, name="get")
class DeviceInterfacesAPIView(DeviceAPIView):
    pagination_class = None
    cache_timeout = 4

    def get_queryset(self):
        return super().get_queryset().select_related("auth_group", "devicesinfo")

    @except_connection_errors
    def get(self, request, *args, **kwargs) -> Response:
        """
        Вывод интерфейсов оборудования

        Пример вывода:

            {
                "interfaces": [
                    {
                        "name": "gi1/0/1",
                        "status": "up",
                        "description": "To_DEVICE-1",
                        "link": {
                            "deviceName": "DEVICE-1",
                            "url": "/device/DEVICE-1"
                        },
                        "comments": [
                            {
                                "text": "Какой-то комментарий",
                                "user": "irudenko",
                                "id": 14
                            }
                        ],
                        "vlans": [],
                    },

                    ...

                    {
                        "name": "te1/0/4",
                        "status": "down",
                        "description": ""
                    }
                ],
                "deviceAvailable": true,
                "collected": "2023-03-01T15:13:11.559175"
            }
        """
        query = self._get_query()
        device: models.Devices = self.get_object()

        interfaces_data: DeviceInterfacesResult | None = None
        cache_key = f"interfaces:{device.name.encode().hex()}:cs:{query.current_status}:vlans:{query.vlans}:check_status:{query.check_status}"
        if query.current_status:
            interfaces_data = cache.get(cache_key)

        if not interfaces_data:
            interfaces_data = get_device_interfaces(
                device,
                DeviceManager.from_model(device),
                current_status=query.current_status,
                with_vlans=query.vlans,
                check_status=query.check_status,
            )
            cache.set(cache_key, interfaces_data, timeout=self.cache_timeout)

        interfaces_builder = InterfacesBuilder(device)
        interfaces = interfaces_builder.build(
            interfaces=interfaces_data.interfaces.json(),
            add_links=query.add_links,
            add_comments=query.add_comments,
            add_zabbix_graph=query.add_zabbix_graph,
        )

        return Response(
            {
                "interfaces": interfaces,
                "deviceAvailable": interfaces_data.device_available,
                "collected": interfaces_data.collected,
            }
        )

    def _get_query(self) -> DeviceInterfaceQuery:
        serializer = DeviceInterfaceQuerySerializer(data=self.request.query_params)
        serializer.is_valid(raise_exception=True)
        return serializer.create(serializer.validated_data)


@method_decorator(device_info_api_doc, name="get")
class DeviceInfoAPIView(DeviceAPIView):
    """
    Возвращаем общую информацию оборудования

    Пример вывода:

        {
            "deviceName": "DEVICE-NAME",
            "deviceIP": "10.10.10.10",
            "elasticStackLink": "URL",
            "zabbixHostID": "45632",
            "zabbixInfo": {
                "description": "ОПИСАНИЕ ОБОРУДОВАНИЯ В ZABBIX",
                "inventory": {
                    "type": "Eltex",
                    "type_full": "MES3324F 28-port 1G/10G Managed Switch",
                    "serialno_a": "",
                    "macaddress_a": "",
                    "hardware": "MES3324F 28-port 1G/10G Managed Switch",

                    ...

                    "model": "MES3324F",
                    "vendor": "Eltex"
                }
            },
            "coords": [
                23.322332,
                32.233223
            ],
            "consoleURL": "",
            "uptime": 23434,
        }

    """

    def get_queryset(self):
        """Загрузить тип вместе с устройством."""
        return super().get_queryset().select_related("device_type")

    def get(self, request, *args, **kwargs) -> Response:
        device: models.Devices = self.get_object()
        device_type = device.device_type
        images = []
        if device_type:
            images = [
                {"url": link.image.image.url, "caption": link.image.caption}
                for link in device_type.image_links.select_related("image")
            ]
        zabbix_info = DeviceManager(name=device.name).zabbix_info
        coordinates = get_devices_coordinates([device.name]).get(device.name)

        devices_maps, uptime = get_zabbix_host_map_and_uptime(zabbix_info.hostid)

        return Response(
            {
                "deviceName": device.name,
                "deviceIP": device.ip,
                "vendor": device.vendor,
                "model": device.model,
                "images": images,
                "serialNumber": device.serial_number,
                "osVersion": device.os_version,
                # Создание URL-адреса для запроса журналов Kibana.
                "elasticStackLink": LogsElasticStackSettings.load().query_kibana_url(device=device),
                "zabbixHostID": int(zabbix_info.hostid or 0),
                "zabbixURL": zabbix_api.zabbix_url,
                "zabbixInfo": {
                    "description": zabbix_info.description,
                    "monitoringAvailable": zabbix_info.status == 1,
                    "inventory": zabbix_info.inventory.to_dict,
                    "maps": devices_maps,
                },
                "coords": (coordinates.lat, coordinates.lon) if coordinates else None,
                "consoleURL": get_device_console_url(
                    self.current_user.profile,
                    username=self.current_user.username,
                    ip=device.ip,
                    name=device.name,
                    cmd_protocol=device.cmd_protocol,
                ),
                "uptime": uptime,
            }
        )


class DeviceVlanInfoAPIView(DeviceAPIView):
    """
    Возвращаем информацию о VLAN-ах
    """

    pagination_class = None
    serializer_class = DeviceVlanSerializer

    def get(self, request, *args, **kwargs) -> Response:
        device: Devices = self.get_object()
        queryset = device.vlan_set.all().prefetch_related("ports")
        serializer = self.get_serializer(queryset, many=True)
        return Response(serializer.data)


@method_decorator(device_stats_api_doc, name="get")
class DeviceStatsInfoAPIView(DeviceAPIView):
    """
    Возвращаем данные CPU, FLASH, RAM, TEMP

    Пример вывода:

        {
            "cpu": {
                "util": [ 2 ]
            },
            "ram": {
                "util": 15
            },
            "flash": {
                "util": 50
            },
            "temp": {
                "value": 43.5,
                "status": "normal"
            }
        }
    """

    pagination_class = None

    def get_queryset(self):
        return super().get_queryset().select_related("auth_group")

    @except_connection_errors
    def get(self, request, *args, **kwargs) -> Response:
        device: models.Devices = self.get_object()

        # Если оборудование недоступно
        if not device.available:
            raise DeviceUnavailable({"detail": "Device unavailable", "device": device.name})

        device_stats: dict = get_device_stats(device)

        for key in ["cpu", "ram", "flash", "temp"]:
            device_stats.setdefault(key, {})

        return Response(device_stats)


class GetDeviceByZabbixHostIDAPIView(DeviceAPIView):
    @get_device_by_zabbix_serializer_api_doc
    def get(self, request, host_id: str):
        """
        Преобразование идентификатора узла сети "host_id" Zabbix в URL ecstasy.

        :param request: Запрос.
        :param host_id: Идентификатор узла сети в Zabbix.
        """

        dev = DeviceManager.from_hostid(host_id, zabbix_info=False)
        if dev is None:
            raise Http404

        # Ищем по имени
        found_dev = self.get_queryset().filter(name=dev.name)
        if not found_dev.exists():
            # Или по IP
            found_dev = self.get_queryset().filter(ip=dev.ip)

        model_dev = found_dev.first()
        if not model_dev:
            # Не нашли оборудование
            raise Http404

        return Response({"device": model_dev.name})
