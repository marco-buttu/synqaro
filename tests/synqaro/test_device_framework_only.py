"""Reusable Device components work in a framework-only Python process."""

import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


REPO = Path(__file__).resolve().parents[2]


PURE_IMPORTS = """
import importlib.util
import sys
if len(sys.argv) > 1:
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


class FrameworkOnlyDeviceTests(unittest.TestCase):
    def test_components_import_without_control_system_or_site_packages(self):
        # -I ignores user paths/environment; -S excludes all site packages.
        # Only the framework source is explicitly added to the isolated path.
        with TemporaryDirectory() as directory:
            result = subprocess.run([sys.executable, "-I", "-S", "-c", PURE_IMPORTS, str(REPO / "src")],
                                    cwd=directory, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    @unittest.skipUnless(os.environ.get("SYNQARO_REAL_INSTALL_TEST") == "1",
                         "enable explicitly for real pip/venv installation")
    def test_plain_framework_wheel_imports_registry_without_extras(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source"
            source.mkdir()
            shutil.copy2(REPO / "pyproject.toml", source)
            shutil.copytree(REPO / "src", source / "src",
                            ignore=shutil.ignore_patterns("__pycache__", "*.egg-info"))
            env = {**os.environ, "HOME": directory, "XDG_CONFIG_HOME": directory}
            for key in ("PYTHONPATH", "PYTHONHOME", "SYNQARO_SYSTEM_FILE", "PIP_TARGET", "VIRTUAL_ENV"):
                env.pop(key, None)

            def run(*args):
                result = subprocess.run(args, cwd=root, env=env, capture_output=True,
                                        text=True, timeout=120)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

            run(sys.executable, "-I", "-m", "pip", "wheel", "--no-deps", "-w", root, source)
            wheel, = root.glob("synqaro-*.whl")
            shutil.rmtree(source)
            python = root / "plain/bin/python"
            run(sys.executable, "-I", "-m", "venv", python.parents[1])
            run(python, "-I", "-m", "pip", "install", "--no-index", wheel)
            run(python, "-I", "-c", PURE_IMPORTS + """
from importlib import metadata
from pathlib import Path
import sysconfig
import synqaro.registry.client as installed
dist = metadata.distribution("synqaro")
site = Path(sysconfig.get_path("purelib")).resolve()
assert Path(installed.__file__).resolve().is_relative_to(site)
assert not (Path(sys.prefix) / "synqaro-system.json").exists()
assert set(dist.metadata.get_all("Provides-Extra")) == {"web", "dev"}
assert all('; extra == ' in req for req in dist.requires)
files = {str(item) for item in dist.files}
for module in ("inventory", "leases", "registration", "client", "api", "cli"):
    assert f"synqaro/registry/{module}.py" in files, module
assert not any(name.startswith("synqaro_dummy/") for name in files)
""")


if __name__ == "__main__":
    unittest.main()
