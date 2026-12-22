# Fictitious Gaia-inspired receiver — operation and verification

**Scope:** [issue #68](https://github.com/marco-buttu/synqaro/issues/68),
Dummy standalone simulator and typed hardware communication client.
**Contract:** approved revision 0.1; wire protocol `gaia_inspired_udp`
version 1. This is a fictitious receiver bias controller, not a full
radio-frequency receiver or an implementation certified for physical Gaia boards.

The [approved hardware contract](../contracts/models/fictitious_gaia_receiver.yaml)
and [protocol specification](fictitious_gaia_receiver_protocol.md)
are the behavioral sources. Their approval record predates implementation;
this document records the subsequent implementation and verification
without changing either approved artifact. See the
[implementation plan](../../../docs/superpowers/plans/2026-12-22-fictitious-gaia-receiver.md)
and the [hardware integration workflow](../../../docs/hardware_integration_workflow.md).

## Run the simulator

Use only a trusted, isolated loopback endpoint that you own. The protocol has
no authentication, encryption, discovery or broadcast. **Do not connect this
client to physical equipment or expose the simulator to untrusted networks.**

From the repository root, prepare the development environment if needed with
`bash install.sh --dev`, then run the standalone module in a terminal:

```bash
PYTHONPATH=src:systems/dummy/src .venv/bin/python -m synqaro_dummy.hardware.fictitious_gaia_receiver --host 127.0.0.1 --port 12400
```

In an environment where Dummy is installed, use that environment's interpreter
without the checkout's `PYTHONPATH`:

```bash
python -m synqaro_dummy.hardware.fictitious_gaia_receiver --host 127.0.0.1 --port 12400
```

The default bind is `127.0.0.1:12400`. A successful bind prints
`Listening on 127.0.0.1:12400`. For isolated tests, select `--port 0` and
read the actual nonzero port from this readiness line; configure the client
with that explicit endpoint. The server rejects wildcard, multicast and
broadcast bind addresses; directed-broadcast classification uses the local
kernel routing check with broadcast disabled (verified on Linux only).
A bind failure exits unsuccessfully rather than reporting readiness.

Press Ctrl+C in the server terminal to stop it and release the bound socket.
A new simulator process starts with ten disabled channels, zero drain/gate
codes, no channel faults and an empty replay cache. State is not persistent.
This separate launch path is intentional: the model is not registered with
the TCP-based simquaro worker, inventory, GUI or Device provisioning.

## Use the typed asynchronous client

The client lives in
`synqaro_dummy.hardware.fictitious_gaia_receiver.client`.
Save the following example as a temporary file outside the repository, for
example `/tmp/demo_gaia.py`. Run it only against the fictitious simulator you
started above. It writes a simulated raw drain code and changes simulated
enable state; do not use it with a real receiver.

```python
import asyncio
import sys

from synqaro_dummy.hardware.fictitious_gaia_receiver.client import (
    GaiaReceiverClient,
)


async def main(port: int) -> None:
    client = await GaiaReceiverClient.open("127.0.0.1", port)
    try:
        print("Identity:", await client.identity())
        print("Drain write ACK:", await client.set_drain_code(1, 250))
        print("Drain code:", await client.get_drain_code(1))
        print("Enable ACK:", await client.enable(1))
        print("Enabled:", await client.is_enabled(1))
        print("Drain current (mA):", await client.get_drain_current(1))
        print("Disable ACK:", await client.disable(1))
        print("Enabled:", await client.is_enabled(1))
        print("Drain current (mA):", await client.get_drain_current(1))
        print("Retained drain code:", await client.get_drain_code(1))
    finally:
        await client.close()


if __name__ == "__main__":
    asyncio.run(main(int(sys.argv[1]) if len(sys.argv) > 1 else 12400))
```

In a second terminal at the checkout root:

```bash
PYTHONPATH=src:systems/dummy/src .venv/bin/python /tmp/demo_gaia.py 12400
```

Replace 12400 with the port from the readiness line if you started with port
zero. For an installed environment, use its Python interpreter without
`PYTHONPATH`. On a normal successful exchange the output is:

```text
Identity: GAIA-INSPIRED RECEIVER 1
Drain write ACK: 1
Drain code: 250
Enable ACK: 1
Enabled: True
Drain current (mA): 25
Disable ACK: 1
Enabled: False
Drain current (mA): 0
Retained drain code: 250
```

An ACK of 1 confirms channel 1 as the target of a completed write, not that
the code or current is 1 or that the prior value was different.
The final read shows the stored code survives disabling. Closing the client in
`finally` releases local resources, not hardware state; if the script fails
partway through, it does not guarantee that the channel was disabled. Never
treat client cleanup as a hardware safety operation.

### Client interface

All calls below are asynchronous. `open(host: str, port: int, *,
timeout: float = 0.5) -> GaiaReceiverClient` requires an explicit IPv4 unicast
literal and an integer port in 1–65535. Timeout is finite and positive,
in seconds (default 500 ms); Boolean values are not accepted. One client
owns one nonblocking UDP endpoint and admits one active exchange. Open
performs no handshake or discovery and sends no datagrams.

Bias channels are integers from 1 through 10, board-read indices 1 or 2.
Codes are exact integers from 0 through 1023, not physical voltages;
Boolean, fractional and out-of-range inputs are rejected locally.
There is no bulk read/write or generic raw-command client API.

| Async method | Wire command | Return type | Meaning / unit |
| --- | --- | --- | --- |
| `identity()` | `*IDN?` | `str` | Fixed `GAIA-INSPIRED RECEIVER 1`; not firmware certification |
| `board_name()` | `NAME?` | `str` | Fixed `DUMMY-GAIA-RECEIVER` |
| `set_drain_code(channel: int, code: int)` | `SETD` | `int` | Acknowledged channel index; changes only that drain code |
| `set_gate_code(channel: int, code: int)` | `SETG` | `int` | Acknowledged channel index; changes only that gate code |
| `get_drain_code(channel: int)` | `GETVD` | `int` | Dimensionless raw drain code |
| `get_gate_code(channel: int)` | `GETVG` | `int` | Dimensionless raw gate code |
| `enable(channel: int)` | `ENABLE` | `int` | Acknowledged channel index; sets enabled |
| `disable(channel: int)` | `DISABLE` | `int` | Acknowledged channel index; clears enabled without changing codes |
| `is_enabled(channel: int)` | `GETEN` | `bool` | Enabled state; wire 0/1 |
| `get_drain_current(channel: int)` | `GETID` | `int` | Simulated current, 0 or 25 mA |
| `get_reference_voltage(index: int)` | `GETREF` | `float` | Simulated reference, 2.5 or 5 V |
| `get_adc_temperature(index: int)` | `GETEMP` | `int` | Simulated temperature, 32 or 34 Cel (degrees Celsius) |

The model performs each newly processed datagram atomically and commits
state and replay information before delivering the reply. The wire
acknowledgement echoes the channel; successful reads give observed values,
not physical measurements, hardware timestamps or an atomic multi-channel
snapshot.

### Errors, uncertainty and recovery

`GaiaClientError(Exception)` and its subclasses expose
`request_id: str | None` and
`write_outcome: Literal["not_sent", "rejected", "unknown"] | None`.
`GaiaCancelledError(asyncio.CancelledError)` carries the same metadata
for an admitted cancelled exchange and preserves asyncio cancellation
semantics; it is not a subclass of GaiaClientError. A read has no write
outcome. A call denied before admission has no request ID; an admitted
call gets a fresh UUID4 hexadecimal ID, including when cancelled before send.

| Exception | Meaning | Write outcome |
| --- | --- | --- |
| `GaiaInputError` | Invalid address/port/timeout or local argument | `not_sent` for a rejected write; configuration error has no write outcome |
| `GaiaBusyError` | Another call already active on this instance | `not_sent` |
| `GaiaClosedError` | Permanently closed instance or interrupted active call | `not_sent` before send, `unknown` after send attempt |
| `GaiaTimeoutError` | One absolute monotonic deadline expired | `unknown` after send attempt |
| `GaiaSocketError` | Socket open/reopen or I/O failure; failed socket requires explicit reopen | `not_sent` for a later pre-send rejection, `unknown` after send attempt; configuration errors have no write outcome |
| `GaiaProtocolError` | Strictly framed matching peer/ID reply has invalid command-specific payload | `unknown` |
| `GaiaRemoteError` | Exact validated remote code/symbol; also exposes `code: int`, `symbol: str` | `rejected` |
| `GaiaCancelledError` | External task cancellation during admitted exchange | `not_sent` before send, `unknown` after send attempt |

All eight remote error code/symbol pairs and their precedence are defined
in the [protocol error table](fictitious_gaia_receiver_protocol.md#4-server-behavior-and-errors);
local channel fault 1100 rejects the selected newly processed bias
command and preserves state; 1101 rejects the conflicting request and
says nothing about the original retained request.

The client attempts at most one send per admitted call and never retries.
A pre-send interruption transmits nothing; the absolute monotonic deadline
includes the send attempt. Completely
invalid framing, wrong peer, wrong request ID, stale and duplicate
responses are discarded without extending that deadline. A matching
strictly framed response with an invalid payload is a protocol error,
not a success. Ordinary timeout and protocol error leave the healthy socket
usable for a fresh call.

- A validated matching write success confirms that effect at execution.
- Local pre-send rejection means this call did not transmit. A validated
  remote rejection means the rejected request did not change state.
- An attempted write without terminal evidence remains **unknown**,
  including timeout, socket failure, invalid response, local close or
  external cancellation. A later fresh read observes current state only;
  it cannot establish whether the first write executed or whether a delayed
  request will execute later. Do not automatically resend a write or mark
  it successful/failed solely from a readback.
- `await client.reopen() -> None` explicitly recreates a failed socket
  when no call is active and the client is not closed. A healthy reopen is
  a no-op. Reopen never retries/replays or transmits a handshake.
- `await client.close() -> None` permanently closes the instance,
  idempotently releases its socket and terminates a local active exchange.
  It does not cancel hardware. Any new instance must explicitly configure
  its peer. Independent instances can communicate concurrently.

## Design decisions and differences from real Gaia

The starting evidence was the
[DISCOS simulator and its tests](https://github.com/discos/simulators/tree/c3d05c83fc3de2e5b5f99aeb68602ddc95d5cc0e)
and the [DISCOS GAIA command library](https://github.com/discos/discos/tree/2b2975e3d9255c932cce26d1d1f770605ce2ab9f/SRT/Libraries/GAIABoardCommandLibrary).
Those inputs are not an authoritative hardware/firmware specification.
The [approved protocol](fictitious_gaia_receiver_protocol.md) records the
exact source evidence and intentional choices. No external code or hardware
installation was needed.

| Aspect | Approved fictitious version 1 |
| --- | --- |
| Transport and framing | Keep IPv4 UDP, hash header and LF terminator; require one complete ASCII datagram, maximum 256 octets, exact spaces, case and canonical numeric tokens. |
| Correlation | Require 32 lowercase hexadecimal characters; client generates fresh UUID4 IDs. Recognize replies by configured endpoint, active ID and strict syntax/payload. |
| Error syntax | Exact decimal code and matching symbol; omit the original simulator's extra hex representation. Add distinct 1101 conflict and 1100 channel-fault outcomes. |
| State and readings | Ten independent channels, stored exact drain/gate codes, real simulated enable/disable state, deterministic current/reference/temperature. Add `GETEN` for observation after delivery uncertainty. No physical measurements or conversion. |
| Supported commands | Only the twelve listed; fixed fictitious identity, `*IDN?` not legacy `IDN?`. No calibration/configuration/memory/reset/mode commands, persistent data, RF functions or long-running procedures. |
| Replay and ordering | Single 1024-entry FIFO of exact request/response bytes keyed by source IPv4 address, UDP port and ID. Retained duplicates replay without execution or refresh; conflicting bytes reject; all newly processed framed outcomes cached before response delivery. Volatile model and cache reset on simulator restart. |
| Failure controls | Local channel fault injection and independent UDP delivery fault controls are test-side only, not hardware commands. |

The replay mechanism is bounded, not exactly-once. An old request may
execute after eviction, simulator restart or from another source endpoint;
even a delayed request may overwrite a value seen in a newer read. No
ordering guarantee follows from sender order. Physical Gaia compatibility,
firmware versions, safety behavior and real-time guarantees remain
unknown/excluded.

## Verification evidence

The verified development commits (before this documentation change) were:

- [Contract/protocol approval record](https://github.com/marco-buttu/synqaro/commit/c76666df0e30264b2b68e6d0390ad53f44d79456),
  explicitly approved revision 0.1 at draft commit
  [a68b769e57f1b5f7b1eec8fae09faa587cb563c9](https://github.com/marco-buttu/synqaro/commit/a68b769e57f1b5f7b1eec8fae09faa587cb563c9)
  in the [maintainer approval comment](https://github.com/marco-buttu/synqaro/issues/68#issuecomment-7944014427).
- [Simulator and independent raw-wire tests](https://github.com/marco-buttu/synqaro/commit/772433131d1bcdb03802d515c6b10ae411e88eaf).
- [Typed client and scripted-peer tests](https://github.com/marco-buttu/synqaro/commit/3e57f8a62fd0c1a1c781bbeff5dea0c8263134c7).
- [End-to-end conformance and transport-fault tests](https://github.com/marco-buttu/synqaro/commit/2d4307dbfeb319596fbed52aec51da796bfb4802).

### Traceability to the approved contract

The following table maps every stable contract scenario ID (16) to the
associated requirement IDs (14 unique IDs across the table) from the
[approved YAML](../contracts/models/fictitious_gaia_receiver.yaml).
Test names are exact; prefixes indicate test files:
**S** = [test_gaia_simulator.py](../tests/test_gaia_simulator.py);
**C** = [test_gaia_client.py](../tests/test_gaia_client.py);
**E** = [test_gaia_conformance.py](../tests/test_gaia_conformance.py).
Tests assert independent literal wire bytes, typed results and observed
state, not expectations generated from the implementation codec. The
conformance route records actual receipt and forwarding, uses barriers to
coordinate faults, and never changes the simulator's cached response.

| Scenario | Requirement IDs | Tests and asserted evidence |
| --- | --- | --- |
| `identity_reads` | `identity`, `startup`, `transport`, `isolated_validation` | S `test_identity_and_startup`, E `test_end_to_end_all_methods`: exact identity/name, matching IDs and initial zero/disabled state. |
| `raw_codes_and_isolation` | `bias_codes`, `startup`, `atomic_processing` | S `test_codes_enable_and_isolation`, E `test_end_to_end_all_methods`: selected-channel ACK, both code boundaries and independent raw readbacks across channels. |
| `enable_disable` | `enable_and_current`, `bias_codes`, `startup` | S `test_codes_enable_and_isolation`, E `test_end_to_end_all_methods`: enabled 0/1, current 0/25/0 mA, writes while enabled and stored codes retained on disable. |
| `fixed_board_reads` | `reference_and_temperature` | S `test_identity_and_startup`, E `test_end_to_end_all_methods`: both reference/temperature indices, exact typed values and full independent state readback before/after board reads. |
| `invalid_frames` | `transport`, `correlated_errors` | S `test_invalid_frames`: missing/invalid delimiters and ID, non-ASCII, oversized and concatenated datagrams are silent, leave the independently observed drain code unchanged and leave IDs reusable; valid exchange succeeds. |
| `invalid_commands_or_arguments` | `correlated_errors`, `bias_codes`, `reference_and_temperature`, `identity` | S `test_validation_order`: exact error symbols/codes and validation priority, unsupported/legacy commands, arity, canonical and range errors, unchanged state. |
| `channel_fault` | `fault_isolation`, `bias_codes`, `enable_and_current`, `reference_and_temperature`, `identity` | S `test_channel_fault_and_priority`, E `test_end_to_end_all_methods`: 1100 without effect for faulted bias commands, unaffected channels/board reads, clearing fault restores unchanged state. |
| `duplicate_request` | `bounded_replay`, `atomic_processing`, `correlated_errors` | S `test_replay_and_conflict`, E `test_delayed_duplicate_corrupt_response`: exact cached replies for identical requests, rejected conflict 1101 does not replace cache, replay cannot reapply prior write while a retained key exists. |
| `cache_limits_and_restart` | `bounded_replay`, `startup` | S `test_fifo_and_restart`, `test_two_peers`: 1024 keys across peers, non-refreshing FIFO, eviction/reexecution, separate peer keys, state/cache reset on restart. |
| `multiple_clients` | `atomic_processing`, `response_correlation` | S `test_two_peers`, E `test_concurrent_clients`: independent endpoints, overlapping instance busy with no transmission, later write wins in observed server processing order. |
| `client_rejection` | `response_correlation`, `timeout_outcome` | C `test_invalid_local_input`, `test_one_active_call`, `test_known_errors_and_validation`, `test_invalid_matching_payloads`: no datagrams for local rejection, exact remote error fields and invalid correlated payload fails rather than succeeds. |
| `discard_unrelated_responses` | `response_correlation`, `timeout_outcome`, `transport_faults` | C `test_wrong_peer_id_and_malformed_frames_ignored`, `test_noise_does_not_extend_deadline`, E `test_unrelated_frames_and_fixed_deadline`, `test_default_timeout_deadline`: wrong peer, wrong ID, malformed and late duplicate ignored; only valid correlated reply completes; continuous noise does not reset deadline, default and configured deadline observed. |
| `lost_write_and_readback` | `timeout_outcome`, `transport_faults`, `bias_codes`, `bounded_replay` | E `test_lost_response_and_lost_request`, `test_delayed_request_after_readback`: one outgoing write, unknown outcomes in both loss cases, different actual readbacks and delayed write still applies after fresh read. |
| `delayed_duplicate_corrupt_recovery` | `transport_faults`, `response_correlation`, `timeout_outcome`, `bounded_replay` | E `test_delayed_duplicate_corrupt_response`, `test_close_and_recovery_integration`; C `test_send_socket_failure_and_explicit_reopen`, `test_receive_socket_failure_after_real_send`, `test_pending_external_cancellation_races_close`: delayed/duplicate ACKs discarded, matching wrong channel gives protocol failure, original cached bytes unmodified, cancellation/close/failure unknown, explicit socket recovery with no replay. |
| `simulator_scope` | `isolated_validation` | S `test_foreground_cli_and_cleanup`, E `test_foreground_simulator_with_typed_client`: actual foreground module, ephemeral IPv4 UDP, typed read/write with dropped ACK and later read, clean stop and port release. No default TCP codec/session. |
| `replay_across_fault_change` | `fault_isolation`, `bounded_replay` | S `test_replay_and_conflict`: cached successful read/write replay even while faulted; cached 1100 repeats after clearing, fresh read observes current unchanged code. |

The eight remote code/symbol pairs (1101, 1001, 1000, 1002, 1003,
1009, 1010, 1100) are independently checked in S
`test_validation_order`, `test_replay_and_conflict`,
`test_channel_fault_and_priority` and C `test_known_errors_and_validation`.
C `test_invalid_matching_payloads` checks rejection of unknown/mismatched
pairs and invalid success values. E `test_end_to_end_all_methods` and the
other integration calls verify actual fresh UUID4 version/variant bits
and unique IDs; C `test_timeout_during_suspended_send` proves the deadline
includes transmission. C `test_external_cancellation_before_send`,
`test_external_cancellation_after_send`, `test_local_close_before_send`,
`test_close_active_exchange` and E `test_close_and_recovery_integration`
exercise the distinction between not sent and unknown and local
closure versus external cancellation. The test deadline observer retains
the real timeout context and UDP I/O; it is not a realtime benchmark.
S `test_server_rejects_invalid_bind`, `test_wildcard_and_limited_broadcast_bind_rejected`,
`test_directed_broadcast_bind_rejected`, `test_concrete_nondefault_loopback_and_broadcast_isolation`
and `test_foreground_cli_binding_failures` cover endpoint and launch checks.
C `test_typed_methods_and_wire`, `test_client_close` and
`test_timeout_and_retry_policy` independently cover open without traffic,
idle and repeated close, typed wire operations, timeout and no retry.

### Reproduce verification in the development checkout

From the repository root after `bash install.sh --dev`, run the target
suite three separate times (no flaky-test retry masking), contract checks,
and the default full regression:

```bash
.venv/bin/pytest -ra systems/dummy/tests/test_gaia_simulator.py systems/dummy/tests/test_gaia_client.py systems/dummy/tests/test_gaia_conformance.py
.venv/bin/pytest -ra systems/dummy/tests/test_gaia_simulator.py systems/dummy/tests/test_gaia_client.py systems/dummy/tests/test_gaia_conformance.py
.venv/bin/pytest -ra systems/dummy/tests/test_gaia_simulator.py systems/dummy/tests/test_gaia_client.py systems/dummy/tests/test_gaia_conformance.py
.venv/bin/python tools/validate_contracts.py contracts/examples/indicator.yaml systems/dummy/contracts/models/*.yaml
.venv/bin/pytest -ra tests/test_contracts.py
.venv/bin/pytest -ra
```

The GAIA target tests use actual isolated UDP loopback endpoints (port zero
for allocation), independent raw/scripted peers, and test-owned routing
rather than Chrome, NATS or external Gaia hardware. Existing full regression
tests have their own prerequisites; see [repository instructions](../../../AGENTS.md)
and [developer verification](getting_started.md#scope-and-developer-verification).

### Actual results

| Verification | Evidence |
| --- | --- |
| Agent: baseline and final targeted simulator/client/conformance | Python 3.12.16, Linux, isolated reconstruction of exact relevant remote file blobs. Final patch applied to fresh verified base: **42 tests passed** (16 simulator, 17 client, 9 conformance) in each of three independent runs, 7.179 s, 7.406 s, 6.999 s. No skips/failures in these runs. |
| Agent: contract validation and existing validator tests | Five selected contracts validated; **21 tests passed** (1.327 s), no failures/skips. Structural/consistency validation is not new approval or physical proof. |
| Agent: independent review | Simulator and client reviews identified and corrected directed-broadcast acceptance and a cancellation/close race respectively. Conformance review independently ran 41 tests before additional UUID4/deadline/state assertions; reviewer approved all three additions and final diff. No unresolved blocking review findings. |
| Maintainer: targeted pytest and contracts | Maintainer ran the fail-fast task-6 block: target suite three times, selected contract validation, validator pytest cases, full default pytest and diff check. Separate target-suite summary/counts not supplied; no fabricated results. |
| Maintainer: full default regression | **1331 passed, 3 skipped, 1 warning in 281.98 s (0:04:41)**, no failures (reported by maintainer on 2026-12-22, against the exact subsequently committed task-6 test bytes). Current checkout environment reported immediately after: Python **3.12.12**, `Linux-6.8.0-139-generic-x86_64-with-glibc2.39`. Warning details were not supplied. |
| Agent: documented example | Python 3.12.16, `Linux-6.18.64-x86_64-with-glibc2.41`. Extracted and ran the exact Python example above as a subprocess using the actual foreground module (source checkout, port zero, owned loopback). Read readiness, supplied the actual port, compared all ten output lines exactly, clean SIGINT exit with no stderr and successfully rebound the released UDP port. Passed. |

Agent commands actually used on the reconstructed base (pytest and all
full-suite dependencies were unavailable in that environment):

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=systems/dummy/src:systems/dummy/tests python3 -W error::ResourceWarning -m unittest discover -s systems/dummy/tests -p 'test_gaia_*.py' -v
python3 tools/validate_contracts.py contracts/examples/indicator.yaml systems/dummy/contracts/models/*.yaml
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p test_contracts.py -q
```

The maintainer's full default regression excluded three opt-in real
pip/venv installation tests:

- `tests/synqaro/test_device_framework_only.py:43`
- `tests/test_installation.py:536`
- `systems/dummy/tests/test_backend_installation.py:224`

Each reported "enable explicitly for real pip/venv installation".
These tests were not run, are not counted as passes and remain unverified
for this change. No installation/registration change was made; the agent
recommended leaving them disabled for this scope. The agent did not run
the full repository regression; the full-suite result is independent
maintainer-reported evidence. The installed-interpreter launch command
describes the intended package usage; the example verification above
uses the source checkout, not an additional real installation test.
No real Gaia hardware, firmware, physical measurement, physical write
safety or performance certification was tested.

## Hardware-boundary assessment and follow-up

The alternative protocol experiment demonstrates that a different
hardware transport, framing, error taxonomy, correlation, timeout and
recovery policy can be implemented and independently verified inside
Dummy. The model-local UDP simulator and typed client do not import the
default Synqaro Hardware Protocol or persistent TCP session code;
the shared framework and existing devices did not require changes for
this hardware-level experiment. The reported full default regression
provides evidence that the existing tested behaviors remain intact,
subject to the stated skips and warning.

This does **not** yet demonstrate Device-level integration. The current
simquaro server/worker/model use TCP and the default protocol, so a
standalone launch/endpoint is used instead of a TCP bridge or speculative
shared abstraction. The additional launch path is an operational
tradeoff. A follow-up issue should assess:

- how a Dummy receiver Device owns/configures this model-specific
  client and endpoint, exposing actual contract-backed capabilities via
  the agreed public Device interface rather than leaking UDP commands;
- how Device commands, observed state and error reporting express an
  unknown attempted-write outcome, readback without execution attribution
  and explicit recovery, without assuming physical measurements,
  hardware cancellation, sample timestamps or bulk atomic reads;
- whether/how common simulator inventory, lifecycle, registration and
  provisioning must support alternative transports, based on concrete
  needs before introducing shared abstractions;
- which Device-level and multi-Device integration tests establish those
  behaviors independently.

These are follow-up questions, not approved Device or framework changes.
Any shared-interface/architecture change needs its own proposal and
maintainer approval. Issue #68 stays within the approved standalone
hardware boundary.
