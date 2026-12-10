"""

# Модели для оборудования

"""

import re
from decimal import Decimal

from django.contrib.auth.models import Group, Permission
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models.signals import post_delete, post_save, pre_delete
from django.dispatch import receiver
from django.utils.text import slugify

from apps.accounting.models import User
from devicemanager.remote import remote_connector
from devicemanager.remote.connector import RemoteDevice


class DeviceTypeImage(models.Model):
    """Фотография, которую можно привязать к нескольким типам оборудования."""

    image = models.ImageField(upload_to="device_type_images/")
    caption = models.CharField(max_length=255, blank=True)

    def __str__(self) -> str:
        """Показать подпись и имя файла при выборе изображения."""
        return f"{self.caption} ({self.image.name})" if self.caption else f"Image: {self.image.name}"

    class Meta:
        db_table = "device_type_images"
        verbose_name = "Device type image"
        verbose_name_plural = "Device type images"


class DeviceType(models.Model):
    """Тип оборудования"""

    vendor = models.CharField(max_length=100, verbose_name="Производитель")
    model = models.CharField(max_length=100, verbose_name="Модель")
    display_name = models.CharField(max_length=150, blank=True)
    product_url = models.URLField(blank=True)
    category = models.CharField(max_length=100, blank=True)
    images = models.ManyToManyField(DeviceTypeImage, through="DeviceTypeImageLink", blank=True)

    def __str__(self) -> str:
        """Показать наименование типа в списках и полях выбора."""
        return self.display_name or f"{self.vendor} {self.model}"

    class Meta:
        db_table = "device_types"
        verbose_name = "Device type"
        verbose_name_plural = "Device types"
        constraints = [models.UniqueConstraint(fields=("vendor", "model"), name="unique_device_type_pair")]


class DeviceTypeImageLink(models.Model):
    """Позиция изображения в галерее конкретного типа."""

    device_type = models.ForeignKey(DeviceType, on_delete=models.CASCADE, related_name="image_links")
    image = models.ForeignKey(DeviceTypeImage, on_delete=models.CASCADE)
    position = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = "device_type_image_links"
        ordering = ("position", "pk")
        constraints = [
            models.UniqueConstraint(fields=("device_type", "image"), name="unique_device_type_image")
        ]


class DeviceGroup(models.Model):
    """Группа для оборудования"""

    name = models.CharField(max_length=100, verbose_name="Название")
    description = models.TextField(max_length=255, null=True, blank=True, verbose_name="Описание")

    def __str__(self):
        return f"[ {self.name} ]"

    class Meta:
        db_table = "device_groups"
        ordering = ("name",)
        verbose_name = "Device group"
        verbose_name_plural = "Device groups"


class AuthGroup(models.Model):
    """Группа авторизации для удаленного подключения к сетевым устройствам"""

    name = models.CharField(max_length=100, null=False, verbose_name="Название")
    login = models.CharField(max_length=64, null=False, verbose_name="Логин")
    password = models.CharField(max_length=64, null=False, verbose_name="Пароль")
    secret = models.CharField(
        max_length=64,
        null=True,
        blank=True,
        verbose_name="Пароль от привилегированного режима",
    )
    description = models.TextField(max_length=255, null=True, blank=True, verbose_name="Описание")

    def __str__(self):
        return f"< {self.name} >"

    class Meta:
        db_table = "device_auth_groups"
        ordering = ("id",)
        verbose_name = "Auth group"
        verbose_name_plural = "Auth groups"


