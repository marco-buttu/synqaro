# Fictitious backend: operation and communication

The Dummy backend is a simulator-only single-input power spectrometer. Its
[approved hardware contract 0.2](../contracts/models/fictitious_backend.yaml)
and [SQDP v1 specification](fictitious_backend_data_protocol.md) define its
behavior. See the [implementation record](fictitious_backend_implementation.md)
and [verification matrix](fictitious_backend_conformance.md) for evidence and
limitations. This is a hardware-level guide, not a backend Device interface.
For normal operation through the Device, use the
[backend Device operator guide](fictitious_backend_device_reference.md).
Do not issue direct control requests concurrently with a running Device.
GUI evaluation is deferred to #54; the receiver frontend remains unchanged.

## Install and configure

Install Synqaro and Dummy as described in the
[installation guide](../../../docs/control_system_installation.md). From a fresh
checkout, on Linux with Python 3.12 or newer:

```sh
bash install.sh
synqaro install ./systems/dummy
```

If a system is already installed, follow the documented replacement procedure
rather than reinstalling over an associated environment. No NATS server or
browser is needed for these hardware examples. New Dummy inventories include
`receiver-a` (control port 9001) and `backend-a` (control port 9002, data
port 9003), on loopback.

Check the inventory and start the backend:

```sh
simquaro list
simquaro start backend-a
```

Keep the foreground terminal open. In another terminal use
`simquaro status backend-a` to inspect the worker. Stop it with Ctrl+C in the
foreground terminal or `simquaro stop backend-a`. Stopping the worker closes
both hardware listeners. Closing a client does not stop the worker or acquisition.

### Existing or custom inventories

Installation preserves existing inventories, including older receiver-only
files. If `backend-a` is missing, use `simquaro config show` to identify the
saved inventory path. Stop affected simulators and close the GUI before editing.
Back up the file, then append this object to its existing `instances` array
without removing or changing other entries:

```json
{
  "name": "backend-a",
  "model": "fictitious_backend",
  "kind": "simulator",
  "host": "127.0.0.1",
  "port": 9002,
  "backend": {
    "hardware_id": "example-backend-01",
    "data_port": 9003
  }
}
```

Use distinct free loopback ports and an unused instance name. The data endpoint
uses the control peer host and the advertised `data_port`. Both listeners must
start successfully before the worker is ready. The omitted firmware labels use
simulator defaults; they do not establish compatible physical firmware.
Run `simquaro config validate` and `simquaro list` after saving. The GUI's
model-specific configuration editor remains receiver-only; edit backend-specific
settings in the inventory file. Frontend evaluation remains in #54.

A separate custom inventory is also supported. If you choose one with
`--config PATH`, pass that same option before every CLI command. A custom
inventory does not isolate an existing runtime name.

## Control-plane operations

Open the diagnostic console:

```sh
simquaro console backend-a
```

Enter one request per line, using strictly increasing IDs per connection:

```text
#get <id=1>: name=configuration
#status <id=2>
#get <id=3>: name=bandwidth
#set <id=4>: name=channels, value=128
#set <id=5>: name=integration_time, value=100, unit=ms
#run <id=6>: name=acquire_single
#status <id=7>: name=acquire_single
```

The descriptor identifies the model and advertises limits, supported commands
and data port. A general status reports health, activity, fault codes and boot
identity. An `accepted` run response is not a successful terminal acquisition.
Poll named status using new IDs until the procedure succeeds or fails. Use
`acquire_continuous` for repeated spectra and `cancel` with the appropriate
procedure name to request cessation. Do not change settings during an active
acquisition. If cessation is not confirmed, the procedure remains nonterminal;
inspect status and resolve the fault before retrying. Reboot is explicit, subject
to the contract's preconditions; it resets settings, ring, counters and boot
identity, not a means of automatically recovering client connections.

| Writable setting | Allowed values | Default |
| --- | --- | --- |
| `bandwidth` | 100 to 1000 MHz in steps of 100 | 500 MHz |
| `channels` | 128, 256, 512, 1024, 2048, 4096 (no unit) | 1024 |
| `integration_time` | Integer 100 to 10000 ms | 1000 ms |

Read `spectral_resolution` for nominal bandwidth divided by channel count,
not physical resolving power. Read `spectra_produced`, `spectra_evicted`,
`buffer_occupancy` and `data_clients` for per-boot diagnostics; `acquisition_id`
is available only during an active acquisition. Spectra contain simulated
nonnegative binary32 power samples and immutable acquisition metadata; they
are not calibrated measurements. Acquisition continues independently of data
clients, retains at most 100 complete spectra, and does not replay missed
integration intervals to catch up. UTC timestamps are both null for an
integration whose clock trust is lost; monotonic timing still governs operation.

## Receive data with the model-specific library

The following example is for a freshly started, idle simulator using the
inventory above. If you change the control port or hardware identity, use the
matching values in the Python example. Do not also run the console acquisition
example in that boot.
It uses `earliest` so that the first spectrum can be received even if acquisition
completes before the lazy SQDP handshake. On a previously used simulator,
`earliest` can return old spectra; match acquisition and boot identities rather
than treating the first received spectrum as a new acquisition.

Save as `try_backend.py` and run with the **installed** interpreter (for the
default installation prefix; substitute your actual prefix if different):

