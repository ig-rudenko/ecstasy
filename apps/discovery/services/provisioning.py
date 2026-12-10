from django.db import IntegrityError, transaction
from rest_framework.exceptions import ValidationError

from apps.check.models import AuthGroup, DeviceGroup, Devices, UsersActions
from apps.check.services.device.device_types import get_device_type
from apps.check.services.device.interfaces_collector import DeviceDBSynchronizer
from devicemanager.device import DeviceManager

from ..models import DiscoveryCandidate, DiscoveryProfile


def accept_candidate(
    candidate: DiscoveryCandidate,
    *,
    profile: DiscoveryProfile | None = None,
    device_group: DeviceGroup | None = None,
    auth_group: AuthGroup | None = None,
    cmd_protocol: str = "",
    port_scan_protocol: str = "",
    snmp_community: str = "",
    collect_interfaces: bool = False,
    user=None,
) -> Devices:
    """Создать `Devices` из подтвержденного discovery candidate."""

    if candidate.status == DiscoveryCandidate.Status.CREATED and candidate.device:
        return candidate.device
    if candidate.status == DiscoveryCandidate.Status.DUPLICATE:
        raise ValidationError({"detail": "Кандидат совпадает с существующим оборудованием"})

    resolved_group = device_group or (profile.device_group if profile else None)
    resolved_auth_group = auth_group or candidate.selected_auth_group
    if resolved_group is None:
        raise ValidationError({"deviceGroup": "Необходимо указать группу оборудования"})
    if resolved_auth_group is None:
        raise ValidationError({"authGroup": "Необходимо указать группу авторизации"})
    if candidate.selected_auth_group_id and resolved_auth_group.id != candidate.selected_auth_group_id:
        raise ValidationError({"authGroup": "AuthGroup не совпадает с проверенной группой кандидата"})
    if candidate.raw_fingerprint.get("authCheck", {}).get("status") == "FAILED":
        raise ValidationError({"authGroup": "Нет AuthGroup, с которой удалось подключиться к кандидату"})

    device_name = candidate.name or f"discovered-{candidate.ip.replace('.', '-')}"
    resolved_cmd_protocol = cmd_protocol or resolve_candidate_cmd_protocol(candidate, profile)
    resolved_port_scan_protocol = port_scan_protocol or resolve_candidate_port_scan_protocol(
        candidate, profile
    )
    resolved_snmp_community = snmp_community or candidate.selected_snmp_community
    resolved_active = resolve_created_device_active(candidate, profile)

    try:
        with transaction.atomic():
            device_type = None
            if candidate.source == DiscoveryCandidate.Source.CLI:
                cli_identity = candidate.raw_fingerprint.get("cli")
                if cli_identity is None:
                    device_type = get_device_type(candidate.vendor, candidate.model)
                else:
                    device_type = get_device_type(cli_identity.get("vendor"), cli_identity.get("model"))
            device = Devices.objects.create(
                ip=candidate.ip,
                name=device_name,
                group=resolved_group,
                auth_group=resolved_auth_group,
                device_type=device_type,
                serial_number=candidate.serial_number,
                os_version=candidate.os_version,
                snmp_community=resolved_snmp_community,
                port_scan_protocol=resolved_port_scan_protocol,
                cmd_protocol=resolved_cmd_protocol,
                active=resolved_active,
            )
            candidate.device = device
            candidate.status = DiscoveryCandidate.Status.CREATED
            candidate.save(update_fields=["device", "status"])
            if user is not None and getattr(user, "is_authenticated", False):
                UsersActions.objects.create(
                    user=user,
                    device=device,
                    action=f"accept discovery candidate {candidate.ip}",
                )
    except IntegrityError as exc:
        raise ValidationError({"detail": "Устройство с таким IP или именем уже существует"}) from exc

    if collect_interfaces:
        collect_initial_interfaces(device)

    return device


def resolve_created_device_active(
    candidate: DiscoveryCandidate,
    profile: DiscoveryProfile | None,
) -> bool:
    """Определить начальный active по профилю discovery кандидата."""

    if profile is None:
        last_attempt = candidate.attempts.select_related("run__profile").order_by("-created_at").first()
        profile = last_attempt.run.profile if last_attempt else None
    return bool(profile and profile.activate_created_devices)


def resolve_candidate_cmd_protocol(candidate: DiscoveryCandidate, profile: DiscoveryProfile | None) -> str:
    """Определить cmd_protocol из профиля или fingerprint кандидата."""

    if profile and profile.cmd_protocol != DiscoveryProfile.AUTO_PROTOCOL:
        return profile.cmd_protocol
    return resolve_candidate_cli_protocol(candidate)


def resolve_candidate_cli_protocol(candidate: DiscoveryCandidate) -> str:
    """Определить рабочий CLI-протокол кандидата с приоритетом SSH."""

    cli_protocol = str(candidate.raw_fingerprint.get("cliProtocol", "")).lower()
    if cli_protocol in {"ssh", "telnet"}:
        return cli_protocol
    if candidate.detected_protocols.get("ssh"):
        return "ssh"
    if candidate.detected_protocols.get("telnet"):
        return "telnet"
    return "ssh"


def resolve_candidate_port_scan_protocol(
    candidate: DiscoveryCandidate, profile: DiscoveryProfile | None
) -> str:
    """Определить port_scan_protocol из профиля или fingerprint кандидата."""

    if profile:
        if profile.port_scan_protocol == DiscoveryProfile.AUTO_PROTOCOL:
            return resolve_candidate_cli_protocol(candidate)
        return profile.port_scan_protocol
    if candidate.detected_protocols.get("snmp"):
        return "snmp"
    if candidate.detected_protocols.get("ssh"):
        return "ssh"
    if candidate.detected_protocols.get("telnet"):
        return "telnet"
    return "snmp"


def collect_initial_interfaces(device: Devices) -> None:
    """Выполнить первичный сбор интерфейсов и активировать устройство при успехе."""

    synchronizer = DeviceDBSynchronizer(
        device=device,
        device_collector=DeviceManager.from_model(device),
        with_vlans=device.port_scan_protocol != "snmp",
    )
    synchronizer.collect_current_interfaces(make_session_global=False)
    synchronizer.sync_device_info_to_db()
    synchronizer.save_interfaces_to_db()
    device.active = True
    device.save(update_fields=["active"])
