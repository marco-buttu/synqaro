# Fictitious mount Device — operation and verification

Issue [#66](https://github.com/marco-buttu/synqaro/issues/66).
The Dummy mount is an independently executable Device for the simulator
defined by [the approved hardware contract and review](fictitious_mount_contract_review.md).
See the [Device design](fictitious_mount_device_design.md),
[hardware verification](fictitious_mount_verification.md) and
[common public interface](../../../docs/device_public_interface.md) for
the underlying requirements. This is not a physical antenna controller
or a hard real-time or safety guarantee.

## Provision and run

Install and associate the Dummy control system as described in
[installation and registration](../../../docs/control_system_installation.md).
Use a separate private inventory rather than replacing an existing one.
For example, save the following as `mount.json` (mode 0600), selecting
unused ports on your host:

```json
{
  "version": 1,
  "instances": [
    {
      "name": "mount-sim",
      "model": "fictitious_mount",
      "kind": "simulator",
      "host": "127.0.0.1",
      "port": 18080,
      "mount": {"hardware_id": "mount-demo"}
    }
  ]
}
```

Validate once and initialize a new Device configuration once (a repeated
init must not overwrite it):

```sh
chmod 600 mount.json
simquaro --config mount.json --json config validate
synqaro --config mount.json device init antenna --target mount-sim --http-port 18081
```

Start these processes in separate terminals in the same directory.
Run a local Core NATS server if live publication is required:

```sh
nats-server -a 127.0.0.1 -p 4222
```

```sh
simquaro --config mount.json start mount-sim
```

```sh
synqaro --config mount.json device run antenna
```

The Device runs in the foreground, even without a broker or registry.
It connects to the selected simulator, validates its identity, profile
and boot/status evidence, and independently acquires observations.
Inspect `/health` before issuing commands. Stop the Device with Ctrl-C;
shutting it down closes its own resources but does **not** stop movement,
reboot firmware, or stop the simulator. A simulator started separately
can be stopped explicitly with `simquaro --config mount.json stop mount-sim`
when the experiment is finished. Do not share a mount between modifying
Device processes or use direct firmware control concurrently.

Optional registry registration uses both flags, on the Device run command:

```sh
synqaro --config mount.json device run antenna \
  --registry-url http://127.0.0.1:8090 \
  --advertise-url http://127.0.0.1:18081
```

Run the registry independently, with an inventory declaring the matching
Device name, category and model, following the
[registry guide](../../../docs/device_registry.md). The advertised port
must match the listener. Registration follows the existing lease/retry
policy and announces only after the listener responds with its own
description. It neither establishes hardware readiness nor grants exclusive
ownership; registry failure does not prevent direct HTTP operation.

## HTTP interface

The default HTTP listener is loopback port 8080 (18081 in this example).
OpenAPI is served at `/openapi.json`. Examples use `curl` and `python3`
from a shell on the same host.

```sh
base=http://127.0.0.1:18081
curl --fail-with-body -sS "$base/description"
curl --fail-with-body -sS "$base/health"
curl --fail-with-body -sS "$base/state"
curl --fail-with-body -sS "$base/position"
curl --fail-with-body -sS "$base/position?fresh=true"
curl --fail-with-body -sS "$base/configuration"
```

| Method and path | Meaning |
| --- | --- |
| GET /description | Stable Device name, category, hardware model, session and API discovery |
| GET /health | Passive Device health/readiness, hardware connectivity/health, NATS connectivity |
| GET /state | Passive independently acquired position and status, tracking and configuration revision |
| GET /position | Coherent pair, with cache reuse when valid and within TTL; `fresh=true` requests a hardware acquisition |
| GET, PATCH /configuration | Public runtime policy with optimistic revision checking |
| POST /move | Admit an explicitly requested move |
| GET /operations/{operation_id} | Retained Device operation record |
| POST /operations/{operation_id}/cancel | Request cancellation of an attributable active move |
| POST /stop_move | Explicitly stop verified untracked motion in the expected hardware boot |
| POST /reboot | Explicit firmware maintenance reboot |

All coordinates are numeric degrees (`deg`): azimuth [-180, 180],
positive clockwise from north, no wrap; elevation [0, 90] above the
horizon. Move inputs must lie on the 0.001 degree grid. The simulator
starts at (0, 45) and moves each axis at 10 deg/s until its target.
The two coordinates of a position sample come from the same hardware
response, not separate axis reads; general status and named move status
are not atomically sampled with position. An observation carries
`value`, `quality`, `acquired_at`, `received_at`, `reason` and `code`.
Use `valid` values only as current evidence; `stale` retains the old
value and timestamps, while `invalid` and `unavailable` do not assert
a current value. An untrusted hardware clock can leave `acquired_at`
null even for valid coordinates. The Device receipt time is separate;
freshness uses monotonic receipt age, not wall-clock subtraction.
Neither receipt, repeated publication nor a fresh request guarantees
valid data or repairs a hardware timestamp.

### Move and cancel

Issue one fresh client-generated UUID for each intended execution.
Run only when the current state permits the command:

```sh
move_id=$(python3 -c 'import uuid; print(uuid.uuid4())')
curl --fail-with-body -sS -X POST "$base/move" \
  -H 'Content-Type: application/json' \
  -d "{\"operation_id\":\"$move_id\",\"azimuth\":60.125,\"elevation\":70.340}"
curl --fail-with-body -sS "$base/operations/$move_id"
```

Poll the operation separately from position. HTTP 202 means admission,
not completion. The statuses are accepted, running, cancelling,
succeeded, failed, cancelled and unknown. A retained UUID cannot be
used for another execution (409); an admission rejected before an
operation is recorded has no record. After an ambiguous HTTP response,
look up the UUID rather than automatically resending a move. The
register is in-memory and bounded; 404 can also mean an expired or
previous-session operation.

While the move is running and its operation is reported as cancellable:

```sh
curl --fail-with-body -sS -X POST "$base/operations/$move_id/cancel"
curl --fail-with-body -sS "$base/operations/$move_id"
```

Cancellation is a request, not evidence that motion ceased.
Follow the operation and its `cessation_verified` evidence.
Natural completion can win the cancellation race. Hardware/transport
loss or ambiguous attribution can leave the outcome unknown.
Neither an idle observation nor apparent arrival at target proves the
outcome of a particular request.

### Stop untracked movement or reboot

A Device restart can leave simulator movement active with no attributable
Device operation. Inspect `/state`: tracking can be none, tracked,
untracked or unknown. Use the common cancel route for a cancellable
tracked move; use `stop_move` only for a current verified untracked move.
Do not send it for unknown tracking. Obtain the boot ID from valid
general status in the same state snapshot and use a new operation UUID:

```sh
boot_id=$(curl --fail-with-body -sS "$base/state" | python3 -c '
import json, sys
s = json.load(sys.stdin)["status"]
assert s["tracking"] == "untracked" and s["general"]["quality"] == "valid"
print(s["general"]["value"]["boot_id"])
') &&
stop_id=$(python3 -c 'import uuid; print(uuid.uuid4())') &&
curl --fail-with-body -sS -X POST "$base/stop_move" \
  -H 'Content-Type: application/json' \
  -d "{\"operation_id\":\"$stop_id\",\"boot_id\":\"$boot_id\"}"
curl --fail-with-body -sS "$base/operations/$stop_id"
```

Proceed only if boot extraction succeeded. The server revalidates boot
and untracked motion before the effect; a boot mismatch or changed
tracking is rejected. The firmware stop protocol cannot condition the
effect atomically on a boot or movement identity, so the exclusive
control boundary remains essential. Success requires evidence of
cessation; it is not a promise about a subsequently started move.

For intentional maintenance, the reboot command can be admitted when
current writable boot/status evidence permits it, including idle or
moving hardware. It is not cancellable or an automatic recovery action:

```sh
reboot_id=$(python3 -c 'import uuid; print(uuid.uuid4())')
curl --fail-with-body -sS -X POST "$base/reboot" \
  -H 'Content-Type: application/json' \
  -d "{\"operation_id\":\"$reboot_id\"}"
curl --fail-with-body -sS "$base/operations/$reboot_id"
```

Wait for verified new boot and reconnect evidence; an acknowledgment
alone is insufficient. The simulator preserves actual frozen coordinates
on reboot, not the previous target. Unresolved operations stay honest
about uncertainty. Device restart is distinct from firmware reboot:
a new Device session resets publication counters and the RAM operation
register, not the hardware boot or persistent configuration.

## Configuration, publication and diagnosis

The private instance file is
`${XDG_CONFIG_HOME:-$HOME/.config}/synqaro/devices/antenna.json`
(or the explicit `--device-config` path), with mode 0600 and the
existing locked, atomic configuration store. Identity, inventory target,
listener and NATS URL are private launch settings, not public PATCH
fields. Default NATS URL is `nats://127.0.0.1:4222`.

| Public setting | Default |
| --- | ---: |
| Position acquisition / publication period | 50 / 50 ms |
| Position cache TTL / stale threshold | 50 / 250 ms |
| Status acquisition / publication period | 500 / 500 ms |
| Status cache TTL / stale threshold | 250 / 1500 ms |
| Health publication period | 1000 ms |
| Operation monitor period | 500 ms |
| Operation retention | 86400 s / 1000 records |
| Log level | INFO |

Read the current revision before a partial update, for example:

```sh
revision=$(curl --fail-with-body -sS "$base/configuration" |
  python3 -c 'import json,sys; print(json.load(sys.stdin)["configuration_revision"])') &&
curl --fail-with-body -sS -X PATCH "$base/configuration" \
  -H 'Content-Type: application/json' \
  -d "{\"configuration_revision\":$revision,\"log_level\":\"DEBUG\"}"
```

A stale revision returns 409 without applying changes. Invalid or null
values are rejected; unchanged policy does not increment the revision.
Effective changes persist across Device restart. Restore INFO after
diagnosis using the same revision-aware procedure.

| Core NATS subject for this example | Content |
| --- | --- |
| `state.mount.antenna.position` | Coherent position observation |
| `state.mount.antenna.status` | General and movement evidence, tracking |
| `health.mount.antenna` | Passive health |
| `operations.mount.antenna` | Retained operation transitions |
| `configuration.mount.antenna` | Effective public configuration changes |

Messages are JSON with top-level device_name, category, session_id,
schema_version ("1"), sequence and published_at; state includes
configuration_revision and observation evidence. The counters are
per subject and Device session. Acquisition and publication have
independent periods; repeated observations can legitimately carry the
same acquired_at and received_at, even while sequence increases. Adding
subscribers does not cause more hardware reads. Core NATS is best
effort, not durable: a flush is broker transport evidence, not evidence
of every subscriber receiving a message. A disconnect stops sends,
not acquisition or permitted HTTP commands; missed state and events
are not replayed. Sequence gaps reveal some losses but absence of a
gap does not prove continuous availability.

For diagnosis, distinguish Device readiness, hardware health/connectivity,
broker connectivity, registry logs and position quality. Ready does
not guarantee every command will succeed: identity/profile or boot
revalidation and transport write readiness can fail even when a read
path works. Read failures can invalidate a particular observation
without proving a persistent hardware fault. Position sampling continues
independently of the operation monitor; status and motion reconciliation
may lag position. HTTP errors include a category, code, timestamp and
correlation ID; inspect structured Device/session/operation logs rather
than assuming a transport failure is a physical fault. This trusted
local simulator setup does not enforce exclusive hardware ownership
across processes and adds no astronomical tracking, parking,
orchestration, durable telemetry or physical verification.

## Local nominal 20 Hz acceptance — 2026-12-21

Run from a development checkout after preparing the environment with
`bash install.sh --dev`. Require the actual `nats-server` executable
and the Python `nats-py` and Uvicorn dependencies. The standalone tool
starts and cleans up its own real broker, TCP simulator, HTTP Device
and independent subscriber connections:

```sh
PYTHONPATH=src:systems/dummy/src .venv/bin/python systems/dummy/tools/measure_mount_device.py
```

Keep the raw JSON, including the environment, source and tool revisions,
all distributions, failures and final passed flag. The process exits
nonzero on failure or missing prerequisites. A hardware-only polling
test is not equivalent to this end-to-end measurement.

### Evidence and method

The maintainer ran the corrected tool at 14:21:08–14:21:32 UTC on
2026-12-21, using Python 3.12.12, Linux 6.8.0-139-generic x86_64
(glibc 2.39), 20 logical CPUs, NATS server 2.10.7, nats-py 2.17.0
and Uvicorn 0.54.0. Load averages (1/5/15 min) were
0.878/0.799/0.586 before and 1.100/0.863/0.614 after. One Python
process hosted real TCP simulator, MountState, Uvicorn and subscriber
connections; a separate owned broker process used IPv4 loopback.
The event loop was not in debug mode. Local monotonic observations
measure intervals and latency; system UTC supplies hardware acquisition
and Device receipt/publication timestamps. No cross-host clock claim.

- Source at invocation: `c02b941df895876198a16a942afdfbbe68daf510`
  with the four scheduler/measurement correction files modified or new.
- The corrected four-file change was subsequently committed as
  [8812046bd7eec5f72c0477395bc35d459bb210ef](https://github.com/marco-buttu/synqaro/commit/8812046bd7eec5f72c0477395bc35d459bb210ef);
  its verified tree is `2733d20d9adbb02c12a44e0862c907c0d373cc9c`.
- Tool SHA-256:
  `2fb3d68102d411d7b7bb1e5398391ab8b233dc2abecf0f2f5ae09557b583c24c`.
- Raw corrected output supplied by the maintainer (retained as the local
  verification record, to be attached to the issue or PR):
  SHA-256 `f1d2b56c8447a1ccf59ee6a687db6479c54fcccae4616b454844a18aee3efdc7`.

The previous real measurement exposed accumulated publication scheduling
drift (98, 98, 99, 98 dispatches in the fixed five-second windows;
effective dispatch rates 19.584314, 19.553819, 19.608282, 19.587677 Hz).
That nominal gate did not pass. With separate maintainer approval,
the shared publisher now advances periodic deadlines from due slots,
skipping overdue slots rather than bursting catch-up sends. The
corrected measurement anchors the reference independently to observed
scheduler deadlines, counts actual calls and deliveries, and retains
the original failed evidence. Acceptance requires 100 distinct due
slots in each fixed 50-ms schedule, 100 actual publish calls in its
fixed reference window and matching real deliveries, not merely
eventually receiving 100 messages.

### Nominal results

Each condition used 100 acquisition and 100 publication slots
(5 seconds nominal), excluding bootstrap and explicit fresh reads.
All four conditions passed. Both axes remained coherent; the moving
windows each observed 12 samples after elevation reached its target,
while azimuth continued to move. The one/two-subscriber comparisons
both passed: each uses exactly 100 wire requests for 100 acquisition
slots, irrespective of subscriber count.

| Condition | Subscribers | Acquisition Hz | Dispatch Hz | Actual publish-call Hz | Span of 100 dispatches (s) | Distinct published observations | Repeats |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| idle | 1 | 19.999510 | 19.999285 | 19.998992 | 4.950177 | 100 | 0 |
| idle | 2 | 20.003689 | 20.002160 | 20.002142 | 4.949465 | 100 | 0 |
| moving | 1 | 20.002714 | 20.001022 | 20.000774 | 4.949747 | 99 | 1 |
| moving | 2 | 20.001859 | 20.002016 | 20.002080 | 4.949501 | 99 | 1 |

For every row: acquisition scheduled/observed/attempted slots, attempted
and transmitted requests, responses, validated samples and distinct
hardware timestamps were all 100; publication scheduled/observed slots,
dispatches within window, actual calls within window and confirmed
flushes were all 100. Each independent subscriber received 100 valid
messages from nominal dispatches within the window. Unanswered requests,
missed acquisition/publication slots, duplicate publication slots,
missed intervals, subscriber sequence gaps and duplicate sequences were
all zero. Invalid, stale and unavailable counts were zero. The two
moving conditions each published one legitimate repeat (99 distinct
hardware timestamps); no timestamps were fabricated.

All timing distributions below are in milliseconds, expressed as
min / median / nearest-rank p95 / max. I1/I2 are idle with one/two
subscribers, M1/M2 are moving with one/two subscribers.

| Acquisition metric | I1 | I2 | M1 | M2 |
| --- | --- | --- | --- | --- |
| Wire TX to RX | 0.381 / 1.331 / 2.589 / 3.926 | 0.206 / 0.838 / 2.035 / 3.601 | 0.364 / 2.444 / 3.293 / 4.401 | 0.364 / 2.110 / 3.293 / 3.808 |
| Request to validated response | 0.945 / 2.181 / 4.053 / 5.561 | 0.447 / 1.344 / 3.141 / 5.079 | 0.872 / 3.772 / 4.711 / 5.806 | 0.751 / 3.331 / 5.016 / 5.585 |
| Due slot to send lateness | 0.386 / 1.119 / 1.756 / 6.475 | 0.359 / 1.081 / 1.760 / 7.143 | 0.282 / 1.358 / 3.336 / 9.888 | 0.339 / 1.198 / 5.165 / 9.835 |
| Wire interval | 44.953 / 49.921 / 51.016 / 55.402 | 43.429 / 49.981 / 50.925 / 55.349 | 41.644 / 49.983 / 53.099 / 58.163 | 40.929 / 50.023 / 55.444 / 58.947 |
| Absolute wire interval jitter | 0.027 / 0.392 / 1.245 / 5.402 | 0.006 / 0.416 / 1.359 / 6.571 | 0.000 / 0.501 / 6.097 / 8.356 | 0.004 / 0.452 / 6.682 / 9.071 |
| Hardware sample interval | 46.307 / 49.837 / 51.768 / 54.201 | 44.333 / 49.917 / 51.305 / 53.088 | 42.473 / 50.019 / 52.966 / 57.306 | 41.666 / 50.149 / 53.552 / 57.174 |
| Validated observation interval | 47.128 / 49.954 / 52.274 / 53.203 | 45.294 / 49.876 / 51.882 / 53.871 | 43.049 / 49.990 / 53.238 / 56.671 | 42.097 / 50.168 / 52.641 / 55.997 |

| Publication metric | I1 | I2 | M1 | M2 |
| --- | --- | --- | --- | --- |
| Dispatch lateness | 0.125 / 0.547 / 1.255 / 2.274 | 0.150 / 0.600 / 1.581 / 1.785 | 0.198 / 0.994 / 1.934 / 3.172 | 0.139 / 0.807 / 1.627 / 2.670 |
| Dispatch interval | 48.253 / 49.987 / 50.726 / 51.097 | 48.416 / 49.957 / 50.678 / 51.153 | 47.750 / 49.972 / 51.339 / 51.859 | 47.713 / 50.018 / 51.037 / 51.701 |
| Absolute dispatch interval jitter | 0.000 / 0.284 / 1.035 / 1.747 | 0.004 / 0.289 / 1.078 / 1.584 | 0.004 / 0.353 / 1.524 / 2.250 | 0.000 / 0.256 / 1.213 / 2.287 |
| Dispatch interval minus period | -1.747 / -0.013 / 0.726 / 1.097 | -1.584 / -0.043 / 0.678 / 1.153 | -2.250 / -0.028 / 1.339 / 1.859 | -2.287 / 0.018 / 1.037 / 1.701 |
| Acquisition to publication | 44.462 / 48.553 / 49.884 / 50.136 | 43.585 / 48.902 / 49.874 / 50.538 | 0.112 / 47.259 / 49.627 / 50.202 | 0.104 / 47.511 / 49.666 / 50.850 |
| Actual publish-call interval | 48.213 / 49.988 / 50.823 / 51.130 | 48.421 / 49.958 / 50.730 / 51.130 | 47.635 / 49.968 / 51.459 / 51.913 | 47.612 / 50.012 / 51.059 / 51.726 |
| Absolute publish-call interval jitter | 0.000 / 0.318 / 1.032 / 1.787 | 0.007 / 0.295 / 1.130 / 1.579 | 0.002 / 0.387 / 1.567 / 2.365 | 0.009 / 0.304 / 1.292 / 2.388 |

| Condition | Subscriber | Publish to receipt | Acquisition to receipt | Receipt interval | Absolute receipt jitter | Receipt Hz |
| --- | ---: | --- | --- | --- | --- | ---: |
| idle/1 | 1 | 0.288 / 0.770 / 1.672 / 2.315 | 45.812 / 49.320 / 50.938 / 51.281 | 47.269 / 49.993 / 51.457 / 52.059 | 0.007 / 0.526 / 1.776 / 2.731 | 19.998802 |
| idle/2 | 1 | 0.341 / 0.567 / 1.624 / 2.513 | 44.510 / 49.505 / 50.581 / 52.530 | 47.780 / 49.952 / 51.103 / 52.685 | 0.006 / 0.401 / 1.963 / 2.685 | 20.002594 |
| idle/2 | 2 | 0.283 / 0.526 / 1.446 / 2.495 | 44.446 / 49.397 / 50.455 / 52.512 | 47.884 / 49.952 / 51.149 / 52.695 | 0.007 / 0.396 / 1.898 / 2.695 | 20.002622 |
| moving/1 | 1 | 0.184 / 1.390 / 2.088 / 2.796 | 0.297 / 48.722 / 50.977 / 52.170 | 46.716 / 50.023 / 52.101 / 52.808 | 0.023 / 0.660 / 2.513 / 3.284 | 19.997854 |
| moving/2 | 1 | 0.281 / 1.361 / 1.939 / 2.561 | 0.385 / 48.971 / 50.829 / 52.788 | 46.173 / 49.999 / 51.354 / 53.080 | 0.001 / 0.643 / 1.673 / 3.827 | 20.002667 |
| moving/2 | 2 | 0.230 / 1.257 / 1.905 / 2.544 | 0.334 / 48.893 / 50.789 / 52.773 | 46.112 / 50.029 / 51.406 / 53.096 | 0.029 / 0.616 / 1.664 / 3.888 | 20.002901 |

### Broker outage and restart

The separate outage/restart scenario also passed. While the broker
was offline, 10 position wire requests were observed and an explicit
move completed successfully. The first sequence after broker recovery
was 3, after sequence 2 before the outage, with no observed sequence
gap and no replay of offline events. The same Device session resumed.
After Device restart a new session started at sequence 1, with the
first valid sample at sequence 2; the hardware boot was unchanged,
the previous operation was absent, and configuration revision 2
persisted. These observations are not a durable-delivery guarantee.

### Verification scope and remaining gate

In the agent checkout the exact inventory example was accepted by
the simulator CLI and the Device CLI created the expected private
file at mode 0600; the run command help confirms the registry flags.
The installed supervisor cannot be fully exercised in that sandbox.
The prior Task 4 installed/lifecycle verification and the focused
post-correction regression passed as reported by the maintainer;
the corrected real NATS output above independently records a passing
measurement, not a pytest summary.

The agent's independent correction checks yielded 17 focused timing
tests passed; expanded publication/process coverage yielded 27 passed
and 5 skipped (real NATS executable absent there). The full sandbox
suite yielded 1,152 passed, 118 failed, 19 errors, 9 skipped, one
warning and 574 subtests passed. All 131 unique failed/error nodes
matched the Task 4 sandbox baseline, including environment-dependent
prerequisites; this is not a passing full regression. The diagnostic
run using a substituted broker is not real NATS acceptance evidence.

Final framework, Dummy and actual installed regression on the
maintainer host remain a gate at the time of writing. From the root,
with real NATS and Google Chrome (required by AGENTS.md) available:

```sh
.venv/bin/pytest -ra tests
.venv/bin/pytest -ra systems/dummy/tests
SYNQARO_REAL_INSTALL_TEST=1 .venv/bin/pytest -ra
git diff --check
```

Record the actual results and any skipped/unavailable prerequisites
in the issue/PR verification record. Do not count unrun or skipped
required checks as passing. The above nominal measurements describe
only one local simulator workload and documented conditions, not
production capacity, multi-host performance, worst-case deadlines
or physical motion safety.
