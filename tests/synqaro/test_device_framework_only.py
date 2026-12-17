"""Reusable Device components work in a framework-only Python process."""

from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


REPO = Path(__file__).resolve().parents[2]


class FrameworkOnlyDeviceTests(unittest.TestCase):
    def test_components_import_without_control_system_or_site_packages(self):
        # -I ignores user paths/environment; -S excludes all site packages.
        # Only the framework source is explicitly added to the isolated path.
        code = """
import importlib.util
import sys
sys.path.insert(0, sys.argv[1])
from synqaro.device.configuration import ConfigurationStore
from synqaro.device.logging import DeviceJsonFormatter
from synqaro.device.publication import DevicePublisher, connect_nats
from synqaro.registry.client import RegistryClient, HttpTransport
from synqaro.registry.registration import RegistrationWorker
from synqaro.registry.inventory import Inventory
from synqaro.registry.leases import Registry
from simquaro.registry import MODELS
assert not MODELS
for name in ("synqaro_dummy", "nats", "pydantic", "fastapi", "uvicorn"):
    assert importlib.util.find_spec(name) is None, name
"""
        with TemporaryDirectory() as directory:
            result = subprocess.run([sys.executable, "-I", "-S", "-c", code, str(REPO / "src")],
                                    cwd=directory, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
