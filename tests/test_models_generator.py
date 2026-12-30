import random
import unittest

from hw_identity_sandbox.errors import ProfileFormatError, ValidationError
from hw_identity_sandbox.generator import ProfileGenerator, rename_profile
from hw_identity_sandbox.models import (
    HardwareProfile,
    Lifetime,
    contains_value,
    normalize_identifier,
    simulated_values,
    validate_profile,
    validate_name,
)


def make_generator(seed: int = 1234) -> ProfileGenerator:
    return ProfileGenerator(rng=random.Random(seed))


class GeneratorTests(unittest.TestCase):
    def test_generated_profile_is_valid_and_well_formed(self):
        profile = make_generator().generate()
        self.assertEqual(profile.lifetime, Lifetime.TEMPORARY)
        self.assertEqual(profile.name, f"Test profile {profile.profile_id[:4].upper()}")
        self.assertTrue(profile.tpm.enabled)
        self.assertEqual(profile.tpm.backend, "hyper-v")
        self.assertEqual(profile.tpm.version, "2.0")
        self.assertEqual(profile.tpm.key_protector, "certificate")
        self.assertEqual(len(profile.storage_serials), 2)
        self.assertEqual(len(profile.mac_addresses), 2)
        self.assertRegex(profile.board_serial, r"^SIM-MB-[0-9A-F]{12}$")
        self.assertRegex(profile.computer_name, r"^SIM-PC-[0-9A-F]{4}$")
        self.assertTrue(profile.smbios_uuid.isupper())
        self.assertEqual(validate_profile(profile), [])
        for mac in profile.mac_addresses:
            first = int(mac[:2], 16)
            self.assertTrue(first & 0x02, "MAC must be locally administered")
            self.assertFalse(first & 0x01, "MAC must be unicast")

    def test_same_seed_gives_same_identifiers(self):
        first = make_generator(99).generate()
        second = make_generator(99).generate()
        self.assertEqual(first.to_dict()["simulated"], second.to_dict()["simulated"])
        self.assertEqual(first.profile_id, second.profile_id)
        self.assertEqual(first.name, second.name)

    def test_generated_values_are_unique(self):
        profile = make_generator(7).generate()
        tokens = [normalize_identifier(value) for _, value in simulated_values(profile)]
        self.assertEqual(len(tokens), len(set(tokens)))

    def test_forbidden_physical_values_are_avoided(self):
        first = make_generator(5).generate()
        second = make_generator(6).generate(forbidden_values=[value for _, value in simulated_values(first)])
        self.assertIsNone(contains_value(second, first.board_serial))
        self.assertIsNone(contains_value(second, first.smbios_uuid))
        self.assertIsNone(contains_value(second, first.mac_addresses[0]))
        self.assertIsNone(contains_value(second, first.machine_id))

    def test_generation_fails_cleanly_if_nothing_can_be_distinct(self):
        probe = make_generator(1).generate()

        class AlwaysColliding(ProfileGenerator):
            def _build(self, **kwargs):
                return probe

        generator = AlwaysColliding(rng=random.Random(1), max_attempts=2)
        with self.assertRaises(Exception) as context:
            generator.generate(forbidden_values=[value for _, value in simulated_values(probe)])
        self.assertIn("differs from the physical identifiers", str(context.exception))

    def test_bad_names_are_rejected(self):
        generator = make_generator()
        for bad in ("", "   ", "a" * 65, "bad\nname"):
            with self.assertRaises(ValidationError):
                generator.generate(name=bad)
        self.assertTrue(validate_name(""))
        self.assertTrue(validate_name("x" * 65))
        profile = generator.generate(name="  Lab   profile  ")
        self.assertEqual(profile.name, "Lab profile")
        renamed = rename_profile(profile, "  New   name ")
        self.assertEqual(renamed.name, "New name")

    def test_tpm_can_be_disabled_at_generation(self):
        profile = make_generator().generate(tpm_enabled=False)
        self.assertFalse(profile.tpm.enabled)
        self.assertEqual(validate_profile(profile), [])


class ModelTests(unittest.TestCase):
    def setUp(self):
        self.profile = make_generator().generate(lifetime=Lifetime.SAVED)

    def test_dict_round_trip(self):
        data = self.profile.to_dict()
        clone = HardwareProfile.from_dict(data)
        self.assertEqual(clone, self.profile)
        self.assertEqual(data["lifetime"], "saved")

    def test_from_dict_rejects_wrong_schema_and_bad_types(self):
        data = self.profile.to_dict()
        data["schema_version"] = 99
        with self.assertRaises(ProfileFormatError):
            HardwareProfile.from_dict(data)
        data = self.profile.to_dict()
        data["simulated"]["storage_serials"] = "not-a-list"
        with self.assertRaises(ProfileFormatError):
            HardwareProfile.from_dict(data)
        data = self.profile.to_dict()
        data["lifetime"] = "forever"
        with self.assertRaises(ProfileFormatError):
            HardwareProfile.from_dict(data)

    def test_validation_rejects_bad_identifiers(self):
        data = self.profile.to_dict()
        data["simulated"]["mac_addresses"] = ["00:11:22:33:44:55"]
        data["simulated"]["board_serial"] = "REAL-BOARD-123"
        data["simulated"]["smbios_uuid"] = "not-a-uuid"
        data["tpm"]["backend"] = "host-tpm"
        with self.assertRaises(ProfileFormatError):
            HardwareProfile.from_dict(data)
        broken = HardwareProfile.from_dict(self.profile.to_dict(), strict=False)
        broken_dict = broken.to_dict()
        broken_dict["simulated"]["mac_addresses"] = ["01:11:22:33:44:55"]
        broken = HardwareProfile.from_dict(broken_dict, strict=False)
        fields = {issue.field for issue in validate_profile(broken) if issue.severity == "error"}
        self.assertIn("mac_addresses", fields)

    def test_duplicate_simulated_values_are_rejected(self):
        data = self.profile.to_dict()
        data["simulated"]["machine_id"] = data["simulated"]["smbios_uuid"]
        clone = HardwareProfile.from_dict(data, strict=False)
        messages = [issue.message for issue in validate_profile(clone)]
        self.assertTrue(any("duplicates" in message for message in messages))

    def test_contains_value_matches_ignoring_case_and_separators(self):
        self.assertIsNotNone(contains_value(self.profile, self.profile.smbios_uuid.lower()))
        self.assertIsNotNone(contains_value(self.profile, self.profile.mac_addresses[0].replace(":", "-")))
        self.assertIsNone(contains_value(self.profile, "not-present"))


if __name__ == "__main__":
    unittest.main()