class Devices(models.Model):
    """Модель для сетевых устройств"""

    PROTOCOLS = (("snmp", "snmp"), ("telnet", "telnet"), ("ssh", "ssh"))

    group = models.ForeignKey(DeviceGroup, on_delete=models.PROTECT, verbose_name="Группа")
    ip = models.GenericIPAddressField(
        protocol="ipv4",
        null=False,
        unique=True,
        verbose_name="IP адрес",
        help_text="ipv4",
    )
    name = models.CharField(
        max_length=100,
        null=False,
        unique=True,
        verbose_name="Имя оборудования",
        help_text="Уникальное поле",
    )
    latitude = models.DecimalField(
        max_digits=9,
        decimal_places=6,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal(-90)), MaxValueValidator(Decimal(90))],
        verbose_name="Широта",
    )
    longitude = models.DecimalField(
        max_digits=9,
        decimal_places=6,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal(-180)), MaxValueValidator(Decimal(180))],
        verbose_name="Долгота",
    )
    device_type = models.ForeignKey(
        DeviceType,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="devices",
        verbose_name="Тип оборудования",
    )
    serial_number = models.CharField(
        max_length=255,
        null=True,
        blank=True,
        verbose_name="Серийный номер",
        help_text="Если не указано, то обновится автоматически при подключении к устройству",
    )
    os_version = models.CharField(
        max_length=512,
        null=True,
        blank=True,
        verbose_name="Версия ПО",
        help_text="Если не указано, то обновится автоматически при подключении к устройству",
    )
    auth_group = models.ForeignKey(
        AuthGroup,
        on_delete=models.PROTECT,
        verbose_name="Группа авторизации",
        help_text="Указываем группу, для удаленного подключения к оборудованию. "
        "Используется для протоколов telnet и ssh. Если на оборудовании "
        "логин/пароль из указанной группы не подошли, то будут "
        "автоматически подбираться пары логин/пароль по очереди, указанной"
        " в этом списке (кроме неверного)",
    )
    snmp_community = models.CharField(
        max_length=64,
        null=True,
        blank=True,
        verbose_name="SNMP community",
        help_text="Версия - v2c. Используется для сбора интерфейсов, если указан протокол - SNMP",
    )
    port_scan_protocol = models.CharField(
        choices=PROTOCOLS,
        max_length=6,
        default="telnet",
        null=False,
        verbose_name="Протокол для поиска интерфейсов",
        help_text="Выберите протокол, с помощью которого будет осуществляться сканирование интерфейсов",
    )
    cmd_protocol = models.CharField(
        choices=PROTOCOLS[1:],
        max_length=6,
        default="telnet",
        null=False,
        verbose_name="Протокол для выполнения команд",
        help_text="Выберите протокол, с помощью которого будет "
        "осуществляться подключение для вызова команд "
        "(например: поиск MAC адресов или сброс порта)",
    )
    interface_pattern = models.CharField(
        default="",
        blank=True,
        max_length=255,
        verbose_name="Паттерн имени интерфейса",
        help_text=r"Паттерн, по которому отфильтрованы интерфейсы. "
        r"Например `^gi\S+|^eth\S+`. По умолчанию все интерфейсы.",
    )
    active = models.BooleanField(
        default=True,
        verbose_name="Активно",
    )
    collect_interfaces = models.BooleanField(
        default=True,
        verbose_name="Сбор интерфейсов",
        help_text='Если включено, то будут собраны интерфейсы во время периодической задачи "interfaces_scan"',
    )
    collect_mac_addresses = models.BooleanField(
        default=True,
        verbose_name="Сбор MAC адресов",
        help_text='Если включено, то будут собраны MAC адреса во время периодической задачи "mac_table_gather_task"',
    )
    collect_vlan_info = models.BooleanField(
        default=True,
        verbose_name="Сбор VLAN информации",
        help_text="Если включено, то будет собрана VLAN информация "
        'во время периодической задачи "vlan_table_gather_task"',
    )
    collect_configurations = models.BooleanField(
        default=True,
        verbose_name="Сбор конфигураций",
        help_text="Если включено, то будут собраны конфигурации "
        'во время периодической задачи "configuration_gather_task"',
    )
    connection_pool_size = models.PositiveSmallIntegerField(
        default=2,
        verbose_name="Размер пула подключений",
        help_text="Количество подключений к оборудованию, которые могут быть одновременно открыты",
    )
    telnet_port = models.PositiveSmallIntegerField(
        default=23,
        validators=[MinValueValidator(1), MaxValueValidator(65_535)],
    )
    ssh_port = models.PositiveSmallIntegerField(
        default=22,
        validators=[MinValueValidator(1), MaxValueValidator(65_535)],
    )
    snmp_port = models.PositiveSmallIntegerField(
        default=161,
        validators=[MinValueValidator(1), MaxValueValidator(65535)],
    )

    def __str__(self):
        return f"{self.name} ({self.ip})"

    @property
    def vendor(self) -> str | None:
        """Вернуть производителя из типа оборудования."""
        device_type = self.device_type
        return device_type.vendor if device_type else None

    @property
    def model(self) -> str | None:
        """Вернуть модель из типа оборудования."""
        device_type = self.device_type
        return device_type.model if device_type else None

    def clean(self):
        """Validate device coordinate pair consistency."""
        super().clean()
        has_latitude = self.latitude is not None
        has_longitude = self.longitude is not None
        if has_latitude != has_longitude:
            raise ValidationError("Широта и долгота должны быть указаны вместе.")
        if self.latitude == Decimal(0) and self.longitude == Decimal(0):
            raise ValidationError("Координаты 0,0 невалидны.")

    def get_absolute_url(self):
        """Возвращает ссылку, которая ведет к просмотру оборудования"""

        return f"/device/{self.name}"

    @property
    def available(self) -> bool:
        return self.connect().ping_device()

    def connect(self, make_session_global=True) -> RemoteDevice:
        """Удаленное подключение к оборудованию"""

        return remote_connector.create(
            ip=self.ip,
            cmd_protocol=self.cmd_protocol,
            port_scan_protocol=self.port_scan_protocol,
            snmp_community=str(self.snmp_community),
            auth_obj=self.auth_group,
            make_session_global=make_session_global,
            pool_size=self.connection_pool_size,
            telnet_port=self.telnet_port,
            ssh_port=self.ssh_port,
            snmp_port=self.snmp_port,
        )

    class Meta:
        db_table = "devices"
        indexes = [models.Index(fields=["ip"], name="device_ip_index")]
        ordering = ("name",)
        verbose_name = "Device"
        verbose_name_plural = "Devices"