```sh
"${XDG_DATA_HOME:-$HOME/.local/share}/synqaro/current/bin/python" -I try_backend.py
```

```python
import asyncio

from synqaro_dummy.hardware.fictitious_backend.client import BackendClient
from synqaro_dummy.hardware.fictitious_backend.data_client import ReceivedSpectrum
from synqaro_protocol.codec import NumericToken


async def main():
    async with asyncio.timeout(15):
        client = await BackendClient.connect(
            "127.0.0.1", 9002, expected_hardware_id="example-backend-01"
        )
        try:
            endpoint = await client.discover_data_endpoint()
            print("Data endpoint:", endpoint)
            for setting in (
                {"name": "channels", "value": NumericToken("128")},
                {"name": "integration_time", "value": NumericToken("100"), "unit": "ms"},
            ):
                reply = await client.request("set", setting)
                if reply.verb != "ok":
                    raise RuntimeError(reply)
            subscription = await client.subscribe(mode="earliest")
            accepted = await client.request("run", {"name": "acquire_single"})
            if accepted.verb != "accepted":
                raise RuntimeError(accepted)
            spectrum = await subscription.receive()
            if not isinstance(spectrum, ReceivedSpectrum):
                raise RuntimeError(f"Unexpected event in fresh boot: {spectrum}")
            while True:
                status = await client.request("status", {"name": "acquire_single"})
                if status.verb != "ok":
                    raise RuntimeError(status)
                if status.fields["state"] == "succeeded":
                    break
                if status.fields["state"] != "running":
                    raise RuntimeError(status)
                await asyncio.sleep(0.05)
            if (spectrum.boot_id != endpoint.boot_id
                    or spectrum.sequence != 1
                    or spectrum.acquisition_id != status.fields["acquisition_id"]
                    or len(spectrum.values) != 128):
                raise RuntimeError("Unexpected spectrum identity or shape")
            print("Spectrum sequence:", spectrum.sequence)
            print("First samples:", spectrum.values[:5])
            print("Next cursor:", subscription.next_sequence)
            print("Initial uncertainty:", subscription.initial_outcome_uncertain)
        finally:
            await client.close()


asyncio.run(main())
```

The client validates descriptor/status before creating a subscription. `receive()`
opens the data connection lazily, then hands off a `ReceivedSpectrum` or a `Gap`.
A gap reports inclusive lost sequence bounds; it must not be interpreted as
spectral values. Up to four data clients may subscribe independently. Use
`mode="live"` for new spectra after acceptance, `mode="earliest"` for the oldest
retained spectrum, or `mode="resume"` with the original `boot_id` and next
`sequence`. The logical cursor advances at delivery, not persistence. Transient
EOF/partial frames and capacity refusal are retried under the specified policy;
invalid complete frames and identity mismatches are terminal. A new boot
requires an explicit new subscription. A failed initial acceptance may leave
uncertainty about lost live data; inspect `initial_outcome_uncertain`. There is
no idle heartbeat or application idle read timeout. Set a caller deadline when
needed; cancelling `receive()` ends that subscription. Neither data recovery
nor control recovery restarts or replays acquisition. Inspect relevant status
before deciding whether to retry an uncertain modifying control request.

## Inject a fault

Use the simulator-only management interface, not a hardware control verb:

```sh
simquaro fault list backend-a
simquaro fault schedule backend-a sqdp_partial_frame --when sqdp_data_ready --times 1
simquaro fault status backend-a
```

Schedule the rule while the freshly started simulator is idle, before running
the Python example. Ensure no other subscriber can consume it. The next selected
spectrum frame is interrupted; the logical client resumes and receives it from
the ring. Check `fault status` again: the rule should be consumed and the last
matching event should identify `sqdp_data_ready`. The same event can target a
gap when a gap is next. `sqdp_subscribed_ready` targets acceptance instead.
`sqdp_disconnect` closes before the frame; `sqdp_malformed_frame` sends complete
invalid metadata and ends automatic recovery. Each occurrence is consumed
instance-wide by the first matching delivery, not broadcast to every subscriber.

The catalog also exposes persistent simulated hardware causes and common
control-wire effects. Follow [Simquaro's fault management guide](../../../docs/simquaro.md)
for scheduling, activation, cancellation and clearing. Resolve persistent
causes explicitly and verify status; clearing a cause does not replay a command.
Stop and restart the demonstration instance before repeating the fresh-boot
Python example. Do not use simulated faults on real hardware.

## Developer verification

From the actual checkout after `bash install.sh --dev`:

```sh
.venv/bin/python tools/validate_contracts.py systems/dummy/contracts/models/fictitious_backend.yaml
.venv/bin/python systems/dummy/tools/generate_backend_contract.py --check
.venv/bin/pytest -q systems/dummy/tests/test_backend*.py
.venv/bin/pytest
SYNQARO_REAL_INSTALL_TEST=1 .venv/bin/pytest -v -ra systems/dummy/tests/test_backend_installation.py
```

The opt-in test installs in a temporary home, verifies installed-package
behavior without build sources, then uninstalls while preserving inventory. It
may need network access for Python dependencies; it does not use a NATS server
or browser. The full development suite has separate browser and optional test
prerequisites. Record skips and failures, not just successful assertions.
The conformance matrix distinguishes simulator evidence from real-hardware
claims. Neither this example nor the test suite establishes scientific
calibration, physical throughput or real-time guarantees.
