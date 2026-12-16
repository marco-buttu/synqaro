"""Private local Device configuration persistence, independent of model schemas."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tempfile
from typing import Generic, TypeVar


T = TypeVar("T")


class RevisionConflict(ValueError):
    """The expected configuration revision is no longer current."""


def default_path(name: str) -> Path:
    if not re.fullmatch(r"[a-z0-9_-]{1,48}", name) or name == "all":
        raise ValueError("Invalid Device name")
    xdg = Path(os.environ.get("XDG_CONFIG_HOME", ""))
    base = xdg if xdg.is_absolute() else Path.home() / ".config"
    return base / "synqaro" / "devices" / f"{name}.json"


def configuration_hash(data: dict) -> str:
    """Fingerprint effective serialized settings, excluding storage metadata."""
    encoded = json.dumps(data, sort_keys=True, separators=(",", ":"),
                         ensure_ascii=True, allow_nan=False)
    return hashlib.sha256(encoded.encode("ascii")).hexdigest()


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result


def decode_configuration(raw: bytes):
    """Decode JSON, rejecting duplicate keys at every nesting level."""
    return json.loads(raw, object_pairs_hook=_unique)


def _safe_file(fd):
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError("Device configuration must be a private regular file owned by this user (mode 0600)")


def read_private_configuration(path: Path) -> bytes:
    """Read a bounded private file, without following a final symlink."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        _safe_file(stream.fileno())
        raw = stream.read(1_048_577)
    if len(raw) > 1_048_576:
        raise ValueError("Device configuration exceeds 1 MiB")
    return raw


class ConfigurationStore(Generic[T]):
    """Persist model-validated settings under one exclusive local file lock.

    The caller supplies schema validation, JSON serialization and identity
    extraction. The typed settings should be immutable. The serialized mapping
    excludes the reserved revision/hash keys. Hold locked() throughout
    provisioning or Device lifetime; serialize updates within that process.
    """

    def __init__(self, path: Path, name: str, *,
                 validate: Callable[[dict], T],
                 serialize: Callable[[T], dict],
                 name_of: Callable[[T], str]):
        default_path(name)  # Validate independently of the selected path.
        self.path = Path(path).expanduser().absolute()
        self.name = name
        self.settings: T | None = None
        self.revision: int | None = None
        self._validate = validate
        self._serialize = serialize
        self._name_of = name_of
        self._locked = False

    @contextmanager
    def locked(self) -> Iterator["ConfigurationStore[T]"]:
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        info = self.path.parent.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o022:
            raise ValueError("Use a private Device configuration directory")
        fd = os.open(str(self.path) + ".lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
        try:
            _safe_file(fd)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise ValueError("Device configuration is already in use") from None
            self._locked = True
            yield self
        finally:
            self._locked = False
            os.close(fd)

    def _check_name(self, settings: T) -> None:
        if self._name_of(settings) != self.name:
            raise ValueError("Device name does not match configuration")

    def _write(self, settings: T, revision: int, *, create: bool = False) -> None:
        if not self._locked:
            raise RuntimeError("Configuration lock is required")
        data = self._serialize(settings)
        record = {**data, "configuration_revision": revision,
                  "configuration_hash": configuration_hash(data)}
        fd, temporary = tempfile.mkstemp(prefix=".device-", dir=self.path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                json.dump(record, stream, indent=2, sort_keys=True, allow_nan=False)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            if create:
                # Atomic, exclusive creation: never overwrite an existing file.
                os.link(temporary, self.path)
            else:
                os.replace(temporary, self.path)
            self.settings, self.revision = settings, revision
        finally:
            Path(temporary).unlink(missing_ok=True)

    def initialize(self, settings: T) -> None:
        """Exclusively create revision 1 from already model-validated settings."""
        self._check_name(settings)
        self._write(settings, 1, create=True)

    def load(self, *, check: Callable[[T], None] | None = None) -> T:
        """Validate existing settings, optionally check routing, then reconcile."""
        if not self._locked:
            raise RuntimeError("Configuration lock is required")
        data = decode_configuration(read_private_configuration(self.path))
        if not isinstance(data, dict):
            raise ValueError("Expected a JSON object")
        revision = data.pop("configuration_revision", None)
        fingerprint = data.pop("configuration_hash", None)
        if (type(revision) is not int or revision < 1 or not isinstance(fingerprint, str)
                or re.fullmatch(r"[0-9a-f]{64}", fingerprint) is None):
            raise ValueError("Invalid or missing configuration revision/hash metadata")
        try:
            settings = self._validate(data)
        except ValueError:
            # Model validation errors may contain private endpoint strings.
            raise ValueError("Invalid Device configuration fields") from None
        self._check_name(settings)
        if check is not None:
            check(settings)
        if fingerprint != configuration_hash(self._serialize(settings)):
            self._write(settings, revision + 1)
        else:
            self.settings, self.revision = settings, revision
        return settings

    def update(self, expected_revision: int, candidate: Callable[[T], dict]) -> None:
        """Validate a complete candidate after revision check; commit before activation."""
        if expected_revision != self.revision:
            raise RevisionConflict("Configuration revision mismatch")
        settings = self._validate(candidate(self.settings))
        self._check_name(settings)
        if settings != self.settings:
            self._write(settings, self.revision + 1)