class DeviceInterfacePatternRule(models.Model):
    """Правило фильтрации интерфейсов для устройств одного вендора или модели."""

    MODEL_MATCH_EXACT = "exact"
    MODEL_MATCH_CONTAINS = "contains"
    MODEL_MATCH_REGEXP = "regexp"
    MODEL_MATCH_TYPES = (
        (MODEL_MATCH_EXACT, "Точное совпадение"),
        (MODEL_MATCH_CONTAINS, "Содержит"),
        (MODEL_MATCH_REGEXP, "RegExp"),
    )
    CACHE_KEY = "check:device_interface_pattern_rules:v1"

    name = models.CharField(max_length=100, verbose_name="Название")
    enabled = models.BooleanField(default=True, verbose_name="Включено")
    vendor = models.CharField(
        max_length=100,
        verbose_name="Производитель",
        help_text="Правило применяется только к оборудованию этого вендора.",
    )
    model_pattern = models.CharField(
        max_length=255,
        blank=True,
        default="",
        verbose_name="Шаблон модели",
        help_text="Пустое значение означает все модели указанного производителя.",
    )
    model_match_type = models.CharField(
        max_length=8,
        choices=MODEL_MATCH_TYPES,
        default=MODEL_MATCH_EXACT,
        verbose_name="Тип совпадения модели",
    )
    interface_pattern = models.CharField(
        max_length=255,
        verbose_name="Паттерн имени интерфейса",
        help_text=r"RegExp, по которому будут оставлены интерфейсы. Например: `^Gi|^Fa`.",
    )
    priority = models.IntegerField(
        default=0,
        verbose_name="Приоритет",
        help_text="При равной специфичности выбирается правило с большим приоритетом.",
    )
    description = models.TextField(blank=True, default="", verbose_name="Описание")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Дата создания")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Дата обновления")

    def __str__(self):
        """Return human-readable rule name."""
        return self.name

    def clean(self):
        """Validate rule regexp fields and normalize text values."""
        super().clean()
        self.vendor = self.vendor.strip()
        self.model_pattern = self.model_pattern.strip()
        self.interface_pattern = self.interface_pattern.strip()

        if not self.vendor:
            raise ValidationError({"vendor": "Укажите производителя оборудования."})

        try:
            re.compile(self.interface_pattern)
        except re.error as exc:
            raise ValidationError({"interface_pattern": f"Неверный RegExp: {exc}"}) from exc

        if self.model_match_type == self.MODEL_MATCH_REGEXP and self.model_pattern:
            try:
                re.compile(self.model_pattern)
            except re.error as exc:
                raise ValidationError({"model_pattern": f"Неверный RegExp: {exc}"}) from exc

    def matches_device(self, device: Devices) -> bool:
        """Return whether this rule matches the provided device."""
        device_vendor = (device.vendor or "").strip().casefold()
        rule_vendor = self.vendor.strip().casefold()
        if not device_vendor or device_vendor != rule_vendor:
            return False
        return self._model_matches(device.model or "")

    def _model_matches(self, model: str) -> bool:
        """Return whether the model value satisfies the rule model condition."""
        rule_model = self.model_pattern.strip()
        if not rule_model:
            return True

        model = model.strip()
        if not model:
            return False

        if self.model_match_type == self.MODEL_MATCH_EXACT:
            return model.casefold() == rule_model.casefold()
        if self.model_match_type == self.MODEL_MATCH_CONTAINS:
            return rule_model.casefold() in model.casefold()

        try:
            return re.search(rule_model, model, flags=re.IGNORECASE) is not None
        except re.error:
            return False

    @property
    def has_model_condition(self) -> bool:
        """Return whether this rule targets a model or model family."""
        return bool(self.model_pattern.strip())

    class Meta:
        db_table = "device_interface_pattern_rules"
        ordering = ("vendor", "model_pattern", "-priority", "id")
        indexes = [
            models.Index(fields=["enabled"], name="dev_int_pat_enabled_idx"),
            models.Index(fields=["vendor"], name="dev_int_pat_vendor_idx"),
            models.Index(fields=["vendor", "enabled"], name="dev_int_pat_vendor_enabled_idx"),
            models.Index(
                fields=["vendor", "model_match_type", "model_pattern"],
                name="dev_int_pat_model_idx",
            ),
        ]
        verbose_name = "Правило паттерна интерфейсов"
        verbose_name_plural = "Правила паттернов интерфейсов"


