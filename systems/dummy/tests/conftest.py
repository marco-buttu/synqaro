"""Explicitly associate checkout tests with Dummy, including child processes."""

import json
import os
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parents[1]
# Collection imports receiver-specific test modules before fixtures run. The
# separate framework-only invocation does not load this conftest.
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(REPO))


@pytest.fixture(scope="module", autouse=True)
def associated_system(tmp_path_factory):
    from simquaro import instances, registry
    from synqaro import control_system

    path = tmp_path_factory.mktemp("association") / "system.json"
    path.write_text(json.dumps({"name": "dummy", "distribution": "synqaro-dummy",
                                "initializer": "synqaro_dummy.registration:initialize"}))
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("SYNQARO_SYSTEM_FILE", str(path))
        pythonpath = [str(REPO / "src"), str(REPO), str(ROOT / "src"), str(ROOT / "tests")]
        if os.environ.get("PYTHONPATH"):
            pythonpath.append(os.environ["PYTHONPATH"])
        patch.setenv("PYTHONPATH", os.pathsep.join(pythonpath))
        patch.setattr(control_system, "_loaded", None)
        patch.setattr(control_system, "_frontend", None)
        patch.setattr(control_system, "_device_command", None)
        patch.setattr(instances, "_default_inventory", None)
        patch.setattr(registry, "MODELS", {})
        control_system.initialize_system()
        yield
