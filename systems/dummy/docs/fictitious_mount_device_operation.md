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
schema_version, sequence and published_at. State uses schema `"2"`
with `configuration_revision` and `data`. Read the coherent position
from `data.value.azimuth` and `data.value.elevation`. For status, use
`data.general`, `data.move` and `data.tracking`. Health, operations and
configuration use schema `"1"`. The counters are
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

## Local nominal 20 Hz acceptance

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

### Schema 2 measurement

Each five-second window requires 100 scheduled acquisitions and 100
publication calls on distinct 50 ms deadlines. Check actual deliveries
against the transmitted bytes, session and sequence. Adding a second
subscriber must leave the number of hardware requests unchanged.

The maintainer ran the [schema 2 implementation](https://github.com/marco-buttu/synqaro/commit/8a681569ec4a7adb95da15e9de788b2a0557a472)
before commit on 2026-12-30 at 07:33:11 UTC. The local simulator used
Linux 6.8.0-139, Python 3.12.12, nats-server 2.10.7, nats-py 2.17.0
and Uvicorn 0.54.0. Latencies use the local monotonic clock from
publication to subscriber receipt. For two subscribers, each latency
column gives the higher of the two reported values.

| Motion | Subscribers | Hardware requests | Calls | Received per subscriber | p95 (ms) | Max (ms) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Idle | 1 | 100 | 100 | 100 | 1.820 | 2.344 |
| Idle | 2 | 100 | 100 | 100 | 2.306 | 3.146 |
| Moving | 1 | 100 | 100 | 100 | 1.509 | 2.111 |
| Moving | 2 | 100 | 100 | 100 | 1.951 | 3.065 |

All four cases passed with 100 validated samples each, zero missing
sequences and zero duplicates. During the broker outage the Device
continued polling and completed a move. Recovery preserved the session
without replay. A Device restart began a new session at sequence 1
and retained configuration revision 2.

The Cloud runs missed deadlines even with a single subscriber. The
local result applies to this simulator and host. It establishes no
hard real-time, multi-host or physical safety guarantee.
