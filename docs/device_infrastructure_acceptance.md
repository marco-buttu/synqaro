# Reusable Device infrastructure — acceptance record

- **Issue:** [#58](https://github.com/marco-buttu/synqaro/issues/58), follow-up to the approved [#50 decision](device_reuse_evaluation.md).
- **Design and interface reference:** [Reusable Device infrastructure](device_infrastructure_design.md).
- **Status:** implementation and software acceptance verification complete; merge pending.

## Implemented increments

| Revision | Evidence |
| --- | --- |
| [f205b0a](https://github.com/marco-buttu/synqaro/commit/f205b0a9f7cb3a53da43c25c2df1abfa76673914) | Design and reusable structured logging, used by both foreground CLIs. |
| [3c71a38](https://github.com/marco-buttu/synqaro/commit/3c71a38aac4e18f5730f7478c5a25308c3594740) | Private configuration persistence and both model adapters. |
| [5ec0911](https://github.com/marco-buttu/synqaro/commit/5ec09116e631ccacd0cf8c8364774f5df674c638) | Shared NATS policy and publication; approved receiver sequence and connection-loss alignments. |
| [863e166](https://github.com/marco-buttu/synqaro/commit/863e166ac209d3c3c64e317cacb3f6a014f90a19) | Reusable public-interface conformance against both Device implementations. |
| [54b4c4f](https://github.com/marco-buttu/synqaro/commit/54b4c4f696572a091cb278d7349fa169db030aa8) | Independent foreground process isolation, framework-only import verification, installed-component import assertions and agent development guidance. No production code changes. |

## Verification evidence

### Maintainer test environment (2026-12-16)

The maintainer supplied the full pytest summary after the conformance increment,
with Linux, Python 3.12.12 and pytest 9.2.0:

| Check | Result |
| --- | --- |
| Full regression at the conformance increment | 825 passed, 2 skipped, 1 warning, 168.86 seconds. |
| Receiver and backend publication suites, including real Core NATS | All 7 tests passed; neither real-broker test was skipped. |
| Browser and existing model-specific/hardware-simulator tests | Passed as part of the full regression. |
| Framework and backend real-installation tests | Both were initially skipped because they require explicit opt-in. After running the opt-in command, the maintainer reported success. The individual opt-in summary was not supplied. |

The reported warning was a Starlette TestClient/httpx deprecation warning,
not a failing test. No dependency change is included to address it.

### Acceptance increment (independent local verification)

The framework source was checked against the GitHub tree of
`863e166ac209d3c3c64e317cacb3f6a014f90a19`. Verification also used the
reconstructed, source-verified Dummy Device and simulator implementations.

- All 21 framework-only Device tests and 8 Dummy configuration, publication,
  public-interface and process-isolation tests passed in the local environment
  (29 test methods total; the common scenarios each exercise both models).
- A real three-process test runs two independent receiver instances and one
  backend, using distinct real simulator control connections, configurations,
  ports, sessions, logs and an intentionally unavailable broker. It commits a
  configuration change to only one receiver, rejects a competing local file
  lock, kills that receiver with SIGKILL, and verifies that both peers still
  execute hardware operations. The failed receiver restarts using the same
  saved configuration with a fresh session and no rewrite. Closing only its
  hardware simulator degrades that Device while the other processes remain
  connected and ready. Their original sessions, private configuration files,
  revisions and shared inventory remain unchanged. Normal shutdown releases
  the surviving process locks. Separate foreground JSON logs retain the
  correct session, Device identity and successful configuration correlation ID.
- Built the framework wheel offline from the verified complete `src/` tree
  and `pyproject.toml`, then installed it with `pip --no-deps --no-index` into a
  fresh isolated venv. From a separate empty working directory with isolated
  Python, all three components imported from the installed wheel. Dummy,
  nats-py, Pydantic, FastAPI and Uvicorn were absent; no hardware models were
  registered. The 20 component tests passed against that installed package;
  the additional isolated-source import test also passed. `pip check` reported
  no broken requirements.
- The earlier configuration increment verified both pre-extraction instance
  files, unchanged revision/hash/bytes on reopen, no migration, and
  model-specific public-field filtering. The common conformance scenarios
  verify concurrent revision conflicts, no-op and pre-commit failure,
  restart, passive observations and notifications against the real simulators.
- The receiver behavior alignments were independently reproduced before
  extraction and verified after it. They change only the approved sequence
  reservation and connection-loss behavior, including asynchronous library
  error reporting. Existing state, configuration, operation and logging
  contracts remain model-owned.

Local full pytest and real-broker/real shell-installation re-execution were
unavailable (no pytest, nats-py or nats-server in this environment). The
maintainer subsequently ran the complete suite on the acceptance increment,
including the revised installed-interpreter import assertion.

### Final maintainer regression (2026-12-16)

The maintainer supplied the complete pytest output for the acceptance revision
[54b4c4f](https://github.com/marco-buttu/synqaro/commit/54b4c4f696572a091cb278d7349fa169db030aa8)
on Linux, with Python 3.12.12 and pytest 9.2.0. The branch was up to date
with its remote.

```bash
SYNQARO_REAL_INSTALL_TEST=1 .venv/bin/pytest -ra
```

| Check | Result |
| --- | --- |
| Complete regression | 829 collected, 829 passed, 0 failed, 0 skipped, 1 warning, 220.14 seconds. |
| Real Core NATS publication tests | Passed. |
| Both opt-in real-installation tests | Passed, including the revised framework-only installed-interpreter import assertion. |
| Independent Device process isolation and framework-only import | Passed. |
| Existing model, simulator, CLI, API and browser tests | Passed. |

The only warning was the previously reported Starlette TestClient/httpx
deprecation. No dependency or production-code change is included to address it.
These results are maintainer-reported verification evidence, not an additional
full-suite execution in the independent local environment.

## Acceptance checklist and merge gate

| Criterion | Evidence |
| --- | --- |
| Reuse without unnecessary duplication | Reviewed the three shared components and both concrete integrations. |
| Independent execution, restart and testing | Three-process test and common interface scenarios passed. |
| Hardware contracts, configuration formats and public behavior preserved | Existing maintainer regressions, model-contract and compatibility tests; approved receiver alignments recorded separately. |
| Broker failures do not block operations or replay commands | Component and common conformance tests, maintainer real-broker tests and multi-process outage test. |
| Framework independent of Dummy | Verified standalone wheel in a new venv; revised opt-in framework installation test passed. |
| Shared behavior independently verified | Framework-only and Dummy conformance tests; no dependency on a Device runtime. |
| Existing regression tests remain valid | Final maintainer regression: 829 passed, including both real-installation tests. |
| Explicitly approved behavior/dependency changes | Only the approved receiver publication alignments; no new framework dependency or installer change. |
| Agent development conventions documented | Design reference, reusable test case instructions and limits of the shared components. |

The required final regression, including real-broker and real-installation
tests, passed with no skipped tests. This record-only update does not modify
production or test code. The final two issue tasks can be marked complete
and the branch can proceed through the normal review and merge procedure.
Re-run the applicable verification if implementation or test code changes.

## Explicit limits

The acceptance concerns the fictitious Device implementations and approved
software contracts. The controlled broker tests do not prove actual broker
delivery; the real Core NATS tests are separate evidence. The process test
uses three instances to test independence, not throughput/capacity or a stress
test of dozens of Devices. File locking is local, logging is process-scoped,
and publication is best effort without durable history or automatic command
replay. There is no claim of physical hardware conformance, stronger crash
durability, production authorization/security or distributed coordination.
GUI, arbitrary grouping, registry, orchestration, supervisor and command
abstractions remain out of scope.
