from drf_yasg import openapi
from drf_yasg.utils import swagger_auto_schema

from apps.maps.api.swagger.responses import MapLayerRenderSerializer, MapUpdateLayersSerializer

map_layers_render_api_doc = swagger_auto_schema(
    manual_parameters=[
        openapi.Parameter(
            "layer_ids",
            openapi.IN_QUERY,
            description="ID слоёв карты. Параметр можно повторять. Без параметра возвращаются все слои.",
            type=openapi.TYPE_ARRAY,
            items=openapi.Items(type=openapi.TYPE_INTEGER),
            collection_format="multi",
        )
    ],
    responses={
        200: MapLayerRenderSerializer(many=True),
    },
)

map_update_layers_api_doc = swagger_auto_schema(
    responses={
        200: MapUpdateLayersSerializer(),
    }
)
