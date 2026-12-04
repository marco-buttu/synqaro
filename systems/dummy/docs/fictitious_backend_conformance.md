# Fictitious backend contract-conformance matrix

Issue [#48](https://github.com/marco-buttu/synqaro/issues/48), approved
[hardware contract 0.2](../contracts/models/fictitious_backend.yaml) (Git blob
`2d6555684b91dcd7d1eee59880c2135450098123`),
[SQDP v1](fictitious_backend_data_protocol.md) (Git blob
`be339e7d7e1d93604d1e7c4de14c273f1abed5e9`). Source baseline:
`fix-issue-48` at `1827e1a6d05d22e34fd53c3924d568d185617122`.

This matrix indexes all 13 named scenarios and their requirement references in
revision 0.2. It records selected simulator and client verification evidence,
not certification of real hardware or exhaustive proof of conformance. The
contract and SQDP specification are the oracle; this matrix does not redefine
requirements. The GUI evaluation previously tracked in #48 (also mentioned in
the contract's `boundary` and `higher_layers`) is deferred to
[#54](https://github.com/marco-buttu/synqaro/issues/54) by maintainer decision on
2026-12-04. This is a scheduling/scope change to the issue, not a change to the
approved hardware behavior. No GUI, Device or orchestration work is included.

## Evidence and independence

The new [cross-plane tests](../tests/test_backend_conformance.py) issue literal
ASCII control requests and use independently encoded/decoded SQDP frames. They
observe responses, public counters, procedure status and the actual binary32
payload rather than using the simulator's internal ring, settings or counters as
the expected result. They reuse the existing test harness for listener lifetime
and manual clock control; the local fault-control helper invokes the public
simulator-only management socket. This is a white-box fixture with black-box
behavioral observations, not a separate hardware implementation. Expected
values are explicit, not generated from the model or contract projection.

The earlier profile, client, simulator, transport, worker and fault tests remain
part of the evidence. Some inspect internal state or use production codecs or
controlled transport doubles; those checks complement independent raw-wire
oracles rather than substituting for them. See the
[implementation record](fictitious_backend_implementation.md) for the individual
phase evidence and limitations.

## Scenario matrix

Each row names the scenario, its associated requirement keys, representative
regression tests and the assertions supported by them. All listed test modules
were included in the selected run below. A row indicates that the scenario has
executable evidence; it does not claim every possible input, interleaving, fault
combination or timing has been exercised.

| Contract scenario | Requirement keys | Representative executable evidence | Verified behavior and qualification |
| --- | --- | --- | --- |
| `scope_descriptor` | `scope`, `boundary`, `descriptor`, `configuration_wire`, `control_recovery` | [Profile](../tests/test_backend_profile.py): `test_descriptor_matches_independent_fixture`, `test_incompatible_descriptor`; [Control client](../tests/test_backend_control_client.py): `test_incompatible_bootstrap_blocks_writes`, `test_read_only_client`; [Conformance](../tests/test_backend_conformance.py): `test_literal_setting_boundaries_and_rejected_requests`, `test_cross_acquisition_wire_snapshot_and_cancel_ordering`; [Runtime](../tests/test_backend_runtime.py) | Independent literal flat descriptor expectations; wrong identity/limits and read-only writes rejected; unsupported control verb rejected; actual advertised data endpoint used over TCP. Worker and model are independent of receiver activity. |
| `setting_boundaries` | `configuration_values`, `configuration_access`, `configuration_wire`, `channel_centers` | [Profile](../tests/test_backend_profile.py): `test_valid_settings`, `test_rejected_settings`, `test_reject_noninteger_wire_tokens`; [Conformance](../tests/test_backend_conformance.py): `test_literal_setting_boundaries_and_rejected_requests`, `test_cross_acquisition_wire_snapshot_and_cancel_ordering`; [Fault control](../tests/test_backend_fault_control.py): `test_persistent_configuration_fault_through_local_control` | All bandwidth grid points and channel choices, representative integration boundaries, invalid values/types/units/duplicate and unknown fields; unchanged readback on error, failed apply preserves previous value. Nominal channel width checked numerically. Individual bin centers follow the specified index convention; there is no separate center array or physical calibration to compare. Descriptor time limits checked; no load/latency certification. |
| `single` | `acquisition`, `identity`, `history`, `timing`, `spectra`, `channel_centers`, `status_wire` | [Simulator](../tests/test_backend_simulator.py): `test_single_and_configuration`; [Conformance](../tests/test_backend_conformance.py): `test_cross_acquisition_wire_snapshot_and_cancel_ordering` | One completed spectrum, matching UUID/boot, one-based indices, immutable settings, finite nonnegative float32 values, progress before completion and terminal success; conflicting starts and setting changes refused. Simulated line/noise tested in the producer test, not calibrated against physical signals. |
| `continuous` | `acquisition`, `history`, `identity`, `timing`, `spectra`, `buffer`, `diagnostics` | [Simulator](../tests/test_backend_simulator.py): `test_continuous_ring_and_reboot`; [Data server](../tests/test_backend_data_server.py): `test_independent_wire_and_modes`, `test_slow_client_gap_and_independent_acquisition`; [Conformance](../tests/test_backend_conformance.py): `test_cross_acquisition_wire_snapshot_and_cancel_ordering`, `test_utc_trust_and_no_backlog_over_wire` | More than 100 spectra without subscribers; bounded ring, count not percent, continuous operation, no catch-up backlog, attach/detach without changing acquisition ownership. Slow sends are gated deterministically rather than reproducing every kernel buffering condition. |
| `stop_and_race` | `stop`, `stop_detail`, `timing`, `history`, `faults` | [Simulator](../tests/test_backend_simulator.py): `test_stop_timeout_and_late_confirmation`; [Conformance](../tests/test_backend_conformance.py): `test_cross_acquisition_wire_snapshot_and_cancel_ordering`, `test_stop_deadline_failure_and_explicit_retry_over_wire` | Cancellation before completion discards partial data; cancellation after completion returns NOT_RUNNING without replacing success. Repeated cancel does not extend stop budget; unconfirmed stop remains nonterminal and blocks work; late confirmation resolves outcome. Tests exercise selected orderings, not all possible event-loop races. |
| `execution_failure` | `faults`, `fault_codes`, `timing`, `stop_detail`, `configuration_access` | [Simulator](../tests/test_backend_simulator.py): `test_timeout_retains_original_failure_and_recovery_reboot`, `test_stop_timeout_and_late_confirmation`, `test_setting_failure_and_clock_faults`; [Fault control](../tests/test_backend_fault_control.py): `test_persistent_configuration_fault_through_local_control`; [Conformance](../tests/test_backend_conformance.py): `test_stop_deadline_failure_and_explicit_retry_over_wire` | Per-integration stall crosses deadline; overlapping failure and stop fault do not replace the original terminal cause; preserve already committed data, reject incompatible work, retain verified setting, clear faults and require explicit restart. Manual monotonic time controls boundary observations. |
| `restart` | `reboot`, `identity`, `history`, `status_wire`, `buffer`, `diagnostics` | [Simulator](../tests/test_backend_simulator.py): `test_continuous_ring_and_reboot`, `test_timeout_retains_original_failure_and_recovery_reboot`; [Fault control](../tests/test_backend_fault_control.py): `test_reboot_with_lost_acceptance_resets_boot_and_ring`; [Data server](../tests/test_backend_data_server.py): `test_reboot_closes_data_and_binds_again`; [Runtime](../tests/test_backend_runtime.py): `test_worker_start_reboot_and_stop_both_endpoints`, `test_worker_startup_failure_releases_owned_resources` | Reboot rejected during ordinary active work; recovery reboot allowed after STOP_TIMEOUT. Actual worker/control restart closes old data connections, changes boot, restores defaults, empties ring, invalidates old history and rebinds both ports; no acquisition replay. |
| `utc` | `clock`, `clock_detail`, `faults`, `spectra` | [Simulator](../tests/test_backend_simulator.py): `test_setting_failure_and_clock_faults`; [Conformance](../tests/test_backend_conformance.py): `test_utc_trust_and_no_backlog_over_wire` | Trustworthy six-digit UTC timestamps, both null on temporary distrust/backward UTC movement, visible active fault, subsequent trustworthy interval, unchanged prior replay and no synthetic catch-up spectra. Simulated clock observations do not establish physical clock accuracy or detection of arbitrary host jumps between observations. |
| `buffer_modes` | `buffer`, `subscriptions`, `diagnostics`, `data_wire` | [Data server](../tests/test_backend_data_server.py): `test_independent_wire_and_modes`, `test_invalid_subscription`, `test_fragmentation_future_sequence_extra_bytes_and_idle_eof`, `test_handshake_slots_and_absolute_deadline`; [Conformance](../tests/test_backend_conformance.py): `test_cross_acquisition_wire_snapshot_and_cancel_ordering` | Live/earliest/resume, retained/evicted/next/ahead/wrong boot, inclusive gap, independent cursors, four-slot admission and non-destructive reads; retained spectra keep old acquisition settings. |
| `wire_frames` | `framing`, `data_limits`, `data_wire`, `verification` | [Data server](../tests/test_backend_data_server.py): `test_bad_header`, `test_codec_independent_float_and_metadata_validation`, `test_partial_frame_timeout_and_coalesced_messages`, `test_send_deadline_covers_blocked_transport`, `test_data_failure_leaves_other_client_and_control_usable`; [Data client](../tests/test_backend_data_client.py): `test_invalid_stream_closes_without_advancing_cursor`; [SQDP faults](../tests/test_backend_sqdp_faults.py): `test_public_injection_wire_and_one_shot` | Independent raw headers/JSON/float bytes, segmentation, coalescing, invalid type/length/value and extra client bytes; bounded failure without resynchronization, no delivery of malformed data; other clients and acquisition isolated. Blocked drain and shortened deadlines use controlled doubles; no physical throughput measurement. |
| `data_reconnect` | `data_recovery`, `recovery_detail`, `subscriptions`, `identity` | [Data client](../tests/test_backend_data_client.py): `test_recovery_after_spectrum_gap_and_partial_frame`, `test_terminal_recovery_errors_preserve_cursor_and_diagnostics`, `test_recovery_close_or_cancel_is_prompt`; [Data server](../tests/test_backend_data_server.py): `test_logical_subscription_recovers_after_real_ring_eviction_and_stops_on_reboot`; [Combined client](../tests/test_backend_client.py): `test_data_recovery_does_not_depend_on_control_connection`, `test_new_boot_requires_explicit_new_subscription`; [SQDP faults](../tests/test_backend_sqdp_faults.py): `test_gap_injection_resumes_without_skipping_gap` | Resume from last delivery with exact inclusive gaps and no duplicates, independent of control availability; stop on identity/boot mismatch; promptly interrupt pending receive or retry. |
| `data_retry_policy` | `data_wire`, `recovery_detail`, `data_limits` | [Data client](../tests/test_backend_data_client.py): `test_unobserved_initial_acceptance_retries_original_mode`, `test_initial_capacity_refusal_is_known_and_retryable`, `test_partial_frame_timeout_recovers_without_advancing`, `test_terminal_recovery_errors_preserve_cursor_and_diagnostics`, `test_complete_invalid_stream_frame_is_not_retried`, `test_recovery_defaults`, `test_failed_initial_attempt_recovers_after_pause`, `test_idle_receive_and_explicit_close_or_cancel`; [SQDP faults](../tests/test_backend_sqdp_faults.py): `test_public_injection_client_recovery_and_terminal_errors` | EOF/partial frame/capacity retry, original initial mode and uncertainty, retry bounds and pauses, protocol/peer-error terminal policy, cursor unchanged on incomplete delivery, idle stream without application timeout. Timeouts accelerated in selected tests with defaults separately checked. |
| `control_uncertainty` | `control_recovery`, `history`, `configuration_access`, `reboot`, `faults` | [Control client](../tests/test_backend_control_client.py): `test_uncertain_set_is_not_replayed`, `test_uncertain_run_refreshes_procedure_without_replay`; [Fault control](../tests/test_backend_fault_control.py): `test_lost_set_reply_managed_recovery_does_not_replay`, `test_run_disconnect_and_lost_cancel_keep_acquisition_owned_by_hardware`, `test_reboot_with_lost_acceptance_resets_boot_and_ring`, `test_delayed_control_reply_does_not_block_other_control_or_data`; [Combined client](../tests/test_backend_client.py): `test_new_subscription_requires_fresh_valid_control_evidence` | Public delay/loss/disconnect after effects, observer can query/cancel accepted work, no silent replay, validated descriptor/status and relevant state refresh. Controlled managed-client peers complement real simulator fault tests; not an exhaustive matrix of every control fault on every command. |

## Execution record: phases 7.1 and 7.2 (2026-12-04)

The local source tree was reconstructed from the archived checkout and previous
patches, not cloned. All backend model/profile source files and the nine
pre-existing backend test modules, shared `src/simquaro` and
`src/synqaro_protocol` Python files, system registration/configuration, test
association fixtures, validator, framework model-delivery tests and the edited
implementation-document preimage were compared by Git blob hash with baseline
`1827e1a`. The required workflow, contract guidance, schema, README, protocol,
separation/installation guidance, receiver contract, backend contract/review,
SQDP specification and approved startup/fault-delivery proposals match their
published blobs. The checkout as a whole has not been proven identical to the
repository. The historical local `docs/ai_project_context.md` also differs from
that baseline; it was not used as a verification oracle.

Python 3.13.5 selected execution: **322 tests and 37 subtests passed**, including
six new cross-plane cases (three setting-boundary parameters and three other
cases). Contract schema/consistency validation and the generated data freshness
check both passed. Commands for reproduction from the actual checkout with the
local development environment prepared:

```sh
.venv/bin/python tools/validate_contracts.py systems/dummy/contracts/models/fictitious_backend.yaml
.venv/bin/python systems/dummy/tools/generate_backend_contract.py --check
.venv/bin/pytest -q \
    tests/simquaro/test_model_delivery_faults.py \
    tests/simquaro/test_protocol_transport.py \
    systems/dummy/tests/test_backend*.py \
    systems/dummy/tests/dummy_tests/simquaro/test_faults.py \
    systems/dummy/tests/dummy_tests/simquaro/test_wire_faults.py
```

## Final verification and closure record (2026-12-04)

| Verification | Evidence | Outcome |
| --- | --- | --- |
| Contract schema/consistency and generated definitions | Development-agent checks in phases 7.1/7.2 | Passed |
| Selected behavioral suite and 13-scenario matrix | Development-agent run in reconstructed checkout | 322 tests and 37 subtests passed |
| Full checkout regression | Maintainer report: "Tutti i test passano, fatto tutto" after phases 7.1/7.2, commit `d4948184322d2ac183c976cd66a16727e871279c` | Passed as reported; exact counts, skips and browser/optional coverage not supplied |
| Installed-wheel smoke check | Development-agent isolated wheel installation; public CLI and TCP, build sources removed | Passed twice; bypassed public installation and dependency resolution |
| Opt-in public installed-system test | Maintainer report: "Il test passa, tutto fatto" after phase 7.3, commit `2c11951eeb908ab28ab0276d8b04b6299b5ca183` | Passed as reported |

The last check is the [installed backend test](../tests/test_backend_installation.py),
run with `SYNQARO_REAL_INSTALL_TEST=1`. It verifies public installation and
registration, explicit inventory, both endpoints, acquisitions, SQDP fault
injection/recovery, shutdown, released resources and configuration preservation
on uninstall. The development agent could not run that full path because pip
could not obtain `setuptools>=68`; the successful maintainer run supplies the
missing evidence. A prior reconstructed full-suite attempt timed out and is
not counted as a successful run. These counts are not additive.

All thirteen named simulator scenarios have executable evidence. The evidence
supports completion of the agreed simulator-only scope of #48; it is not a
certification of real hardware, firmware, latency under load, hard real-time
scheduling, sustained throughput, clock synchronization, or all possible
interleavings. Timing logic uses deterministic clocks, real TCP and controlled
transport doubles. The approved exclusions for physical hardware, calibration,
security, persistent delivery and higher layers remain unchanged. The explicit
backend inventory is intentional; the default receiver inventory is unchanged.
See the [operating guide](fictitious_backend_reference.md) for reproducible use.

GUI assessment and architectural proposals remain in #54. Backend Device work
remains in #49; shared Device evaluation remains in #50. Before integrating,
review this evidence and the final documentation, and verify the final branch
against main. Re-run the full regression on the final checkout if needed;
no new regression count is claimed for the documentation-only phase 7.4.
No production code, generated definitions, protocol, contract revision or
approval was changed by phases 7.1 through 7.4.
