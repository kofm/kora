from django.contrib.auth.models import Permission, User
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from calculator.factories import CropLayoutFactory, ManagementFactory, ManagementTypeFactory
from calculator.models import Management, ManagementType


class ManagementAPITests(APITestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="management-api-user")
        self.client.force_authenticate(user=self.user)

    def grant(self, *codenames):
        self.user.user_permissions.add(
            *Permission.objects.filter(content_type__app_label="calculator", codename__in=codenames)
        )

    def test_layout_filter_keeps_archived_records_readable(self):
        self.grant("view_management")
        archived_layout = CropLayoutFactory(archived_at=timezone.now())
        archived_record = ManagementFactory(layout=archived_layout)
        ManagementFactory()

        response = self.client.get(reverse("restapi:managements-list"), {"layout": archived_layout.pk})
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual([record["id"] for record in response.data["results"]], [archived_record.pk])

        response = self.client.get(reverse("restapi:managements-detail", args=[archived_record.pk]))
        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_create_requires_an_active_layout(self):
        self.grant("add_management")
        active_layout = CropLayoutFactory()
        archived_layout = CropLayoutFactory(archived_at=timezone.now())
        operation = ManagementTypeFactory()
        url = reverse("restapi:managements-list")
        payload = {"type": operation.pk, "date": "2026-01-10"}

        response = self.client.post(url, {**payload, "layout": active_layout.pk}, format="json")
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        record = Management.objects.get(pk=response.data["id"])
        self.assertEqual((record.layout_id, record.type_id), (active_layout.pk, operation.pk))

        response = self.client.post(url, {**payload, "layout": archived_layout.pk}, format="json")
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("layout", response.data)
        self.assertFalse(Management.objects.filter(layout=archived_layout).exists())

    def test_existing_management_records_cannot_be_changed_or_deleted(self):
        self.grant("change_management", "delete_management")
        record = ManagementFactory()
        url = reverse("restapi:managements-detail", args=[record.pk])
        payload = {"type": record.type_id, "layout": record.layout_id, "date": record.date, "notes": "Edited"}

        for request in (self.client.put, self.client.patch):
            with self.subTest(method=request.__name__):
                self.assertEqual(request(url, payload, format="json").status_code, status.HTTP_405_METHOD_NOT_ALLOWED)
        self.assertEqual(self.client.delete(url).status_code, status.HTTP_405_METHOD_NOT_ALLOWED)

    def test_managements_can_be_filtered_by_related_type_ids_and_codes(self):
        self.grant("view_management")
        water, other_water = ManagementTypeFactory.create_batch(2, code="water")
        watering, more_watering = ManagementFactory.create_batch(2, type=water)
        other_watering = ManagementFactory(type=other_water)
        wastewater = ManagementFactory(type__code="wastewater")
        compost = ManagementFactory(type__code="compost")
        url = reverse("restapi:managements-list")
        water_ids = {watering.pk, more_watering.pk}

        cases = (
            ({"type": water.pk}, water_ids),
            ({"type__in": f"{water.pk},{wastewater.type_id}"}, water_ids | {wastewater.pk}),
            ({"type_code": "water"}, water_ids | {other_watering.pk}),
            ({"type_code__in": "water,compost"}, water_ids | {other_watering.pk, compost.pk}),
        )
        for params, expected_ids in cases:
            with self.subTest(params=params):
                response = self.client.get(url, params)
                self.assertEqual(response.status_code, status.HTTP_200_OK)
                self.assertCountEqual([item["id"] for item in response.data["results"]], expected_ids)

    def test_type_deletion_is_blocked_only_while_in_use(self):
        self.grant("delete_managementtype")
        in_use = ManagementFactory().type
        unused = ManagementTypeFactory()

        response = self.client.delete(reverse("restapi:management-types-detail", args=[in_use.pk]))
        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)
        self.assertEqual(response.data["detail"], in_use.cant_delete_msg)
        self.assertTrue(ManagementType.objects.filter(pk=in_use.pk).exists())

        response = self.client.delete(reverse("restapi:management-types-detail", args=[unused.pk]))
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(ManagementType.objects.filter(pk=unused.pk).exists())

    def test_management_reads_require_model_view_permissions(self):
        record = ManagementFactory()
        for basename, pk in (("managements", record.pk), ("management-types", record.type_id)):
            for action, args in (("list", []), ("detail", [pk])):
                with self.subTest(resource=basename, action=action):
                    response = self.client.get(reverse(f"restapi:{basename}-{action}", args=args))
                    self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
