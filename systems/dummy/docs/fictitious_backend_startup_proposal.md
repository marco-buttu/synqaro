# Simulator model lifecycle extension

**Revision:** 0.2. **Status:** approved by the project maintainer on 2026-12-03; implemented and verified in targeted checkout tests. **Scope:** issue [#48](https://github.com/marco-buttu/synqaro/issues/48). This proposal changes the simulator lifecycle interface, not the approved backend hardware contract or SQDP specification.

## Need and evidence

The approved backend contract revision 0.2 (`descriptor`, `subscriptions`, `reboot`, `boundary`) and its SQDP specification require a separate TCP data listener on the control host and a distinct configured data port. Normal simulator startup must initialize both listeners before reporting readiness. A bind failure must fail startup and release owned resources. Reboot must close old data subscriptions before accepting new ones.

At the published partial phase-3 branch commit [`40f744145056f6fd30587e7adb31a1b9a13d0da9`](https://github.com/marco-buttu/synqaro/tree/40f744145056f6fd30587e7adb31a1b9a13d0da9), `src/simquaro/worker.py` (blob `e29d5431967b2e9169660b79e848330f70fa7863`) calls the registered factory synchronously with model settings and faults, constructs `HardwareServer` with the instance host and control port, then starts the hardware and local control servers. `src/simquaro/registry.py` (blob `14d347f120016cf18f7fcc36207d4988b8241ca4`) has no startup callback. `src/simquaro/model.py` (blob `03ad78eb58dafd62813101748239099fadc1981e`) defines `reboot` and `close`, but no startup method. `src/simquaro/server.py` (blob `353de18966f271a85de1a6a64ee5a1c1f83bdcf0`) waits for model reboot before reopening the control listener.

The partial phase-3 model owns `start_data(host, control_port)`, `close`, and `reboot`. Tests explicitly bind both listeners and verify streaming and reboot using the existing control server; the generic worker does not call `start_data`. The limitation is in the framework's lifecycle interface, not in the shared wire protocol. A lazy listener on the first command would falsely report readiness and make data availability depend on control traffic. A separate configurable data host would duplicate instance configuration. A background task in the synchronous factory would hide bind failures. A second worker/process or generic multi-listener management is disproportionate.

## Approved change (revision 0.2)

Revision 0.1 proposed an optional startup callback on `ModelDefinition`. After architectural review, the maintainer and agent chose a required asynchronous model method instead, complementing the existing `reboot()` and `close()` methods. The registry remains unchanged. The structural interface is not an inheritance hierarchy.

- `SimulatorModel.start(host: str, control_port: int) -> None` initializes model-owned resources. It receives the configured control endpoint, with port zero allowed only where existing direct construction permits it. It must complete before the worker constructs and starts its control and management listeners; failures propagate rather than reporting ready.
- The receiver implements a no-op. The backend replaces the internal `start_data` entry point with `start` and binds SQDP on the same host using its configured distinct data port. It retains ownership of the listener, subscriptions and reboot semantics. `close` releases all model resources, including those from a failed initialization; the worker attempts model cleanup even if another service cleanup fails.
- The existing runtime startup deadline and rollback remain unchanged. A bind error at either endpoint fails worker startup. No cross-model static secondary-port analysis, extra readiness state, generic server manager, shared protocol changes, installer or GUI changes are introduced. The configured control/data ports must differ; an occupied endpoint fails normally.
- All runnable models must implement `start`, including a no-op where appropriate. This is a deliberate source-level simulator interface change, not a backward-compatible optional callback. The receiver and the framework's independent test-only model are migrated together. No hardware wire contract or persisted instance configuration changes. Future model authors can use the same lifecycle for their own resources; real firmware may implement the principle without reproducing Python's interface.

## Formal approval

- Approver: Marco Buttu, project maintainer.
- Date: 2026-12-03.
- Scope: revision 0.2 of this proposal, superseding the revision 0.1 callback design; required async `start`, worker invocation before listener startup, `close` after failed initialization, no change to receiver behavior, no Dummy or SQDP dependency in the framework, corresponding tests and documentation. No generic server orchestration or other shared extension authorized.
- Evidence: after the comparison of the optional callback with the explicit model lifecycle, the maintainer replied `Ok, concordo. Mi pare anche che questo schema possa essere implementato nel firmware dell'hardware reale, all'occorrenza. Comunque, era giusto una nota, concordo con la scelta`. The agent restated the approved scope and proposed implementation. The maintainer then authorized implementation with `Ok, procedi`.
- Revision 0.1 is retained in the partial phase-3 commit. The approved hardware contract 0.2 and SQDP specification are unchanged.

## Acceptance checks and verification

- Independent framework test-only model: the worker awaits a gated `start` before constructing either listener, passes the configured endpoint, and closes a partially initialized model that raises an error before exposing listeners.
- Real worker integration in `systems/dummy/tests/test_backend_runtime.py`: start the registered backend through `Runtime.start` on a non-default loopback host; read descriptor/status and subscribe through raw TCP; receive an acquired spectrum; reboot, verify a new boot identity and reset cursor; stop, close subscriptions and rebind both ports.
- Startup errors: equal control/data ports, occupied data port and occupied control port after successful data initialization must fail without leaving worker ownership records, listeners or a child process; retry normally after correction.
- Receiver regression: existing receiver startup, stop, concurrent starts and readiness/fault checks; existing contract and backend wire checks.

Results and limitations are recorded in [implementation evidence](fictitious_backend_implementation.md#phase-3-completion-worker-lifecycle). The backend is registered but the default inventory is unchanged in this increment: installed-system/manual testing and default inventory changes are deferred until the library is available. This does not limit explicit backend instance configuration or the real worker tests. Full regression in the actual checkout remains necessary before merge.
