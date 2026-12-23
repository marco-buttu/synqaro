"""Configuration and observation policy, independent of UDP availability."""

import json
from pathlib import Path
import stat
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from pydantic import ValidationError

from synqaro_dummy.devices.gaia_receiver.config import (
    ConfigurationPatch, ConfigurationStore, RevisionConflict, Settings, Timing,
)
from synqaro_dummy.devices.gaia_receiver.observations import Observation, Sample


GROUPS = ("drain_code", "gate_code", "enabled", "drain_current",
          "reference_voltage", "adc_temperature", "status")


class ConfigurationTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.path = Path(directory) / "device.json"
        self.store = ConfigurationStore(self.path, "gaia-a")
        self.data = {"name": "gaia-a", "udp_host": "127.0.0.1", "udp_port": 9100}
        self.settings = Settings.model_validate(self.data)

    def test_settings_defaults_and_strict_validation(self):
        s = self.settings.model_dump()
        for group in GROUPS:
            self.assertEqual(s[group], {"acquisition_period_ms": 5000,
                "publication_period_ms": 1000, "cache_ttl_ms": 500,
                "stale_after_ms": 15000})
        self.assertEqual(s["hardware_model"], "fictitious_gaia_receiver")
        self.assertEqual(s["health_publication_period_ms"], 1000)
        self.assertEqual(s["udp_timeout_ms"], 500)
        self.assertEqual((s["operation_retention_seconds"], s["operation_retention_count"]), (86400, 1000))
        self.assertEqual((s["http_host"], s["http_port"], s["log_level"], s["nats_url"]),
                         ("127.0.0.1", 8080, "INFO", "nats://127.0.0.1:4222"))
        invalid = [{"name": n} for n in ("all", "UPPER", "", "a" * 49, "a\n")]
        invalid += [{"hardware_model": "receiver"}, {"unknown": 1}, {"nats_url": "http://example"},
                    {"operation_retention_seconds": 31536001}, {"operation_retention_count": 1000001},
                    {"status": None}, {"health_publication_period_ms": 0}]
        for field in ("udp_host", "http_host"):
            invalid += [{field: h} for h in ("localhost", "::1", "0.0.0.0", "224.0.0.1",
                                            "127.255.255.255", "255.255.255.255", "192.0.2.1")]
        for field in ("udp_port", "http_port"):
            invalid += [{field: p} for p in (0, 65536, True, "9100", None)]
        invalid += [{"udp_timeout_ms": t} for t in (0, 60001, True, "500", None)]
        invalid += [{"status": {k: v}} for k, v in (
            ("acquisition_period_ms", 0), ("publication_period_ms", True),
            ("cache_ttl_ms", -1), ("stale_after_ms", 86400001), ("stale_after_ms", "15"),
            ("cache_ttl_ms", None), ("unknown", 1))]
        for update in invalid:
            with self.subTest(update=update), self.assertRaises(ValidationError):
                Settings.model_validate({**self.data, **update})
        self.assertEqual(Settings.model_validate({**self.data, "udp_host": "127.0.0.2",
                         "udp_timeout_ms": 60000, "status": {"cache_ttl_ms": 0}}).udp_timeout_ms, 60000)
        for missing in ("udp_host", "udp_port"):
            with self.assertRaises(ValidationError):
                Settings.model_validate({k: v for k, v in self.data.items() if k != missing})

    def test_private_store_and_lifetime_lock(self):
        with self.store.locked():
            self.store.initialize(self.settings)
            original = self.path.read_bytes()
            self.assertEqual(self.store.revision, 1)
            self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
            with self.assertRaises(FileExistsError):
                self.store.initialize(self.settings)
            self.assertEqual(self.path.read_bytes(), original)
            with self.assertRaises(ValueError):
                with ConfigurationStore(self.path, "gaia-a").locked():
                    self.fail("A second owner acquired the lifetime lock")
            data = json.loads(original)
            reordered = json.dumps(dict(reversed(list(data.items())))).encode()
            self.path.write_bytes(reordered)
            self.store.load()
            self.assertEqual(self.store.revision, 1)
            self.assertEqual(self.path.read_bytes(), reordered)
            self.path.write_text(json.dumps({**data, "operation_retention_count": 42}))
            self.assertEqual(self.store.load().operation_retention_count, 42)
            self.assertEqual(self.store.revision, 2)
            self.store.load()
            self.assertEqual(self.store.revision, 2)
            for modified in ({"name": "gaia-b"}, {"hardware_model": "other"},
                             {"configuration_revision": True}, {"configuration_hash": "bad"}):
                self.path.write_text(json.dumps({**data, **modified}))
                with self.subTest(modified=modified), self.assertRaises(ValueError):
                    self.store.load()
            self.path.write_bytes(b'{"name":"gaia-a",' + original.lstrip()[1:])
            with self.assertRaises(ValueError):
                self.store.load()
            self.path.write_bytes(original)
            self.path.chmod(0o644)
            with self.assertRaises(ValueError):
                self.store.load()
            self.path.chmod(0o600)
            target = self.path.with_name("target.json")
            self.path.rename(target)
            self.path.symlink_to(target)
            with self.assertRaises(OSError):
                self.store.load()

    def test_atomic_patch_and_public_filtering(self):
        with self.store.locked():
            self.store.initialize(self.settings)
            public = self.store.public().model_dump()
            self.assertEqual(set(public), {*GROUPS, "configuration_revision",
                "health_publication_period_ms", "operation_retention_count", "operation_retention_seconds"})
            original = self.path.read_bytes()
            for update in ({"status": None}, {"status": {"cache_ttl_ms": None}},
                           {"status": {"cache_ttl_ms": 0}, "health_publication_period_ms": 0},
                           {"udp_port": 9999}, {"operation_retention_count": 5}):
                with self.assertRaises(ValidationError):
                    ConfigurationPatch.model_validate({"configuration_revision": 1, **update})
            with self.assertRaises(RevisionConflict):
                self.store.patch(ConfigurationPatch(configuration_revision=2))
            change = ConfigurationPatch.model_validate({"configuration_revision": 1,
                "enabled": {"cache_ttl_ms": 0}, "status": {"acquisition_period_ms": 9000},
                "health_publication_period_ms": 250})
            with patch("synqaro.device.configuration.os.replace", side_effect=OSError("save failed")):
                with self.assertRaises(OSError):
                    self.store.patch(change)
            self.assertEqual(self.path.read_bytes(), original)
            self.assertEqual(self.store.public().model_dump(), public)
            updated = self.store.patch(change)
            self.assertEqual(updated.configuration_revision, 2)
            self.assertEqual(updated.enabled.cache_ttl_ms, 0)
            self.assertEqual(updated.status.acquisition_period_ms, 9000)
            self.assertEqual(updated.health_publication_period_ms, 250)
            self.assertEqual(self.store.load().enabled.cache_ttl_ms, 0)
            saved = self.path.read_bytes()
            self.assertEqual(self.store.patch(ConfigurationPatch(configuration_revision=2)), updated)
            self.assertEqual(self.path.read_bytes(), saved)

    def test_observation_model_quality_and_time(self):
        sample = Sample(Observation[int])
        timing = Timing(cache_ttl_ms=500, stale_after_ms=1000)
        self.assertEqual(sample.current(0, timing).model_dump(), {
            "value": None, "quality": "unavailable", "acquired_at": None,
            "received_at": None, "reason": "NOT_ACQUIRED"})
        sample.set(value=0, now=10, received_at="2026-01-01T00:00:00Z")
        observation = sample.current(10, timing)
        self.assertEqual(observation.value, 0)
        self.assertEqual(observation.quality, "valid")
        self.assertIsNone(observation.acquired_at)
        self.assertEqual(observation.received_at, "2026-01-01T00:00:00Z")
        self.assertTrue(sample.reusable(10.49, timing))
        self.assertFalse(sample.reusable(10.5, timing))
        self.assertFalse(sample.reusable(10, Timing(cache_ttl_ms=0)))
        self.assertEqual(sample.current(10.99, timing), observation)
        stale = sample.current(11, timing)
        self.assertEqual((stale.quality, stale.value, stale.received_at),
                         ("stale", 0, observation.received_at))
        self.assertFalse(sample.reusable(11, Timing(cache_ttl_ms=5000, stale_after_ms=1000)))
        sample.invalidate("GAIA_TIMEOUT", unavailable=True)
        self.assertIsNone(sample.current(10, timing).value)
        self.assertFalse(sample.reusable(10, timing))
