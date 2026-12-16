"""The two concrete Devices preserve their own configuration contracts."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from synqaro_dummy.devices.backend import config as backend
from synqaro_dummy.devices.receiver import config as receiver


CASES = (
    (receiver, "receiver-a", "receiver-target", {}, "frequency",
     "87cccfba215d8210e30b85432adfc3593df3b3c181fbee0d170e6043b8ac2aad",
     {"configuration_revision", "frequency", "status", "health_publication_period_ms",
      "operation_retention_seconds", "operation_retention_count"}),
    (backend, "backend-a", "backend-target", {"hardware_model": "fictitious_backend"}, "settings",
     "0c676640cf404322e1bc108f59661040a7b4399e2536bca1005845164c45adb8",
     {"configuration_revision", "settings", "status", "diagnostics", "health_publication_period_ms",
      "operation_monitor_period_ms", "operation_retention_seconds", "operation_retention_count", "log_level"}),
)


class DeviceConfigurationContracts(unittest.TestCase):
    def test_existing_hash_private_fields_and_model_specific_updates(self):
        for model, name, target, fields, group, fingerprint, public_fields in CASES:
            with self.subTest(model=model.__name__), TemporaryDirectory() as directory:
                path = Path(directory) / f"{name}.json"
                store = model.ConfigurationStore(path, name)
                secret = "nats://private@localhost:4222"
                with store.locked():
                    store.initialize(model.Settings(name=name, target=target, nats_url=secret, **fields))
                    original = json.loads(path.read_text())
                    # Reference fingerprints recorded from the pre-extraction implementations.
                    self.assertEqual(original["configuration_hash"], fingerprint)
                    self.assertEqual(original["nats_url"], secret)
                    self.assertEqual(set(store.public().model_dump()), public_fields)
                    self.assertNotIn(secret, store.public().model_dump_json())
                    with self.assertRaises(ValueError):
                        model.ConfigurationPatch.model_validate({"configuration_revision": 1, "nats_url": "nats://other"})
                    result = store.patch(model.ConfigurationPatch.model_validate({
                        "configuration_revision": 1, group: {"publication_period_ms": 2000},
                    }))
                    self.assertEqual(result.configuration_revision, 2)
                    self.assertEqual(getattr(result, group).publication_period_ms, 2000)
                    self.assertEqual(getattr(result, group).acquisition_period_ms, 1000)
                    self.assertEqual(store.settings.nats_url, secret)
                    with self.assertRaises(model.RevisionConflict):
                        store.patch(model.ConfigurationPatch(configuration_revision=1))

                reopened = model.ConfigurationStore(path, name)
                with reopened.locked():
                    reopened.load(expected_target=target)
                    self.assertEqual(reopened.revision, 2)
                    self.assertEqual(getattr(reopened.settings, group).publication_period_ms, 2000)

                edited = json.loads(path.read_text())
                edited["target"] = "wrong-target"
                path.write_text(json.dumps(edited))
                before = path.read_bytes()
                with reopened.locked(), self.assertRaisesRegex(ValueError, "target changed"):
                    reopened.load(expected_target=target)
                self.assertEqual(path.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