@receiver([post_save, post_delete], sender=DeviceInterfacePatternRule)
def clear_device_interface_pattern_rules_cache(sender, **kwargs) -> None:
    """Clear cached interface pattern rules after rule changes."""
    cache.delete(sender.CACHE_KEY)


class AccessGroup(models.Model):
    """Группа доступа к оборудованию"""

    name = models.CharField(max_length=100, verbose_name="Название")
    description = models.TextField(max_length=255, null=True, blank=True, verbose_name="Описание")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Дата создания")

    devices = models.ManyToManyField(
        Devices, verbose_name="Разрешенное оборудование", blank=True, related_name="access_groups"
    )
    forbidden_devices = models.ManyToManyField(
        Devices, verbose_name="Запрещенное оборудование", blank=True, related_name="forbidden_access_groups"
    )
    users = models.ManyToManyField(User, verbose_name="Пользователи", blank=True)
    user_groups = models.ManyToManyField(Group, verbose_name="Группы пользователей", blank=True)

    class Meta:
        db_table = "access_groups"


def get_device_media_path(instance, file_name: str) -> str:
    slug = slugify(instance.device.name, allow_unicode=True)
    return f"{slug}/{file_name}"


class DeviceMedia(models.Model):
    device = models.ForeignKey(Devices, on_delete=models.CASCADE, related_name="medias")
    file = models.FileField(upload_to=get_device_media_path)
    description = models.CharField(max_length=1024, null=True, blank=True)
    mod_time = models.DateTimeField(auto_now=True)

    @property
    def file_type(self) -> str:
        return self.file.path.rsplit(".")[-1]

    @property
    def is_image(self) -> bool:
        return self.file_type.lower() in ["png", "jpeg", "jpg", "bmp", "gif", "svg"]

    @property
    def file_name(self):
        return self.file.name.rsplit("/")[-1]

    class Meta:
        db_table = "device_media"
        verbose_name = "Медиафайл"
        verbose_name_plural = "Медиафайлы"


