from io import BytesIO
from typing import ClassVar
from unittest.mock import MagicMock, Mock, patch

import orjson
from django.contrib.auth.models import Permission
from django.core.cache import cache
from django.urls import reverse
from openpyxl import load_workbook
from rest_framework import status
from rest_framework.test import APITestCase

from apps.net_tools.models import DevicesInfo, VlanName
from devicemanager.vendors.base.device import BaseDevice
from devicemanager.vendors.base.types import SetDescriptionResult

from ..models import (
    AuthGroup,
    BulkDeviceCommandExecution,
    BulkDeviceCommandExecutionResult,
    DeviceCommand,
    DeviceGroup,
    Devices,
    DeviceType,
    Group,
    User,
    UsersActions,
)
from ..services.device.commands import get_device_command_task_results_cache_key


def assert_problem_response(test_case, resp, *, problem_type: str, title: str, status_code: int):
    """Проверяет базовую структуру ответа application/problem+json."""
    test_case.assertEqual(resp.data["type"], f"/api/problems/{problem_type}")
    test_case.assertEqual(resp.data["title"], title)
    test_case.assertEqual(resp.data["status"], status_code)
    test_case.assertIn("detail", resp.data)
    test_case.assertIn("instance", resp.data)


class PortControlAPIViewTestCase(APITestCase):
    user: ClassVar[User]
    group: ClassVar[DeviceGroup]
    device: ClassVar[Devices]
    url: ClassVar[str]
    auth_group: ClassVar[AuthGroup]

    @classmethod
    def setUpTestData(cls) -> None:
        cls.user = User.objects.create_user(username="test_user", password="password")
        cls.group = DeviceGroup.objects.create(name="ASW")
        cls.user.profile.devices_groups.add(cls.group)
        cls.auth_group = AuthGroup.objects.create(
            name="auth_group",
            login="auth_group",
            password="auth_group",
        )
        cls.device = Devices.objects.create(
            ip="10.255.255.255",
            name="dev1",
            group=cls.group,
            auth_group=cls.auth_group,
        )
        DevicesInfo.objects.create(
            dev=cls.device,
            interfaces=orjson.dumps(
                [
                    {
                        "name": "Fa1/0/1",
                        "status": "up",
                        "description": "desc1",
                        "vlans": [1, 2],
                    },
                    {
                        "name": "Gi0/1",
                        "status": "up",
                        "description": "CORE-1",
                        "vlans": [3, 4],
                    },
                ]
            ).decode(),
        )
        cls.url = reverse("devices-api:port-control", args=(cls.device.name,))

    def test_no_auth(self):
        resp = self.client.post(
            self.url,
            data={"port": "Fa1/0/1", "status": "down", "save": True},
        )
        self.assertEqual(resp.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_no_profile_access(self):
        self.client.force_login(user=self.user)
        resp = self.client.post(
            self.url,
            data={"port": "Fa1/0/1", "status": "down", "save": True},
        )
        self.assertEqual(resp.status_code, status.HTTP_403_FORBIDDEN)

    @patch("devicemanager.remote.connector.ping", return_value=False)
    def test_port_down_dev_unavailable(self, *args):
        self.user.profile.set_permission(self.user.profile.INTERFACE_UP_DOWN)
        self.client.force_login(user=self.user)

        resp = self.client.post(
            self.url,
            data={"port": "Fa1/0/1", "status": "down", "save": True},
        )
        self.assertEqual(resp.status_code, status.HTTP_500_INTERNAL_SERVER_ERROR)
        assert_problem_response(
            self,
            resp,
            problem_type="error",
            title="Internal Server Error",
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )
        self.assertEqual(resp.data["errors"]["error"], "Оборудование недоступно!")

    def test_port_down_invalid_request_data(self):
        self.user.profile.set_permission(self.user.profile.INTERFACE_UP_DOWN)
        self.client.force_login(user=self.user)

        # Неверный статус.
        resp = self.client.post(
            self.url,
            data={"port": "Fa1/0/1", "status": "asdasd", "save": True},
        )
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)
        assert_problem_response(
            self,
            resp,
            problem_type="validation-error",
            title="Validation Error",
            status_code=status.HTTP_400_BAD_REQUEST,
        )
        self.assertEqual({error["field"] for error in resp.data["errors"]}, {"status"})

        # Не был передан `save`.
        resp = self.client.post(
            self.url,
            data={"port": "Fa1/0/1", "status": "down"},
        )
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)
        assert_problem_response(
            self,
            resp,
            problem_type="validation-error",
            title="Validation Error",
            status_code=status.HTTP_400_BAD_REQUEST,
        )
        self.assertEqual({error["field"] for error in resp.data["errors"]}, {"save"})

        # Нет данных.
        resp = self.client.post(self.url)
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)
        assert_problem_response(
            self,
            resp,
            problem_type="validation-error",
            title="Validation Error",
            status_code=status.HTTP_400_BAD_REQUEST,
        )
        self.assertEqual({error["field"] for error in resp.data["errors"]}, {"save", "status", "port"})

    @patch("apps.check.models.Devices.connect")
    def test_port_down_invalid_port(self, dev_connect_mock: Mock):
        self.user.profile.set_permission(self.user.profile.INTERFACE_UP_DOWN)
        self.client.force_login(user=self.user)

        # Меняем IP, чтобы работал ping.
        self.device.ip = "127.0.0.1"
        self.device.save()

        device_mock = MagicMock()
        device_mock.set_port.return_value = "Неверный порт"
        dev_connect_mock.return_value = device_mock

        resp = self.client.post(
            self.url,
            data={"port": "eth1", "status": "down", "save": True},
        )
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("detail", resp.data)

    def test_port_down_not_enough_permission(self):
        # Права только на перезагрузку.
        self.user.profile.set_permission(self.user.profile.INTERFACE_REBOOT)
        self.client.force_login(user=self.user)

        # Попытка выключить порт.
        resp = self.client.post(
            self.url,
            data={"port": "Fa1/0/1", "status": "down", "save": True},
        )
        self.assertEqual(resp.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(
            resp.data["detail"],
            "У вас недостаточно прав, для изменения состояния порта!",
        )

        # Имеется запись в логах.
        self.assertEqual(
            UsersActions.objects.filter(
                device=self.device,
                user=self.user,
                action__contains="was refused",
            ).count(),
            1,
            msg="Нет записи в логах о неудачной попытке смены состояния порта",
        )

    def test_port_down_no_access_to_change_core_port_by_desc(self):
        self.user.profile.set_permission(self.user.profile.INTERFACE_UP_DOWN)
        self.user.profile.port_guard_pattern = r"core-\d"
        self.user.profile.save()
        self.client.force_login(user=self.user)

        # Данный порт имеет описание `CORE`, Теперь его состояние нельзя менять.
        resp = self.client.post(
            self.url,
            data={"port": "Gi0/1", "status": "down", "save": True},
        )
        self.assertEqual(resp.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(resp.data["detail"], "Запрещено изменять состояние данного порта!")

    @patch("apps.check.models.Devices.available")
    @patch("apps.check.models.Devices.connect")
    def test_port_down_superuser_access_to_change_core_port_by_desc(
        self, device_connection: Mock, mock_available: Mock
    ):
        mock_available.return_value = True

        self.user.profile.set_permission(self.user.profile.INTERFACE_UP_DOWN)
        self.client.force_login(user=self.user)
        self.user.is_superuser = True
        self.user.save()

        device_connection.return_value.set_port.return_value = "Порт выключен"
        # Данный порт имеет описание `CORE`, изменять его состояние может только суперпользователь.
        data = {"port": "Gi0/1", "status": "down", "save": True}
        resp = self.client.post(self.url, data=data)
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertDictEqual(resp.data, data)

        # Имеется запись в логах.
        self.assertEqual(
            UsersActions.objects.filter(
                device=self.device,
                user=self.user,
                action__contains="down port",
            ).count(),
            1,
            msg="Нет записи в логах смене состояния порта",
        )

    @patch("apps.check.models.Devices.available")
    @patch("apps.check.models.Devices.connect")
    def test_port_down_valid(self, dev_connect_mock: Mock, mock_available: Mock):
        mock_available.return_value = True
        self.user.profile.set_permission(self.user.profile.INTERFACE_UP_DOWN)
        self.client.force_login(user=self.user)

        device_mock = MagicMock()
        device_mock.set_port.return_value = "Порт выключен"
        dev_connect_mock.return_value = device_mock

        data = {"port": "Fa1/0/1", "status": "down", "save": True}
        resp = self.client.post(self.url, data=data)
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertDictEqual(resp.data, data)

        # Имеется запись в логах.
        self.assertEqual(
            UsersActions.objects.filter(
                device=self.device,
                user=self.user,
                action__contains="down port",
            ).count(),
            1,
            msg="Нет записи в логах смене состояния порта",
        )


class ChangeDescriptionAPIViewTestCase(APITestCase):
    user: ClassVar[User]
    group: ClassVar[DeviceGroup]
    device: ClassVar[Devices]
    auth_group: ClassVar[AuthGroup]

    @classmethod
    def setUpTestData(cls) -> None:
        cls.user = User.objects.create_user(username="test_user", password="password")
        cls.group = DeviceGroup.objects.create(name="ASW")
        cls.auth_group = AuthGroup.objects.create(name="test", login="test", password="test")
        cls.user.profile.devices_groups.add(cls.group)
        cls.device = Devices.objects.create(
            ip="172.31.176.21", name="dev1", group=cls.group, auth_group=cls.auth_group
        )

    def setUp(self) -> None:
        self.client.force_login(user=self.user)

    def test_set_description_forbidden(self):
        resp = self.client.post(
            reverse("devices-api:set-description", args=(self.device.name,)),
            data={"port": "eth1", "description": "new_desc"},
        )
        self.assertEqual(resp.status_code, status.HTTP_403_FORBIDDEN)

    def test_set_description_forbidden_with_legacy_bras_permission(self):
        """Legacy BRAS permission must not grant access to interface descriptions."""
        self.user.profile.set_permission(self.user.profile.BRAS_READ_WRITE)

        resp = self.client.post(
            reverse("devices-api:set-description", args=(self.device.name,)),
            data={"port": "eth1", "description": "new_desc"},
        )

        self.assertEqual(resp.status_code, status.HTTP_403_FORBIDDEN)

    @patch("apps.check.models.Devices.connect")
    def test_clear_description(self, device_connect: Mock):
        # Меняем уровень доступа пользователя, чтобы он мог изменять описания портов.
        self.user.profile.set_permission(self.user.profile.INTERFACE_CHANGE_DESC)

        # Подготовка данных.
        set_description_result = SetDescriptionResult(
            status="cleared", description="", saved="Saved OK", port="eth1"
        )
        device_connect.return_value.set_description.return_value = set_description_result
        device_connect.return_value.get_interfaces.return_value = [("eth1", "up", "desc1")]

        # Отправка запроса.
        request_data = {"port": "eth1", "description": ""}
        resp = self.client.post(
            reverse("devices-api:set-description", args=(self.device.name,)),
            data=request_data,
        )

        self.assertEqual(resp.status_code, status.HTTP_200_OK)

        # Кол-во вызванных методов.
        # Первый на поиск интерфейсов, чтобы проверить описание
        # Второй на изменение описания
        self.assertEqual(device_connect.call_count, 2)
        # Правильность вызова `set_description`.
        device_connect.return_value.set_description.assert_called_once_with(
            port=request_data["port"],
            desc="",  # Пустое описание.
        )

        self.assertDictEqual(
            resp.data,
            {
                "description": set_description_result.description,
                "port": set_description_result.port,
                "saved": set_description_result.saved,
            },
            msg="В ответе API неверные данные",
        )

        # Имеется запись в логах.
        self.assertEqual(
            UsersActions.objects.filter(
                device=self.device,
                user=self.user,
                action=str(set_description_result),
            ).count(),
            1,
            msg="Нет записи лога об очищении описания на порту",
        )

    @patch("apps.check.models.Devices.connect")
    def test_set_description(self, device_connect: Mock):
        # Меняем уровень доступа пользователя, чтобы он мог изменять описания портов.
        self.user.profile.set_permission(self.user.profile.INTERFACE_CHANGE_DESC)

        # Подготовка данных.
        description = "Новое описание"
        formatted_description = BaseDevice.clear_description(description)
        set_description_result = SetDescriptionResult(
            status="cleared",
            description=formatted_description,
            saved="Saved OK",
            port="eth1",
        )
        device_connect.return_value.set_description.return_value = set_description_result
        device_connect.return_value.get_interfaces.return_value = [("eth1", "up", "desc1")]
        data = {"port": "eth1", "description": description}

        # Отправка запроса.
        resp = self.client.post(
            reverse("devices-api:set-description", args=(self.device.name,)),
            data=data,
        )
        self.assertEqual(resp.status_code, status.HTTP_200_OK)

        # Кол-во вызванных методов.
        # Первый на поиск интерфейсов, чтобы проверить описание
        # Второй на изменение описания
        self.assertEqual(device_connect.call_count, 2)
        # Правильность вызова `set_description`.
        device_connect.return_value.set_description.assert_called_once_with(
            port=data["port"],
            desc=data["description"],
        )

        self.assertDictEqual(
            resp.data,
            {
                "description": formatted_description,
                "port": set_description_result.port,
                "saved": set_description_result.saved,
            },
            msg="В ответе API неверные данные",
        )

        # Имеется запись в логах.
        self.assertEqual(
            UsersActions.objects.filter(
                device=self.device,
                user=self.user,
                action=str(set_description_result),
            ).count(),
            1,
            msg="Нет записи лога об изменении описания на порту",
        )

    @patch("apps.check.models.Devices.connect")
    def test_set_description_too_long(self, device_connect: Mock):
        # Меняем уровень доступа пользователя, чтобы он мог изменять описания портов.
        self.user.profile.set_permission(self.user.profile.INTERFACE_CHANGE_DESC)

        # Подготовка данных.
        description = "Новое описание" * 100
        set_description_result = SetDescriptionResult(
            status="fail",
            max_length=64,
            port="eth1",
        )
        device_connect.return_value.set_description.return_value = set_description_result
        device_connect.return_value.get_interfaces.return_value = [("eth1", "up", "desc1")]
        data = {"port": "eth1", "description": description}

        # Отправка запроса.
        resp = self.client.post(
            reverse("devices-api:set-description", args=(self.device.name,)),
            data=data,
        )

        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)

        self.assertEqual(device_connect.call_count, 2)
        device_connect.return_value.set_description.assert_called_once_with(
            port=data["port"],
            desc=data["description"],
        )

        assert_problem_response(
            self,
            resp,
            problem_type="validation-error",
            title="Validation Error",
            status_code=status.HTTP_400_BAD_REQUEST,
        )
        self.assertEqual(resp.data["detail"], "Request validation failed.")
        self.assertEqual(
            resp.data["errors"],
            [
                {
                    "detail": (
                        f"Слишком длинное описание! Укажите не более {set_description_result.max_length} символов."
                    ),
                    "field": "detail",
                }
            ],
            msg="В ответе API неверные данные",
        )

        # НЕ Имеется запись в логах.
        self.assertEqual(
            UsersActions.objects.count(),
            0,
            msg="Лишняя запись лога об слишком длинном запросе изменения описания на порту",
        )


class MacListAPIViewTestCase(APITestCase):
    user: ClassVar[User]
    group: ClassVar[DeviceGroup]
    device: ClassVar[Devices]
    auth_group: ClassVar[AuthGroup]

    @classmethod
    def setUpTestData(cls) -> None:
        cls.user = User.objects.create_user(username="test_user", password="password")
        cls.group = DeviceGroup.objects.create(name="ASW")
        cls.auth_group = AuthGroup.objects.create(name="test", login="test", password="test")
        cls.user.profile.devices_groups.add(cls.group)
        cls.device = Devices.objects.create(
            ip="172.31.176.21",
            name="dev1",
            group=cls.group,
            auth_group=cls.auth_group,
        )

    @patch("apps.check.models.Devices.connect")
    def test_mac_list(self, device_connect: Mock):
        self.client.force_login(user=self.user)

        vlan_name = "some_vlan_name"
        device_connect.return_value.get_mac.return_value = [
            ("1051", "00-04-96-51-AD-3D"),
            ("1051", "00-04-96-52-A5-FB"),
            ("1051", "00-04-96-52-A5-5B"),
        ]
        # Добавляем название VLAN
        VlanName.objects.create(vid=1051, name=vlan_name)

        with self.assertNumQueries(4):
            # django_session Cached Now
            # 1. auth_user
            # 2. devices
            # 3. user_profile
            # 5. vlan_name (Только один раз, проверка кэша)
            resp = self.client.get(reverse("devices-api:mac-list", args=(self.device.name,)) + "?port=eth1")

        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertDictEqual(
            resp.data,
            {
                "count": 3,
                "result": [
                    {
                        "vlanID": "1051",
                        "mac": "00-04-96-51-AD-3D",
                        "vlanName": vlan_name,
                    },
                    {
                        "vlanID": "1051",
                        "mac": "00-04-96-52-A5-FB",
                        "vlanName": vlan_name,
                    },
                    {
                        "vlanID": "1051",
                        "mac": "00-04-96-52-A5-5B",
                        "vlanName": vlan_name,
                    },
                ],
            },
        )

        self.assertEqual(device_connect.call_count, 1)
        device_connect.return_value.get_mac.assert_called_once_with("eth1")


class BulkDeviceCommandAPIViewTestCase(APITestCase):
    user: ClassVar[User]
    group: ClassVar[DeviceGroup]
    auth_group: ClassVar[AuthGroup]
    device: ClassVar[Devices]
    unmatched_device: ClassVar[Devices]
    command: ClassVar[DeviceCommand]

    @classmethod
    def setUpTestData(cls) -> None:
        cls.user = User.objects.create_user(username="bulk_user", password="password")
        cls.user.profile.set_permission(cls.user.profile.CMD_RUN)
        cls.user.user_permissions.add(Permission.objects.get(codename="access_bulk_device_cmd"))

        cls.group = DeviceGroup.objects.create(name="Bulk devices")
        cls.user.profile.devices_groups.add(cls.group)
        cls.auth_group = AuthGroup.objects.create(name="bulk_auth", login="user", password="pass")

        cls.device = Devices.objects.create(
            ip="172.31.176.31",
            name="bulk-dev-1",
            device_type=DeviceType.objects.create(vendor="D-Link", model="DES-3200-28"),
            group=cls.group,
            auth_group=cls.auth_group,
        )
        cls.unmatched_device = Devices.objects.create(
            ip="172.31.176.32",
            name="bulk-dev-2",
            device_type=DeviceType.objects.create(vendor="Cisco", model="C2960"),
            group=cls.group,
            auth_group=cls.auth_group,
        )

        cmd_group = Group.objects.create(name="cmd-run-group")
        cls.user.groups.add(cmd_group)
        cls.command = DeviceCommand.objects.create(
            name="Show version",
            command="show version",
            device_vendor="D-Link",
            model_regexp=r"DES-\d+",
        )
        cls.command.perm_groups.add(cmd_group)

    def setUp(self) -> None:
        self.client.force_login(self.user)

    def create_user_without_bulk_permission(self) -> User:
        """Create authenticated user with CMD_RUN access but without bulk command permission."""
        user = User.objects.create_user(username="bulk_user_no_perm", password="password")
        user.profile.set_permission(user.profile.CMD_RUN)
        user.profile.devices_groups.add(self.group)
        user.groups.add(*self.user.groups.all())
        return user

    @patch("apps.check.api.views.device_manager.dispatch_bulk_execute_command_task")
    def test_execute_bulk_command(self, dispatch_task: Mock):
        dispatch_task.return_value = {
            "taskId": "task-1",
            "devices": [
                {
                    "deviceId": self.device.id,
                    "deviceName": self.device.name,
                }
            ],
            "skipped": [
                {
                    "deviceId": self.unmatched_device.id,
                    "deviceName": self.unmatched_device.name,
                    "detail": "Command is unavailable for this device",
                }
            ],
        }

        response = self.client.post(
            reverse("devices-api:device-command-execute-multiple", args=(self.command.id,)),
            data={
                "device_ids": [self.device.id, self.unmatched_device.id],
                "word": {"_": "TEST"},
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_202_ACCEPTED)
        self.assertEqual(response.data["taskId"], "task-1")
        self.assertEqual(len(response.data["devices"]), 1)
        self.assertEqual(len(response.data["skipped"]), 1)
        dispatch_task.assert_called_once()

    def test_execute_bulk_command_forbidden_without_permission(self):
        no_perm_user = self.create_user_without_bulk_permission()
        self.client.force_login(no_perm_user)

        response = self.client.post(
            reverse("devices-api:device-command-execute-multiple", args=(self.command.id,)),
            data={"device_ids": [self.device.id], "word": {"_": "TEST"}},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_get_bulk_command_task_status(self):
        BulkDeviceCommandExecution.objects.create(
            task_id="task-2",
            user=self.user,
            command=self.command,
            command_name=self.command.name,
            command_body=self.command.command,
            context={},
            status=BulkDeviceCommandExecution.STATUS_PROGRESS,
            progress=50,
            processed=1,
            total=2,
        )
        cache.set(
            get_device_command_task_results_cache_key("task-2"),
            {
                str(self.device.id): {
                    "command_id": self.command.id,
                    "command_text": self.command.command,
                    "output": "show version output",
                    "duration": 0.231,
                }
            },
            timeout=None,
        )

        response = self.client.get(reverse("devices-api:device-command-task-status", args=("task-2",)))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["status"], BulkDeviceCommandExecution.STATUS_PROGRESS)
        self.assertEqual(response.data["progress"], 50)
        self.assertEqual(response.data["processed"], 1)
        self.assertEqual(response.data["total"], 2)
        self.assertEqual(response.data["resultsCount"], 1)
        self.assertEqual(response.data["resultDeviceIds"], [self.device.id])
        self.assertEqual(response.data["results"][0]["deviceId"], self.device.id)
        self.assertEqual(response.data["results"][0]["output"], "show version output")

    def test_get_bulk_command_task_status_forbidden_without_permission(self):
        no_perm_user = self.create_user_without_bulk_permission()
        self.client.force_login(no_perm_user)

        response = self.client.get(reverse("devices-api:device-command-task-status", args=("task-2",)))

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_get_bulk_command_history(self):
        execution = BulkDeviceCommandExecution.objects.create(
            task_id="task-history-1",
            user=self.user,
            command=self.command,
            command_name=self.command.name,
            command_body=self.command.command,
            context={"word": {"_": "TEST"}},
            status=BulkDeviceCommandExecution.STATUS_SUCCESS,
            progress=100,
            processed=1,
            total=1,
        )
        BulkDeviceCommandExecutionResult.objects.create(
            execution=execution,
            device=self.device,
            device_name=self.device.name,
            status=BulkDeviceCommandExecutionResult.STATUS_SUCCESS,
            command_text="show version",
            output="show version output",
            duration=0.231,
        )

        response = self.client.get(reverse("devices-api:device-command-history"))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["count"], 1)
        self.assertEqual(response.data["results"][0]["task_id"], execution.task_id)
        self.assertEqual(response.data["results"][0]["commandName"], self.command.name)

    def test_get_bulk_command_history_forbidden_without_permission(self):
        no_perm_user = self.create_user_without_bulk_permission()
        self.client.force_login(no_perm_user)

        response = self.client.get(reverse("devices-api:device-command-history"))

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_get_bulk_command_history_results(self):
        execution = BulkDeviceCommandExecution.objects.create(
            task_id="task-history-2",
            user=self.user,
            command=self.command,
            command_name=self.command.name,
            command_body=self.command.command,
            context={"word": {"_": "TEST"}},
            status=BulkDeviceCommandExecution.STATUS_FAILURE,
            progress=100,
            processed=1,
            total=1,
        )
        BulkDeviceCommandExecutionResult.objects.create(
            execution=execution,
            device=self.device,
            device_name=self.device.name,
            status=BulkDeviceCommandExecutionResult.STATUS_ERROR,
            command_text="show version",
            detail="boom",
            error="boom",
            duration=0.231,
        )

        response = self.client.get(
            reverse("devices-api:device-command-history-results", args=(execution.id,)),
            data={"search": "bulk-dev-1"},
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["count"], 1)
        self.assertEqual(response.data["results"][0]["deviceId"], self.device.id)
        self.assertEqual(response.data["results"][0]["error"], "boom")

    def test_export_bulk_command_task_results(self):
        execution = BulkDeviceCommandExecution.objects.create(
            task_id="task-export-1",
            user=self.user,
            command=self.command,
            command_name=self.command.name,
            command_body=self.command.command,
            context={"word": {"_": "TEST"}},
            status=BulkDeviceCommandExecution.STATUS_SUCCESS,
            progress=100,
            processed=2,
            total=2,
        )
        BulkDeviceCommandExecutionResult.objects.create(
            execution=execution,
            device=self.device,
            device_name=self.device.name,
            status=BulkDeviceCommandExecutionResult.STATUS_SUCCESS,
            command_text="show version",
            output="show version output",
            duration=0.231,
        )
        BulkDeviceCommandExecutionResult.objects.create(
            execution=execution,
            device=self.unmatched_device,
            device_name=self.unmatched_device.name,
            status=BulkDeviceCommandExecutionResult.STATUS_ERROR,
            command_text="show version",
            error="boom",
            duration=0.5,
        )

        response = self.client.get(
            reverse("devices-api:device-command-task-results-export", args=(execution.task_id,)),
            data={"search": self.device.name},
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            response["Content-Type"],
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        self.assertIn("bulk_command_results_task-export-1.xlsx", response["Content-Disposition"])

        workbook = load_workbook(BytesIO(response.content))
        sheet = workbook["results"]
        self.assertEqual(sheet["B1"].value, execution.task_id)
        self.assertEqual(sheet["B2"].value, self.command.name)
        self.assertEqual(sheet["A10"].value, "Device ID")
        self.assertEqual(sheet["B11"].value, self.device.name)
        self.assertEqual(sheet["E11"].value, "show version output")
        self.assertIsNone(sheet["B12"].value)

    def test_get_bulk_command_history_results_forbidden_without_permission(self):
        execution = BulkDeviceCommandExecution.objects.create(
            task_id="task-history-3",
            user=self.user,
            command=self.command,
            command_name=self.command.name,
            command_body=self.command.command,
            context={},
            status=BulkDeviceCommandExecution.STATUS_SUCCESS,
            progress=100,
            processed=1,
            total=1,
        )
        no_perm_user = self.create_user_without_bulk_permission()
        self.client.force_login(no_perm_user)

        response = self.client.get(
            reverse("devices-api:device-command-history-results", args=(execution.id,))
        )

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_export_bulk_command_task_results_forbidden_without_permission(self):
        execution = BulkDeviceCommandExecution.objects.create(
            task_id="task-export-2",
            user=self.user,
            command=self.command,
            command_name=self.command.name,
            command_body=self.command.command,
            context={},
            status=BulkDeviceCommandExecution.STATUS_SUCCESS,
            progress=100,
            processed=1,
            total=1,
        )
        no_perm_user = self.create_user_without_bulk_permission()
        self.client.force_login(no_perm_user)

        response = self.client.get(
            reverse("devices-api:device-command-task-results-export", args=(execution.task_id,))
        )

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
