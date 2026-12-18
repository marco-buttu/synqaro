# Device registry verification record

**Phase 6 of issue #62.** The implementation and tests in this record are at [`b707bdb3743a94bd075db3bcd222082ea00001ec`](https://github.com/marco-buttu/synqaro/commit/b707bdb3743a94bd075db3bcd222082ea00001ec) on `fix-issue-62`. The final branch review and maintainer merge decision belong to phase 7. See the [approved design and verification matrix](device_registry_design.md#8-verification-plan-implementation-acceptance-not-yet-executed), [Device public interface specification](device_public_interface.md), [implementation plan and checklist](https://github.com/marco-buttu/synqaro/issues/62) and [operator guide](device_registry.md).

## Installed configurations exercised

| Configuration | Observable result |
| --- | --- |
| Plain framework wheel in a fresh virtual environment | Built the wheel from a temporary source tree, removed the source, installed the wheel offline and imported the registry client, lease state, inventory and registration worker using isolated Python. The installation contained the registry modules and had no system association, Dummy, NATS Python package, FastAPI, Pydantic or Uvicorn. The separate checkout test also exercised imports with `-I -S`. |
| Managed framework with its web extra, before installing a control system | The installed `synqaro registry run` served an operator-declared pump with an arbitrary category/model. List, name and group queries returned the expected inactive record. Lookup and registration of an undeclared name returned `404 UNKNOWN_DEVICE`. An unsupported inventory version failed startup with `INVALID_REQUEST`. The test checked the installed registry CLI help and absence of an association before and after the run. |
| Managed framework plus installed Dummy | After removing the copied source trees, the installed backend operated standalone against its simulator. The same Device then started with the registry flags using the existing private configuration. An isolated client imported from the installed framework discovered its session beyond the first observed lease deadline, verified the Device description, read its OpenAPI and checked connected hardware through direct HTTP. The private configuration remained byte-identical across the opt-in run. The installed Device CLI help exposed both deployment options. |
| Independent processes and failures | The phase 5 scenarios ran again in the full suite. Two receivers, one backend and an inactive declaration exercised discovery, isolation, registry restart, hardware and broker outages, graceful release, crash expiry, endpoint relocation and stale ownership. The deterministic caller exercised identity mismatch, redirects, expiry and ambiguous command results. |

The relevant tests are the [plain wheel test](../tests/synqaro/test_device_framework_only.py), [framework installation test](../tests/test_installation.py), [installed Dummy test](../systems/dummy/tests/test_backend_installation.py), [installed caller](../systems/dummy/tests/backend_device_installation_probe.py) and [single-host process suite](../systems/dummy/tests/dummy_tests/devices/test_device_registry_processes.py).

## Reproduction

Run from the repository root on Linux. Prepare the checkout with `bash install.sh --dev` when needed. The acceptance host used Linux Mint 22.1, x86_64, Python 3.12.12, pytest 9.2.0, Google Chrome 156.0.8078.79 and nats-server 2.10.7. The real-install tests use disposable homes and virtual environments. They need build/runtime dependencies available to pip. Browser, broker, loopback and local process support are required to reproduce the full run.

```sh
SYNQARO_REAL_INSTALL_TEST=1 .venv/bin/pytest -ra tests/test_installation.py systems/dummy/tests/test_backend_installation.py tests/synqaro/test_device_framework_only.py
SYNQARO_REAL_INSTALL_TEST=1 .venv/bin/pytest -ra
```

The focused tests passed on the tree committed above: **35 passed in 62.27 s**, zero skips or warnings. This includes both installed CLI help checks, the standalone wheel and the installed Device scenario.

The full regression at `b707bdb` completed with **1170 passed, 0 skipped, 1 warning in 255.89 s** (exit status 0). It included the real installations, Chrome browser tests, real Core NATS tests and single-host registry process tests. The warning was the existing Starlette TestClient/httpx deprecation emitted by `fastapi/testclient.py`.

## Wheel comparison

Framework and Dummy wheels were built separately from clean source snapshots of `837ffc8` (the approved design on `main`) and `b707bdb`, using `python -m pip wheel --no-deps`. Both distributions retained every original wheel path. Distribution metadata, dependency requirements and any entry-point declarations matched byte for byte. The framework added nine registry modules and changed its CLI. Dummy added its discovery module and changed five existing Device integration modules. The generated wheel `RECORD` changed in both packages, as expected. The installer scripts and both `pyproject.toml` files matched the baseline.

## Verification limits

The hardware targets were Dummy simulators. The results cover installed packages and independent processes on one Linux host. They establish neither physical-hardware conformance nor multi-host behavior, capacity under deployment load, high availability, production authentication or safe distributed command fencing. Device and group discovery does not imply command authorization. See the [trust boundaries](device_registry_design.md#7-package-deployment-and-trust-boundaries).