@receiver(pre_delete, sender=DeviceMedia)
def delete_files(sender, instance: DeviceMedia, **kwargs):
    instance.file.delete()


class Bras(models.Model):
    """
    Модель для маршрутизаторов широкополосного удалённого доступа (BRAS - Broadband Remote Access Server)
    """

    device = models.ForeignKey(
        Devices,
        on_delete=models.PROTECT,
        related_name="bras",
        verbose_name="Оборудование",
    )

    def __str__(self):
        """Вернуть имя связанного оборудования."""
        return self.device.name

    class Meta:
        db_table = "brases"
        ordering = ("device__name",)
        constraints = [
            models.UniqueConstraint(fields=["device"], name="unique_bras_device"),
        ]
        verbose_name = "BRAS"
        verbose_name_plural = "BRASes"

    def connect(self) -> RemoteDevice:
        """Подключиться к BRAS через связанную запись оборудования."""
        return self.device.connect()


class Profile(models.Model):
    """Профиль пользователя"""

    INTERFACE_REBOOT = "device_interface_reboot"
    INTERFACE_UP_DOWN = "device_interface_up_down"
    INTERFACE_CHANGE_DESC = "device_interface_change_desc"
    BRAS_READ = "device_bras_read"
    BRAS_READ_WRITE = "device_bras_read_write"
    CONFIG_VIEW = "device_config_view"
    CONFIG_COLLECT = "device_config_collect"
    CONFIG_DELETE = "device_config_delete"
    CMD_RUN = "device_cmd_run"

    PERMISSION_APP_LABEL = "check"
    PERMISSION_LEVELS = [
        INTERFACE_REBOOT,
        INTERFACE_UP_DOWN,
        INTERFACE_CHANGE_DESC,
        BRAS_READ,
        BRAS_READ_WRITE,
        CONFIG_VIEW,
        CONFIG_COLLECT,
        CONFIG_DELETE,
        CMD_RUN,
    ]
    DEVICE_PERMISSION_NAMES = {
        "check.device_interface_reboot",
        "check.device_interface_up_down",
        "check.device_interface_change_desc",
        "check.device_bras_read",
        "check.device_bras_read_write",
        "check.device_config_view",
        "check.device_config_collect",
        "check.device_config_delete",
        "check.device_cmd_run",
    }

    PERMS = (
        (INTERFACE_REBOOT, "Перезагрузка порта"),
        (INTERFACE_UP_DOWN, "Изменение состояния порта"),
        (INTERFACE_CHANGE_DESC, "Изменение описания порта"),
        (BRAS_READ, "Просмотр сессий BRAS"),
        (BRAS_READ_WRITE, "Сброс сессий BRAS"),
        (CONFIG_VIEW, "Просмотр конфигураций оборудования"),
        (CONFIG_COLLECT, "Сбор конфигураций оборудования"),
        (CONFIG_DELETE, "Удаление конфигураций оборудования"),
        (CMD_RUN, "Выполнение команд"),
    )

    user = models.OneToOneField(User, on_delete=models.CASCADE, primary_key=True, verbose_name="Пользователь")
    devices_groups = models.ManyToManyField(DeviceGroup, verbose_name="Доступные группы оборудования")
    port_guard_pattern = models.CharField(
        max_length=500,
        null=True,
        blank=True,
        verbose_name="Защитный RegExp для описания порта",
        help_text="Регулярное выражение, совпадение которого с описанием"
        " порта будет запрещать изменять его статус и менять описание",
    )
    console_access = models.BooleanField(
        default=False,
        verbose_name="Доступ к консоли",
        help_text="Доступ к консоли сервера удаленных подключений",
    )
    console_url = models.CharField(
        default="",
        max_length=500,
        blank=True,
        verbose_name="URL консоли",
    )
    device_console_url = models.CharField(
        default="{protocol}://{ip}",
        max_length=500,
        blank=True,
        verbose_name="URL консоли оборудования",
        help_text="Вы можете использовать макросы, чтобы подставить значения."
        " Доступны: {ip}, {name}, {username} и {protocol}",
    )

    def has_device_permission(self, codename: str) -> bool:
        """Return whether user has a device access permission."""
        return self.user.has_perm(f"{self.PERMISSION_APP_LABEL}.{codename}")

    @classmethod
    def get_permission(cls, codename: str):
        """Return queryset with one device permission by codename."""
        return Permission.objects.filter(
            content_type__app_label=cls.PERMISSION_APP_LABEL,
            codename=codename,
        )

    @classmethod
    def get_permissions(cls):
        """Return queryset with all device permissions."""
        return Permission.objects.filter(
            content_type__app_label=cls.PERMISSION_APP_LABEL,
            codename__in=cls.PERMISSION_LEVELS,
        )

    @classmethod
    def get_user_device_permissions(cls, user: User) -> set[str]:
        """Return device permission names assigned to user."""
        return set(user.get_all_permissions()) & cls.DEVICE_PERMISSION_NAMES

    def set_permission(self, codename: str) -> None:
        """Assign one device permission directly to profile user."""
        self.user.user_permissions.remove(*self.get_permissions())
        self.user.user_permissions.add(*self.get_permission(codename))
        for cache_name in ("_perm_cache", "_user_perm_cache", "_group_perm_cache"):
            self.user.__dict__.pop(cache_name, None)

    def __str__(self):
        return f"Profile: {self.user.username}"

    class Meta:
        db_table = "user_profiles"
        ordering = ("user",)
        verbose_name = "User Profile"
        verbose_name_plural = "User Profiles"


