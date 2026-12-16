"""Framework-only tests of reusable private Device configuration storage."""

from dataclasses import asdict, dataclass
import json
import os
from pathlib import Path
import stat
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from synqaro.device.configuration import ConfigurationStore, RevisionConflict, default_path


@dataclass(frozen=True)
class ExampleSettings:
    name: str
    target: str
    period: int


def validate(data):
    if set(data) != {"name", "target", "period"} or type(data["period"]) is not int or data["period"] <= 0:
        raise ValueError("Invalid settings")
    return ExampleSettings(**data)


class ConfigurationTests(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "alpha.json"
        self.initial = ExampleSettings("alpha", "target-a", 10)

    def store(self, name="alpha"):
        return ConfigurationStore(self.path, name, validate=validate, serialize=asdict,
                                  name_of=lambda settings: settings.name)

    def initialize(self):
        store = self.store()
        with store.locked():
            store.initialize(self.initial)
        return store

    def edit(self, **changes):
        record = json.loads(self.path.read_text())
        record.update(changes)
        self.path.write_text(json.dumps(record))

    def test_default_path_validates_name_and_xdg(self):
        with patch.dict(os.environ, {"XDG_CONFIG_HOME": self.directory.name}):
            self.assertEqual(default_path("alpha"), Path(self.directory.name) / "synqaro/devices/alpha.json")
            for invalid in ("../alpha", "all", "Alpha", "", "a" * 49):
                with self.subTest(name=invalid), self.assertRaises(ValueError):
                    default_path(invalid)
        with patch.dict(os.environ, {"XDG_CONFIG_HOME": "relative"}):
            self.assertEqual(default_path("alpha"), Path.home() / ".config/synqaro/devices/alpha.json")

    def test_exclusive_private_creation_and_canonical_hash(self):
        store = self.store()
        self.assertRaises(RuntimeError, store.initialize, self.initial)
        with store.locked():
            store.initialize(self.initial)
            original = self.path.read_bytes()
            self.assertEqual(json.loads(original), {
                "name": "alpha", "target": "target-a", "period": 10, "configuration_revision": 1,
                "configuration_hash": "c474a690e82a6291106cce02ec8511c938a00f6ba46abe12b992ff3859f3e6d8",
            })
            self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(Path(str(self.path) + ".lock").stat().st_mode), 0o600)
            with self.assertRaises(FileExistsError):
                store.initialize(ExampleSettings("alpha", "changed", 20))
            self.assertEqual(self.path.read_bytes(), original)
            self.assertEqual((store.settings, store.revision), (self.initial, 1))
            self.assertFalse(list(self.path.parent.glob(".device-*")))

    def test_competing_writer_rejected_and_lock_released(self):
        store = self.store()
        with store.locked():
            store.initialize(self.initial)
            with self.assertRaisesRegex(ValueError, "already in use"):
                with self.store().locked():
                    self.fail("Competing writer acquired the lock")
        with self.store().locked() as reopened:
            self.assertEqual(reopened.load(), self.initial)
            self.assertEqual(reopened.revision, 1)

    def test_private_file_permissions_symlink_and_directory(self):
        self.initialize()
        self.path.chmod(0o644)
        with self.store().locked() as store, self.assertRaisesRegex(ValueError, "private regular file"):
            store.load()
        self.path.chmod(0o600)
        real_path = self.path.with_suffix(".real")
        self.path.rename(real_path)
        self.path.symlink_to(real_path)
        with self.store().locked() as store, self.assertRaises(OSError):
            store.load()
        self.path.unlink()
        real_path.rename(self.path)
        self.path.parent.chmod(0o777)
        try:
            with self.assertRaisesRegex(ValueError, "private Device configuration directory"):
                with self.store().locked():
                    self.fail("Unsafe directory was accepted")
        finally:
            self.path.parent.chmod(0o700)

    def test_invalid_metadata_or_json_not_rewritten(self):
        self.initialize()
        original = self.path.read_bytes()
        invalid = [
            b'{"name":"alpha","name":"alpha"}', b'[]', b'{"broken":', b" " * 1_048_577,
            json.dumps({**json.loads(original), "configuration_revision": True}).encode(),
            json.dumps({**json.loads(original), "configuration_revision": 0}).encode(),
            json.dumps({**json.loads(original), "configuration_hash": "bad"}).encode(),
            json.dumps({k: v for k, v in json.loads(original).items() if k != "configuration_hash"}).encode(),
        ]
        for index, raw in enumerate(invalid):
            with self.subTest(case=index):
                self.path.write_bytes(raw)
                with self.store().locked() as store, self.assertRaises(ValueError):
                    store.load()
                self.assertEqual(self.path.read_bytes(), raw)
                self.assertIsNone(store.settings)
                self.assertIsNone(store.revision)

    def test_manual_edit_and_unchanged_restart(self):
        self.initialize()
        self.edit()
        unchanged = self.path.read_bytes()
        with self.store().locked() as store:
            self.assertEqual(store.load(), self.initial)
            self.assertEqual(store.revision, 1)
        self.assertEqual(self.path.read_bytes(), unchanged)
        self.edit(period=20)
        with self.store().locked() as store:
            self.assertEqual(store.load(), ExampleSettings("alpha", "target-a", 20))
            self.assertEqual(store.revision, 2)
        with self.store().locked() as store:
            store.load()
            self.assertEqual(store.revision, 2)

    def test_validation_identity_and_routing_precede_manual_revision_save(self):
        self.initialize()
        original = self.path.read_bytes()
        for changes, message in (({"period": 0}, "Invalid Device configuration fields"),
                                 ({"name": "other"}, "Device name does not match configuration"),
                                 ({"target": "target-b"}, "Target changed")):
            with self.subTest(changes=changes):
                self.path.write_bytes(original)
                self.edit(**changes)
                edited = self.path.read_bytes()

                def check(settings):
                    if settings.target != "target-a":
                        raise ValueError("Target changed")

                with self.store().locked() as store, self.assertRaisesRegex(ValueError, message):
                    store.load(check=check)
                self.assertEqual(self.path.read_bytes(), edited)
                self.assertIsNone(store.settings)

    def test_no_op_conflict_and_complete_candidate_validation(self):
        store = self.initialize()
        original = self.path.read_bytes()
        inode = self.path.stat().st_ino
        with store.locked():
            store.update(1, asdict)
            self.assertEqual(store.revision, 1)
            with self.assertRaises(RevisionConflict):
                store.update(2, lambda current: self.fail("Stale update constructed a candidate"))
            with self.assertRaises(ValueError):
                store.update(1, lambda current: {**asdict(current), "period": 0})
            self.assertEqual((store.settings, store.revision), (self.initial, 1))
            self.assertEqual(self.path.read_bytes(), original)
            self.assertEqual(self.path.stat().st_ino, inode)
            store.update(1, lambda current: {**asdict(current), "period": 25})
            self.assertEqual((store.settings, store.revision), (ExampleSettings("alpha", "target-a", 25), 2))
        with self.store().locked() as reopened:
            reopened.load()
            self.assertEqual(reopened.revision, 2)
            self.assertEqual(reopened.settings.period, 25)

    def test_failed_replace_does_not_activate_and_cleans_temporary_file(self):
        store = self.initialize()
        original = self.path.read_bytes()
        with store.locked(), patch("synqaro.device.configuration.os.replace", side_effect=OSError("disk error")):
            with self.assertRaises(OSError):
                store.update(1, lambda current: {**asdict(current), "period": 25})
            self.assertEqual((store.settings, store.revision), (self.initial, 1))
        self.assertEqual(self.path.read_bytes(), original)
        self.assertFalse(list(self.path.parent.glob(".device-*")))


if __name__ == "__main__":
    unittest.main()
