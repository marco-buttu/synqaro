"""Offline real-pip tests for installation without implicit upgrades."""
import json
import os
from pathlib import Path
import subprocess
import sys
import zipfile

import pytest

ROOT = Path(__file__).resolve().parents[2]


def wheel(directory, name, version, requires=(), files=None):
    stem = f'{name.replace("-", "_")}-{version}'
    info = f'{stem}.dist-info'
    path = directory / f'{stem}-py3-none-any.whl'
    members = dict(files or {})
    members[f'{info}/METADATA'] = (f'Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n'
                                    + ''.join(f'Requires-Dist: {item}\n' for item in requires))
    members[f'{info}/WHEEL'] = 'Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n'
    members[f'{info}/RECORD'] = ''.join(f'{item},,\n' for item in [*members, f'{info}/RECORD'])
    with zipfile.ZipFile(path, 'w') as archive:
        for item, content in members.items():
            archive.writestr(item, content)
    return path


@pytest.mark.skipif(not sys.platform.startswith('linux'), reason='Linux managed environment')
def test_dependency_resolution_and_failed_activation(tmp_path):
    home = tmp_path / 'home'
    home.mkdir()
    prefix = home / 'application'
    prefix.mkdir()
    environment = prefix / 'environment.test'
    (prefix / '.synqaro-installation').write_text(
        f'synqaro-install-v1\n{prefix}\n{home}/simquaro\n{home}/.config/simquaro\n')
    env = {**os.environ, 'HOME': str(home), 'XDG_CONFIG_HOME': str(home / '.config')}
    env.pop('PYTHONPATH', None)
    subprocess.run([sys.executable, '-I', '-m', 'venv', str(environment)],
                   env=env, check=True, timeout=60)
    (prefix / 'current').symlink_to(environment)
    python = environment / 'bin/python'
    wheels = tmp_path / 'wheels'
    wheels.mkdir()
    files = {str(path.relative_to(ROOT / 'src')): path.read_bytes()
             for path in (ROOT / 'src').rglob('*.py')}
    framework = wheel(wheels, 'synqaro', '0.1.0', files=files)
    shared = wheel(wheels, 'shared-dependency', '1.0')
    wheel(wheels, 'synqaro', '0.2.0')
    wheel(wheels, 'shared-dependency', '2.0')
    wheel(wheels, 'leaf-dependency', '1.0')
    wheel(wheels, 'direct-dependency', '1.0', ['leaf-dependency>=1'])
    subprocess.run([str(python), '-I', '-m', 'pip', 'install', '--no-index',
                    str(framework), str(shared)], env=env, check=True, timeout=60)
    env.update(PIP_NO_INDEX='1', PIP_FIND_LINKS=wheels.as_uri(), PIP_NO_DEPS='1',
               PIP_UPGRADE='1', PIP_FORCE_REINSTALL='1')
    association = environment / 'synqaro-system.json'

    def installed():
        result = subprocess.run([str(python), '-I', '-c',
            'import json, importlib.metadata as m; print(json.dumps({d.metadata["Name"]: d.version for d in m.distributions()}))'],
            env=env, capture_output=True, text=True, check=True)
        return json.loads(result.stdout)

    before = installed()
    for label, requirements, broken in (
            ('framework conflict', ['synqaro>=0.2', 'direct-dependency>=1'], False),
            ('shared conflict', ['synqaro>=0.1,<0.2', 'shared-dependency>=2'], False),
            ('missing framework requirement', ['direct-dependency>=1'], False),
            ('initializer failure', ['synqaro>=0.1,<0.2', 'direct-dependency>=1'], True),
            ('success', ['synqaro>=0.1,<0.2', 'shared-dependency>=1', 'direct-dependency>=1'], False)):
        source = tmp_path / label
        source.mkdir()
        (source / 'pyproject.toml').write_text(
            '[build-system]\nrequires=[]\nbuild-backend="backend"\nbackend-path=["."]\n'
            '[project]\nname="sample-system"\nversion="1.0"\n'
            '[tool.synqaro]\nname="sample"\ninitializer="sample_system:initialize"\n')
        package = wheel(source, 'sample-system', '1.0', requirements,
            {'sample_system.py': ('def initialize():\n    raise ValueError("broken")\n' if broken
                                  else 'def initialize():\n    pass\n')})
        (source / 'backend.py').write_text(
            'from pathlib import Path\nimport shutil\ndef build_wheel(wheel_directory, config_settings=None, metadata_directory=None):\n'
            f'    name = {package.name!r}\n'
            '    shutil.copy(Path(__file__).with_name(name), Path(wheel_directory) / name)\n    return name\n')
        result = subprocess.run([str(python), '-I', '-m', 'synqaro', 'install', str(source)],
            env=env, capture_output=True, text=True, timeout=60)
        if label != 'success':
            assert result.returncode != 0, label
            assert not association.exists(), label
            assert installed() == before, (label, result.stderr)
        else:
            assert result.returncode == 0, result.stdout + result.stderr
            assert association.exists()
            assert installed() == {**before, 'sample-system': '1.0',
                'direct-dependency': '1.0', 'leaf-dependency': '1.0'}