class UsersActions(models.Model):
    """Логирование действий пользователя"""

    time = models.DateTimeField(auto_now_add=True, verbose_name="Дата/время")
    user = models.ForeignKey(User, on_delete=models.CASCADE, verbose_name="Пользователь")
    device = models.ForeignKey(Devices, on_delete=models.CASCADE, null=True, verbose_name="Оборудование")
    action = models.TextField(max_length=1024, verbose_name="Действия")

    class Meta:
        db_table = "users_actions"
        ordering = ("-time",)
        indexes = [models.Index(fields=["time"], name="logs_time_index")]
        verbose_name = "User Action"
        verbose_name_plural = "Users Actions"

    def __str__(self):
        return (
            f"{self.time.strftime('%d.%m.%Y %H:%M:%S')} |"
            f" {self.user.username:<10} | {self.device or ''} |"
            f" {self.action}"
        )


class InterfacesComments(models.Model):
    device = models.ForeignKey(Devices, on_delete=models.CASCADE)
    interface = models.CharField(max_length=100, null=False, blank=False)
    comment = models.TextField(null=False, blank=False)
    user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True)
    datetime = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"InterfaceComment: {self.device.name} ({self.interface})"

    class Meta:
        db_table = "interfaces_comments"
        verbose_name = "Комментарий к интерфейсу"
        verbose_name_plural = "Комментарии к интерфейсам"


@receiver(post_save, sender=User)
def auto_create_profile(sender, instance: User, created: bool, **kwargs):
    """Автоматически создаем профиль пользователя после его создания"""

    if created:
        Profile.objects.create(user=instance)


class DeviceCommand(models.Model):
    name = models.CharField(
        max_length=100,
        null=False,
        blank=False,
        verbose_name="Название команды",
        help_text="Кратко, что она делает",
    )
    description = models.TextField(null=True, blank=True, verbose_name="Описание команды")
    command = models.TextField(
        null=False,
        blank=False,
        verbose_name="Команды",
        help_text="Вы можете использовать макросы - {port}, чтобы подставить название интерфейса, а также {ip}, {mac}",
    )
    device_vendor = models.CharField(
        max_length=100,
        null=False,
        blank=False,
        verbose_name="Вендор",
        help_text="Команда будет доступна только оборудованию с тем же вендором",
    )
    model_regexp = models.CharField(
        max_length=512,
        null=True,
        blank=True,
        verbose_name="Регулярное выражение для модели",
        help_text="Команда будет доступна только оборудованию с той же моделью",
    )
    perm_groups = models.ManyToManyField(Group, verbose_name="Права доступа", blank=True)
    valid_regexp = models.CharField(
        max_length=512,
        null=True,
        blank=True,
        verbose_name="Регулярное выражение проверки",
        help_text="Проверяет, что команда верно выполнилась",
    )

    class Meta:
        db_table = "device_commands"
        verbose_name = "Команда для оборудования"
        verbose_name_plural = "Команды для оборудования"


