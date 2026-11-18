from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase


class ProtectionCountryMigrationTest(TestCase):
    before = [("register", "0018_rename_latin_name_plantspecies_botanical_name_and_more")]
    after = [("register", "0019_normalize_protection_country")]

    def migrate(self, targets):
        executor = MigrationExecutor(connection)
        executor.migrate(targets)
        return executor.loader.project_state(targets).apps

    def test_normalizes_only_empty_protection_countries(self):
        apps = self.migrate(self.before)
        species = apps.get_model("register", "PlantSpecies").objects.create(
            common_name="Rye", botanical_name="Secale cereale"
        )
        variety = apps.get_model("register", "PlantVariety").objects.create(species=species, name="Rye")
        protection_type = apps.get_model("register", "ProtectionType").objects.create(code="TST", name="Test")
        entity = apps.get_model("register", "Entity").objects.create(name="Breeder", country="")
        protections = apps.get_model("register", "Protection").objects
        blank, null, assigned = [
            protections.create(variety=variety, type=protection_type, country=country) for country in ("", None, "IT")
        ]
        expected = {blank.pk: None, null.pk: None, assigned.pk: "IT"}

        apps = self.migrate(self.after)
        self.assertEqual(dict(apps.get_model("register", "Protection").objects.values_list("pk", "country")), expected)
        entities = apps.get_model("register", "Entity").objects
        self.assertEqual(entities.values_list("country", flat=True).get(pk=entity.pk), "")

        apps = self.migrate(self.before)
        self.assertEqual(dict(apps.get_model("register", "Protection").objects.values_list("pk", "country")), expected)
