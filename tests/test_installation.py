"""Acceptance tests for shell installers; every write stays inside a temp home.

Breaks caught: help with side effects; unsafe destination deletion; treating an
unrelated launcher as ours; deleting config by default; no --purge confirmation;
editable rather than independent install; failed reinstallation breaking the old
launcher. Integration uses real venv/pip/package entry points, not a pip mock.
Run the opt-in network test with SYNQARO_REAL_INSTALL_TEST=1 and
python -m unittest tests.test_installation -v.
"""

import fcntl
import json
import os
from pathlib import Path
import pty
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
import zipfile
from uuid import uuid4

from tests.installed_registry import installed_registry


REPO = Path(__file__).resolve().parents[1]
ROOT = Path(tempfile.gettempdir())
PYTHON = REPO / '.venv/bin/python'
if not PYTHON.is_file():
    PYTHON = Path(sys.executable)


@unittest.skipUnless(sys.platform.startswith('linux'), 'Linux shell installers')
class Scripts(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='case-', dir=ROOT)
        self.addCleanup(self.temporary.cleanup)
        self.home = Path(self.temporary.name) / 'user home'
        self.home.mkdir(mode=0o700)
        self.env = os.environ.copy()
        # Scoped to subprocesses only: never change the actual session home.
        self.env.update(HOME=str(self.home), XDG_DATA_HOME='', XDG_CONFIG_HOME='')
        self.env.pop('PYTHONPATH', None)
        self.env.pop('PYTHONHOME', None)
        self.env.pop('SYNQARO_SYSTEM_FILE', None)
        self.prefix = self.home / '.local/share/synqaro'
        self.launcher = self.home / '.local/bin/simquaro'
        self.gui_launcher = self.home / '.local/bin/synqaro'
        self.config = self.home / '.config/simquaro/instances.json'
        self.device_config = self.home / '.config/synqaro/devices/pippo.json'

    def run_script(self, script, *args, env=None, source=REPO):
        return subprocess.run(['bash', str(source / script), *map(str, args)],
                              cwd=ROOT, env=env or self.env, input='',
                              text=True, capture_output=True, timeout=180)

    def test_help_succeeds_without_creating_any_files(self):
        for script in ('install.sh', 'uninstall.sh'):
            with self.subTest(script=script):
                result = self.run_script(script, '--help')
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn('Usage:', result.stdout)
        self.assertEqual(list(self.home.iterdir()), [])

    def test_unknown_option_refuses_without_writes(self):
        for script in ('install.sh', 'uninstall.sh'):
            result = self.run_script(script, '--not-an-option')
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('--help', result.stderr)
        self.assertEqual(list(self.home.iterdir()), [])

    def test_missing_python_reports_how_to_retry_without_writes(self):
        result = self.run_script('install.sh', '--python', '/missing/python')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Python', result.stderr)
        self.assertIn('--python', result.stderr)
        self.assertFalse(self.prefix.exists())
        self.assertFalse(self.launcher.exists())

    def test_foreign_prefix_is_never_removed(self):
        self.prefix.mkdir(parents=True)
        precious = self.prefix / 'unrelated.txt'
        precious.write_text('keep me')
        for script in ('install.sh', 'uninstall.sh'):
            result = self.run_script(script)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(precious.read_text(), 'keep me')

    def test_symlink_prefix_is_never_followed(self):
        target = self.home / 'other application'
        target.mkdir()
        self.prefix.parent.mkdir(parents=True)
        self.prefix.symlink_to(target)
        for script in ('install.sh', 'uninstall.sh'):
            result = self.run_script(script)
            self.assertNotEqual(result.returncode, 0)
            self.assertTrue(self.prefix.is_symlink())
            self.assertTrue(target.exists())

    def test_home_is_rejected_as_prefix(self):
        for script in ('install.sh', 'uninstall.sh'):
            result = self.run_script(script, '--prefix', self.home)
            self.assertNotEqual(result.returncode, 0)
            self.assertTrue(self.home.is_dir())

    def test_foreign_launcher_is_not_replaced(self):
        self.launcher.parent.mkdir(parents=True)
        self.launcher.write_text('another application')
        result = self.run_script('install.sh', '--python', PYTHON)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.launcher.read_text(), 'another application')
        self.assertFalse(self.prefix.exists())

    def test_uninstall_missing_install_is_idempotent_and_preserves_config(self):
        self.config.parent.mkdir(parents=True)
        self.config.write_text('user settings')
        for _ in range(2):
            result = self.run_script('uninstall.sh')
            self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.config.read_text(), 'user settings')

    def test_ordinary_removal_preserves_device_configuration_and_lock(self):
        self.fixture_installation()
        self.config.parent.mkdir(parents=True)
        self.config.write_text('inventory settings')
        self.device_config.parent.mkdir(parents=True)
        self.device_config.write_bytes(b'{"configuration_revision": 7}\n')
        lock = self.device_config.with_suffix('.json.lock')
        lock.write_bytes(b'')
        before = self.device_config.stat()
        result = self.run_script('uninstall.sh')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.prefix.exists())
        self.assertEqual(self.config.read_text(), 'inventory settings')
        self.assertEqual(self.device_config.read_bytes(), b'{"configuration_revision": 7}\n')
        self.assertEqual(self.device_config.stat().st_ino, before.st_ino)
        self.assertEqual(self.device_config.stat().st_mtime_ns, before.st_mtime_ns)
        self.assertTrue(lock.is_file())
        # A subsequent failed installation must also leave configuration alone.
        result = self.run_script('install.sh', '--python', '/missing/python')
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.device_config.read_bytes(), b'{"configuration_revision": 7}\n')
        self.assertTrue(lock.is_file())

    def test_installation_prefix_cannot_overlap_configuration(self):
        self.device_config.parent.mkdir(parents=True)
        self.device_config.write_text('keep me')
        for prefix in (self.device_config.parent.parent, self.device_config.parent,
                       self.device_config.parent / 'application', self.config.parent / 'application'):
            for script in ('install.sh', 'uninstall.sh'):
                with self.subTest(prefix=prefix, script=script):
                    result = self.run_script(script, '--prefix', prefix)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn('Unsafe installation directory', result.stderr)
                    self.assertEqual(self.device_config.read_text(), 'keep me')
        self.assertFalse((self.device_config.parent / 'application').exists())

    def test_removal_protects_recorded_configuration_after_xdg_change(self):
        self.prefix = self.device_config.parent
        self.fixture_installation()
        self.device_config.write_text('keep me')
        result = self.run_script('uninstall.sh', '--prefix', self.prefix,
                                 env={**self.env, 'XDG_CONFIG_HOME': str(self.home / 'new config')})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Unsafe installation directory', result.stderr)
        self.assertEqual(self.device_config.read_text(), 'keep me')

    def test_installation_prefix_cannot_overlap_resolved_device_directory(self):
        self.fixture_installation()
        self.device_config.parent.parent.mkdir(parents=True)
        self.device_config.parent.symlink_to(self.prefix, target_is_directory=True)
        precious = self.prefix / 'pippo.json'
        precious.write_text('keep me')
        for script in ('install.sh', 'uninstall.sh'):
            result = self.run_script(script)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('Unsafe installation directory', result.stderr)
            self.assertEqual(precious.read_text(), 'keep me')

    def test_purge_removes_reserved_device_files_only(self):
        self.fixture_installation()
        self.device_config.parent.mkdir(parents=True)
        self.device_config.write_text('settings')
        lock = self.device_config.with_suffix('.json.lock')
        lock.touch()
        other = self.device_config.parent / 'baudo.json'
        other.write_text('settings')
        unrelated = self.device_config.parent / 'notes.txt'
        unrelated.write_text('keep')
        invalid_name = self.device_config.parent / 'Not-a-device.json'
        invalid_name.write_text('keep')
        outside = self.home / 'custom.json'
        outside.write_text('keep')
        result = self.run_script('uninstall.sh', '--purge', '--yes')
        self.assertEqual(result.returncode, 0, result.stderr)
        for file in (self.device_config, lock, other):
            self.assertIn(str(file), result.stdout)
            self.assertFalse(file.exists())
        for file in (unrelated, invalid_name, outside):
            self.assertEqual(file.read_text(), 'keep')

    def test_purge_refuses_symlinked_device_directory(self):
        self.fixture_installation()
        external = self.home / 'external devices'
        external.mkdir()
        precious = external / 'pippo.json'
        precious.write_text('keep')
        self.device_config.parent.parent.mkdir(parents=True)
        self.device_config.parent.symlink_to(external, target_is_directory=True)
        result = self.run_script('uninstall.sh', '--purge', '--yes')
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(precious.read_text(), 'keep')
        self.assertTrue(self.prefix.exists())

    def test_purge_refuses_symlinked_device_file(self):
        self.fixture_installation()
        self.device_config.parent.mkdir(parents=True)
        precious = self.home / 'external.json'
        precious.write_text('keep')
        self.device_config.symlink_to(precious)
        result = self.run_script('uninstall.sh', '--purge', '--yes')
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(precious.read_text(), 'keep')
        self.assertTrue(self.device_config.is_symlink())
        self.assertTrue(self.prefix.exists())

    def test_purge_refuses_device_configuration_in_use(self):
        self.fixture_installation()
        self.device_config.parent.mkdir(parents=True)
        self.device_config.write_text('keep')
        lock = self.device_config.with_suffix('.json.lock')
        with lock.open('w') as stream:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            result = self.run_script('uninstall.sh', '--purge', '--yes')
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('in use', result.stderr)
        self.assertTrue(lock.exists())
        self.assertEqual(self.device_config.read_text(), 'keep')
        self.assertTrue(self.prefix.exists())

    def test_purge_uses_recorded_xdg_configuration_location(self):
        original = self.home / 'original config'
        self.config = original / 'simquaro/instances.json'
        self.device_config = original / 'synqaro/devices/pippo.json'
        self.fixture_installation()
        self.device_config.parent.mkdir(parents=True)
        self.device_config.write_text('old settings')
        current = self.home / 'current config'
        other = current / 'synqaro/devices/pippo.json'
        other.parent.mkdir(parents=True)
        other.write_text('keep')
        result = self.run_script('uninstall.sh', '--purge', '--yes',
                                 env={**self.env, 'XDG_CONFIG_HOME': str(current)})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.device_config.exists())
        self.assertEqual(other.read_text(), 'keep')

    def test_foreign_synqaro_launcher_is_not_replaced(self):
        self.gui_launcher.parent.mkdir(parents=True)
        self.gui_launcher.write_text('another application')
        result = self.run_script('install.sh', '--python', '/missing/python')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(str(self.gui_launcher), result.stderr)
        self.assertEqual(self.gui_launcher.read_text(), 'another application')
        self.assertFalse(self.prefix.exists())

    def test_removal_handles_companion_launcher_with_existing_marker(self):
        self.fixture_installation()
        self.launcher.parent.mkdir(parents=True)
        self.launcher.symlink_to(self.prefix / 'current/bin/simquaro')
        self.gui_launcher.symlink_to(self.prefix / 'current/bin/synqaro')
        result = self.run_script('uninstall.sh')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.launcher.is_symlink())
        self.assertFalse(self.gui_launcher.is_symlink())

    def test_removal_preserves_foreign_companion_launcher(self):
        self.fixture_installation()
        self.gui_launcher.parent.mkdir(parents=True)
        self.gui_launcher.write_text('another application')
        result = self.run_script('uninstall.sh')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.gui_launcher.read_text(), 'another application')

    def test_noninteractive_purge_requires_yes_without_side_effects(self):
        self.config.parent.mkdir(parents=True)
        self.config.write_text('user settings')
        result = self.run_script('uninstall.sh', '--purge')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('--yes', result.stderr)
        self.assertEqual(self.config.read_text(), 'user settings')

    def test_purge_removes_only_managed_config_and_does_not_follow_references(self):
        self.config.parent.mkdir(parents=True)
        external = self.home / 'external.json'
        external.write_text('external settings')
        self.config.write_text('{"external": "' + str(external) + '"}')
        self.config.with_name('instances.json.lock').touch()
        other = self.config.parent / 'notes.txt'
        other.write_text('unrelated')
        result = self.run_script('uninstall.sh', '--purge', '--yes')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.config.exists())
        self.assertFalse(self.config.with_name('instances.json.lock').exists())
        self.assertEqual(external.read_text(), 'external settings')
        self.assertEqual(other.read_text(), 'unrelated')

    def test_purge_refuses_symlink_config_directory(self):
        external = self.home / 'external config'
        external.mkdir()
        precious = external / 'instances.json'
        precious.write_text('keep')
        self.config.parent.parent.mkdir(parents=True)
        self.config.parent.symlink_to(external)
        result = self.run_script('uninstall.sh', '--purge', '--yes')
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(precious.read_text(), 'keep')

    def fixture_installation(self):
        self.prefix.mkdir(parents=True)
        marker = self.prefix / '.synqaro-installation'
        marker.write_text('synqaro-install-v1\n' + str(self.prefix) + '\n' +
                          str(self.launcher) + '\n' + str(self.config.parent) + '\n')
        return marker

    def development_checkout(self):
        source = self.home / 'development checkout'
        (source / 'src/synqaro').mkdir(parents=True)
        (source / 'src/simquaro').mkdir()
        for name in ('install.sh', 'pyproject.toml'):
            shutil.copy(REPO / name, source)
        dummy = source / 'systems/dummy'
        dummy.mkdir(parents=True)
        shutil.copy(REPO / 'systems/dummy/pyproject.toml', dummy)
        return source

    def test_dev_rejects_prefix_without_writes(self):
        source = self.development_checkout()
        result = self.run_script('install.sh', '--dev', '--prefix', self.prefix,
                                 source=source)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((source / '.venv').exists())
        self.assertFalse(self.prefix.exists())

    def test_dev_preserves_unrelated_venv_directory(self):
        source = self.development_checkout()
        environment = source / '.venv'
        environment.mkdir()
        precious = environment / 'user-data.txt'
        precious.write_text('keep me')
        result = self.run_script('install.sh', '--dev', '--python', PYTHON,
                                 source=source)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(precious.read_text(), 'keep me')
        self.assertFalse(self.prefix.exists())

    def test_dev_installs_only_dependencies_offline(self):
        probe = subprocess.run([str(PYTHON), '-I', '-c', 'import venv, ensurepip'],
                               capture_output=True)
        if probe.returncode:
            self.skipTest('An interpreter with venv/ensurepip is needed')
        source = self.development_checkout()
        marker = self.fixture_installation()
        original = marker.read_bytes()
        wheels = self.home / 'test wheels'
        wheels.mkdir()
        # Metadata-only wheels exercise real pip without network downloads.
        # Explicit expectations catch accidental changes to the dependency groups.
        expected = {'fastapi': '0.115.0', 'uvicorn': '0.30.0', 'httpx': '0.27.0',
                    'playwright': '1.48.0', 'PyYAML': '6.0.0', 'jsonschema': '4.18.0',
                    'pytest': '8.3.0', 'pydantic': '2.10.0', 'nats-py': '2.9.0'}
        for name, version in expected.items():
            stem = f'{name.replace("-", "_")}-{version}'
            info = f'{stem}.dist-info'
            with zipfile.ZipFile(wheels / f'{stem}-py3-none-any.whl', 'w') as wheel:
                wheel.writestr(f'{info}/METADATA',
                               f'Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n')
                wheel.writestr(f'{info}/WHEEL',
                               'Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n')
                wheel.writestr(f'{info}/RECORD', '\n'.join(
                    f'{info}/{item},,' for item in ('METADATA', 'WHEEL', 'RECORD')) + '\n')
        escaped = self.home / 'external pip target'
        env = {**self.env, 'PIP_NO_INDEX': '1', 'PIP_FIND_LINKS': wheels.as_uri(),
               'PIP_TARGET': str(escaped)}
        for _ in range(2):
            result = self.run_script('install.sh', '--dev', '--python', PYTHON,
                                     source=source, env=env)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        python = source / '.venv/bin/python'
        result = subprocess.run([str(python), '-I', '-c',
                                 'import importlib.metadata as m, json; '
                                 'print(json.dumps({d.metadata["Name"].lower(): d.version '
                                 'for d in m.distributions()}))'],
                                capture_output=True, text=True, check=True)
        installed = json.loads(result.stdout)
        for name, version in expected.items():
            self.assertEqual(installed[name.lower()], version)
        self.assertNotIn('synqaro', installed)
        self.assertNotIn('simquaro', installed)
        self.assertFalse((python.parent / 'synqaro').exists())
        self.assertFalse((python.parent / 'simquaro').exists())
        self.assertFalse(escaped.exists())
        self.assertEqual(marker.read_bytes(), original)
        self.assertFalse(self.launcher.exists())
        self.assertFalse(self.gui_launcher.exists())

    def test_purge_refuses_changed_ancestor_symlink(self):
        self.fixture_installation()
        external = self.home / 'external config'
        (external / 'simquaro').mkdir(parents=True)
        precious = external / 'simquaro/instances.json'
        precious.write_text('external settings')
        (self.home / '.config').symlink_to(external)
        result = self.run_script('uninstall.sh', '--purge', '--yes')
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(precious.read_text(), 'external settings')
        self.assertTrue(self.prefix.exists())

    def test_interruption_during_bootstrap_is_retryable(self):
        probe = subprocess.run([str(PYTHON), '-I', '-c', 'import venv, ensurepip'],
                               capture_output=True)
        if probe.returncode:
            self.skipTest('An interpreter with venv/ensurepip is needed for bootstrap')
        tools = self.home / 'fault tools'
        tools.mkdir()
        (tools / 'flock').write_text('#!/usr/bin/env bash\nkill -KILL "$PPID"\n')
        (tools / 'flock').chmod(0o700)
        result = self.run_script('install.sh', '--python', PYTHON,
                                 env={**self.env, 'PATH': str(tools) + ':' + self.env['PATH']})
        self.assertEqual(result.returncode, -9, result.stdout + result.stderr)
        result = self.run_script('install.sh', '--python', '/missing/python')
        self.assertIn('Python', result.stderr,
                      'retry must get past prefix validation, not reject its own interrupted bootstrap')

    def test_interrupted_removal_is_retryable(self):
        self.fixture_installation()
        (self.prefix / 'payload').write_text('installed code')
        tools = self.home / 'fault tools'
        tools.mkdir()
        (tools / 'rm').write_text(
            '#!/usr/bin/env bash\ntarget=${!#}\n'
            'if [[ -f "$target/.synqaro-installation" ]]; then\n'
            '    /bin/rm -- "$target/.synqaro-installation"\nfi\nexit 1\n')
        (tools / 'rm').chmod(0o700)
        self.run_script('uninstall.sh',
                        env={**self.env, 'PATH': str(tools) + ':' + self.env['PATH']})
        result = self.run_script('uninstall.sh')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(self.prefix.exists())

    def test_lock_alias_does_not_truncate_external_data(self):
        self.fixture_installation()
        precious = self.home / 'external user data'
        precious.write_text('do not truncate')
        os.link(precious, self.prefix / '.maintenance.lock')
        result = self.run_script('uninstall.sh')
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(precious.read_text(), 'do not truncate')

    def test_interactive_purge_can_be_cancelled_then_confirmed(self):
        self.fixture_installation()
        self.config.parent.mkdir(parents=True)
        self.config.write_text('user settings')
        self.device_config.parent.mkdir(parents=True)
        self.device_config.write_text('device settings')
        for answer in (b'no\n', b'yes\n'):
            master, slave = pty.openpty()
            try:
                process = subprocess.Popen(['bash', str(REPO / 'uninstall.sh'), '--purge'],
                                           stdin=slave, stdout=subprocess.PIPE,
                                           stderr=subprocess.PIPE, env=self.env, text=True)
                os.close(slave)
                slave = None
                os.write(master, answer)
                stdout, stderr = process.communicate(timeout=10)
                self.assertEqual(process.returncode, 0, stdout + stderr)
                self.assertIn(str(self.device_config), stdout)
                self.assertEqual(self.device_config.exists(), answer == b'no\n')
                self.assertEqual(self.config.exists(), answer == b'no\n')
                self.assertEqual(self.prefix.exists(), answer == b'no\n')
            finally:
                os.close(master)
                if slave is not None:
                    os.close(slave)

    def check_registry_without_associated_system(self):
        work = self.home
        inventory = work / "declared.json"
        name = "pump-17"
        declaration = {"name": name, "category": "fluid", "hardware_model": "pump-v3",
                       "groups": ["circulation"]}
        inventory.write_text(json.dumps({"schema_version": 1, "devices": [declaration]}))
        association = self.prefix / "current/synqaro-system.json"
        self.assertFalse(association.exists())
        help_result = subprocess.run([self.gui_launcher, "registry", "run", "--help"],
                                     env=self.env, cwd=work, capture_output=True, text=True, timeout=10)
        self.assertEqual(help_result.returncode, 0, help_result.stderr)
        for option in ("--inventory", "--heartbeat-ms", "--lease-ms", "--request-timeout-ms", "--retry-max-ms"):
            self.assertIn(option, help_result.stdout)
        with installed_registry(self.gui_launcher, inventory, work=work, env=self.env) as origin:
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

            def get(path):
                with opener.open(origin + path, timeout=2) as response:
                    return json.load(response)

            record = dict(declaration, registered=False, registration=None)
            self.assertEqual(get("/devices"), {"schema_version": 1, "devices": [record]})
            self.assertEqual(get("/devices/" + name), record)
            self.assertEqual(get("/groups"), {"schema_version": 1, "groups": [
                {"name": "circulation", "members": [name]}]})
            advertisement = {"name": "undeclared", "category": "fluid", "hardware_model": "pump-v3",
                             "device_version": "1", "api_version": "1", "session_id": str(uuid4()),
                             "openapi": "/openapi.json", "base_url": "http://127.0.0.1:8081"}
            registration = urllib.request.Request(origin + "/registrations", data=json.dumps(advertisement).encode(),
                                                  headers={"Content-Type": "application/json"})
            for request in (origin + "/devices/undeclared", registration):
                with self.assertRaises(urllib.error.HTTPError) as unknown:
                    opener.open(request, timeout=2)
                with unknown.exception as response:
                    self.assertEqual(response.code, 404)
                    self.assertEqual(json.load(response)["error"]["code"], "UNKNOWN_DEVICE")
            self.assertEqual(get("/devices")["devices"], [record])
        inventory.write_text('{"schema_version": 99, "devices": []}')
        invalid = subprocess.run([self.gui_launcher, "--json", "registry", "run", "--inventory", inventory],
                                 env=self.env, cwd=work, capture_output=True, text=True, timeout=10)
        self.assertNotEqual(invalid.returncode, 0)
        self.assertEqual(json.loads(invalid.stdout)["error"]["code"], "INVALID_REQUEST")
        self.assertFalse(association.exists())

    @unittest.skipUnless(os.environ.get('SYNQARO_REAL_INSTALL_TEST') == '1',
                         'enable explicitly for real pip/venv installation')
    def test_real_install_reinstall_and_removal(self):
        source = self.home / 'downloaded archive'
        source.mkdir()
        shutil.copy(REPO / 'pyproject.toml', source)
        shutil.copy(REPO / 'install.sh', source)
        shutil.copytree(REPO / 'src', source / 'src',
                        ignore=shutil.ignore_patterns('__pycache__', '*.egg-info'))
        self.config.parent.mkdir(parents=True)
        self.config.write_text('existing user settings')
        escaped_target = self.home / 'pip external target'
        unsafe_pip = {**self.env, 'PIP_TARGET': str(escaped_target)}
        result = self.run_script('install.sh', '--python', PYTHON,
                                 source=source, env=unsafe_pip)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(escaped_target.exists(), 'pip must stay inside its private environment')
        self.assertTrue(self.launcher.is_symlink())
        self.assertTrue(self.gui_launcher.is_symlink())
        self.assertEqual(self.config.read_text(), 'existing user settings')
        shutil.rmtree(source)
        result = subprocess.run([str(self.launcher), '--help'], env=self.env,
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('gui', result.stdout)
        target = self.launcher.resolve()
        gui_target = self.gui_launcher.resolve()
        # A failed dependency installation must leave the old launcher usable.
        broken_env = {**self.env, 'PIP_NO_INDEX': '1',
                      'PIP_FIND_LINKS': str(self.home / 'no wheels'),
                      'PIP_CACHE_DIR': str(self.home / 'empty cache')}
        result = self.run_script('install.sh', '--python', PYTHON, env=broken_env)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.launcher.resolve(), target)
        self.assertEqual(self.gui_launcher.resolve(), gui_target)
        result = subprocess.run([str(self.launcher), '--help'], env=self.env,
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        # The existing four-line marker remains usable when upgrading an
        # installation that originally had only the simulator launcher.
        self.gui_launcher.unlink()
        result = self.run_script('install.sh', '--python', PYTHON)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(self.gui_launcher.is_symlink())
        result = subprocess.run([str(self.gui_launcher), 'gui', '--help'], env=self.env,
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        # The framework distribution has no model-specific package or assets.
        python = self.prefix / 'current/bin/python'
        check = subprocess.run([str(python), '-I', '-c',
            'import importlib.util, sys; from simquaro.registry import MODELS; '
            'from synqaro.device.configuration import ConfigurationStore; '
            'from synqaro.device.logging import DeviceJsonFormatter; '
            'from synqaro.device.publication import DevicePublisher, connect_nats; '
            'assert importlib.util.find_spec("synqaro_dummy") is None and not MODELS; '
            'assert "nats" not in sys.modules and "pydantic" not in sys.modules'],
            env=self.env, capture_output=True, text=True, timeout=10)
        self.assertEqual(check.returncode, 0, check.stderr)
        self.check_registry_without_associated_system()
        # Install the system by the same generic local-source procedure as any
        # control system. Keep the unrelated existing inventory intact.
        system_source = self.home / 'control system source'
        shutil.copytree(REPO / 'systems/dummy', system_source,
                        ignore=shutil.ignore_patterns('__pycache__', '*.egg-info', 'build', 'dist'))
        gui_config = self.home / 'gui-config.json'
        result = subprocess.run([str(python), '-I', '-c',
                                 'import importlib.util; assert importlib.util.find_spec("nats") is None'],
                                env=self.env, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        args = [str(self.gui_launcher), '--config', str(gui_config), 'install', str(system_source)]
        result = subprocess.run(args, env=unsafe_pip, capture_output=True, text=True, timeout=180)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        result = subprocess.run([str(python), '-I', '-c', 'import nats'], env=self.env,
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(escaped_target.exists())
        self.assertEqual(self.config.read_text(), 'existing user settings')
        self.assertEqual({item['name'] for item in json.loads(gui_config.read_text())['instances']},
                         {'receiver-a', 'backend-a'})
        init_args = [str(self.gui_launcher), '--config', str(gui_config),
                     'device', 'init', 'pippo', '--target', 'receiver-a']
        result = subprocess.run(init_args, env=self.env, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        device_bytes = self.device_config.read_bytes()
        self.assertEqual(json.loads(device_bytes)['configuration_revision'], 1)
        repeat = subprocess.run(args, env=self.env, capture_output=True, text=True, timeout=10)
        self.assertNotEqual(repeat.returncode, 0)
        shutil.rmtree(system_source)
        result = self.run_script('install.sh', '--python', PYTHON)
        self.assertNotEqual(result.returncode, 0, 'Replacing an associated environment must be explicit')
        inventory = subprocess.run([str(self.launcher), '--json', '--config', str(gui_config), 'list'],
                                   env=self.env, capture_output=True, text=True, timeout=10)
        self.assertEqual(inventory.returncode, 0, inventory.stderr)
        self.assertEqual({item['name'] for item in json.loads(inventory.stdout)['result']['instances']},
                         {'receiver-a', 'backend-a'})
        # Launch the installed GUI with current resolved dependencies, its
        # packaged static files, and a private runtime; never start a simulator.
        runtime = self.home / 'runtime'
        runtime.mkdir(mode=0o700)
        with socket.socket() as listener:
            listener.bind(('127.0.0.1', 0))
            port = listener.getsockname()[1]
        gui = subprocess.Popen([str(self.gui_launcher), '--config', str(gui_config),
                                'gui', '--no-browser', '--port', str(port)],
                               env={**self.env, 'XDG_RUNTIME_DIR': str(runtime)},
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            deadline = time.monotonic() + 10
            while True:
                try:
                    with opener.open(f'http://127.0.0.1:{port}/', timeout=1) as response:
                        self.assertIn(b'Synqaro', response.read())
                    with opener.open(f'http://127.0.0.1:{port}/static/app.js', timeout=1) as response:
                        self.assertEqual(response.status, 200)
                    break
                except (urllib.error.URLError, TimeoutError):
                    if time.monotonic() >= deadline or gui.poll() is not None:
                        self.fail('Installed GUI did not become ready')
                    time.sleep(.05)
        finally:
            gui.terminate()
            output, errors = gui.communicate(timeout=10)
            self.assertIn(gui.returncode, (0, -15), output + errors)
        # Refuse removal while this installation still runs a Python process.
        python = self.prefix / 'current/bin/python'
        process = subprocess.Popen([str(python), '-c', 'import time; time.sleep(60)'],
                                   env=self.env)
        try:
            result = self.run_script('uninstall.sh')
            self.assertNotEqual(result.returncode, 0)
            self.assertTrue(self.launcher.exists())
        finally:
            process.terminate()
            process.wait(timeout=5)
        result = self.run_script('uninstall.sh')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(self.prefix.exists())
        self.assertFalse(self.launcher.is_symlink())
        self.assertFalse(self.gui_launcher.is_symlink())
        self.assertEqual(self.config.read_text(), 'existing user settings')
        self.assertEqual(self.device_config.read_bytes(), device_bytes)
        # Reinstall both independently packaged components without provisioning
        # the Device again. Its configuration and revision must survive.
        result = self.run_script('install.sh', '--python', PYTHON)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        result = subprocess.run([str(self.gui_launcher), '--config', str(gui_config),
                                 'install', str(REPO / 'systems/dummy')],
                                env=self.env, capture_output=True, text=True, timeout=180)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.device_config.read_bytes(), device_bytes)
        result = self.run_script('uninstall.sh', '--purge', '--yes')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(self.config.exists())
        self.assertFalse(self.device_config.exists())
        self.assertFalse(self.device_config.with_suffix('.json.lock').exists())


if __name__ == '__main__':
    unittest.main(verbosity=2)
