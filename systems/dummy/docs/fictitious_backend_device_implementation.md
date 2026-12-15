# Fictitious backend Device — implementation record

**Issue:** [#49](https://github.com/marco-buttu/synqaro/issues/49).
**Authority:** [approved Device design](fictitious_backend_device_design.md).
**Status:** phase 2 (provisioning, dispatch and process lifecycle); the complete
Device is not yet implemented or verified.

## Phase 2: provisioning and startup

Dummy selects the concrete Device by the model of the target in the selected
inventory. The framework's existing Device CLI registration is unchanged.
Neither a shared Device runtime nor a new registry is introduced. The existing
receiver policy format remains unchanged. The backend configuration includes a
required `hardware_model: "fictitious_backend"` discriminator in addition to the
logical target; an incompatible configuration is rejected rather than converted.
On run, the dispatch reads the target as a routing hint and the selected store
validates that hint under its lifetime lock before updating the revision/hash.
Only explicitly configured simulator targets are supported.

New Dummy inventories include `backend-a`. See the [hardware reference](fictitious_backend_reference.md)
for adding it to an older saved inventory. Use `--config PATH` only when selecting
an alternative inventory.
For example, from a development environment with Dummy associated, or after
installing the updated package:

```sh
synqaro device init spectrometer-a --target backend-a --http-port 8080
synqaro device run spectrometer-a
```

Use the existing `--device-config PATH` option for an alternate instance file.
Provisioning neither launches services nor modifies hardware settings. The process
runs in the foreground, holds the configuration lock throughout its lifetime,
uses a new session UUID on restart, and shuts down on SIGINT or SIGTERM. Use a
separate HTTP port if another Device is running.

At this phase the exposed HTTP routes are `/description`, `/health`,
`/configuration` (GET and PATCH), and generated OpenAPI/documentation. The
health response is explicitly degraded/not ready with hardware and NATS
unconnected. The hardware connection, observations, operation routes and
publication are intentionally absent until the following implementation phases.
Do not use this intermediate implementation to control hardware. No simulator,
control/data connection or NATS client is started by this phase.

The backend policy has separate `settings`, `status` and `diagnostics` timing
objects, health and operation-monitor periods, retention limits and logging
level as approved. It uses the receiver's existing private-file, deterministic
hash, revision and atomic-save conventions without introducing shared runtime
abstractions. The public configuration exposes only hot policy and its revision;
physical settings and private infrastructure details are not included. Logging
level changes take effect in the process before the successful PATCH response;
the timing and retention settings will be consumed by the subsequent runtime
implementation. NATS configuration notifications follow in the publication
phase. No hardware operating settings are restored or persisted here.

## Phase 2 verification

New tests cover defaults, policy validation, revision and hash behavior, failure
before save commit, private configuration, HTTP policy changes, explicit target
selection, cross-model rejection, physical-target rejection, process lock,
session changes and clean SIGINT/SIGTERM shutdown. They also verify that this
intermediate Device opens no hardware or data-plane connection and no broker
connection. The existing receiver read-side provisioning and framework
registration tests remain unchanged.

Run from the repository root using the development environment:

```sh
.venv/bin/pytest systems/dummy/tests/dummy_tests/devices/test_backend_provisioning.py
.venv/bin/pytest systems/dummy/tests/dummy_tests/devices/test_receiver_read_side.py
.venv/bin/pytest tests/synqaro/test_control_system.py
.venv/bin/pytest
```

Agent-side checks used a reconstructed checkout from the supplied archive and
patches, with relevant source blobs compared to the published phase 1 commit
`99da7e088bd7f793610bf54dcaf9866aa7a6547b`. The 22 new tests, 12 selected receiver
read-side configuration/provisioning tests, and 9 framework control-system tests
passed there. A wider Device test invocation exceeded the execution time limit;
it is not a completed regression result. NATS Python dependency is absent in the
agent environment. Full verification on the maintainer's actual checkout and
installed-system verification remain pending; no full-suite success, hardware
control readiness, or complete Device conformance is claimed.
