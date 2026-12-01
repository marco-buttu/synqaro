"""Framework-only association and registration tests, without a product model."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]


class AssociationTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix="sq-association-")
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.association = self.root / "system.json"
        self.env = {**os.environ, "HOME": str(self.root), "XDG_CONFIG_HOME": str(self.root / "config"),
                    "PYTHONPATH": os.pathsep.join((str(ROOT / "src"), str(self.root))),
                    "SYNQARO_SYSTEM_FILE": str(self.association)}

    def python(self, script):
        return subprocess.run([sys.executable, "-c", script], env=self.env, cwd=self.root,
                              text=True, capture_output=True, timeout=10)

    def cli(self, module, *args):
        return subprocess.run([sys.executable, "-m", module, *args], env=self.env, cwd=self.root,
                              text=True, capture_output=True, timeout=10)

    def declare(self, initializer="sample_system:initialize"):
        self.association.write_text(json.dumps({"name": "sample", "distribution": "sample-system",
                                                "initializer": initializer}))

    def test_framework_imports_and_empty_inventory_without_system(self):
        result = self.python("from simquaro.registry import MODELS; "
                             "from simquaro.instances import builtin_inventory; "
                             "from synqaro.control_system import initialize_system, frontend_directory; "
                             "assert initialize_system() is None; "
                             "assert MODELS == {} and builtin_inventory() == {} and frontend_directory() is None")
        self.assertEqual(result.returncode, 0, result.stderr)
        result = self.cli("simquaro", "--json", "list")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["result"]["instances"], [])
        self.assertFalse((self.root / "config").exists())
        result = self.cli("simquaro", "--json", "start", "absent")
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("No control system", json.loads(result.stdout)["error"]["message"])

    def test_installed_initializer_runs_once_and_registers_explicitly(self):
        self.declare()
        (self.root / "sample_system.py").write_text(
            "from simquaro.registry import ModelDefinition, register_model\n"
            "from simquaro.instances import register_inventory\n"
            "def initialize():\n"
            "    register_model('sample', ModelDefinition(dict, object, object, {}, 'settings'))\n"
            "    register_inventory(lambda: {})\n")
        result = self.python("from synqaro.control_system import initialize_system; "
                             "from simquaro.registry import MODELS; "
                             "assert initialize_system() == initialize_system() == 'sample'; "
                             "assert set(MODELS) == {'sample'}")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_failed_initializer_restores_registrations_and_cli_reports_failure(self):
        self.declare()
        (self.root / "sample_system.py").write_text(
            "from simquaro.registry import ModelDefinition, register_model\n"
            "def initialize():\n"
            "    model = ModelDefinition(dict, object, object, {}, 'settings')\n"
            "    register_model('sample', model)\n"
            "    register_model('sample', model)\n")
        result = self.python("from synqaro.control_system import initialize_system, SystemError; "
                             "from simquaro.registry import MODELS\n"
                             "try:\n    initialize_system()\nexcept SystemError as error:\n"
                             "    assert 'Duplicate hardware model' in str(error)\n"
                             "else:\n    raise AssertionError('Initializer did not fail')\n"
                             "assert not MODELS\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        result = self.cli("simquaro", "--json", "list")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(json.loads(result.stdout)["error"]["code"], "CONTROL_SYSTEM_ERROR")
        self.assertEqual(self.cli("synqaro", "install", "--help").returncode, 0)

    def test_missing_frontend_reports_absence(self):
        try:
            import fastapi  # noqa: F401
            import uvicorn  # noqa: F401
        except ImportError:
            self.skipTest("Install web dependencies")
        result = self.cli("synqaro", "--json", "gui", "--no-browser")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(json.loads(result.stdout)["error"]["code"], "UI_NOT_INSTALLED")

    def test_invalid_association_does_not_fall_back(self):
        self.association.write_text('{"initializer":"os:system"}')
        result = self.cli("simquaro", "--json", "list")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(json.loads(result.stdout)["error"]["code"], "CONTROL_SYSTEM_ERROR")

    def test_early_successful_exit_is_an_initialization_error(self):
        self.declare()
        (self.root / "sample_system.py").write_text("def initialize():\n    raise SystemExit(0)\n")
        result = self.cli("simquaro", "--json", "list")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(json.loads(result.stdout)["error"]["code"], "CONTROL_SYSTEM_ERROR")

    def test_device_command_requires_a_registered_handler(self):
        result = self.cli("synqaro", "--json", "device", "run", "pippo")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(json.loads(result.stdout)["error"]["code"], "CONTROL_SYSTEM_ERROR")

    def test_device_command_is_delegated_to_system(self):
        self.declare()
        (self.root / "sample_system.py").write_text(
            "from synqaro.control_system import register_device_command\n"
            "def run(arguments, *, inventory_path):\n"
            "    assert arguments == ['run', 'pippo']\n"
            "    assert inventory_path is None\n"
            "    print('delegated')\n"
            "    return 0\n"
            "def initialize():\n"
            "    register_device_command(run)\n")
        result = self.cli("synqaro", "device", "run", "pippo")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "delegated")

    def test_failed_initialization_rolls_back_device_command(self):
        self.declare()
        (self.root / "sample_system.py").write_text(
            "from synqaro.control_system import register_device_command\n"
            "def initialize():\n"
            "    register_device_command(lambda *args, **kwargs: 0)\n"
            "    raise ValueError('broken')\n")
        result = self.python("from synqaro import control_system as c\n"
                             "try:\n    c.initialize_system()\nexcept c.SystemError:\n    pass\n"
                             "else:\n    raise AssertionError('Initialization did not fail')\n"
                             "assert c._device_command is None\n")
        self.assertEqual(result.returncode, 0, result.stderr)
