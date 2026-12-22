# Fictitious Gaia-inspired receiver — UDP protocol specification

**Status:** approved specification revision 0.1, 2026-12-22. Wire protocol
version 1 is approved for the fictitious model, not yet implemented or
verified. See [the hardware contract](../contracts/models/fictitious_gaia_receiver.yaml)
and [issue #68](https://github.com/marco-buttu/synqaro/issues/68).

**Approval:** Marco Buttu approved this exact specification and contract
at draft commit `a68b769e57f1b5f7b1eec8fae09faa587cb563c9` in the
[approval comment](https://github.com/marco-buttu/synqaro/issues/68#issuecomment-7944014427)
on 2026-12-22. The approved scope is the standalone Dummy simulator
and communication client; shared infrastructure, Device and GUI
changes, and physical hardware verification are excluded. Only status
and approval evidence have been updated here.

## 1. Intent and source evidence

Dummy needs a second receiver whose hardware communication does not use
Synqaro Hardware Protocol v1. This is a small receiver bias-controller
model, not a full radio-frequency receiver, nor firmware for physical
GAIA boards. Its ten bias channels are intentionally different from the
existing fictitious receiver. No frequency tuning, calibration, RF
signals or physical effects are modeled.

The following inputs are versioned:

- [DISCOS Gaia simulator](https://github.com/discos/simulators/blob/c3d05c83fc3de2e5b5f99aeb68602ddc95d5cc0e/simulators/gaia/__init__.py)
  and [tests](https://github.com/discos/simulators/blob/c3d05c83fc3de2e5b5f99aeb68602ddc95d5cc0e/tests/test_gaia.py),
  commit `c3d05c83fc3de2e5b5f99aeb68602ddc95d5cc0e`: UDP port 12400,
  textual hash/newline framing, request identifier echoed in replies,
  ten channels, integer drain/gate settings from 0 through 1023, reads,
  reference voltages, temperature and structured errors. Several other
  commands are acknowledgement-only stubs. Those tests exercise the
  parser rather than independently proving physical behavior.
- [DISCOS GAIA command library](https://github.com/discos/discos/tree/2b2975e3d9255c932cce26d1d1f770605ce2ab9f/SRT/Libraries/GAIABoardCommandLibrary),
  commit `2b2975e3d9255c932cce26d1d1f770605ce2ab9f`: identification
  spelling, generated command identifiers and test channel indices
  differ from the simulator. Its
  [implementation commit](https://github.com/discos/discos/commit/16df094082b6c69b67ca161020ec81dd051b0a2f)
  limits potentially damaging commands. It is not a complete protocol
  specification.
- Synqaro baseline `01318620d349912cc1c2a52bbcfb0c88b97ed185`:
  [hardware integration workflow](../../../docs/hardware_integration_workflow.md),
  [contract format](../../../contracts/README.md), and the issue scope.

The maintainer chose a fictitious protocol inspired by those sources,
not compatibility with actual boards. No original GAIA specification
or verified physical firmware is available. The details below are
approved requirements for the new fictitious model, including those
derived from the simulator. No external code need be copied or installed.

## 2. Datagram syntax and endpoint

The wire protocol is called `gaia_inspired_udp`, version `1`. It uses
IPv4 UDP unicast and ASCII (not JSON or a TCP stream). The standalone
simulator defaults to loopback and port 12400; a caller can select an
explicit bind address and port, including port zero for isolated tests.
The client uses an explicitly configured IPv4 peer endpoint, normally
the local simulator. There is no discovery, broadcast, authentication
or encryption; do not expose this fictitious service to an untrusted
network or use its client with physical hardware.

One UDP datagram contains exactly one complete message, at most 256
octets including delimiters. Requests have the form:

```text
#COMMAND [ARG ...] REQUEST_ID\n
```

The literal terminator is LF (0x0a), not the two characters backslash
and n. The header is the single ASCII character `#`. There is exactly
one space between tokens, with no leading/trailing space, embedded LF,
CR, tabs or control characters. A command token is one or more
printable non-space ASCII characters; command names are case-sensitive.
An argument token is one or more printable non-space ASCII characters.
Integer argument tokens use canonical decimal notation: `0`, or
optionally a minus sign followed by a nonzero digit and any remaining
digits. No plus sign, leading zero, negative zero, fraction or exponent
is accepted. Range checks are separate from syntax.

`REQUEST_ID` is exactly 32 lowercase hexadecimal ASCII characters.
This deliberately replaces the unconstrained simulator identifier with
a UUID-size identifier. The client generates a fresh random UUID4 hex
identifier for every new call and never intentionally reuses it,
including across process restarts. Client and server must not confuse
this identifier with a Device operation ID or firmware identity.

A success or error response is one datagram of the same framing and
size, with the same request ID as its last token:

```text
#PAYLOAD REQUEST_ID\n
#ERROR(CODE)[SYMBOL] REQUEST_ID\n
```

Success payload syntax depends on the command; only the fixed identity
reply has multiple space-separated tokens. The error payload is one
token, with a canonical decimal code and its exact symbolic name.
The extra hex rendering present in the original simulator's error
format is not retained; neither a checksum nor a second error
representation is required.

Illustrative exchanges (LF shown escaped):

```text
#SETD 1 250 0000000000000000000000000000002a\n
#1 0000000000000000000000000000002a\n

#GETVD 1 0000000000000000000000000000002b\n
#250 0000000000000000000000000000002b\n

#GETVG 11 0000000000000000000000000000002c\n
#ERROR(1003)[ERROR_FIRST_ARG_OUT_OF_RANGE] 0000000000000000000000000000002c\n
```

## 3. Command set

All arguments are mandatory. Channel indices for bias commands are
1 through 10; reference/temperature indices are 1 and 2. Drain and
gate codes are exact integers from 0 through 1023, dimensionless raw
settings. Do not infer a physical voltage conversion from the command
names or the original simulator. An acknowledgement of a write echoes
the channel, not the setting; a read obtains the currently applied code.

| Command | Arguments | Success payload / effect |
| --- | --- | --- |
| `*IDN?` | none | Exact text `GAIA-INSPIRED RECEIVER 1` (model/protocol identity, not verified firmware) |
| `NAME?` | none | Exact text `DUMMY-GAIA-RECEIVER` |
| `SETD` | channel, drain code | Channel index; set its drain code |
| `SETG` | channel, gate code | Channel index; set its gate code |
| `GETVD` | channel | Current drain code |
| `GETVG` | channel | Current gate code |
| `ENABLE` | channel | Channel index; set its enabled state to true |
| `DISABLE` | channel | Channel index; set its enabled state to false |
| `GETEN` | channel | `0` (disabled) or `1` (enabled) |
| `GETID` | channel | Simulated drain current: `0` mA if disabled, `25` mA if enabled |
| `GETREF` | reference index | `2.5` V at index 1, `5` V at index 2 |
| `GETEMP` | ADC index | `32` Cel at index 1, `34` Cel at index 2 |

All successful value payloads use exactly the representations shown
or a canonical nonnegative decimal integer. Boolean values on the wire
are only `0` and `1`. The fictitious current and temperature values
are deliberately deterministic, not physical equations or measured
values. `GETEN` is an added command to permit observational recovery
after a lost enable/disable reply. Unlike the original simulator's
stubs, enables and disables change observable state. Other Gaia
commands (memory/configuration loading/saving, calibration, slopes,
resetting individual DACs, and additional modes) are excluded. Unknown
commands, including legacy `IDN?`, are rejected.

At startup, all ten channels are disabled, both raw codes are zero,
no injected channel faults are active and the request cache is empty.
Setting a code is allowed in either enabled state; it affects only
that channel and that code. Enabling or disabling a channel does not
change its stored codes. Reads do not change hardware state. There is
no persistent state: restarting the simulator creates the initial
state again. No wire reboot, boot ID, hardware sample timestamp,
long-running operation, cancellation or unsolicited notification
is supplied. Clients may record receipt time, but must not claim a
hardware sample timestamp. Indexed reads/writes are individual
operations; there is no atomic multi-channel snapshot or bulk write.

## 4. Server behavior and errors

A server first validates the full datagram framing, ASCII, size,
tokenization, presence of command and valid identifier. A failure
here drops the entire datagram silently, with no state change or cache
entry. Never try to interpret a valid-looking prefix of a larger or
malformed message. If framing and ID are valid, the server can
correlate the following errors, in the order specified:

| Code | Symbol | Condition |
| --- | --- | --- |
| 1101 | ERROR_REQUEST_ID_CONFLICT | Same retained peer/ID used with different request bytes |
| 1001 | ERROR_COMMAND_UNKNOWN | Command token not recognized |
| 1000 | ERROR_ARGS_NOT_VALID | Wrong argument count |
| 1002 | ERROR_FIRST_ARG_NOT_NUMBER | First argument not a canonical integer |
| 1003 | ERROR_FIRST_ARG_OUT_OF_RANGE | First argument outside the command's index range |
| 1009 | ERROR_SECOND_ARG_NOT_NUMBER | Second argument not a canonical integer |
| 1010 | ERROR_SECOND_ARG_OUT_OF_RANGE | Second argument outside the code range |
| 1100 | ERROR_HARDWARE_FAULT | Selected bias channel is faulted |

For a new validly framed request, apply checks in the table order
after the replay lookup below. No error changes hardware state.
A conflict does not replace the original cache entry. All other
correlatable outcomes (including validation errors and hardware errors)
are cached. Error 1100 is a new fictitious error: a simulator-side
fault injection can independently mark a bias channel faulted or
clear it, retaining its last state. While faulted, newly processed, otherwise valid bias commands
for that channel return error 1100; retained duplicate requests
replay their original response before the fault check, even if the
fault state has changed. Other channels, identity, references and
temperature remain usable. There is no wire command
to inject/clear faults. Test/local simulator control is separate
from the hardware API.

Each complete newly admitted datagram is processed atomically, one
at a time, in the server's order of processing. Different clients
can address the same model. UDP does not imply sender ordering;
for conflicting writes, the last actually applied write determines
the value. A success reply means the corresponding read or write
was completed before the response was generated, not that the
response was delivered. No queued long-running procedure is started.

### Bounded duplicate suppression

Retain the last 1024 distinct newly processed validly framed
request keys, in a single FIFO per running simulator. A key is the
source IPv4 address, source UDP port and request ID. Retain the
original exact request bytes and exact response bytes. On a retained
key with identical request bytes, return the cached response
without re-execution, regardless of current hardware/fault state.
A retained key with different bytes returns error 1101 without
re-execution or cache replacement. Duplicate lookups do not refresh
FIFO order. Inserting a new entry when full evicts the oldest; an
evicted key is no longer protected. Commit state change and cache
entry before response delivery. Clear cache on process restart.

This is a bounded suppression mechanism, not exactly-once execution:
a duplicate request after eviction, restart or from a different source
endpoint may execute. Delayed datagrams can also arrive after a newer
request. Do not promise permanent ordering, durable operation history
or safety on an untrusted network. It is sufficient to test the
different protocol's behavior in a controlled simulator.

### Fault injection

Separate transport effects from model effects. The simulator/test
harness can drop, delay, duplicate or corrupt a response **after**
the normal execution and cache decision, or drop a request before
execution. It may arrange late/out-of-order response delivery without
blocking unrelated processing. No fault controls form part of the
wire API; tests own the simulator or an isolated UDP intermediary.
Injecting a transport failure must not itself modify model state.
A corrupt response is not cached instead of the normal response.

## 5. Client policy and outcome semantics

Use an independent asynchronous Python UDP client in Dummy, not
`synqaro_protocol.Request`, `Response`, descriptors, TCP transport or
the persistent-session client. It exposes typed model-specific calls
and protocol-specific errors; no universal hardware-client interface
is proposed here.

- One outstanding exchange per client instance; an overlapping call
  is rejected locally as busy without transmission. Independent client
  instances may run simultaneously.
- Validate local arguments before transmission. Admit a configured
  positive finite response timeout (default 500 ms, measured on a
  monotonic clock from transmission initiation); do not invent a
  physical timing guarantee.
- Send exactly one datagram per admitted call. No automatic retry, even
  for reads. Only accept a reply from the configured peer, with the
  exact active request identifier, and the exact success grammar
  and value constraints for the outstanding command (including an
  acknowledgement's channel matching the requested channel) or a known,
  exact structured error. Strict framing is a prerequisite for correlation: discard every
  invalidly framed datagram even if its suffix resembles the active
  ID. Drop wrong-peer, wrong-ID and late/duplicate replies; none may
  complete or extend the active exchange. If a strictly framed
  response from the configured peer with the active ID has an invalid
  payload, report a local protocol failure.
- A valid hardware error is distinct from local input/busy errors,
  timeout, socket failure and invalid response. A valid error
  reports rejection/no effect for the request being handled; a
  conflicting reused key is not evidence about its original request.
- A write with a valid matching success has a confirmed applied
  effect at execution; a local pre-send rejection has no effect.
  If transmission was attempted and no valid terminal response was
  received, the write outcome is **unknown**, including on timeout,
  socket error, cancellation of the client call or malformed response.
  Never silently resend it. A subsequent fresh read can establish
  current state as observed, not prove the original request's
  execution or preclude a later-arriving datagram.
- After ordinary timeout or invalid response, a fresh request with a
  fresh ID may use the same UDP endpoint. A failed socket can be
  reopened explicitly for a later fresh call. No connected-stream
  session, handshake, firmware detection of restarts or replay of
  pending writes is implied by UDP socket reuse. Close releases local
  resources and terminates an outstanding call without claiming
  hardware cancellation. A closed client rejects new calls locally;
  repeated close is harmless. A later client instance can use the same
  explicitly configured endpoint.

## 6. Synqaro fit assessment and approved scope

The operational need is to test a non-default hardware communication
protocol with a separate hardware model and then a Device, not to
increase the number of framework abstractions.

At the verified baseline, `src/simquaro/server.py` uses
`asyncio.start_server` and persistent TCP sessions;
`src/simquaro/worker.py` unconditionally constructs that HardwareServer.
`src/simquaro/model.py` uses the default protocol's Request/Response
types. Dummy's `registration.py` registers models for that server.
The limitation is in current simulator infrastructure, not a
requirement that all hardware speak the default protocol.

Alternatives:

1. Adapt the UDP commands to the default protocol or wrap them behind
   a TCP bridge. This would hide the actual communication boundary
   under test and is rejected for this experiment.
2. Implement a small standalone UDP simulator and client in Dummy,
   with explicit endpoint configuration and a foreground entry
   point, and exercise real loopback UDP in tests. This does not
   require changes to existing simulator management, inventory,
   GUI, registration or public Device APIs. It introduces a second
   simulator launch path but isolates the experiment.
3. Generalize simquaro's registry, model/server/worker interfaces,
   lifecycle and transport/fault handling immediately. This could
   unify operation, but would affect all current models and introduce
   an abstraction before the alternate implementation provides
   evidence. Such changes need a separate scope and maintainer
   approval, including migration/regression criteria.

Option 2 is approved for issue #68 by the maintainer's approval comment.
Keep only the protocol-specific simulator/client and tests in Dummy.
Do not register a UDP model behind a TCP listener or silently change
shared interfaces. Test the new simulator through its own explicit
endpoint and real UDP, independently of the default protocol stack.
Common inventory/lifecycle integration and Device provisioning are
explicitly excluded here and may be evaluated for the follow-up
Device after the hardware implementation. A future Device can use
the existing common Device interface while mapping the new client
outcomes without assuming unavailable hardware features; this has
not yet been verified.

## 7. Verification and approval

The hardware contract is the behavioral source, and this document
specifies its selected wire protocol. Test independent expected
datagrams and resulting states, not merely the codec against itself.
Exercise the normal command set, ranges and index boundaries,
invalid ASCII/framing/size/IDs, all error priorities, state isolation,
fault scope, cache retention/conflict/eviction/restart, client
correlation and source/ID filtering, dropped/delayed/duplicate/
malformed replies, lost write replies with readback, resource
cleanup, concurrent clients and recovery. Use isolated loopback UDP
and test-owned endpoints. Do not report simulator conformance as
physical hardware verification.

No runtime behavior or conformance test result is claimed by this
approval record. Firmware compatibility remains undeclared; physical
hardware, advanced Gaia commands, persistence, long-running
procedures and real-time guarantees are outside the agreed
experiment. Implementation follows the approved contract and reviewed
implementation plan; any future change to shared Synqaro infrastructure
requires separate maintainer approval.
