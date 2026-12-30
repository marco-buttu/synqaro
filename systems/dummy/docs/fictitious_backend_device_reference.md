# Fictitious backend Device: operation and configuration

This is the operator guide for the simulator-only backend Device (issue #49).
The [approved design](fictitious_backend_device_design.md) and
[hardware contract 0.2](../contracts/models/fictitious_backend.yaml) define its
scope. See the [implementation and verification record](fictitious_backend_device_implementation.md)
and [final review](fictitious_backend_device_verification.md) for evidence and
outstanding acceptance checks. The [hardware guide](fictitious_backend_reference.md)
is for independent simulator verification and direct diagnostics, not normal
Device operation.

## Install and start

Follow the [installation guide](../../../docs/control_system_installation.md).
From the repository root on Linux with Python 3.12 or later, for a fresh install:

```sh
bash install.sh
synqaro install ./systems/dummy
simquaro list
```

If already installed, stop affected processes and follow the replacement
procedure in that guide; do not install over an associated environment. New
inventories include `receiver-a` and `backend-a`. Older saved inventories are
preserved; add a backend explicitly as described in the hardware guide. If using
a custom inventory, pass the same `--config PATH` before each relevant command.

In one terminal start the simulator:

```sh
simquaro start backend-a
```

In another terminal provision a logical Device once and start it:

```sh
synqaro device init spectrometer-a --target backend-a --http-port 8080
synqaro device run spectrometer-a
```

Provisioning creates a private configuration file, not a simulator or hardware
setting. Use an unused HTTP port for each Device. Run the Device and simulator
independently in the foreground. No automatic orchestration, broker startup,
physical hardware support or backend-specific GUI is introduced. Stop the Device
with Ctrl+C or SIGTERM; stop the simulator separately with Ctrl+C or
`simquaro stop backend-a`. Stopping the Device does not stop an acquisition.
During normal operation the Device alone owns the hardware control plane. Do not
use the direct console or control client concurrently to modify the hardware.
Scientific consumers use the separate read-only data plane.

If live publication is desired, run a separately provisioned Core NATS broker
at the configured URL (default `nats://127.0.0.1:4222`). For an isolated local
example with `nats-server` installed, run `nats-server -a 127.0.0.1 -p 4222` in
a separate terminal if that port is free. No broker is necessary for HTTP or
hardware acquisition. These examples use a trusted local test network; the
Device does not implement production authentication, authorization enforcement
or TLS. Do not expose the service or simulator ports on untrusted networks.

## HTTP interface

Use `http://127.0.0.1:8080/docs` for interactive OpenAPI documentation, or
`/openapi.json` for the generated schema. The examples require curl and uuidgen.
Use fresh operation IDs for each new intended modifying request.

```sh
base=http://127.0.0.1:8080
curl -fsS "$base/description"
curl -fsS "$base/health"
curl -fsS "$base/state"
curl -fsS "$base/bandwidth?fresh=true"
```

`/description`, `/health`, `/state`, `/configuration` and retained operation
queries are passive. A property GET may acquire fresh evidence; `fresh=true`
bypasses reuse. A valid or stale observation retains its original value and
receipt time; invalid or unavailable observations have null values and diagnostic
evidence. The control contract has no timestamped property reads, so their
`acquired_at` is null. Groups are not atomic hardware snapshots. Health separates
process status/readiness, hardware health/connection and broker connection.
A degraded process can be ready without NATS. A ready process can still reject
individual commands based on verified hardware preconditions.

| Property | HTTP methods | Public value |
| --- | --- | --- |
| `bandwidth` | GET, PUT | Integer 100–1000 MHz in steps of 100 |
| `channels` | GET, PUT | Integer 128, 256, 512, 1024, 2048 or 4096 |
| `integration_time` | GET, PUT | Integer 100–10000 ms |
| `spectral_resolution` | GET | Nominal channel width in MHz |
| `spectra_produced`, `spectra_evicted` | GET | Per-boot counts |
| `buffer_occupancy`, `data_clients` | GET | Counts (0–100 and 0–4 respectively) |
| `acquisition_id` | GET | Current hardware UUID when available |

Set one property at a time while idle. Inputs are exact integers, not rounded
or implicitly converted. The hardware remains authoritative; a successful PUT
returns a verified operation result. Separate writes are not a transaction.

```sh
curl -fsS -X PUT "$base/channels" -H 'Content-Type: application/json' \
  -d "{\"operation_id\":\"$(uuidgen)\",\"value\":128}"
curl -fsS -X PUT "$base/integration_time" -H 'Content-Type: application/json' \
  -d "{\"operation_id\":\"$(uuidgen)\",\"value\":100}"
```

Start a single spectrum or a continuous acquisition:

```sh
operation_id=$(uuidgen)
curl -fsS -X POST "$base/acquire_continuous" -H 'Content-Type: application/json' \
  -d "{\"operation_id\":\"$operation_id\"}"
curl -fsS "$base/operations/$operation_id"
```

Use `/acquire_single` instead for one complete spectrum. HTTP 202 means admitted,
not successful. The retained operation reports `accepted`, `running`,
`cancelling`, `succeeded`, `failed`, `cancelled` or `unknown`. Single progress
is a percentage; continuous progress is a count with no total duration deadline.
The hardware-generated acquisition ID and boot ID are distinct from the client
operation ID and the Device process session ID.

For a retained cancellable acquisition, request cancellation with its operation
ID (not the hardware acquisition ID):

```sh
curl -sS -X POST "$base/operations/$operation_id/cancel"
curl -fsS "$base/operations/$operation_id"
```

202 indicates accepted or pending cancellation; 200 indicates already verified
cancelled; 409 indicates incompatible/completed non-cancelled work; 404 means no
retained record. Unverifiable cancellation can return 503. A natural completion
or execution failure can win a cancellation race. A stop timeout is nonterminal.
Do not repeat a modifying command merely because its result is unknown. Inspect
the retained record, `cessation_verified`, health, state and diagnostic evidence.
No command is automatically replayed, and a later matching setting is not proof
that a lost write succeeded. Operations are retained in memory only; an expired
or previous-process ID is not proof of non-execution.

### Maintenance and recovery

An acquisition can survive Device shutdown. After restart, inspect fresh
`/state` status, `/acquisition_id?fresh=true` and `/health`. For an active,
untracked acquisition only, submit a new stop request containing the expected
hardware boot and acquisition IDs and a new client operation ID. Substitute
actual values obtained from current evidence; do not reuse an old identity:

```sh
curl -fsS -X POST "$base/stop_acquisition" -H 'Content-Type: application/json' \
  -d "{\"operation_id\":\"$(uuidgen)\",\"boot_id\":\"$boot_id\",\"acquisition_id\":\"$acquisition_id\"}"
```

Set `boot_id` and `acquisition_id` to the verified current values before running
this example. Tracked acquisitions must use their retained cancellation route.
A successful stop request means verified cessation of the specified acquisition;
its result preserves the actual acquisition outcome, which may be natural
success, failure or cancellation. Conflicting work remains blocked until the
approved cessation/recovery conditions are established.

Explicit hardware reboot is permitted only while idle or under `STOP_TIMEOUT`:

```sh
operation_id=$(uuidgen)
curl -fsS -X POST "$base/reboot" -H 'Content-Type: application/json' \
  -d "{\"operation_id\":\"$operation_id\"}"
curl -fsS "$base/operations/$operation_id"
```

Reboot resets the simulator settings, spectrum ring and counters and changes
its boot ID. The Device process session does not change. Recovery revalidates
control identity and effective settings; the Device does not restore previous
hardware settings or restart acquisition. If no attributable acknowledgement is
available, a changed boot alone cannot establish the outcome of the request.
A missing or unresolved result may require explicit maintenance investigation.

## Independent scientific consumer

Obtain the current validated endpoint from the Device:

```sh
curl -fsS "$base/data_endpoint"
```

Example using the installed Python interpreter (which must have Dummy installed).
No direct hardware control client or Device data proxy is needed:

```python
import asyncio
import json
from urllib.request import urlopen

from synqaro_dummy.hardware.fictitious_backend.data_client import DataSubscription


async def main():
    with urlopen("http://127.0.0.1:8080/data_endpoint", timeout=5) as response:
        endpoint = json.load(response)
    subscription = DataSubscription(
        endpoint["host"], endpoint["port"],
        expected_hardware_id=endpoint["hardware_id"],
        expected_boot_id=endpoint["boot_id"], mode="earliest",
    )
    try:
        while True:
            sample = await subscription.receive()
            print(sample)
    finally:
        subscription.close()


asyncio.run(main())
```

`earliest` can return retained spectra from prior acquisitions; correlate each
spectrum's acquisition ID with the operation result and boot ID. A consumer can
also choose `live` or an explicit boot/sequence `resume` as defined by SQDP.
No subscription starts acquisition. A consumer can continue across Device or
broker outages and recover its own data connection without control-plane access.
A hardware reboot invalidates the old boot's subscription; new discovery is
required. Handle gap messages explicitly; no complete delivery guarantee is
provided. The Device uses no data slot and does not transport spectra.

## Device policy and NATS

The default configuration is `~/.config/synqaro/devices/spectrometer-a.json`
(or under the absolute `XDG_CONFIG_HOME`), created with mode 0600. `--device-config
PATH` selects an alternative. Private fields include logical target, HTTP bind
address/port and `nats_url`; set restart-only fields with the Device stopped.
The file has a revision and hash; a valid manual edit is detected at the next
start. Invalid or incompatible files are rejected, not automatically converted.
Never edit a configuration concurrently with its running Device. Ordinary
uninstallation preserves the inventory and Device configuration.

Use `GET /configuration` to obtain the effective public policy and revision.
For example, if the current revision is 1:

```sh
curl -fsS -X PATCH "$base/configuration" -H 'Content-Type: application/json' \
  -d '{"configuration_revision":1,"settings":{"publication_period_ms":500}}'
```

Use the actual current revision; a stale revision is rejected. Policy updates
are validated and saved atomically. No-op updates do not increment the revision
or emit an event. Hot fields include separate timing for settings/status/
diagnostics, health publication, operation monitor and retention periods/count,
and log level. No hardware settings are part of Device policy. See the design
for defaults and `/openapi.json` for exact schemas.

| Subject for `spectrometer-a` | Contents |
| --- | --- |
| `state.backend.spectrometer-a.settings` | Independent setting observations |
| `state.backend.spectrometer-a.status` | General status and acquisition identity |
| `state.backend.spectrometer-a.diagnostics` | Independent diagnostic observations |
| `health.backend.spectrometer-a` | Periodic and changed health |
| `operations.backend.spectrometer-a` | Meaningful operation changes |
| `configuration.backend.spectrometer-a` | Effective policy changes |

Each subject has its own sequence within the Device session. State uses
schema `"2"`. For settings, read `data.bandwidth.value` and its individual
`data.bandwidth.quality` and `data.bandwidth.received_at`. The configuration
revision remains at the root. Other subjects use schema `"1"`.
Reconnect resumes current state, not an offline backlog. Core NATS delivery is
best effort and not durable. Use HTTP to query authoritative current observations,
retained operations and effective configuration after gaps. The broker URL and
private configuration are not published. Logs are structured JSON on stdout.
No scientific data is published on NATS by the Device.
