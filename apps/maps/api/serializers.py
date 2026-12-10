from rest_framework import serializers

from ..models import Layers, Maps, TileLayer


class MapLayerField(serializers.CharField):
    def to_representation(self, value):
        if value.type == "zabbix":
            return value.zabbix_group_name
        if value.type in ("file", "device_group"):
            return value.name
        return "None"


class MapSerializer(serializers.ModelSerializer):
    class Meta:
        model = Maps
        fields = ["id", "name", "description", "interactive", "preview_image", "type"]


class MapDetailSerializer(serializers.ModelSerializer):
    class Meta:
        model = Maps
        fields = ["id", "name", "description", "interactive", "preview_image", "type", "from_file", "map_url"]


class TileLayerSerializer(serializers.ModelSerializer):
    class Meta:
        model = TileLayer
        fields = ["name", "url", "crs"]


GroupsType = serializers.ListSerializer[MapLayerField]


class MapLayerSerializer(serializers.Serializer):
    groups: GroupsType = serializers.ListSerializer(child=MapLayerField(), source="layers")
    layers = serializers.SerializerMethodField()

    def get_layers(self, obj: Maps) -> list[dict]:
        """Возвращает идентификаторы, отображаемые имена и версии файловых слоёв."""
        display_name = MapLayerField()
        return [
            {
                "id": layer.pk,
                "name": display_name.to_representation(layer),
                "type": layer.type,
                **({"file_hash": layer.file_hash} if layer.type == "file" else {}),
            }
            for layer in obj.layers.all()
        ]


class MapRenderQuerySerializer(serializers.Serializer):
    layer_ids = serializers.ListField(
        child=serializers.IntegerField(min_value=1), required=False, allow_empty=False
    )


class LayerSerializer(serializers.ModelSerializer):
    class Meta:
        model = Layers
        fields = [
            "id",
            "name",
            "description",
            "type",
            "from_file",
            "zabbix_group_name",
            "device_group",
        ]
