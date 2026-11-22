import hashlib
import tempfile
from importlib import import_module
from types import SimpleNamespace
from unittest.mock import patch

from django.apps import apps
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test import TestCase
from rest_framework.test import APIClient

from apps.maps.models import Layers, Maps


class FileLayerUpdateTests(TestCase):
    """Проверяет версии файлов и выборочную выдачу слоёв карты."""

    original = b'{"type":"FeatureCollection","features":[]}'
    changed = b'{"type":"FeatureCollection","features":[],"name":"updated"}'

    def setUp(self):
        """Создаёт временное хранилище и карту с загруженным файлом."""
        media = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(self.settings(MEDIA_ROOT=media))
        self.layer = Layers.objects.create(
            name="GeoJSON", from_file=SimpleUploadedFile("layer.geojson", self.original)
        )
        self.map = Maps.objects.create(name="Карта", interactive=True)
        self.map.layers.add(self.layer)
        self.url = f"/api/v1/maps/{self.map.pk}"
        self.client = APIClient()
        self.client.force_authenticate(
            get_user_model().objects.create(is_superuser=True, username="map-admin")
        )

    def test_hash_and_selective_render(self):
        """Метаданные читаются без открытия файлов, render возвращает только выбранные слои карты."""
        other = Layers.objects.create(name="Zabbix", zabbix_group_name="group")
        self.map.layers.add(other)
        outside = Layers.objects.create(
            name=self.layer.name, from_file=SimpleUploadedFile("outside.geojson", self.original)
        )
        digest = hashlib.sha256(self.original).hexdigest()

        with patch.object(self.layer.from_file.storage, "open", side_effect=AssertionError):
            response = self.client.get(f"{self.url}/layers")
        self.assertEqual(response.status_code, 200)
        self.assertCountEqual(response.data["groups"], ["GeoJSON", "group"])
        self.assertIn(
            {"id": self.layer.pk, "name": self.layer.name, "type": "file", "file_hash": digest},
            response.data["layers"],
        )
        with patch("apps.maps.services.maps.zabbix_api.connect", side_effect=AssertionError):
            response = self.client.get(f"{self.url}/render", {"layer_ids": [self.layer.pk, outside.pk]})
        self.assertEqual(response.status_code, 200)
        self.assertEqual([item["id"] for item in response.data], [self.layer.pk])
        self.assertEqual(response.data[0]["file_hash"], digest)
        self.assertEqual(self.client.get(f"{self.url}/render", {"layer_ids": ""}).status_code, 400)

    def test_existing_files_are_backfilled_and_file_only_map_skips_zabbix(self):
        """Миграция хеширует существующий файл, а опрос карты без Zabbix не подключается к API."""
        Layers.objects.filter(pk=self.layer.pk).update(file_hash="")
        migration = import_module("apps.maps.migrations.0015_layers_file_hash")
        migration.populate_file_hashes(apps, SimpleNamespace(connection=connection))
        self.layer.refresh_from_db()
        self.assertEqual(self.layer.file_hash, hashlib.sha256(self.original).hexdigest())

        with patch("apps.maps.services.maps.zabbix_api.connect", side_effect=AssertionError):
            response = self.client.get(f"{self.url}/update")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data, {"problems": []})

    def test_replace_file_via_api_and_clear_via_model(self):
        """Замена файла через API и очистка через модель обновляют сохранённый хеш."""
        response = self.client.put(
            f"/api/v1/maps/layers/{self.layer.pk}/",
            {"name": self.layer.name, "from_file": SimpleUploadedFile("layer.geojson", self.changed)},
            format="multipart",
        )
        self.assertEqual(response.status_code, 200)
        self.layer.refresh_from_db()
        self.assertEqual(self.layer.file_hash, hashlib.sha256(self.changed).hexdigest())

        self.layer.from_file = None
        self.layer.save(update_fields=["from_file"])
        self.layer.refresh_from_db()
        self.assertEqual(self.layer.file_hash, "")
