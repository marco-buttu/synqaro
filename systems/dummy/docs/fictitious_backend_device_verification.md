# Backend Device: final review and acceptance evidence

**Issue:** [#49](https://github.com/marco-buttu/synqaro/issues/49).
**Reviewed baseline:** `15d50455c05e656289050d3f88032c4f7b13746f` (phase 5).
**Authority:** [twelve approved design decisions](fictitious_backend_device_design.md),
[hardware contract 0.2](../contracts/models/fictitious_backend.yaml),
[Device public interface](../../../docs/device_public_interface.md), and the
[hardware verification record](fictitious_backend_conformance.md).
**Status:** simulator-only acceptance checks passed in the maintainer's checkout;
see the final execution record below. Issue closure remains a maintainer decision.

The maintainer reported passing tests after phases 3, 4a, 4b and 5; the last phase
is committed on `fix-issue-49`. Exact counts, skip reasons and commands run were
not supplied for those earlier runs. Final execution evidence is recorded below.
The review checks the mapping of the implemented interfaces, behavior and test
cases to the approved requirements, not independent physical hardware
certification. The phase 6 additions are test/documentation changes only.

## Decision review matrix

| Approved decision | Implementation and evidence to verify |
| --- | --- |
| 1. Control and scientific data | Backend owns control plane, never subscribes to SQDP; independent data consumer; read-side discovery, acquisition restart tests and final cross-plane/installed checks. |
| 2. Identity, deployment and lifecycle | Dummy-specific target dispatch, distinct model configuration, private lifetime lock and session; provisioning and foreground process tests. Default inventory includes both models; old inventories preserved. |
| 3. Typed HTTP interface and units | All seven common operations and model-specific property/start/stop/discovery routes in `backend/api.py`; strict integers, exact units, structured errors; read-side, setting, acquisition and installed OpenAPI tests. |
| 4. State and publication groups | Separate settings, status and diagnostics with per-observation evidence; passive snapshot and six NATS subjects; read-side and publication tests. |
| 5. Timing, caching and quality | Independent acquisition loops, serialized control, skipped missed ticks, independent publisher; TTL/stale boundaries and boot invalidation tests; no property acquisition timestamps fabricated. |
| 6. Operation identity and lifecycle | In-memory UUID admission/retention, exclusive modification, named evidence and separate boot/acquisition IDs, progress/counts, uncertainty; setting/acquisition tests. |
| 7. Cancellation, recovery and reboot | Verified identity, no automatic replay, nonterminal stop timeout, eligible reboot and fresh settings, unknown outcomes; acquisition tests and installed reboot check. |
| 8. Health, diagnostics and logging | Independent hardware, Device and NATS health; hot log level; no broker dependency for commands, bounded live publication and reconnect; publication, provisioning and acceptance tests. |
| 9. Persistent Device configuration | Private atomic JSON, revision/hash, strict policy and separate model; configuration and provisioning tests; installed test includes persistence and uninstall preservation. |
| 10. Verification and acceptance | Existing simulator/receiver/framework tests; final cross-plane acceptance and installed probe added here. Final run results and skip coverage are recorded below. |
| 11. Data endpoint discovery | Fresh same-session descriptor and general status, validated identity/port/boot; direct consumer test; no cached discovery fallback or proxy. |
| 12. Untracked active acquisition | No adoption or implicit stop on Device restart, explicit stop with expected boot and acquisition identity, tracked cancellation separate; acquisition tests include restart/SQDP continuity, mismatches and races. |

The implemented control adapter uses the model-specific managed client factory
and profile validation; the data-only consumer uses the existing SQDP library.
No changes to the common interface, hardware contract, protocol, receiver or
framework are proposed by this final verification increment.

## Final checks

From the repository root in the existing development environment:

```sh
.venv/bin/pytest -ra systems/dummy/tests/dummy_tests/devices/
.venv/bin/pytest -ra
```

The added `test_backend_device_acceptance.py` checks clock distrust and the
per-spectrum integration timeout at Device level, and independent scientific
stream continuity during combined control-plane and broker interruption. It
checks original operation identity/uncertainty on recovery and absence of
notification replay. The prior acquisition tests cover Device restart with a
continuing acquisition, explicit untracked stop, lost responses and stop timeout.
The test oracle uses the simulator's actual SQDP stream and API responses, with
virtual hardware time for repeatable acquisition/fault scenarios.

For actual Core NATS verification, install the separately provisioned
`nats-server` executable if necessary. Dummy's development dependencies include
`nats-py`. The real-broker tests create and stop their own loopback brokers:

```sh
.venv/bin/pytest -ra \
  systems/dummy/tests/dummy_tests/devices/test_backend_publication.py::test_backend_real_broker_two_subscribers \
  systems/dummy/tests/dummy_tests/devices/test_receiver_publication.py::test_real_core_nats_two_subscribers_and_restart
```

If skipped for an unavailable broker/dependency, do not count this as actual
broker verification. The controlled broker tests provide distinct evidence.
The complete regression includes Chrome-dependent browser tests; record any
unavailable prerequisites and skips. Do not expand #54 GUI scope to close #49.

Run the isolated, opt-in public installation test (Linux, working pip/build
requirements, temporary local ports, sufficient disk space):

```sh
SYNQARO_REAL_INSTALL_TEST=1 .venv/bin/pytest -ra \
  systems/dummy/tests/test_backend_installation.py::test_installed_backend_end_to_end
```

This extends the #48 installed hardware test after its direct-control probe has
closed. It then starts the installed Device via `synqaro device init/run`, checks
all OpenAPI routes, passive state, hot policy, verified setting changes, single
and continuous acquisition with an independent data-only subscription, conflict
rejection, cancellation, verified hardware reboot, and release of the HTTP
listener. The Device remains operational without NATS, using a deliberately
unavailable isolated broker endpoint. The source tree is removed before the
installed probes. Uninstallation must preserve the inventory and Device file;
no real user's configuration, installation or broker is modified. This does not
replace the actual broker test above. Tests using the development checkout and
those using installed wheels are distinct evidence.

## Final execution record (2026-12-15)

The maintainer provided the pytest output for the final verification patch
on top of baseline `15d50455c05e656289050d3f88032c4f7b13746f`, using Linux,
Python 3.12.12, pytest 9.2.0 and anyio 4.16.0.

| Evidence | Result |
| --- | --- |
| Full regression: `.venv/bin/pytest -ra` | 800 collected; 798 passed, 2 skipped, 1 warning; 168.06 s |
| Final cross-plane and fault acceptance tests | Both passed within the full regression |
| Explicit real Core NATS tests (backend and receiver) | 2 passed in 0.79 s; already included in the full regression |
| Extended installed-system test | Initial failure in test harness; passed on corrected rerun as reported by maintainer |

The two regression skips were `tests/test_installation.py` and
`systems/dummy/tests/test_backend_installation.py`, both requiring explicit
opt-in for real pip/venv installation. Browser tests and both real-broker
checks passed in the full regression. The warning was a Starlette
`TestClient` deprecation concerning httpx; it did not fail any test.

The first explicit run of the extended installed test successfully reached
its Device probe call, but raised `TypeError` because `exercise_installed_device`
was called with `cwd=work` instead of `work=work`. The maintainer corrected
that keyword in `systems/dummy/tests/test_backend_installation.py` and
reported success on rerunning the same opt-in command documented above.
The exact output and duration of the successful rerun were not supplied.
The full regression output predates this test-only correction; no subsequent
full-regression result is claimed. The separate framework-only opt-in
installation test remains skipped in the supplied evidence. The extended
backend test covers the public framework/Dummy installation and removal path
as described above. Repeated test runs are not additive.

The development agent did not independently run the full checkout or the
installed/broker integration tests; this record distinguishes the supplied
maintainer output from the reported corrected rerun. Acceptance is limited to
the agreed simulator-only Device scope. No physical firmware compatibility,
calibration, throughput, production security or synchronization claim follows
from these checks. No framework or common-interface refactoring was introduced.

## Concrete comparison for issue #50

The two Devices are independent model-specific implementations in Dummy, with
separate policy models and operation registers. Compare the published files
rather than abstracting from hypothetical hardware types.

| Responsibility | Receiver and backend similarities | Differences and reuse observations |
| --- | --- | --- |
| Provisioning and foreground CLI | Shared Dummy dispatch already selects by inventory target; same private-file, revision/hash, lifecycle and JSON log conventions. | Receiver policy retains its original shape; backend has a hardware-model discriminator and three timing groups. File locking/atomic persistence and log formatting are potential small utilities; model policy and routing remain explicit. |
| HTTP boundary | FastAPI, Pydantic, common route meanings, correlation IDs, structured validation and retained outcomes. | Receiver frequency rounding, calibration and scanning versus exact backend integers, multiple settings, acquisitions, data discovery and maintenance stop. Possible correlation/error helpers; typed model routes and validation should not be generalized into a command dispatcher. |
| Observation/cache | Both implement monotonic TTL/stale quality, independent receipt evidence, passive snapshot and managed control. | Receiver frequency can be timestamped and invalidated by autonomous tuning; backend has multiple independent observations, separate status/acquisition ID and boot-scoped diagnostic counters. Small observation/quality helpers may be reusable; model-specific invalidation and grouping are not interchangeable. |
| Operation register | In-memory client UUIDs, exclusive modification, retention, no implicit queue or replay, cancellation and uncertainty. | Receiver tuning/calibration/scan rules differ from backend unbounded continuous acquisition, independent acquisition UUID, untracked-stop maintenance and STOP_TIMEOUT recovery. Genericizing the lifecycle could obscure attribution and safety rules. Consider narrowly scoped retention or identity helpers only after reviewing behavioral differences. |
| Hardware communication | Same managed protocol infrastructure already in `synqaro_protocol`; both use model-specific adapters and validation. | Backend has independent SQDP data plane, receiver does not. Keep model-specific wire mapping and data boundary; no Device data proxy. |
| Publication | Dedicated connected-only bounded Core NATS queue, periodic passive snapshots, independent sequences, reconnect, no offline replay. | Receiver has frequency/status; backend settings/status/diagnostics and progress-specific notifications. Backend reserves sequence at enqueue to preserve ordering across dropped events. Strong candidate for evaluation of a small shared publisher mechanism with model-provided groups and payloads, but preserve behavior and test independently. |
| Testing | Real TCP simulators, virtual clocks, API contracts, independent results, broker controls. | Receiver frequency/calibration/scan and backend acquisition/SQDP have different oracles. Shared fixture helpers may reduce test setup repetition without sharing model expectations. |

These are candidate reuse opportunities, not a decision to implement a common
framework or even a shared library. #50 should compare keeping independent
Devices, narrowly shared utilities and a lightweight framework against real
maintenance, testability, dependencies, isolation and agent-development needs.
Any shared API changes or runtime abstractions require separate maintainer
approval. #54 GUI evaluation remains separate. No refactor was performed here.
