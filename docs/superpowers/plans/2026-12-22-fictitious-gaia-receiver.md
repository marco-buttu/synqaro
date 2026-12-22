# Fictitious Gaia-inspired Receiver Hardware Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Implement a fictitious receiver simulator and typed asynchronous communication client using independent real UDP, and verify contract revision 0.1 with independent wire, state and failure tests.

**Architecture:** A small Dummy-local protocol module defines framing and tokens; a synchronous, per-datagram model owns the ten channels, errors and bounded replay cache. A foreground IPv4 UDP server wraps the model, while an independent UDP client owns its own socket and one active request. A test-owned UDP delivery path exercises transport faults without adding operational fault commands or modifying the default simulator stack.

**Tech Stack:** Python >=3.12, standard-library asyncio, socket, argparse, dataclasses, collections, uuid, pytest >=8.3; real IPv4 loopback UDP. No new dependency.

**Spec:** [Protocol specification revision 0.1, wire version 1](../../../systems/dummy/docs/fictitious_gaia_receiver_protocol.md) and [approved hardware contract revision 0.1](../../../systems/dummy/contracts/models/fictitious_gaia_receiver.yaml), exact approved version recorded in commit [c76666df0e30264b2b68e6d0390ad53f44d79456](https://github.com/marco-buttu/synqaro/commit/c76666df0e30264b2b68e6d0390ad53f44d79456), blobs `f4168fe2e40f3148da5cd87adc6fc08491fff423` and `f54a98cf296d0f43faf625758939c4058613cf32`. [Issue #68](https://github.com/marco-buttu/synqaro/issues/68), [explicit approval](https://github.com/marco-buttu/synqaro/issues/68#issuecomment-7944014427).

**Status:** proposed implementation plan, 2026-12-22. Obtain maintainer review of this plan before starting production implementation. The contract's approval does not certify simulator conformance. No implementation/test success is implied by this plan.

## Global Constraints

- Follow `AGENTS.md`, `docs/hardware_integration_workflow.md`, `docs/hardware_contract.md`, `contracts/README.md`, `contracts/schema-v1.json` and the two approved documents. If a substantive ambiguity or conflict emerges, stop affected work; obtain approval before changing the contract.
- Keep model-specific implementation in `systems/dummy`; no Device, GUI, framework, shared hardware protocol, registration, inventory, installer or shared lifecycle changes. Do not adapt the UDP model into a TCP bridge. No physical hardware traffic, physical compatibility claims or firmware versions.
- Use English source, comments, messages, documentation and commits. Package discovery already includes `synqaro_dummy*`; use its normal module execution path instead of a new shared command. No YAML or schema runtime dependency.
- IPv4 UDP unicast, default bind `127.0.0.1:12400`, explicit bind address and port including zero, explicit client peer. One strictly ASCII-framed datagram, maximum 256 octets including LF; single # prefix, single spaces, no CR, control characters, extra messages, trailing spaces or invalid ID. ID exactly 32 lowercase hex digits; fresh UUID4 hex for each admitted client call. Receive whole datagrams, not a truncated 256-byte prefix.
- Ten channels indexed 1–10, exact raw integer drain/gate codes 0–1023; reference and ADC indices 1–2. All channels initially disabled, codes zero, no faults/cache. No persistence, reboot command, sample timestamps, bulk operations or procedures. Codes remain on enable/disable; current 0/25 mA, refs 2.5/5 V, temperatures 32/34 Cel.
- Atomic processing in server processing order, FIFO 1024 distinct peer(address, port)/ID entries with exact original request/reply bytes; duplicates do not refresh FIFO; conflict 1101 before other checks; retain all correlatable outcomes; invalid frames and conflicts do not insert or replace entries. Model state/cache committed before delivery. No exactly-once guarantee.
- Exactly the twelve documented commands; all eight error code/symbol pairs and priority per protocol section 4. New valid faulted-channel bias commands reject with 1100 after all syntax/range checks; replay before fault validation. Channel fault and transport faults independent, controlled locally only.
- One outstanding exchange per client, busy rejection without transmission; one datagram per accepted call, no retry. Positive finite timeout default 0.5 seconds, one monotonic deadline from transmission initiation. Ignore unrelated/invalidly framed datagrams even if their suffix matches ID; strictly framed active-ID invalid payload fails. Validate acknowledgement channel and index-specific fixed-value replies. No inferred physical measurement or hardware sample time.
- Writes: local pre-send denial means not sent, valid matching success confirms applied effect at execution, valid remote rejection means no effect for this request, otherwise attempted write outcome unknown. A later fresh read only observes the current value; cancellation, close and socket recovery do not replay or cancel hardware. Distinguish valid rejection, input, busy, timeout, invalid payload, socket error, cancellation and closure.
- Test with explicit owned loopback endpoints bound to port zero; use hard independent assertions, not the production codec/command constants as the test oracle. No fixed-port or timing-sensitive shared test assumptions. Record failures, skips and unrun prerequisites, not just successful results.
- Maintainer performs all Git writes. Before each implementation task, publish and verify its separate handoff checkpoint; after independent validation deliver a patch against the exact current remote head of `fix-issue-68`. Follow the documented local verification/commit/push workflow; the plans below name the intended commit, not authority for direct GitHub writes.

## Review Focus

1. A valid-looking 256-byte prefix of an oversized datagram, multiple/invalid LF or noncanonical ID: discard the complete datagram; no reply, state change or cache entry (Task 4).
2. A cached success later faulted, a cached 1100 after clearing, or a duplicate just before eviction: replay exact original bytes, do not refresh or execute (Task 4).
3. Strictly framed matching acknowledgement for another channel, wrong reference index value, numeric payload with plus/zero padding, or code/symbol mismatch: protocol failure; attempted write remains unknown (Task 5).
4. Cancel/close while sending or awaiting a reply, socket failure and explicit reopen: consistently report uncertainty, release the busy slot, no implicit replacement write (Tasks 5–6).
5. Noise arriving repeatedly just before timeout, delayed write arriving after fresh read, or delayed/duplicated delivery to a later call: no deadline extension, no execution attribution or reuse of old ID (Task 6).

## File map and conventions

All production file paths in tasks 4–5 are relative to
`systems/dummy/src/synqaro_dummy/hardware/fictitious_gaia_receiver/`.
All test paths are relative to `systems/dummy/tests/`.
No other production package or existing shared test needs changes.

| File | Responsibility |
| --- | --- |
| `__init__.py` | Package, no I/O or registration on import |
| `protocol.py` | Model-local byte framing and canonical token/argument rules; error definitions |
| `model.py` | Synchronous channel state, validation, per-peer FIFO replay, local channel fault controls |
| `server.py` | Standalone IPv4 datagram listener, start/close and bound endpoint |
| `__main__.py` | Explicit foreground launch, argument validation, readiness output and shutdown |
| `client.py` | Typed model methods, separate UDP socket, deadline, correlation, outcome/errors, lifecycle |
| `gaia_test_support.py` | Test-owned bound sockets, raw literal datagrams, bounded receive/cleanup |
| `test_gaia_simulator.py` | Independent raw-wire/model behavior, server lifecycle and foreground launch |
| `test_gaia_client.py` | Independent scripted UDP peer, typed results and local failures |
| `test_gaia_conformance.py` | End-to-end real UDP, independent delivery faults, traceability and recovery |
| `systems/dummy/docs/fictitious_gaia_receiver_verification.md` | How to run it, typed calls/errors, requirement coverage, actual evidence and limits |

The existing Dummy package discovery and conftest cover these paths. The
standalone client and server do not import `synqaro_protocol` or `simquaro`.
Prior evidence for the decision: `src/simquaro/server.py` uses
`asyncio.start_server`; `src/simquaro/worker.py` constructs that TCP server;
`src/simquaro/model.py` imports default Request/Response; Dummy registration
registers only existing models. The existing model-specific backend data
client/server and mount communication client/test modules establish the
package layout and asynchronous lifecycle conventions; their framing, shared
control transport and bootstrap are not suitable for this protocol.

Use existing pytest configuration and `asyncio.run` for async test cases
without an asyncio plugin; tests own sockets and processes with bounded
timeouts and finally/context cleanup. Do not rely on Chrome or NATS for the
new target tests. Use `bash install.sh --dev` if the development environment
is not current; outside pytest use the explicit checkout
`PYTHONPATH=src:systems/dummy/src`, or the installed package. For CLI testing,
launch the module through the test interpreter in the existing test
environment; bind port zero and obtain actual endpoint from its readiness
line. Require actual UDP socket traffic.

---

### Task 4: Implement the hardware simulator

**Files:** create `__init__.py`, `protocol.py`, `model.py`, `server.py`,
`__main__.py`, `gaia_test_support.py`, `test_gaia_simulator.py`.

**Interfaces:**

- `protocol.parse_frame(data: bytes) -> tuple[tuple[str, ...], str] | None`: tokens before ID and ID, or None for invalid framing; at least one token before ID; parsing does not execute commands. `encode_frame(tokens: tuple[str, ...], request_id: str) -> bytes`. `parse_integer(token: str) -> int | None`, canonical integer only. `ERRORS: dict[int, str]` maps exact eight codes to symbols; `error_frame(code: int, request_id: str) -> bytes`. Share syntax definitions, not runtime state; responses use same frame rules.
- `model.GaiaReceiverModel()`; `handle_datagram(data: bytes, peer: tuple[str, int]) -> bytes | None`, synchronous atomic processing; `set_channel_fault(channel: int, faulted: bool) -> None`, local only, exact int 1–10, bool, rejects invalid values without mutation. No public raw state table required; tests observe wire readback and replay.
- `server.GaiaReceiverServer(model: GaiaReceiverModel, host: str = "127.0.0.1", port: int = 12400)`; `await start() -> GaiaReceiverServer`, property `endpoint: tuple[str, int]` available while started, `await close() -> None` idempotent, releases socket and waits for close. A new instance with a new model represents a fresh simulator process; close does not itself pretend to reboot hardware.
- `__main__.main() -> None`: `python -m synqaro_dummy.hardware.fictitious_gaia_receiver --host 127.0.0.1 --port 12400`; use argparse, print flushed `Listening on 127.0.0.1:<actual-port>` once bound (actual selected IPv4 address), run until SIGINT/KeyboardInterrupt, finally close. Invalid bind/port or bind error exits nonzero, no false readiness. Explicitly document trusted loopback use.
- Test-only `gaia_test_support.UdpPeer` as an async context: bind actual socket to `("127.0.0.1", 0)`; property `endpoint`, `async send(data: bytes, target: tuple[str, int])`, `async receive(timeout: float = 1.0) -> tuple[bytes, tuple[str, int]]`, no production imports for encoding/parsing. Helpers construct literal #/space/LF bytes with deterministic 32-character hex IDs and compare entire replies. Use separate peers and IDs when exercising conflict.

- [ ] **Step 1: Write failing raw model/UDP tests.** Name and assertions:

  `test_identity_and_startup`: literal `#*IDN? <A>\n` yields
  `#GAIA-INSPIRED RECEIVER 1 <A>\n`; NAME? yields
  `#DUMMY-GAIA-RECEIVER <B>\n`. For every channel 1–10, fresh
  GETVD, GETVG, GETEN, GETID each yield `0`. Both indexed board reads yield
  exact payloads `2.5`, `5`, `32`, `34`.

  `test_codes_enable_and_isolation`: set drain 1=250, gate 10=1023,
  assert ACK 1/10 and fresh readbacks; set boundary codes 0/1023 on each
  code, test channels 1 and 10, check other fields/channels unchanged;
  enable 1 then GETEN=1/GETID=25, modify code while enabled, disable
  with GETEN=0/GETID=0 while code retained.

  `test_invalid_frames`: parameterize missing #/LF, CR, tabs, control
  bytes, non-ASCII, extra LF/multiple commands, doubled/leading/trailing
  spaces, missing command, uppercase/31/33-char ID, embedded space,
  257-byte valid-looking prefix/suffix and max-size boundary. Assert
  no reply (bounded receive timeout), unchanged code, and a corrected
  valid request reusing its candidate ID (where the original has a valid ID)
  is processed (no cache entry).
  A valid framed 256-byte unknown command returns 1001 instead of drop.

  `test_validation_order`: literal frames with fresh IDs and full error
  payloads exactly `ERROR(1001)[ERROR_COMMAND_UNKNOWN]` (including IDN?),
  `ERROR(1000)[ERROR_ARGS_NOT_VALID]`,
  `ERROR(1002)[ERROR_FIRST_ARG_NOT_NUMBER]`,
  `ERROR(1003)[ERROR_FIRST_ARG_OUT_OF_RANGE]`,
  `ERROR(1009)[ERROR_SECOND_ARG_NOT_NUMBER]`,
  `ERROR(1010)[ERROR_SECOND_ARG_OUT_OF_RANGE]` respectively.
  Include plus sign, leading zero, negative zero, fraction, exponent,
  negative canonical values, index 0/11, code -1/1024, ref/ADC 0/3;
  invalid first arg and second arg together, wrong arity+bad arg and
  unknown command+bad arity. Assert state preserved, boundary success.

  `test_channel_fault_and_priority`: mark 1 locally faulted after setting
  values/enabled; all seven bias operation kinds (SETD, SETG, GETVD,
  GETVG, ENABLE, DISABLE, GETEN) plus GETID return exact
  `ERROR(1100)[ERROR_HARDWARE_FAULT]` with active ID for new otherwise
  valid requests. Invalid codes retain earlier 1009/1010 priority.
  Channel 2 and board reads succeed; after clear, state is unchanged.

  `test_replay_and_conflict`: on same peer, A writes 250, B writes 10;
  replay A returns exact original ACK, read still 10; A with different
  request bytes (even unknown command) yields exact
  `ERROR(1101)[ERROR_REQUEST_ID_CONFLICT]`; original A still replays.
  A rejected request repeats exact error. A second peer using A
  can apply distinct write. Cache successful read then alter state;
  replay reads old cached bytes. Fault transition test: replay cached
  success while faulted, and cached 1100 after clearing; new read
  returns retained state. Assert byte equality and no state mutation.

  `test_fifo_and_restart`: retain A, then 1023 new keys, replay A before
  eviction, insert one further key and resend A: re-executes rather
  than replays (verify via intervening changed drain code). Include
  new validation errors among entries; lookup/conflict not refreshing
  order. New simulator model/server accepts prior peer/ID as new and
  all codes/enables/faults reset. Avoid peeking at production cache.
  `test_two_peers`: ordered A ACK before B request, B ACK then fresh A
  read sees B's value, each response from actual server to the
  correct peer. No assertion of sender order for simultaneous datagrams.

  For example, the following literal on-wire oracle checks the reply
  independently of the production formatter:

  ```python
  request_id = b"0000000000000000000000000000002a"
  await peer.send(b"#SETD 1 250 " + request_id + b"\n", server.endpoint)
  reply, source = await peer.receive()
  assert source == server.endpoint
  assert reply == b"#1 " + request_id + b"\n"
  read_id = b"0000000000000000000000000000002b"
  await peer.send(b"#GETVD 1 " + read_id + b"\n", server.endpoint)
  assert (await peer.receive())[0] == b"#250 " + read_id + b"\n"
  ```

- [ ] **Step 2: Run failing test.**
  `.venv/bin/pytest -ra systems/dummy/tests/test_gaia_simulator.py`.
  Expected before implementation: missing new imports or failing assertions,
  not a missing pytest/dependency/network prerequisite.
- [ ] **Step 3: Implement protocol/model/server.** Validate bytes and full
  framing before looking at cache. In `handle_datagram` use FIFO insertion
  order (e.g. OrderedDict); lookup without movement; conflicts do not
  cache; on new valid frame run arity, canonical integer, index range,
  second integer/range, channel fault checks in exact order. Model
  writes and cache commit happen synchronously with no await; one listener
  event-loop callback sends the returned bytes, or nothing. Use IPv4
  `create_datagram_endpoint` and `DatagramProtocol` with connection-lost
  completion for start/close; never truncate before validation or
  assume sender order. Fault controls execute on the model's owning
  event loop, not exposed via network. Strict int checks reject bool.
- [ ] **Step 4: Exercise CLI/lifecycle.** Add `test_foreground_cli_and_cleanup`
  (actual subprocess, port zero readiness line, literal NAME? UDP,
  SIGINT, bounded clean exit and socket release; try bad port/bind collision
  without readiness) and `test_server_close` (idle double close and
  no remaining listener). First observe CLI test fail, then implement
  `__main__.py` and cleanup; run all simulator tests. Exact new command
  and API must work without default protocol/registration.
- [ ] **Step 5: Verify and commit.** Run targeted simulator tests, contract
  validation and `git diff --check`. Stage only task files; commit
  `Implement standalone Gaia-inspired UDP simulator` after independent
  review, local tests and handoff workflow. Record observed counts.

### Task 5: Implement the typed asynchronous UDP client

**Files:** create `client.py`, `test_gaia_client.py`; reuse test support
and protocol syntax module from task 4. No production dependency on model/server.

**Interfaces (proposed Python API, not a shared Synqaro interface):**

- `GaiaReceiverClient`, `await GaiaReceiverClient.open(host: str, port: int, *, timeout: float = 0.5) -> GaiaReceiverClient`; explicit IPv4 literal unicast address, port exact int 1–65535, positive finite numeric timeout (reject bool), no discovery or handshake; own one nonblocking AF_INET UDP socket bound to an ephemeral local endpoint. No traffic until call.
- Typed async methods:
  `identity() -> str`, `board_name() -> str`,
  `set_drain_code(channel: int, code: int) -> int`,
  `set_gate_code(channel: int, code: int) -> int`,
  `get_drain_code(channel: int) -> int`, `get_gate_code(channel: int) -> int`,
  `enable(channel: int) -> int`, `disable(channel: int) -> int`,
  `is_enabled(channel: int) -> bool`, `get_drain_current(channel: int) -> int` (mA),
  `get_reference_voltage(index: int) -> float` (V), `get_adc_temperature(index: int) -> int` (Cel).
  Write result is the acknowledged channel, not the setting, and only
  follows a validated success. No generic raw command API or bulk operations.
- Protocol-specific exceptions: `GaiaClientError(Exception)` with
  `request_id: str | None` and `write_outcome: Literal["not_sent", "rejected", "unknown"] | None`
  (None for a read; no success property needed); distinct subclasses
  `GaiaInputError`, `GaiaBusyError`, `GaiaClosedError`,
  `GaiaTimeoutError`, `GaiaSocketError`, `GaiaProtocolError`,
  `GaiaRemoteError` (also `code: int, symbol: str`).
  A failed-socket, later pre-send request raises GaiaSocketError with
  not_sent for a write; an OSError while transmitting/receiving raises
  GaiaSocketError and unknown for an attempted write. A remote 1101 rejects
  the current request, gives no information about the original one.
  Preserve asyncio cancellation semantics with
  `GaiaCancelledError(asyncio.CancelledError)` carrying the same
  request_id and write_outcome fields; use unknown after send attempt,
  not_sent if cancellation is detected before it. No swallowing cancellation.
- `await client.close() -> None` permanently closes this instance,
  idempotent, terminates active exchange (closed error for local close,
  cancellation for external task cancellation), never cancels hardware.
  `await client.reopen() -> None` explicitly recreates a failed socket
  only when no exchange active and client not permanently closed;
  reject closed or busy, healthy reopen is a no-op. No implicit traffic.
  New instance may use same configured peer.

- [ ] **Step 1: Write scripted-peer client tests, independent of simulator
  and production codec.** Bind peer before opening client; split and check
  captured literal outgoing bytes with independent ASCII regex/format;
  verify every new ID is 32 lowercase hex and unique within test.
  `test_typed_methods_and_wire`: for each method in interface assert exact
  command/args, send exact literal
  success payload from peer with captured ID, assert type/value (bool
  is bool, code/ACK/current/temp int, reference float). Assert defaults
  and reference values at both indices.
  `test_invalid_local_input`: test local argument invalidity
  for all range/type variants incl. True, float, str, invalid index/code,
  NaN/infinite/nonpositive timeout, invalid endpoints; no UDP datagram.
  `test_client_close`: closing idle twice sends nothing and future methods reject locally.
- [ ] **Step 2: Add error and deadline tests.**
  `test_known_errors_and_validation`: peer returns all eight exact
  code/symbol pairs; assert GaiaRemoteError fields and rejected for write.
  Parameterize unknown code, mismatched code/symbol, noncanonical error,
  ACK wrong channel, code outside 0–1023, padded/signed integer, GETEN=2,
  current 24, reference value for wrong index, temperature wrong index,
  identity with extra tokens/case; strictly framed matching replies
  raise GaiaProtocolError, unknown on writes. Test malformed framing
  with matching suffix is ignored, not classified as correlated.
  `test_one_active_call`: hold one admitted read with Event or peer
  capture, second admitted-intent write fails busy/not_sent and no
  second datagram; then complete first and fresh call succeeds.
  `test_timeout_and_retry_policy`: drop matching response, assert
  GaiaTimeoutError unknown for attempted write, exactly one datagram,
  subsequent read new ID; read timeout is distinct (write_outcome None).
  Test valid remote rejection and local invalid input never become
  unknown or accepted. `test_cancel_close_socket_reopen`: cancel
  transmitted write, await GaiaCancelledError (also CancelledError)
  unknown; future call succeeds without retry. Close active write,
  GaiaClosedError unknown, close again and no further request; captured
  count 1. Deterministically inject OSError at the socket I/O boundary
  (not by sending to an arbitrary unreachable address); assert
  GaiaSocketError unknown after attempted send, not_sent when failed
  socket prohibits a later call, explicit reopen yields fresh
  socket/ID/no replay, no automatic reconnect or traffic.
- [ ] **Step 3: Run failing client tests.**
  `.venv/bin/pytest -ra systems/dummy/tests/test_gaia_client.py`.
  Expected missing implementation or assertion failure; not collection
  failure caused by any unrelated missing dependency.
- [ ] **Step 4: Implement.** Encode from typed parameters; exact int
  (not bool), canonical tokens, per-command response constraints and
  error symbol validation. Use event loop monotonic `timeout_at` for
  the original absolute deadline including sending; set attempted
  immediately before socket transmission is invoked. Use complete
  datagrams (recvfrom buffer at least 65535); compare peer tuple and
  strict frame and active ID before classifying any payload. Do not
  extend deadline for noise. Match fixed values per index and ACK
  against requested channel. Generate UUID4 hex only for admitted
  exchanges. Own single active inner exchange task, clear busy slot
  in finally, terminate owned task on close, distinguish external
  cancellation from close-driven interruption, wait for cleanup.
  On socket error dispose failed socket, do not replay. An ordinary
  timeout/protocol failure does not close a healthy socket. Handle
  cancellation before/after transmit without suppressing CancelledError;
  never report completion on a cancelled/closed request without
  valid terminal evidence. No model/server or shared control client import.
- [ ] **Step 5: Verify and commit.** Target client and simulator tests:
  `.venv/bin/pytest -ra systems/dummy/tests/test_gaia_client.py systems/dummy/tests/test_gaia_simulator.py`.
  Verify contract checks, `git diff --check`, independent review of
  socket/lifecycle/correlation and outcome. Maintainer commits
  `Implement typed Gaia-inspired UDP communication client` after local
  confirmation. Record results.

### Task 6: Verify independent conformance and transport faults

**Files:** create `test_gaia_conformance.py`; extend `gaia_test_support.py`
only if a real test-owned forwarding endpoint helps. Production changes
only to correct confirmed defects under the approved spec, separately
reviewed; never relax expected values or expand contract scope.

**Interfaces:** Use real `GaiaReceiverServer`/model and
`GaiaReceiverClient` from prior tasks. Test-owned `UdpRoute` holds a
bound UDP endpoint between one client and server, records exact bytes,
direction and source, forwards requests/replies unchanged by default,
can suppress a selected request before forwarding, or
hold/drop/duplicate/replace a selected response after actual receipt
from the server. Explicit event barriers and manual release, no blocking
unrelated forwarding. For unexpected peer use another owned bound
socket; direct real peers for model multi-client tests. Route actions
are out of band, never wire commands; a corrupted response never
replaces bytes stored by the server.

- [ ] **Step 1: Write integration and independent adversarial tests.**
  `test_end_to_end_all_methods`: real isolated server/client on
  loopback, validate twelve methods, raw independent readbacks through
  another peer, matching units/typed values and state isolation;
  channel fault 1100 versus client error, unfault and unchanged readback.
  `test_lost_response_and_lost_request`: initialize drain 1=10; forward
  SETD 1 250, drop actual ACK; timeout unknown, captured write count 1,
  fresh read reports 250. Then drop request SETD 1 300 before server,
  timeout unknown, observed code remains 250. No request ID reuse.
  `test_delayed_request_after_readback`: hold SETD 1 400 until first
  timeout unknown and fresh read confirms 250, release held request,
  independently observe 400; neither read attributes earlier execution.
  `test_unrelated_frames_and_fixed_deadline`: active write/known ID,
  inject correct-looking ACK from other bound peer, wrong ID from
  configured peer, invalid frame with matching suffix, late duplicate of
  prior response; none complete. Valid reply then succeeds. Repeat
  without valid reply while peer delivers bounded noise through the
  original deadline: timeout, one send and deadline not extended
  (use generous scheduling margin and an outer watchdog; no microsecond
  performance assertion).
  `test_delayed_duplicate_corrupt_response`: retain actual ACK beyond
  deadline; new fresh call, deliver old ACK plus duplicate then valid
  new response; only new response completes. For next write corrupt
  matching strictly framed ACK to wrong channel, GaiaProtocolError
  unknown, subsequent raw read observes applied code; replay captured
  exact original request via same forwarding peer and independently
  compare original normal cached reply (not corrupt bytes). Verify
  duplicated requests did not execute again by writing another code
  before replay. Separately corrupt framing and assert it is discarded.
  `test_close_and_recovery_integration`: close/cancel while route holds
  response after execution, evidence remains unknown, later client
  fresh read sees execution, never automatic retry; repeat with
  explicit client socket failure/reopen in the task-5 controlled
  fault fixture. Close server/client/route and collect all tasks.
  `test_concurrent_clients`: two distinct endpoints operate while
  holding one response; another client's write succeeds without
  waiting for release; final fresh read matches final applied write
  in known server order; a second call on busy client is rejected
  locally, no wire. No race assertion equating send order to receive order.

- [ ] **Step 2: Run test suite, diagnose discrepancies.**
  `.venv/bin/pytest -ra systems/dummy/tests/test_gaia_simulator.py systems/dummy/tests/test_gaia_client.py systems/dummy/tests/test_gaia_conformance.py`.
  Expect behaviors from approved spec, not necessarily failure if
  preceding implementation is correct. For any failure distinguish test
  oracle, environment, implementation or specification defect; add
  targeted failing regression before a permitted implementation fix.
- [ ] **Step 3: Record coverage for every contract scenario.**
  Map independent tests to all 16 scenarios from contract YAML by
  stable ID: identity_reads, raw_codes_and_isolation, enable_disable,
  fixed_board_reads, invalid_frames, invalid_commands_or_arguments,
  channel_fault, duplicate_request, cache_limits_and_restart,
  multiple_clients, client_rejection, discard_unrelated_responses,
  lost_write_and_readback, delayed_duplicate_corrupt_recovery,
  simulator_scope, replay_across_fault_change. Use the scenario map in
  Task 7 documentation; cross-check all 14 requirements and eight error
  pairs. Ensure the tests independently cover exactly the outcomes, not
  just an existence of names. No need to introduce a generic generator.
- [ ] **Step 4: Run new tests repeatedly** (three separate pytest
  invocations of the three files, no flaky rerun masking), then run
  `.venv/bin/python tools/validate_contracts.py contracts/examples/indicator.yaml systems/dummy/contracts/models/*.yaml`
  and `.venv/bin/pytest -ra tests/test_contracts.py`.
  Run `.venv/bin/pytest -ra` for the full repository regression from
  the root, including applicable Dummy/browser/installation/NATS tests.
  Confirm actual counts, reasons for skips and unrun tests, and
  prerequisites; required Chrome/NATS/services as applicable to existing
  tests. If missing, report the affected evidence and arrange the
  maintainer's local run; don't declare acceptance prematurely.
- [ ] **Step 5: Independent review and commit.** Review all requirements
  against approved wire/contract, actual test assertions and remote
  diff. Stage only intended test files and explicitly reviewed defect
  fixes. Commit `Verify Gaia-inspired UDP conformance and transport faults`
  through the maintainer/manual workflow; record both agent and
  maintainer results and exact verified commit.

### Task 7: Document operation, design and verification

**Files:** create
`systems/dummy/docs/fictitious_gaia_receiver_verification.md`.

**Interfaces:** the foreground module and typed Python API from tasks
4–5; independent scenario tests and exact measured results from task 6;
approved protocol/contract remain unchanged.

- [ ] **Step 1: Write the documentation.** Include:
  - source checkout launch
    `PYTHONPATH=src:systems/dummy/src .venv/bin/python -m synqaro_dummy.hardware.fictitious_gaia_receiver --host 127.0.0.1 --port 12400`,
    installed interpreter equivalent, port zero for tests, readiness
    output, Ctrl-C shutdown, explicit endpoints, no untrusted network
    or physical hardware use; not a registered simquaro model.
  - runnable small async client example using open, identity,
    set_drain_code(1, 250), get_drain_code(1), enable/disable and
    close in finally, aimed exclusively at the fictitious loopback
    simulator; full typed method/return/units and exception table,
    unknown write even on close/cancel and fresh read only observational,
    explicit healthy/failed socket recovery/no retry.
  - approved differences from original Gaia, i.e. strict length/framing,
    correlation ID, simplified error pairs, deterministic state,
    added GETEN, bounded cache/volatile state/limited command set,
    no actual boards or firmware certification.
  - source/commit references and requirement/scenario-to-test map
    with exact test names and asserted observable outcomes. Actual
    commands, Python/platform, new test/full regression counts and
    exceptions, limitations and any outstanding evidence. Do not
    prefill a result as passed; cite the verified test commit(s) and
    distinguish maintainer-run from agent-run.
  - evaluate what the alternative protocol demonstrated at the
    hardware communication boundary and what still needs a follow-up
    Device/interface assessment. No new architectural proposal
    represented as approved.
- [ ] **Step 2: Independently execute documented local-only example
  with owned ephemeral loopback endpoint, including identity, write,
  observed read, enable/disable and cleanup.** Verify all paths and
  names and compare scenario coverage to approved YAML. Run
  `git diff --check`; if code changed, rerun affected tests and full
  applicable regression. Record actual evidence.
- [ ] **Step 3: Review acceptance and commit.** Maintainer commits
  `Document Gaia-inspired hardware operation and verification`.
  Verify remote commit, final diff and evidence and issue tasks
  separately. Link the documentation in #68; only mark tasks complete
  on verified evidence. Obtain maintainer approval for final merge.
  Keep Device and shared infrastructure changes for a separate issue.

## Reading and change control

The working baseline for this plan is the verified approval commit above.
Read the authoritative documents at that SHA (and refresh them before each
task). Root `AGENTS.md` is the only applicable AGENTS.md in the verified
tree. For package and test conventions consult `README.md`,
`docs/ai_project_context.md`, `docs/control_system_separation.md`,
`docs/control_system_installation.md`, `systems/dummy/docs/getting_started.md`,
root and Dummy `pyproject.toml`, `systems/dummy/tests/conftest.py`, and
existing model-specific client/server/tests listed above. The default
hardware protocol is a comparison, not a specification for this model.
The plan leaves compatible physical firmware empty and preserves the
existing contract revision and architecture. If the plan's proposed
internal Python API needs adjustment without behavioral change, document
that in the relevant patch and review it; any shared interface or
substantive contract change requires a separate explicit decision.
