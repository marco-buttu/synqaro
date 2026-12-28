# Fictitious Gaia receiver Device — operation and integration reference

Issue [#70](https://github.com/marco-buttu/synqaro/issues/70) implements the
[approved Device design](fictitious_gaia_receiver_device_design.md) over the
[Gaia-inspired UDP protocol](fictitious_gaia_receiver_protocol.md) from #68.
Use only an independently owned fictitious simulator on trusted IPv4
loopback. This is not a physical Gaia controller or a verified hardware
safety mechanism. The upstream simulator inspired the protocol; exact
physical-board interoperability is not a goal.

The Device owns the typed hardware client, not the simulator process.
Applications use the same [Device public interface](../../../docs/device_public_interface.md)
and [Device registry](../../../docs/device_registry.md) as the other Dummy
Devices. The specific resources and their typed values are discovered
through OpenAPI.

## 1. Provision and run

From a complete development checkout on Linux with Python 3.12 or later,
prepare the environment using `bash install.sh --dev`. Use
`PYTHONPATH=src:systems/dummy/src` from the repository root for source
invocations, or the appropriate environment with Dummy installed.
The source-environment operation was verified; a real pip/venv installation
was not part of the issue acceptance run.

Launch the simulator independently in a terminal:

```sh
PYTHONPATH=src:systems/dummy/src .venv/bin/python -m synqaro_dummy.hardware.fictitious_gaia_receiver --host 127.0.0.1 --port 0
```

It reports its actual UDP port as `Listening on 127.0.0.1:<port>`.
Keep it running. Choose a distinct unused TCP port for the Device.
For a longer-lived instance, in a second terminal set the following
variables to your own newly created private directory, the actual
simulator port and a dedicated available HTTP port. Do not use an existing
configuration or someone else's endpoint.

```sh
export PYTHONPATH=src:systems/dummy/src
private_dir=$(mktemp -d)
# Set udp_port to the port reported by the owned simulator.
# Set http_port to an available TCP port on 127.0.0.1.
: "${udp_port:?Set the simulator UDP port}" "${http_port:?Set the Device HTTP port}"
config="$private_dir/device.json"
.venv/bin/python -m synqaro_dummy.devices.gaia_receiver init gaia-a \
  --udp-host 127.0.0.1 --udp-port "$udp_port" --http-port "$http_port" \
  --device-config "$config"
```

The foreground command syntax is
`python -m synqaro_dummy.devices.gaia_receiver run gaia-a --device-config PATH`.
Before running, set the private file's `nats_url` offline to the
intended test broker, or an unused, isolated local TCP endpoint for an
offline experiment. The default is `nats://127.0.0.1:4222`; do not
unintentionally publish to an existing broker. An example with explicit
ports, offline configuration and cleanup follows below.

The Device accepts only literal IPv4 loopback UDP and HTTP addresses,
explicit UDP port 1–65535, and a lifetime configuration lock. `init`
creates a new file exclusively and sends no hardware or infrastructure
traffic. `run` does not create the file or start a simulator. The default
configuration path, if omitted, is
`$XDG_CONFIG_HOME/synqaro/devices/<name>.json` (or
`~/.config/synqaro/devices/<name>.json` when XDG_CONFIG_HOME is not
absolute). Use a private directory (0700 is recommended) and owner-only
regular file (0600). Names use lowercase ASCII letters, digits, hyphens
or underscores, 1–48 characters; `all` is reserved. Always use a
unique logical Device name for the installation.

A new process has a fresh session UUID; its `/description` identifies
`receiver`, `fictitious_gaia_receiver`, Device version `0.1.0`,
API version `1`, and `/openapi.json`. The listener can serve passive
HTTP requests before the peer responds. Wait for `device.ready=true`
and `hardware.connected=true` in `/health` before an operation.
These indicate observed valid identity/name interaction, not an
authenticated hardware identity or a guarantee of future reachability.
Stop the Device with Ctrl-C; shutdown does not stop the simulator.

## 2. Reproducible isolated example

The following complete example provisions a new instance using the
actual module commands, starts separate simulator and Device processes,
and checks the HTTP interface against the simulated hardware. The
simulator binds an ephemeral UDP port. The script reserves TCP ports for
the HTTP listener and an intentionally unavailable broker, then releases
only the HTTP reservation at launch. It uses a private, temporary
configuration and stops both processes on exit. No external services
or default broker are used. For this short example, acquisition periods
are set to ten minutes offline, to keep the interactive sequence clear
of ordinary scheduled acquisition. This is example policy, not a
recommended production sampling rate.

```python
# Isolated foreground example: run using the checkout environment.
import json
from contextlib import contextmanager
from pathlib import Path
import re
import select
import signal
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from uuid import UUID, uuid4

import httpx

SIMULATOR = "synqaro_dummy.hardware.fictitious_gaia_receiver"
DEVICE = "synqaro_dummy.devices.gaia_receiver"
GROUPS = ("drain_code", "gate_code", "enabled", "drain_current",
          "reference_voltage", "adc_temperature", "status")


@contextmanager
def foreground(args, *, output):
    with subprocess.Popen(args, stdout=output, stderr=subprocess.STDOUT,
                          text=True, stdin=subprocess.DEVNULL) as child:
        try:
            yield child
        finally:
            if child.poll() is None:
                child.send_signal(signal.SIGINT)
                try:
                    child.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait()
                    raise RuntimeError("Foreground process did not stop")
            assert child.returncode in (0, -signal.SIGINT), args


def get(http, path):
    response = http.get(path)
    response.raise_for_status()
    return response.json()


def read(http, path, expected):
    sample = get(http, path + "?fresh=true")
    assert sample["quality"] == "valid"
    assert sample["value"] == expected and type(sample["value"]) is type(expected)
    assert sample["acquired_at"] is None and sample["received_at"].endswith("Z")
    return sample


def write(http, path, value):
    operation_id = str(uuid4())
    body = {"operation_id": operation_id, "value": value}
    # An ambiguous or unsuccessful request is never retried by this example.
    response = http.put(path, json=body)
    response.raise_for_status()
    record = response.json()
    assert record["operation_id"] == operation_id and record["status"] == "succeeded"
    assert record["result"] == {"channel": 1, "value": value}
    assert record["cancellable"] is False
    assert get(http, "/operations/" + operation_id) == record
    return body, record


with TemporaryDirectory(prefix="gaia-demo-") as tmp, socket.socket() as broker, \
        socket.socket() as listener:
    root = Path(tmp)
    broker.bind(("127.0.0.1", 0))
    listener.bind(("127.0.0.1", 0))
    broker_port = broker.getsockname()[1]
    http_port = listener.getsockname()[1]
    origin = f"http://127.0.0.1:{http_port}"
    name = "gaia-demo-" + uuid4().hex[:8]
    config = root / "device.json"
    with foreground([sys.executable, "-m", SIMULATOR, "--host", "127.0.0.1",
                     "--port", "0"], output=subprocess.PIPE) as simulator:
        assert select.select([simulator.stdout], [], [], 8)[0], "Simulator not ready"
        line = simulator.stdout.readline()
        match = re.fullmatch(r"Listening on 127\.0\.0\.1:([0-9]+)\n", line)
        assert match, line
        udp_port = int(match[1])
        subprocess.run([sys.executable, "-m", DEVICE, "init", name,
                        "--udp-host", "127.0.0.1", "--udp-port", str(udp_port),
                        "--http-port", str(http_port), "--device-config", str(config)],
                       check=True, timeout=10)

        # Offline edit: preserve revision/hash metadata and the private file mode.
        settings = json.loads(config.read_text())
        settings["nats_url"] = f"nats://127.0.0.1:{broker_port}"
        for group in GROUPS:
            settings[group]["acquisition_period_ms"] = 600000
        config.write_text(json.dumps(settings, indent=2) + "\n")
        listener.close()
        with (root / "device.log").open("w+") as log:
            try:
                with foreground([sys.executable, "-m", DEVICE, "run", name,
                                 "--device-config", str(config)], output=log) as device, \
                        httpx.Client(base_url=origin, timeout=2, trust_env=False) as http:
                    deadline = time.monotonic() + 10
                    while time.monotonic() < deadline:
                        assert device.poll() is None, "Device exited"
                        try:
                            health = get(http, "/health")
                            if health["device"]["ready"] and health["hardware"]["connected"]:
                                break
                        except httpx.TransportError:
                            pass
                        time.sleep(.05)
                    else:
                        raise RuntimeError("Device not ready")
                    assert health["nats"]["status"] == "disconnected"
                    description = get(http, "/description")
                    assert (description["name"], description["category"],
                            description["hardware_model"], description["api_version"]) == (
                                name, "receiver", "fictitious_gaia_receiver", "1")
                    UUID(description["session_id"])
                    schema = get(http, description["openapi"])
                    assert "/channels/{channel}/drain_code" in schema["paths"]
                    for model, unit in (("CurrentObservation", "mA"),
                                        ("VoltageObservation", "V"),
                                        ("TemperatureObservation", "Cel")):
                        assert schema["components"]["schemas"][model]["properties"]["value"]["x-unit"] == unit

                    drain = "/channels/1/drain_code"
                    body, record = write(http, drain, 250)
                    assert record["name"] == "set_drain_code"
                    duplicate = http.put(drain, json=body)
                    assert duplicate.status_code == 409
                    assert duplicate.json()["error"]["code"] == "DUPLICATE_OPERATION_ID"
                    refused = http.post("/operations/" + body["operation_id"] + "/cancel")
                    assert refused.status_code == 409
                    assert refused.json()["error"]["code"] == "NOT_CANCELLABLE"
                    read(http, drain, 250)
                    read(http, "/channels/2/drain_code", 0)
                    write(http, "/channels/1/gate_code", 125)
                    read(http, "/channels/1/gate_code", 125)

                    for enabled, current in ((True, 25), (False, 0)):
                        write(http, "/channels/1/enabled", enabled)
                        read(http, "/channels/1/enabled", enabled)
                        read(http, "/channels/1/drain_current", current)
                    sample = read(http, drain, 250)
                    read(http, "/reference_voltage/1", 2.5)
                    read(http, "/reference_voltage/2", 5.0)
                    read(http, "/adc_temperature/1", 32)
                    read(http, "/adc_temperature/2", 34)
                    state = get(http, "/state")
                    assert state["drain_code"][0] == {"index": 1, **sample}
                    assert state["status"]["write_inhibited_channels"] == []

                    revision = get(http, "/configuration")["configuration_revision"]
                    response = http.patch("/configuration", json={
                        "configuration_revision": revision, "health_publication_period_ms": 750})
                    response.raise_for_status()
                    assert response.json()["configuration_revision"] == revision + 1
                    assert http.patch("/configuration", json={
                        "configuration_revision": revision,
                        "health_publication_period_ms": 900}).status_code == 409
                    print("Verified: identity, typed operations, readback, units and configuration revision.")
                    print("Drain code: 250; enable/current: true/25 mA then false/0 mA.")
                # The Device has stopped; its independently owned simulator has not.
                assert simulator.poll() is None
                assert device.poll() is not None
                with socket.socket() as released:
                    released.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                    released.bind(("127.0.0.1", http_port))
            except BaseException:
                log.seek(0)
                print(log.read()[-4000:], file=sys.stderr)
                raise
print("Foreground processes stopped; temporary configuration removed.")
```

Save the Python block as, for example, `gaia-demo.py` and execute it from
the repository root with
`PYTHONPATH=src:systems/dummy/src .venv/bin/python gaia-demo.py`.
Expected output is the three verification lines printed by the example.
The port numbers, timestamps, operation IDs and session UUID are
deliberately not fixed. The example uses HTTP rather than an internal
Device instance; complementary acceptance tests independently inspect
the UDP request and simulator state. A failing assertion is not a
reason to replay a write.

## 3. Read, command and interpret

All channel resources use canonical channel indices 1–10, board
resources indices 1–2. The available GET and PUT routes are:

| Resource | Read value | Write |
| --- | --- | --- |
| `/channels/{channel}/drain_code` | Raw integer code 0–1023, no unit | Same strict integer |
| `/channels/{channel}/gate_code` | Raw integer code 0–1023, no unit | Same strict integer |
| `/channels/{channel}/enabled` | Boolean | Strict JSON boolean |
| `/channels/{channel}/drain_current` | 0 or 25 mA (simulated) | No |
| `/reference_voltage/{index}` | Index 1 = 2.5 V; index 2 = 5 V | No |
| `/adc_temperature/{index}` | Index 1 = 32 Cel; index 2 = 34 Cel | No |

The UCUM `x-unit` values are `mA`, `V`, `Cel`. Codes are not
voltages. The simulated current depends on enable state, not a real
current measurement. No permissive coercion, clamping, rounding,
extra body fields, leading-zero path indices or generic wire-command
route. Unsupported receiver operations (frequency, calibrate, scan,
reboot, reset) are not exposed.

GET with `fresh=true` performs a fresh typed acquisition when admitted;
ordinary GET can reuse a valid sample within the cache TTL, otherwise
acquires. Read results contain `value`, `quality`, `acquired_at`,
`received_at` and `reason`. The hardware provides no acquisition
timestamp, so `acquired_at` is always null. Receipt time is UTC at
the Device, and age uses monotonic time. Stale observations preserve
the last verified value and timestamps; invalid and unavailable
observations have null value. No cached simulator defaults are
manufactured. A failed fresh read returns a non-success diagnostic,
not a successful null result; inspect passive state for invalidation.

PUT bodies have a client-generated UUID `operation_id` and a typed
`value`. Operation names are `set_drain_code`, `set_gate_code`,
`set_enabled`. A verified ACK yields `succeeded` and the applied
request parameters; this is not a new observation. Affected samples
are invalidated, including drain current on an enable/disable.
Read separately to observe current hardware state. A write ACK is
not permanent protection against a late independent datagram.

Only one write reservation is accepted at a time. An accepted write
can wait for one already-dispatched bounded read; subsequent busy
requests are rejected, not queued. A retained execution survives HTTP
caller cancellation. Lookup `GET /operations/{operation_id}` is
authoritative while a record exists. HTTP 200 for lookup does not
mean the operation succeeded. Known records cannot be cancelled
(`POST /operations/{operation_id}/cancel`: 409 NOT_CANCELLABLE);
unknown IDs return 404. A retained duplicate UUID is rejected
without a new hardware effect.

| Outcome | What to do |
| --- | --- |
| 200 `succeeded` for PUT | Inspect the result, and perform a fresh read if a current observation is needed. |
| 422 invalid input; 409 BUSY, duplicate, known fault or write inhibition; 503 not ready | Inspect the structured error and operation lookup. A pre-admission rejection does not create a new operation; a duplicate can refer to an existing record. |
| After admission: 409 known hardware fault; 502 failed/unknown; 500 internal failure | Inspect the returned operation record, including status, error, and write outcome. Never infer a successful write from HTTP connectivity. |
| HTTP response lost or caller timed out | Consult the original operation UUID and passive state; do not retry the modifying command or assume absence of a record proves no effect. |

Error responses carry category, code, message, timestamp, correlation
ID and safe details (including remote/wire metadata when available).
Successful typed calls do not expose a wire request ID or hardware
timestamp. The HTTP response provides `X-Correlation-ID`; operation
records and structured Device logs retain correlation evidence.

## 4. State, health and policy

`GET /state` is passive: four groups of ten indexed channel
observations, two groups of two indexed board observations and
`status`. It contains the Device session and configuration revision.
Identity and board name are individually validated observations.
Status exposes `current_fault_channels`, `last_known_fault_channels`,
`write_inhibited_channels`, and `unresolved_operation_ids`. Groups
are not coherent simultaneous hardware samples. `/description`,
`/health`, `/configuration`, operation lookup and OpenAPI are
also passive.

A verified responding peer is connected; hardware health is
`unknown` unless a current channel fault is observed (`fault`).
It is never certified healthy merely because no error has been
observed. Device readiness is independent of broker and registry
availability. Loss of the broker, peer, a known channel fault or
unknown write can degrade Device health; an internal fatal defect
is unhealthy. Readiness does not override individual channel
inhibitions or admission checks.

All seven timing groups default to 5000 ms acquisition, 1000 ms
publication, 500 ms cache TTL, 15000 ms stale age. Health publication
defaults to 1000 ms. These are Device policy, not hardware or
real-time guarantees. Polling is bounded and fair, skips missed
intervals and cannot perform an entire group atomically; publication
does not initiate hardware reads. A slow peer can produce stale
or unavailable observations. The default client timeout is 500 ms
(bound 1–60000 ms); use deliberately selected endpoints and bounded
timeouts.

GET `/configuration` exposes the effective timings, health cadence,
operation retention and revision, not the private hardware/infrastructure
addresses, credentials, hash, listener, or log settings. PATCH accepts
the current `configuration_revision` and partial timing-group fields
or health publication period. Periods are strict positive integers
up to one day in milliseconds; cache TTL permits zero (disable reuse).
A stale revision gives 409; invalid fields or explicit nulls give 422.
A no-op does not increment revision; a valid effective change is saved
atomically before activation. The script above demonstrates the
revision guard.

To change private settings, including the UDP endpoint, timeout, HTTP
listener, NATS URL, log level, or operation-retention policy, first
stop the Device. Preserve owner-only permissions, identity,
`configuration_revision` and `configuration_hash` in its JSON file;
the store validates and reconciles an effective offline change on
load. Do not edit a live file or use a configuration change to bypass
a write inhibition. Known completed operation records retain up to
86400 seconds/1000 records by default (configurable offline); active
and unresolved unknown records are retained regardless of those
bounds. The register is in memory.

## 5. Registry and live publication

For a longer-lived, separately provisioned `gaia-a` instance, use
the independent foreground registry and a dedicated Core NATS broker
on owned loopback ports. The registry inventory is not the simulator
manager inventory. Declare the Gaia logical identity in a registry
inventory file, e.g. `"$private_dir/declared.json"`:

```json
{"schema_version": 1, "devices": [
  {"name": "gaia-a", "category": "receiver",
   "hardware_model": "fictitious_gaia_receiver", "groups": ["science"]}
]}
```

With full Synqaro available, choose unused dedicated local TCP ports
for the following services (`registry_port`, `broker_port`).
In each separate terminal, set the relevant shell variables to the
same selected values and use the development environment/import path
(or the installed commands). Run the existing services:

```sh
nats-server -a 127.0.0.1 -p "$broker_port"
```

```sh
.venv/bin/python -m synqaro registry run --inventory "$private_dir/declared.json" \
  --host 127.0.0.1 --port "$registry_port"
```

While the Device is stopped, set its private `nats_url` to
`nats://127.0.0.1:<broker_port>` using the actual port. With the
original simulator still running and `config`, `http_port` and
`registry_port` set to the instance's actual values, launch:

```sh
.venv/bin/python -m synqaro_dummy.devices.gaia_receiver run gaia-a \
  --device-config "$config" \
  --registry-url "http://127.0.0.1:$registry_port" \
  --advertise-url "http://127.0.0.1:$http_port"
```

Both flags are required together, or omit both for standalone mode.
These are explicit deployment origins, not stored in the private file.
Registry registration waits for the actual listener's matching
description, not hardware or NATS readiness. For example, query the directory and the intended Device listener
with the selected ports:

```sh
curl -fsS "http://127.0.0.1:$registry_port/devices/gaia-a"
curl -fsS "http://127.0.0.1:$http_port/description"
curl -fsS "http://127.0.0.1:$http_port/health"
```

Verify declared
name, model, category, fresh lease, API version and actual
description/session before using the advertised HTTP endpoint;
follow the [registry caller verification procedure](../../../docs/device_registry.md#use-a-resolved-endpoint).
Commands and reads go directly to that Device, not via the registry.

Core NATS subjects:

| Subject | Content |
| --- | --- |
| `state.receiver.gaia-a.<group>` | One of the seven passive state groups, effective configuration revision |
| `health.receiver.gaia-a` | Current Device/hardware/broker health |
| `operations.receiver.gaia-a` | Accepted/running/terminal operation transitions |
| `configuration.receiver.gaia-a` | Effective configuration change notification |

Each message has `device_name`, `category`, `session_id`,
`schema_version` ("1"), `sequence` and `published_at`.
The state group observations retain the same index, quality and
timestamps as HTTP, even when published repeatedly. Sequence is
per subject in the Device session; gaps are possible, and it is not
a durable log. A client
can subscribe to `state.receiver.gaia-a.drain_code` on the dedicated
broker using nats-py, check the envelope against the resolved
description, and inspect `drain_code[0]` for channel 1. Do not
treat the receipt of an arbitrary message as proof of the intended
operation; compare the observation, session and sequence.

Publication is best-effort Core NATS, without replay or durability.
Disconnected events may be lost, and recovery publishes current
passive state/health. Broker availability does not gate HTTP writes
or hardware reads. Registry leases recover independently; a
registry outage does not stop hardware, HTTP or NATS. A graceful
Device stop releases its registration when the registry is available.
Neither service is owned or stopped by the Device. Actual broker
and registry recovery and shared discovery were verified in the
maintainer's process acceptance tests listed below.

## 6. Uncertain effects and simulator-only recovery

The UDP client correlates requests and replies; peer/identifier
mismatches are not successful replies. Transport loss or invalid
matching replies invalidate observations and readiness; identity
and board name must be validated again. A validated remote channel
fault (1100) invalidates that channel's samples and inhibits writes
until a fresh successful bias-channel read removes the observed
fault. Other channels remain available when their own preconditions
hold. Last-known fault evidence persists across a connection loss.

A valid ACK confirms execution at that instant. A known pre-send
failure or validated remote rejection can be recorded as failed
with no-effect evidence for that invocation. A timeout, socket
failure, invalid matching response or local close after possible
send **cannot** establish non-execution. The retained operation
becomes `unknown` (typically HTTP 502), with
`error.details.write_outcome` equal to `unknown`. Other modifying
commands on that channel are rejected with 409
`WRITE_OUTCOME_UNKNOWN` even if connectivity returns. Reads are
allowed once ready and cannot reuse cached observations on the
inhibited channel; a fresh value can be valid at that instant
without resolving the original operation. Unaffected channels
can still operate. There is no automatic replay, compensation,
operation cancellation or public latch clear.

An uncertain operation must not be resolved by checking whether
the readback equals the requested value: a delayed request may
execute after that observation. The simulator's bounded 1024-entry
duplicate FIFO is not exactly-once delivery or a permanent fence.
The Device operation register and inhibition are session-local;
an evicted completed ID or a restart does not provide duplicate
protection or durable quarantine.

For this **isolated fictitious simulator only**, if a new experiment
is required after an unknown write:

1. Retain the original operation ID, status and diagnostics while
   the old Device is available. Stop modifying the inhibited channel;
   do not resend or issue a compensating write.
2. Stop the old Device and isolate/stop the old simulator and any
   test fault route. Ensure old pending datagrams cannot reach the
   next owned simulator. Do not restart against the old endpoint.
3. Launch a new simulator at a distinct unused loopback address/port
   (verify its reported endpoint differs), with no route from
   retained old traffic. Provision a new private configuration or
   change the stopped Device's private endpoint offline.
4. Start a fresh Device session, verify its different session ID
   and actual peer/state using fresh reads. The old operation remains
   unattributable; the new experiment is not proof of cessation.

The operator procedure was exercised under isolated test-owned
endpoints; it is not a general network or hardware recovery guarantee.
Physical installations would require independently approved durable
interlocks or protocol fencing where needed.

## 7. Architectural findings

The integration required a model-local Device, not a new common
hardware adapter or a second control-system protocol. With the exact
Task-6 development head
[`35594def6c1de7670aa54888c7feb228e34a6d4a`](https://github.com/marco-buttu/synqaro/commit/35594def6c1de7670aa54888c7feb228e34a6d4a),
the diff against main
[`d0f363a015eb50e2a4af53e4272fe685c67b50fa`](https://github.com/marco-buttu/synqaro/commit/d0f363a015eb50e2a4af53e4272fe685c67b50fa)
contains seven commits and 19 added paths: design/plan, nine Device
modules, model-local test support and seven test modules. This guide
adds documentation only. No existing framework, shared protocol,
default-model Device, hardware simulator/client, manager, GUI,
dependency or packaging source was changed.

The model-specific package [gaia_receiver](../src/synqaro_dummy/devices/gaia_receiver/)
uses its already existing
[typed UDP client](../src/synqaro_dummy/hardware/fictitious_gaia_receiver/client.py).
Model-specific exchange, acquisition and operation policy live in
`state.py`, `observations.py` and `operations.py`; typed HTTP
routes in `api.py`; private settings and foreground composition in
`config.py` and `cli.py`. `publication.py` adapts indexed
passive snapshots to the existing shared
[DevicePublisher](../../../src/synqaro/device/publication.py);
[configuration storage](../../../src/synqaro/device/configuration.py),
[logging](../../../src/synqaro/device/logging.py) and
[Dummy registry composition](../src/synqaro_dummy/devices/discovery.py)
are reused without a transport-specific framework change.

The remaining operational limitation is the existing
[Dummy Device CLI](../src/synqaro_dummy/devices/cli.py), which selects
a managed simulator target from the default inventory and dispatches
only the three existing models. Dummy
[registration](../src/synqaro_dummy/registration.py) registers those
models; the existing simulator manager
[worker](../../../src/simquaro/worker.py) constructs
[HardwareServer](../../../src/simquaro/server.py), a TCP server.
The UDP simulator is deliberately not registered as a managed TCP
model. Use module-specific `init/run`, not
`synqaro device init/run` with a Gaia inventory target or
`simquaro start` for Gaia. Registry declarations are nevertheless
fully supported and are independent of that inventory.

The two Device processes coexist with different transport ownership,
independent operations and the same discovery/publication conventions.
The observed result supports retaining the existing framework and
model-local hardware libraries. A unified managed simulator lifecycle
or uniform invocation may become useful, but this issue establishes
neither its need nor a proposed shared implementation. A new
transport abstraction, manager extension, physical hardware safety
or further common interface change needs a separate evidence-based
proposal and approval.

## 8. Verification and reproducibility

Design revision 0.1 was approved by the maintainer on 2026-12-23
([approval](https://github.com/marco-buttu/synqaro/issues/70#issuecomment-7982660118)).
The [hardware contract](../contracts/models/fictitious_gaia_receiver.yaml)
and [hardware verification record](fictitious_gaia_receiver_verification.md)
from #68 remain unchanged; hardware validation and Device validation
are distinct. The
[implementation plan](../../../docs/superpowers/plans/2026-12-23-gaia-receiver-device.md)
defines the task acceptance gates.

The following trace refers to actual tests in `systems/dummy/tests/`.
Representative test names are given so a reviewer can locate the
specific evidence rather than infer coverage from the design.

| Approved design area | Verification |
| --- | --- |
| Sections 1–2, identity/composition/private endpoint and lifecycle | `test_gaia_device_configuration.py::ConfigurationTests::test_private_store_and_lifetime_lock`; `test_gaia_device_lifecycle.py` (identity/passive endpoints, wrong/unavailable peer, socket reopen, distinct session, init/run and cleanup). |
| Sections 3–4, typed routes, units, samples and fairness | `test_gaia_device_api.py`: `test_public_schema_and_passive_state`, `test_indexed_reads_and_writes`, `test_strict_input_no_effect`, `test_fresh_cache_and_stale_individually`, `test_scheduler_fairness_and_hot_policy`, `test_http_can_claim_between_overdue_polls`. Independent UDP and typed observation assertions. |
| Sections 5–6, operations, faults and uncertainty | `test_gaia_device_operations.py`: reservation, duplicate UUID, cancellation, ACK/unknown, record retention and caller disconnect. `test_gaia_device_faults.py`: `test_lost_request_vs_lost_response`, `test_delayed_request_after_fresh_read`, `test_wrong_peer_id_malformed_and_duplicate`, `test_socket_reopen_and_identity_revalidation`, `test_remote_channel_fault_isolation`, `test_close_and_cancellation_outcomes`, `test_fresh_isolated_recovery_session`. |
| Section 7, configuration and close | `test_gaia_device_configuration.py` (strict settings, private store, atomic patch/public filtering, quality/time); `test_gaia_device_lifecycle.py` (periodic loss/hot timing, long startup close, foreground cleanup); operation/fault tests for unsent/attempted write accounting. |
| Section 8, NATS and registration | `test_gaia_device_publication.py`: `test_state_group_payload_and_sequences`, `test_operation_config_and_health_publication`, `test_broker_loss_and_recovery`, independent cleanup, `test_registry_optional_and_unavailable`, `test_real_nats_during_registry_and_broker_outages`. |
| Section 9, standalone and mixed-process acceptance | `test_gaia_device_processes.py`: `test_standalone_gaia_process`, `test_standalone_gaia_process_with_nats`, `test_default_and_gaia_coexist`, `test_default_and_gaia_registry_outage`, `test_default_and_gaia_broker_outage`. Real foreground processes, independent UDP reads, common metadata, lease behavior, two different transports, service loss/recovery and resource release. |
| Section 9, hardware and default regression | `test_gaia_simulator.py`, `test_gaia_client.py`, `test_gaia_conformance.py`, the contract validator, `tests/test_contracts.py` and complete pytest suite. |
| Section 9, documentation | Runnable isolated example above, source/reference and scope review, evidence and explicit limits here. |

From a full prepared checkout the planned verification commands are:

```sh
.venv/bin/pytest -ra systems/dummy/tests/test_gaia_device_processes.py
.venv/bin/pytest -ra systems/dummy/tests/test_gaia_device_{configuration,lifecycle,api,operations,faults,publication,processes}.py
.venv/bin/pytest -ra systems/dummy/tests/test_gaia_device_{faults,processes}.py
.venv/bin/pytest -ra systems/dummy/tests/test_gaia_device_{faults,processes}.py
.venv/bin/pytest -ra systems/dummy/tests/test_gaia_{simulator,client,conformance}.py
.venv/bin/python tools/validate_contracts.py contracts/examples/indicator.yaml systems/dummy/contracts/models/*.yaml
.venv/bin/pytest -ra tests/test_contracts.py
.venv/bin/pytest -ra
```

The complete suite needs the installed browser prerequisite (Google
Chrome) and applicable managed development dependencies. The real
broker cases need `nats-server` and nats-py; without them the
specific real-NATS tests skip and are not verified.

Actual maintainer verification at Task 6 (Linux, Python 3.12.12 and
pytest 9.2.0 in the initial run): both standalone cases passed; three
mixed cases initially failed because the test directory was not
private under the maintainer's umask. The test-only correction
`gaia_root.mkdir(mode=0o700)` retained the configuration guard.
The maintainer confirmed all five new process tests passed and
completed the regression block above on the corrected source:

**1382 passed, 3 skipped, 1 warning in 344.11 s (0:05:44).**

The three skips were opt-in real pip/venv installation tests:

- `tests/synqaro/test_device_framework_only.py:43`
- `tests/test_installation.py:536`
- `systems/dummy/tests/test_backend_installation.py:224`

No real-NATS test was skipped in this full run. The warning text
and intermediate suite counts/timings were not supplied. The
assistant's earlier reconstructed Task-6 checkout yielded 88 passed,
five real-NATS skips (54.083 s); the repeated faults/process suites
each yielded 11 passed, four skips. Those runs did not substitute
for the full maintainer run.

For Task 7, the exact Python example in Section 2 was extracted and
executed three times on the reconstructed source environment
(Python 3.12.16, Linux 6.18.64/glibc 2.41, ResourceWarning treated as
an error). All three runs printed the stated verification lines and
completed cleanly. They used the actual simulator and Device module
commands, private instances and owned UDP/TCP endpoints. No broker
was started deliberately; the optional service-launch walkthrough
in Section 5 was not re-executed in this environment, which lacks
nats-server, nats-py and the complete managed CLI checkout. The
real-service verification remains the maintainer's Task-6 evidence,
not a new Task-7 real-service or installation claim. Independent
review matched all 19 existing branch blobs, the manager/CLI boundary,
the linked references and all 23 explicitly cited test method names.

No physical hardware, live instrument, real pip/venv installation,
real-time throughput, durable delivery, or physical safety guarantee
was established. A documentation-only update does not imply another
full regression run.
