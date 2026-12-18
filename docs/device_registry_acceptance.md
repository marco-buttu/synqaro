# Device registry verification record

**Issue #62, phases 6 and 7.** The detailed installation and regression results below were recorded at [`b707bdb3743a94bd075db3bcd222082ea00001ec`](https://github.com/marco-buttu/synqaro/commit/b707bdb3743a94bd075db3bcd222082ea00001ec) on `fix-issue-62`. The final review and supplementary tests are recorded separately for [`8387828fcf5afcccef78cc41c11bd0f3a54a7013`](https://github.com/marco-buttu/synqaro/commit/8387828fcf5afcccef78cc41c11bd0f3a54a7013). The maintainer reported successful targeted and full regression runs on that tested content. The maintainer's PR review and merge decision remain separate gates. See the [approved design and verification matrix](device_registry_design.md#8-verification-plan-implementation-acceptance-not-yet-executed), [Device public interface specification](device_public_interface.md), [implementation checklist](https://github.com/marco-buttu/synqaro/issues/62) and [operator guide](device_registry.md).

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

## Phase 7: final review and supplemental verification

The review compared the approved baseline [`837ffc87d110ebf740c336c69aa15e8621d1dbe0`](https://github.com/marco-buttu/synqaro/commit/837ffc87d110ebf740c336c69aa15e8621d1dbe0) with the implementation branch. At the initial review revision `ac811a2667a4f9dde57851302a59b6bed0abf3b4`, the changes following the phase 6 tested revision were documentation-only. The review retrieved all changed files, and the corresponding baseline versions of existing files, from GitHub and checked their contents against the returned blob hashes. The implementation, public API boundaries, failure semantics and tests were reviewed against section 8 of the approved design. No blocking production-code deviation was identified.

One acceptance gap was identified: the existing independent-process test exercised registry loss with an unavailable NATS broker, while the separate real-broker tests did not exercise registry loss. The approved design also calls for observing live publication during a registry outage. Commit [`8387828`](https://github.com/marco-buttu/synqaro/commit/8387828fcf5afcccef78cc41c11bd0f3a54a7013) adds a second variant of the existing three-Device process scenario with an isolated real Core NATS broker. It verifies valid state observations with the expected values and sessions and increasing per-subject sequences before registry loss, while discovery fails, and after re-registration. It then stops the broker while the registry remains available. Both process variants additionally check actual Device and registry process logs for the original and recovered lease tokens. The previous broker-unavailable scenario is retained. The change affects only the process test file; production code, public APIs, dependencies and installation behavior are unchanged.

### Final acceptance matrix

The following maps every scenario in [design section 8](device_registry_design.md#8-verification-plan-implementation-acceptance-not-yet-executed) to implemented tests. The phase 6 regression provides the counted execution evidence for the original tests; the maintainer's reported final targeted and full regression results cover the supplemental test content as described below.

| Design scenario | Evidence in the reviewed implementation and tests |
| --- | --- |
| Inventory validation and ownership | [Inventory tests](../tests/synqaro/test_registry_inventory.py) check deterministic immutable declarations, empty inventory, duplicate keys, unsupported versions, invalid fields/types, bounds and unchanged inventory bytes. [CLI tests](../tests/synqaro/test_registry_cli.py) reject invalid inventory before service launch. |
| Independent framework | [Framework-only tests](../tests/synqaro/test_device_framework_only.py) exercise isolated imports and a plain installed wheel; the [managed installation test](../tests/test_installation.py) runs and queries the installed registry without a control-system association or Dummy. |
| Discovery without startup | [Lease](../tests/synqaro/test_registry_leases.py) and [HTTP API tests](../tests/synqaro/test_registry_api.py) verify declared inactive records and group members. The [process test](../systems/dummy/tests/dummy_tests/devices/test_device_registry_processes.py) preserves an inactive declaration throughout. |
| Normal registration and renewal | The [process test](../systems/dummy/tests/dummy_tests/devices/test_device_registry_processes.py) runs two independent receivers and one backend, checks exact filters, ordering, overlapping groups, endpoints and sessions, and verifies description, health and OpenAPI before direct commands. [Registration worker tests](../tests/synqaro/test_registry_registration.py) verify readiness and renewal scheduling. |
| Admission and conflicts | [Lease](../tests/synqaro/test_registry_leases.py) and [HTTP API tests](../tests/synqaro/test_registry_api.py) exercise declared metadata, unknown names, normalized endpoint and session uniqueness, concurrent ownership, malformed inputs and idempotent retry. |
| Lease lifetime | [Lease](../tests/synqaro/test_registry_leases.py) and [registration worker tests](../tests/synqaro/test_registry_registration.py) verify monotonic expiry, conservative remaining validity, renewed ownership, reacquisition, and stale-token rejection even with unchanged sessions after restart. |
| Real process termination | The [process test](../systems/dummy/tests/dummy_tests/devices/test_device_registry_processes.py) verifies graceful release, SIGKILL followed by expiry, continued independent peer operations and relocation with a fresh session. |
| Registry outage and restart | [Registration worker tests](../tests/synqaro/test_registry_registration.py) and the [process tests](../systems/dummy/tests/dummy_tests/devices/test_device_registry_processes.py) cover bounded retries, startup without a registry, direct operation during outage, empty in-memory state after restart, and re-registration with fresh lease tokens. The supplemental real-broker variant also verifies actual live publication during outage and after recovery. |
| Separate failure dimensions | [Device option](../systems/dummy/tests/dummy_tests/devices/test_device_registry_options.py) and [process tests](../systems/dummy/tests/dummy_tests/devices/test_device_registry_processes.py) verify registration with unavailable hardware, unhealthy direct observations, continued lease renewal and independent healthy peers. The caller tests distinguish directory and direct communication failures. |
| NATS independence | The original [process test](../systems/dummy/tests/dummy_tests/devices/test_device_registry_processes.py) exercises registration and renewal with an unavailable broker. The supplemental variant observes live Core NATS publication across registry loss and recovery, then loses the real broker while the registry remains available. Existing [receiver](../systems/dummy/tests/dummy_tests/devices/test_receiver_publication.py) and [backend](../systems/dummy/tests/dummy_tests/devices/test_backend_publication.py) publication tests cover the actual broker transport and established publication behavior. |
| Client safety, identity and API discovery | [Client tests](../tests/synqaro/test_registry_client.py) verify fresh bounded resolutions, rejection of expired/invalid records, incompatible APIs, redirects, truncated responses and stalled transport. The [process caller tests](../systems/dummy/tests/dummy_tests/devices/test_device_registry_processes.py) check direct identity, health and OpenAPI and reject mismatches without forwarding or replaying commands. HTTP and lease tests check token exclusion from discovery; the supplemental process assertions check the observed tokens are absent from foreground logs. |
| Configuration and compatibility | [Device option tests](../systems/dummy/tests/dummy_tests/devices/test_device_registry_options.py) cover standalone behavior, paired flags, private configuration preservation and identical Device description/OpenAPI with opt-in registration. [Installed Dummy](../systems/dummy/tests/test_backend_installation.py), the phase 6 wheel comparison and the full regression cover the existing packaging and model interfaces. The reviewed production diff changes Device lifecycle composition, not the typed hardware routes. |

### Final execution record (2026-12-18)

The maintainer verified the patch against the base commit, applied it in the local checkout, ran the requested focused and full regression commands, and reported that all tests passed. The tested working-tree change was subsequently committed and pushed as `8387828fcf5afcccef78cc41c11bd0f3a54a7013`. The published process test blob was checked against the exact patch content; the branch was 14 commits ahead of the approved baseline and not behind it.

```sh
.venv/bin/pytest -ra systems/dummy/tests/dummy_tests/devices/test_device_registry_processes.py
SYNQARO_REAL_INSTALL_TEST=1 .venv/bin/pytest -ra
```

| Check | Result |
| --- | --- |
| Focused process and deterministic-caller suite | Passed, as reported by the maintainer. |
| Full regression with real-installation opt-in | All tests passed, as reported by the maintainer. |
| Patch integrity and published revision | SHA-256 and applicability checked by the maintainer; published test blob matches the prepared patch. |

The final raw pytest summaries (exact counts, skip and warning totals, exit code and durations) were not supplied. The expected count increases by one test, but no exact count or zero-skip total is asserted for this final run. The measured phase 6 results above remain evidence for their own revision, not a substitute for the final summaries. The independent reviewer verified syntax, patch applicability and repository content, but did not rerun pytest or the real broker/installation scenarios; the checkout clone failed and the review environment lacked pytest and NATS prerequisites.

### Plan and completion status

The first six implementation phases were marked complete in [issue #62](https://github.com/marco-buttu/synqaro/issues/62). The original standalone implementation plan (`docs/superpowers/plans/2026-12-17-device-registry.md`) could not be recovered. The maintainer agreed to proceed using the approved [design](device_registry_design.md) and existing issue checklist; no reconstructed plan is represented as the original. The final review, supplemental verification and available evidence are recorded here. The raw final execution summaries remain a documentation limitation. The maintainer must review the actual PR head and applicable checks and explicitly approve the merge; this document does not claim that a PR was merged or the issue closed.

## Verification limits

The hardware targets were Dummy simulators. The results cover installed packages and independent processes on one Linux host. They establish neither physical-hardware conformance nor multi-host behavior, capacity under deployment load, high availability, production authentication or safe distributed command fencing. Device and group discovery does not imply command authorization. See the [trust boundaries](device_registry_design.md#7-package-deployment-and-trust-boundaries).
