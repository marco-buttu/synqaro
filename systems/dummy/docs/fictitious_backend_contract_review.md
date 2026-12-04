# Fictitious backend hardware contract — review 0.2

**Issue:** [#48](https://github.com/marco-buttu/synqaro/issues/48). **Date:** 2026-12-03. **Status:** approved on 2026-12-03. The [YAML contract](../contracts/models/fictitious_backend.yaml) and [SQDP specification](fictitious_backend_data_protocol.md) are approved together. This record preserves the interview, follow-up decisions, draft validation and formal approval.

## Scope and fit assessment

The second hardware model exercises a different problem from receiver tuning: time-based single/continuous spectral acquisition and bounded scientific data streaming. Existing shared control protocol v1 provides generic verbs, correlation, validation, asynchronous lifecycle, descriptors and recovery. It intentionally does not specify bulk or continuous scientific data. Extending its ASCII messages to carry arrays would conflict with the 4096-byte bootstrap/frame limit and couple telemetry to control. A separate model-specific TCP data plane meets the requirement without changing the shared protocol, framework, installer, or receiver contract. The maintainer agreed to keep SQDP and its library inside Dummy and generalize only after concrete reuse needs emerge. No shared-extension dependency is requested. If implementation reveals one, stop the affected work and obtain separate approval. Evaluate frontend fit only after backend implementation; no generic GUI architecture is assumed.

## Interview decisions

The hardware team/project maintainer confirmed decisions 1–34 in the 2026-12-02 interview and decisions 35–41 in the subsequent review, completed by 2026-12-03. The numbered entries correspond to the interview; formal approval of the complete revision is recorded separately below.

| Decision | Confirmed behavior |
|---|---|
| 1 | Fictitious spectrometer, no real hardware or physical firmware. |
| 2 | Single spectrum or indefinite continuous acquisition. |
| 3–5 | Bandwidth in MHz, channels, integration_time in ms; derived resolution, no rounding. Bandwidth 100–1000 step100 default500; channels 128/256/512/1024/2048/4096 default1024; integration 100–10000 step1 default1000. Read at any time, change only idle, verified application. |
| 6–7 | Two fieldless mutually exclusive procedures; cancel throughout; discard partial, retain completed. Confirm stop within 5000 ms or STOP_TIMEOUT; no invented terminal outcome, later verified stop or explicit recovery reboot. |
| 8 | Spectrum identity/index, integration start/end, snapshot settings and simulated uncalibrated power values, noise floor and artificial line. |
| 9–10 | Separate ASCII control and TCP data planes; fixed header, JSON metadata, big-endian float32 payload. No hardware NATS. |
| 11–13 | Acquisition independent of clients; non-destructive ring of 100, oldest eviction, across acquisitions, independent cursors, maximum four data clients. No delivery guarantee or authentication on trusted network. |
| 14–16 | Boot identifier, global per-boot one-based sequence, one-based spectrum index; live/earliest/resume; inclusive resume, explicit gaps, wrong boot or future sequence refused. |
| 17–19 | Five frame types; SQDP magic, 16-byte header, uint16 version/type, uint32 lengths; metadata <=4096 and payload <=16384. Framing/handshake 2s, blocked send 5s; close bad connections, no idle timeout/resync. |
| 20–21 | Read-only produced/evicted/occupancy/data_clients/current acquisition ID; discovery data protocol version, data port, capacity and client limit. |
| 22–23 | UTC microsecond representation when trusted, null spectrum timestamps otherwise and CLOCK_UNTRUSTED; monotonic timing. Reboot defaults, empty ring, reset counters, new boot identity, old outcomes unknown, no automatic acquisition. |
| 24–25 | Acquisition/configuration/stop/clock failures and communication faults; preserve committed spectra and atomic old setting; explicit recovery, no automatic restart. |
| 26 | Control disconnect does not stop acquisition or data plane; any admitted trusted client can inspect/cancel, no owner lease/watchdog. |
| 27 | General activity and named procedure states use receiver conventions, including never_started vs unknown; retain latest execution per procedure. Single progress percentage, continuous completed count. |
| 28 | Read 100 ms, set 500 ms, each spectrum integration time + 500 ms maximum, controlled stop 5000 ms; ACQUISITION_TIMEOUT on exceeded execution limit. |
| 29 | Reboot only idle or recovery from STOP_TIMEOUT; ordinary running/cancelling BUSY. |
| 30 | Hardware generates acquisition UUID, independent of request and Device operation ID. |
| 31 | Ordered relative uniform frequency channels, finite nonnegative power, no receiver coupling. |
| 32 | Independent data reconnect with resume, explicit gaps, no duplicate delivery, stop on new boot, no extra unbounded buffer. |
| 33 | Verify subscribed hardware_id and boot_id against control-discovered identity, not authentication. |
| 34 | SQDP and library in Dummy; defer generalization until justified. |
| 35 | Reuse receiver control transport limits and client defaults; explicit MHz/ms, no units for dimensionless quantities, no implicit conversion, no sampled_at on property reads. |
| 36 | Model error catalog; genuine acquisition failure takes precedence over cancellation; retain original error through STOP_TIMEOUT, one stop deadline, actual single success can win cancellation race. |
| 37 | Both integration timestamps null if UTC loses trust at any point or jumps backward; visible CLOCK_UNTRUSTED, monotonic integration unaffected; recover timestamps on subsequent trustworthy integrations. |
| 38 | Relative bin center for zero-based i: -B/2 + (i + 0.5)*B/N MHz; no separate frequency array. |
| 39 | SQDP types 1–5; strict JSON types and keys, finite numbers, direction/phase validation, exact spectrum payload length, no payload on other messages; version 1 only. |
| 40 | subscribed.start_sequence is logical cursor even if evicted; inclusive gap endpoints; advance only after complete validated spectrum or gap handed to caller, not on partial receipt; no processing/persistence guarantee. |
| 41 | SQDP error catalog; close only affected connection; retry transient disconnect/timeouts/capacity, stop on incompatibilities and protocol violations; 2000 ms connect, 5000 ms retry pause; no heartbeat or idle timeout. |

## Control profile formalization

These specify wire-level details within the agreed profile, not silently inherited hardware behavior. The shared grammar, response correlation, common errors, sample timestamp semantics, and staged control recovery remain unchanged. Use model-specific control limits equal to the existing receiver transport profile (4096 bytes including LF, 2000 ms incomplete-frame deadline, four pending requests per connection). Reuse client defaults 2000 ms response/connection attempt, 5000 ms retry pause, 500 ms status polling. Do not reinterpret a response timeout as hardware failure or replay a modifying request.

The YAML lists the required flat descriptor fields, with `sampled_at_properties=[]`: configuration settings/counters are current state rather than new scientific samples. Spectra have their own integration timestamps. The descriptor's per-instance data port is separate from control port; no fixed default port is prescribed here. Validate descriptor coherence and bootstrap identity; refuse incompatible writes. Units are MHz for bandwidth and spectral_resolution, ms for integration_time; no unit field for channels and dimensionless counts. Accept integral numeric values only; use shared INVALID_TYPE, OUT_OF_RANGE and INVALID_PARAMETER (OFF_GRID/UNSUPPORTED_VALUE) as appropriate. No implicit unit conversions. Examples (literal LF terminates each frame):

```text
#set <id=10>: name=bandwidth, value=500, unit=MHz
#ok <id=10>: name=bandwidth, value=500, unit=MHz
#get <id=11>: name=channels
#ok <id=11>: name=channels, value=1024
#get <id=12>: name=spectral_resolution
#ok <id=12>: name=spectral_resolution, value=0.48828125, unit=MHz
#run <id=13>: name=acquire_single
#accepted <id=13>
#status <id=14>: name=acquire_single
#ok <id=14>: name=acquire_single, state=running, acquisition_id="3c14736f-b03b-40ab-b445-1c0515145d1d", progress=50
```

General status contains health (`ok`, `fault`, `unknown`), activity (`idle`, `acquiring_single`, `acquiring_continuous`, `unknown`), always-present current confirmed fault_codes list, boot_id, and optional booted_at when trustworthy. Known active fault takes precedence; healthy requires sufficient diagnostic evidence, otherwise unknown. No claim of idle until verified stop. The named status retains acquisition_id, state, optional trustworthy started_at/finished_at, error_code when failed, single `progress` (0–100) or continuous `spectra_completed`. `never_started` and `unknown` are query-only, not invocation states. Omit nonapplicable fields rather than inventing values. Fresh initialization with positive knowledge may return never_started; reboot clears knowledge of prior history and returns unknown until a new attempt. Current acquisition_id unavailable returns `VALUE_UNAVAILABLE, reason=NO_ACTIVE_ACQUISITION`. The backend uses hardware-generated UUIDs; acceptance remains acceptance, not completion or proof of receipt. Query named status to obtain identity, noting another accepted invocation may replace retained history.

Model errors: `ACQUISITION_FAILED`, `CONFIGURATION_FAILED`, `ACQUISITION_TIMEOUT`, `STOP_TIMEOUT`, `CLOCK_UNTRUSTED`. An active fault is a confirmed continuing condition, not necessarily every historical failure. Fault restrictions are specific: confirmed acquisition/configuration faults block affected modifying work until resolution; clock fault does not block integration. Reads/status remain available if valid. During a failure-triggered stop report nonterminal cancelling; retain initiating failure through a STOP_TIMEOUT and report failed after verified stop. A genuine failure during cancellation takes precedence over cancelled; actual single successful completion can win a cancellation race. Repeated cancels do not reset the deadline, terminal cancel NOT_RUNNING. Reboot may interrupt uncertain stop only as explicitly authorized by the contract. The reboot accept reply is transmitted before restart where possible, with bounded transport handling, not a new acknowledgment protocol. No guaranteed terminal deadline during unresolved stop; the per-spectrum deadline initiates stop, not a false terminal state.

## Data-plane formalization

The companion SQDP specification makes the agreed framing precise: type IDs 1–5, exact field schemas, strict validation, inclusive gap endpoints, start_sequence equal to logical cursor even when data were evicted, one bounded in-flight frame per client, bounded four-slot admission including handshake, no idle heartbeat. Client retry defaults reuse existing control values, but recovery state is independent; cursor advances after handoff of complete validated data/gap, not on partial receive. If initial subscribed is lost, retry original mode and expose uncertainty; no lossless promise. Different boot or hardware identity and deterministic incompatibility require caller action. See companion for exact error and deadline semantics.

Additional model details: channel centers at half-bin offsets from the band edges, rather than assigning a bin to an edge; if UTC is untrusted at any time in an integration or moves backward, both timestamps null; no artificial catch-up spectra after a delay. These are model semantics, not changes to common protocol or physical guarantees.

## Sources consulted and revision record

The source record uses blob SHAs obtained from GitHub file responses, not an assumed checkout revision. A request for the earlier reported main commit returned 404 for the schema/authoring guide; those and the remaining checks were retrieved from main instead. The workflow blob on main differs from the earlier reading; its current approval and assessment rules were consulted. No unresolved change to the agreed hardware behavior was identified in the consulted sections. The receiver is a reference for conventions only, not authority for backend-specific behavior.

| Source | Revision/blob SHA |
|---|---|
| AGENTS.md | 86781ada3085470c75368e3af7952f89d7e893a2 |
| docs/hardware_integration_workflow.md | 967b992a9555c41d2d4acca4510b4d1116f3f30a (current main approval/assessment sections; earlier workflow read also consulted) |
| docs/hardware_contract.md | dd54462a85d3b72d2847e4db5832faf494502186 |
| README.md | 12be4aec467555fb2270874c2505febeb5fa056c |
| contracts/README.md | 3e37a5f1101191991d6f2e3e033638121ec37e75 |
| contracts/schema-v1.json | b11eb1ff8eda606335903077a6423e064c78daa3 |
| tools/validate_contracts.py | c68651621a1d349f7965d2f85daef97d59efa308 |
| docs/hardware_protocol.md | ce04fb587cacd6c3a9df7336442e9d2d9fcfa635 |
| systems/dummy/contracts/models/fictitious_receiver.yaml | revision 0.2; fe8cc157058c53c01fe353d37055979655704628 |
| docs/control_system_separation.md | 9f99cd7a4ae84300237b965934b00d0f96434f61 |
| docs/control_system_installation.md | 819f0e9dc8dc330dda16664dc7cbb5e279b26418 (relevant ownership and installation excerpts) |
| docs/ai_project_context.md | 177a1d9071fd13c49474d7bc43f3eac260c7510d (relevant architecture excerpts) |
| Issue #48 | task and scope retrieved 2026-12-02 |
| Maintainer interview and review | 2026-12-02 to 2026-12-03, decisions 1–41 above |

## Revision 0.2 review notes

Decisions 35–41 resolve the three blocking groups from 0.1. All included requirements are marked confirmed within the agreed scope; the contract itself remained a draft until formal approval. The exact field names and ancillary implementation-neutral details carried over from 0.1 (including OFF_GRID/UNSUPPORTED_VALUE, NO_ACTIVE_ACQUISITION, status field presence, four admission slots including handshakes, handshake response deadline, retrying the original mode if no valid subscribed arrived, bounded in-flight frame, and no synthetic catch-up spectra) were not voted on individually. They were presented as part of the exact revision and are covered by the subsequent formal approval. No new framework abstraction or shared-protocol extension is introduced. For decision 41, a detected malformed/oversized server frame terminates automatic recovery, whereas an incomplete frame interrupted by EOF or timeout is retryable; unknown error codes are preserved and stop automatic retry. A dedicated verification scenario covers that distinction.

## Validation and approval gate

Validation performed 2026-12-03: all twelve source-file blob SHAs listed above were checked against GitHub main and remain unchanged; issue #48 remains open with the same task and scope. The validator and schema were extracted from the existing section-6 archive and checked against the corresponding Git blob hashes above. Running the repository validator on the revision 0.2 YAML returned exit code 0 (`valid structure/consistency; not approval or proof of hardware behavior`). Additional consistency checks confirmed 30 confirmed requirements, 13 simulator scenarios covering every requirement, 4 explicit exclusions, no blocking open items, unchanged structured properties/procedures/control error catalog, and draft status with null approval. This establishes authoring format/consistency, not semantic approval, wire conformance or runtime behavior. No implementation or conformance test was run. Independent scenarios are in the YAML. The physical platform, calibrated power, external synchronization, data storage, production access controls, independent safety mechanisms, backend Device and orchestration are excluded. GUI fit assessment remains required by issue #48; architectural changes are not authorized.

The three previously blocking review groups were resolved by decisions 35–41. The draft was presented for explicit approval of revision 0.2 and its scope. The approval below was given in the review conversation; the repository and issue have not yet been updated. Publish the reviewed documents and link this approval record from issue #48 before starting implementation, preserving the reviewed draft as evidence.

## Formal approval

- Approver: Marco Buttu, project maintainer and hardware-team approver.
- Date: 2026-12-03.
- Approved revision: hardware contract 0.2 and its companion SQDP v1 specification.
- Evidence: in the contract-review conversation, the assistant explicitly requested formal approval of revision 0.2 and the related SQDP specification; the maintainer replied `Ok, approvo`.
- Reviewed artifact: `synqaro_issue48_contract_draft_v0.2.zip`.
- SHA-256 of reviewed archive: `5ae7588969d92e602861cbc389aaedf9c1fd6e61099c7b4afe33e74f0a41c2c8`.
- Scope: the approved model-specific hardware behavior and SQDP, simulator, communication library, applicable fault injection, independent verification and documentation within issue #48. GUI fit evaluation remains required; no GUI architectural change, backend Device, orchestration, framework change or shared-protocol extension is authorized by this approval.
- Approval changes only status, provenance and review metadata. No behavioral requirement, wire field, error meaning, verification scenario or exclusion was changed. The revision remains 0.2. Approval does not establish implementation or physical-hardware conformance.

The repository and issue have not been modified by this approval-record preparation. The exact approved files and evidence must be versioned and linked from issue #48 before implementation begins.


### Approved-version validation

On 2026-12-03, the repository's authoring validator (blob `c68651621a1d349f7965d2f85daef97d59efa308`) and schema (blob `b11eb1ff8eda606335903077a6423e064c78daa3`) were verified by Git blob hash and the validator returned exit code 0 for the approved contract. A parsed YAML comparison against the reviewed archive confirmed that only approval status/evidence and SQDP source revision metadata changed. A line-by-line comparison confirmed that the SQDP body is unchanged; only its introductory approval notice changed. No runtime or simulator conformance tests were run.
