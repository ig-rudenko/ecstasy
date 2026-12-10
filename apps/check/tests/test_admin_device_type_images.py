from django.test import TestCase
from django.urls import reverse

from apps.accounting.models import User

from ..models import DeviceType, DeviceTypeImage, DeviceTypeImageLink


class DeviceTypeImagePreviewTest(TestCase):
    source = {"app_label": "check", "model_name": "devicetypeimagelink", "field_name": "image"}

    @classmethod
    def setUpTestData(cls):
        """Подготовить фотографию, которая уже привязана к типу."""
        cls.user = User.objects.create_superuser(username="admin", password="password")
        cls.device_type = DeviceType.objects.create(vendor="MikroTik", model="Test")
        cls.image = DeviceTypeImage.objects.create(
            image="device_type_images/front.png", caption="Передняя панель"
        )
        DeviceTypeImageLink.objects.create(device_type=cls.device_type, image=cls.image)

    def test_change_form_contains_selected_image_preview(self):
        """Подготовить URL для миниатюры уже выбранного изображения."""
        self.client.force_login(self.user)

        response = self.client.get(reverse("admin:check_devicetype_change", args=(self.device_type.pk,)))

        self.assertContains(response, f'data-image-url="{self.image.image.url}"')
        self.assertContains(response, "check/device_type_image_preview.js")

    def test_autocomplete_returns_image_preview(self):
        """Добавить URL к результату поиска по подписи."""
        self.client.force_login(self.user)

        response = self.client.get(
            reverse("admin:check_devicetypeimage_autocomplete"),
            {**self.source, "term": "панель"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json()["results"],
            [{"id": str(self.image.pk), "text": str(self.image), "image_url": self.image.image.url}],
        )

    def test_lookup_by_id_after_upload(self):
        """Получить миниатюру выбранного файла после добавления через окно админки."""
        self.client.force_login(self.user)
        url = reverse("admin:check_devicetypeimage_autocomplete")

        response = self.client.get(url, {**self.source, "image_id": self.image.pk})

        self.assertEqual(response.status_code, 200)
        self.assertEqual([result["id"] for result in response.json()["results"]], [str(self.image.pk)])

    def test_lookup_requires_permission_to_view_images(self):
        """Пользователь админки без права просмотра фото не получает их URL."""
        staff = User.objects.create_user(username="staff", is_staff=True)
        self.client.force_login(staff)

        response = self.client.get(reverse("admin:check_devicetypeimage_autocomplete"), self.source)

        self.assertEqual(response.status_code, 403)
