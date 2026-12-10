from rest_framework import generics
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from ..models import Maps, TileLayer
from ..services.maps import get_map_layers_geo_data, get_zabbix_problems_on_map
from .permissions import CanViewMapsPermission, MapPermission
from .serializers import (
    MapDetailSerializer,
    MapLayerSerializer,
    MapRenderQuerySerializer,
    MapSerializer,
    TileLayerSerializer,
)
from .swagger.schemas import map_layers_render_api_doc, map_update_layers_api_doc


class MapPageNumberPagination(PageNumberPagination):
    page_size = 100


class MapListAPIView(generics.ListAPIView):
    queryset = Maps.objects.all()
    serializer_class = MapSerializer
    pagination_class = MapPageNumberPagination


class MapRetrieveAPIView(generics.RetrieveAPIView):
    queryset = Maps.objects.all()
    serializer_class = MapDetailSerializer


class TileLayerListAPIView(generics.ListAPIView):
    queryset = TileLayer.objects.all()
    permission_classes = [IsAuthenticated, CanViewMapsPermission]
    serializer_class = TileLayerSerializer
    pagination_class = None


class MapLayersListAPIView(generics.RetrieveAPIView):
    queryset = Maps.objects.prefetch_related("layers")
    lookup_url_kwarg = "map_id"
    lookup_field = "id"
    permission_classes = [IsAuthenticated, MapPermission]
    serializer_class = MapLayerSerializer


class InteractiveMapAPIView(generics.RetrieveAPIView):
    queryset = Maps.objects.all()
    lookup_url_kwarg = "map_id"
    lookup_field = "id"
    permission_classes = [IsAuthenticated, MapPermission]

    @map_layers_render_api_doc
    def get(self, request, *args, **kwargs) -> Response:
        """
        Эта функция извлекает данные из слоев объекта карты и возвращает их в формате списка.
        """
        map_obj = self.get_object()
        params = (
            {"layer_ids": request.query_params.getlist("layer_ids")}
            if "layer_ids" in request.query_params
            else {}
        )
        query = MapRenderQuerySerializer(data=params)
        query.is_valid(raise_exception=True)
        data = get_map_layers_geo_data(map_obj, query.validated_data.get("layer_ids"))
        return Response(data)


class UpdateInteractiveMapAPIView(generics.RetrieveAPIView):
    queryset = Maps.objects.all()
    lookup_url_kwarg = "map_id"
    lookup_field = "id"
    permission_classes = [IsAuthenticated, MapPermission]

    @map_update_layers_api_doc
    def get(self, request, *args, **kwargs) -> Response:
        """
        # Проверяем какие из узлов сети недоступны на интерактивной карте с заданным идентификатором

        Возвращаем JSON ответ с проблемными узлами сети и подтверждение проблем (если они есть в Zabbix):

            {
                "problems": [
                    {"id": "host_id", "acknowledges": [["text", "datetime"], ... ]},
                    {"id": "host_id", "acknowledges": [["text", "datetime"], ... ]},
                    ...
                ]

            }
        """
        map_obj: Maps = self.get_object()
        problems = get_zabbix_problems_on_map(map_obj)
        return Response({"problems": problems})
