# Simulator startup hook proposal

**Revision:** 0.1. **Status:** awaiting maintainer approval. **Scope:** issue [#48](https://github.com/marco-buttu/synqaro/issues/48). This proposal is not a change to the approved backend hardware contract or SQDP specification.

## Need and evidence

The approved backend contract revision 0.2 requires a separate TCP data listener on the control host and a distinct configured data port. Both listeners must be available before normal startup reports readiness; a bind failure must fail startup and release owned resources. Reboot must close old data subscriptions before accepting new ones.

At branch commit `4cebd5525673c08d3fc24d0448725a86abf1246e`, `src/simquaro/worker.py` (blob `e29d5431967b2e9169660b79e848330f70fa7863`) calls the registered factory synchronously with model settings and faults, constructs `HardwareServer` with the instance host and control port, then starts the hardware and local control servers. `src/simquaro/registry.py` (blob `14d347f120016cf18f7fcc36207d4988b8241ca4`) has no startup callback. `src/simquaro/model.py` (blob `03ad78eb58dafd62813101748239099fadc1981e`) defines `reboot` and `close`, but no startup method. `src/simquaro/server.py` (blob `353de18966f271a85de1a6a64ee5a1c1f83bdcf0`) waits for model reboot before reopening the control listener.

The phase-3 model owns `start_data(host, control_port)`, `close`, and `reboot`. Tests explicitly bind both listeners and verify streaming and reboot using the existing control server; the generic worker does not call `start_data`. The limitation is in the framework's lifecycle interface, not in the shared wire protocol. A lazy listener on the first command would falsely report readiness, prevent reliable startup failure detection, and make data availability depend on control traffic. A separate configurable data host would duplicate instance configuration and could disagree with the control host. A background task in the synchronous factory would hide bind failures and still lack the correct host/port. A second worker/process or generic multi-listener management is disproportionate.

## Smallest proposed change

Append one optional asynchronous `startup` callback to `ModelDefinition`, defaulting to `None`. The callback receives the constructed model and the configured control host and port. The worker awaits it, when present, before starting its existing hardware and local control listeners. On failure use the existing worker exception/finally cleanup; do not report ready. Dummy's backend registration supplies a callback that awaits `model.start_data(host, control_port)`. The backend itself continues to own its data listener, subscription resources and reboot semantics. A model with no callback takes the existing path. No changes to shared TCP grammar, discovery protocol, receiver implementation, generic inventory schema, installer, GUI, or runtime supervision architecture are proposed.

The backend checks the distinct ports before binding; a port collision with any already bound endpoint fails startup normally. Cross-model static inventory analysis of secondary endpoints is not necessary for this scope. No generic multi-port registry, extra readiness state or speculative abstraction is introduced. Existing model registrations remain compatible because the optional field is appended. If the existing cleanup path proves insufficient in tests, stop and review the specific gap rather than expand the proposal silently.

## Acceptance checks

- Framework-only test: models without a callback retain the existing startup order and cleanup behavior; no Dummy imports in framework code.
- Worker integration: a registered backend started through the ordinary Simquaro runtime binds the configured data port on the control host; both endpoints are usable after ready, and descriptor identity/port matches the data endpoint.
- Reject a control/data port collision and occupied data port before readiness, with no leaked listeners or worker-owned processes. If the control endpoint fails to bind after data startup, release the data endpoint.
- Stop and reboot through normal control/runtime paths: old subscriptions close, boot ID changes, data endpoint becomes usable before control reopens, counters and cursor semantics follow the approved contract.
- Run existing receiver and framework regression tests, plus independent backend wire tests. Record failures, skips and verification limits explicitly.

**Approval requested:** authorize only this optional model startup callback and worker invocation, with the corresponding Dummy registration and tests. No implementation of the framework change is included in the phase-3 partial patch. Approval and verification must be recorded separately before completing the integrated backend simulator. Keep the default inventory unchanged until integrated startup is verified.
