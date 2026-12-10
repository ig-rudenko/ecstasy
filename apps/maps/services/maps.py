from django.db.models import QuerySet
from requests import RequestException
from rest_framework.exceptions import APIException

from devicemanager.device import zabbix_api

from ..models import Layers, Maps
from .layers import get_device_group_layer_data, get_file_layer_data, get_zabbix_layer_data
from .map_alerts import get_group_problems


def get_map_layers_geo_data(map_object: Maps, layer_ids: list[int] | None = None) -> list[dict]:
    """Возвращает список гео данных для каждого слоя карты."""
    layers_data = []
    zabbix_layers = []

    layers = map_object.layers.all()
    if layer_ids is not None:
        layers = layers.filter(pk__in=layer_ids)

    for layer in layers:
        if layer.type == "zabbix":
            zabbix_layers.append(layer)

        elif layer.type == "file":
            layer_data = get_file_layer_data(layer)
            if layer_data:
                layers_data.append({**layer_data, "id": layer.pk, "file_hash": layer.file_hash})

        elif layer.type == "device_group":
            layers_data.append({**get_device_group_layer_data(layer), "id": layer.pk})

    if zabbix_layers:  # Если есть zabbix слои
        try:
            with zabbix_api.connect() as zbx_session:
                for layer in zabbix_layers:
                    layer_data = get_zabbix_layer_data(zbx_session, layer)
                    if layer_data:
                        layers_data.append({**layer_data, "id": layer.pk})
        except RequestException as exc:
            raise APIException({"detail": "Не удалось подключиться к Zabbix API"}) from exc

    return layers_data


def get_zabbix_problems_on_map(map_object: Maps) -> list[dict]:
    """Возвращает список текущих проблем для каждой zabbix группы на карте по каждому слою."""

    layers: QuerySet[Layers] = map_object.layers.all()
    groups = [
        layer.zabbix_group_name for layer in layers if layer.type == "zabbix" and layer.zabbix_group_name
    ]
    if not groups:
        return []
    problems: list[dict] = []

    try:
        with zabbix_api.connect() as zbx_session:
            for group_name in groups:
                problems += get_group_problems(zbx_session, group_name)

    except RequestException as exc:
        raise APIException({"detail": "Не удалось подключиться к Zabbix API"}) from exc

    return problems
