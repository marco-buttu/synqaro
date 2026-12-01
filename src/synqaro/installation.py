"""Install one trusted local control-system distribution into a managed environment."""

from contextlib import contextmanager
import fcntl
from importlib import metadata
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import tomllib

from synqaro.control_system import SystemError, read_association, validate_association


def _safe_file(path):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1:
        raise SystemError(f"Unsafe installation file: {path}")


@contextmanager
def _maintenance():
    environment = Path(sys.prefix).resolve()
    prefix = environment.parent
    marker = prefix / ".synqaro-installation"
    if (sys.prefix == sys.base_prefix or not environment.name.startswith("environment.")
            or not marker.is_file() or not (prefix / "current").is_symlink()
            or (prefix / "current").resolve() != environment):
        raise SystemError("Install Synqaro with bash install.sh before installing a control system")
    _safe_file(marker)
    lines = marker.read_text().splitlines()
    if len(lines) != 4 or lines[:2] != ["synqaro-install-v1", str(prefix)]:
        raise SystemError("Invalid managed installation marker")
    lock = prefix / ".maintenance.lock"
    fd = os.open(lock, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1:
            raise SystemError("Unsafe maintenance lock")
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise SystemError("Another installation or removal is in progress") from exc
        if (prefix / "current").resolve() != environment:
            raise SystemError("The installation changed; retry using the current launcher")
        for proc in Path("/proc").glob("[0-9]*/cmdline"):
            if proc.parent.name == str(os.getpid()):
                continue
            try:
                executable = os.fsdecode(proc.read_bytes().split(b"\0", 1)[0])
            except OSError:
                continue
            if executable.startswith(str(prefix) + "/"):
                raise SystemError("Stop the GUI, simulators and other application processes before installing")
        yield environment
    finally:
        os.close(fd)


def _environment():
    env = os.environ.copy()
    for key in ("PYTHONHOME", "PYTHONPATH", "PIP_TARGET", "PIP_PREFIX", "PIP_ROOT",
                "PIP_PYTHON", "PIP_USER", "PIP_UPGRADE", "PIP_FORCE_REINSTALL",
                "PIP_IGNORE_INSTALLED", "PIP_NO_DEPS", "PIP_DRY_RUN",
                "PIP_EDITABLE", "PIP_REQUIREMENT", "SYNQARO_SYSTEM_FILE"):
        env.pop(key, None)
    env["PIP_CONFIG_FILE"] = os.devnull
    return env


def _run(*arguments, env=None):
    result = subprocess.run([sys.executable, "-I", *arguments], env=env or _environment(),
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if result.returncode:
        raise SystemError(f"Installation command failed: {result.stdout[-4000:].strip()}")
    return result.stdout


def _pip(*arguments):
    return _run("-m", "pip", "--disable-pip-version-check", *arguments)


def _distribution_key(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def _source_association(source):
    try:
        with (source / "pyproject.toml").open("rb") as stream:
            project = tomllib.load(stream)
        identity = project["tool"]["synqaro"]
        if set(identity) != {"name", "initializer"}:
            raise ValueError("Expected name and initializer in [tool.synqaro]")
        return validate_association({**identity, "distribution": project["project"]["name"]})
    except (OSError, KeyError, TypeError, ValueError) as exc:
        raise SystemError(f"Invalid local control-system package: {exc}") from exc


def _require_framework_dependency(requires):
    # Inspect the built wheel before pip can modify the environment.
    if not any(re.match(r"^synqaro\s*\(?\s*(?:~=|==|!=|<=|>=|<|>|===)", item, re.I)
               and ";" not in item and "@" not in item for item in requires):
        raise SystemError("The system must declare a version-constrained Synqaro dependency")


def _installed_versions():
    return {_distribution_key(dist.metadata["Name"]): dist.version
            for dist in metadata.distributions()}


def _check_preserved_versions(before):
    after = _installed_versions()
    if any(after.get(name) != version for name, version in before.items()):
        raise SystemError("Installed package versions changed unexpectedly; remove and reinstall Synqaro")
    return after


def _cleanup_new_packages(before):
    # A failed activation must not remove any pre-existing distribution.
    after = _check_preserved_versions(before)
    added = sorted(after.keys() - before.keys())
    if added:
        _pip("uninstall", "--yes", *added)
    if _check_preserved_versions(before) != before:
        raise SystemError("New packages remain after cleanup")
    _pip("check")


def install_system(source, *, config_path=None):
    source = Path(source).expanduser().resolve(strict=True)
    if not source.is_dir():
        raise SystemError("Select a local control-system source directory")
    data = _source_association(source)
    with _maintenance() as environment:
        association = environment / "synqaro-system.json"
        if read_association(association) is not None:
            raise SystemError("A control system is already associated; remove and reinstall Synqaro to replace it")
        try:
            metadata.distribution(data["distribution"])
        except metadata.PackageNotFoundError:
            pass
        else:
            raise SystemError("The system distribution is already present without an association; remove and reinstall Synqaro")
        with tempfile.TemporaryDirectory(prefix="synqaro-system-") as directory:
            staging = Path(directory)
            provisional = staging / "system.json"
            provisional.write_text(json.dumps(data) + "\n")
            # Pin all existing runtime distributions, including Synqaro. Pip
            # resolves missing direct and transitive requirements, but refuses
            # conflicts rather than upgrading or downgrading installed packages.
            before = _installed_versions()
            _pip("check")
            constraints = staging / "installed-constraints.txt"
            constraints.write_text("".join(f"{name}=={version}\n" for name, version in sorted(before.items())))
            installation_attempted = False
            try:
                _pip("wheel", "--no-deps", "--wheel-dir", str(staging), str(source))
                wheels = list(staging.glob("*.whl"))
                if len(wheels) != 1:
                    raise SystemError("Expected exactly one control-system wheel")
                # Inspect actual wheel metadata before installing anything.
                from email.parser import BytesParser
                import zipfile
                with zipfile.ZipFile(wheels[0]) as wheel:
                    names = wheel.namelist()
                    candidates = [name for name in names if name.endswith(".dist-info/METADATA")]
                    if len(candidates) != 1:
                        raise SystemError("Invalid wheel metadata")
                    package = BytesParser().parsebytes(wheel.read(candidates[0]))
                    if _distribution_key(package["Name"] or "") != _distribution_key(data["distribution"]):
                        raise SystemError("Built package name does not match the declared distribution")
                    if any(name.split("/", 1)[0] in {"synqaro", "simquaro", "synqaro_protocol"} for name in names):
                        raise SystemError("A control system must not provide framework packages")
                    _require_framework_dependency(package.get_all("Requires-Dist", []))
                installation_attempted = True
                _pip("install", "--constraint", str(constraints), str(wheels[0]))
                _check_preserved_versions(before)
                _pip("check")
                # Initialize and validate inventory in an isolated interpreter.
                # Existing user configuration is never overwritten. If present but
                # incompatible, refuse activation and let the user choose a file.
                script = ("import sys; from synqaro.control_system import initialize_system; "
                          "from simquaro.configuration import ConfigStore; initialize_system(sys.argv[1]); "
                          "ConfigStore(sys.argv[2] if len(sys.argv)>2 else None).initialize(); "
                          "print('SYNQARO_ASSOCIATION_VALIDATED')")
                result = _run("-c", script, str(provisional), *([str(config_path)] if config_path is not None else []))
                if not result.rstrip().endswith("SYNQARO_ASSOCIATION_VALIDATED"):
                    raise SystemError("System initialization did not complete")
                # Publish the complete association only after all checks pass.
                fd, filename = tempfile.mkstemp(prefix=".synqaro-system-", dir=environment)
                try:
                    with os.fdopen(fd, "w", encoding="utf-8") as stream:
                        stream.write(json.dumps(data) + "\n")
                        stream.flush()
                        os.fsync(stream.fileno())
                    os.replace(filename, association)
                finally:
                    Path(filename).unlink(missing_ok=True)
            except BaseException:
                # Once the association is published, the installation is committed.
                # An interrupt after publication must not uninstall its package.
                if installation_attempted and not association.exists():
                    try:
                        _cleanup_new_packages(before)
                    except SystemError as exc:
                        raise SystemError("System installation failed and package cleanup failed; remove and reinstall Synqaro") from exc
                raise
        return data