class BulkDeviceCommandExecution(models.Model):
    """Audit record for a bulk device command execution."""

    STATUS_PENDING = "PENDING"
    STATUS_PROGRESS = "PROGRESS"
    STATUS_SUCCESS = "SUCCESS"
    STATUS_FAILURE = "FAILURE"
    STATUS_REVOKED = "REVOKED"

    STATUS_CHOICES = (
        (STATUS_PENDING, STATUS_PENDING),
        (STATUS_PROGRESS, STATUS_PROGRESS),
        (STATUS_SUCCESS, STATUS_SUCCESS),
        (STATUS_FAILURE, STATUS_FAILURE),
        (STATUS_REVOKED, STATUS_REVOKED),
    )

    task_id = models.CharField(max_length=255, unique=True, verbose_name="Celery task ID")
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="bulk_device_command_executions")
    command = models.ForeignKey(
        DeviceCommand,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="bulk_executions",
    )
    command_name = models.CharField(max_length=100, verbose_name="Command name")
    command_body = models.TextField(verbose_name="Command body")
    context = models.JSONField(default=dict, blank=True, verbose_name="Command context")
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default=STATUS_PENDING,
        verbose_name="Status",
    )
    progress = models.PositiveSmallIntegerField(default=0, verbose_name="Progress")
    processed = models.PositiveIntegerField(default=0, verbose_name="Processed devices")
    total = models.PositiveIntegerField(default=0, verbose_name="Total devices")
    launched_at = models.DateTimeField(auto_now_add=True, verbose_name="Launched at")
    finished_at = models.DateTimeField(null=True, blank=True, verbose_name="Finished at")

    class Meta:
        db_table = "bulk_device_command_executions"
        ordering = ("-launched_at",)
        verbose_name = "Bulk device command execution"
        verbose_name_plural = "Bulk device command executions"

    def __str__(self):
        return f"{self.task_id} | {self.command_name} | {self.user.username}"


class BulkDeviceCommandExecutionResult(models.Model):
    """Execution result for one device inside a bulk command task."""

    STATUS_PENDING = "PENDING"
    STATUS_RUNNING = "RUNNING"
    STATUS_SUCCESS = "SUCCESS"
    STATUS_ERROR = "ERROR"
    STATUS_SKIPPED = "SKIPPED"

    STATUS_CHOICES = (
        (STATUS_PENDING, STATUS_PENDING),
        (STATUS_RUNNING, STATUS_RUNNING),
        (STATUS_SUCCESS, STATUS_SUCCESS),
        (STATUS_ERROR, STATUS_ERROR),
        (STATUS_SKIPPED, STATUS_SKIPPED),
    )

    execution = models.ForeignKey(
        BulkDeviceCommandExecution,
        on_delete=models.CASCADE,
        related_name="results",
    )
    device = models.ForeignKey(
        Devices,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="bulk_command_results",
    )
    device_name = models.CharField(max_length=100, verbose_name="Device name")
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default=STATUS_PENDING,
        verbose_name="Status",
    )
    command_text = models.TextField(blank=True, verbose_name="Rendered command text")
    output = models.TextField(blank=True, verbose_name="Output")
    detail = models.TextField(blank=True, verbose_name="Detail")
    error = models.TextField(blank=True, verbose_name="Error")
    duration = models.FloatField(default=0, verbose_name="Duration")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Created at")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Updated at")

    class Meta:
        db_table = "bulk_device_command_execution_results"
        ordering = ("-created_at",)
        verbose_name = "Bulk command execution result"
        verbose_name_plural = "Bulk command execution results"
        constraints = [
            models.UniqueConstraint(
                fields=("execution", "device"),
                name="bulk_device_command_execution_device_unique",
            )
        ]

    def __str__(self):
        return f"{self.execution_id} | {self.device_name} | {self.status}"
