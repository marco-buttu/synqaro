# Device state schema 2 implementation plan

Revision 0.1 for [issue #72](https://github.com/marco-buttu/synqaro/issues/72), Task 2.
Pending separate maintainer approval. [Design 0.2](../../device_state_publication_design.md)
was [approved](https://github.com/marco-buttu/synqaro/issues/72#issuecomment-8182295065)
at `075d683577b679a782e29a779419da5bef6f463d` on fix-issue-72.
That commit is the planning base. Pin the actual implementation base after
the plan commit and approval. Follow AGENTS.md and the handoff workflow.

## Delivery boundaries

- [ ] Verify the exact plan approval, current issue, branch and clean base.
  Publish and verify the next handoff checkpoint before implementation.
- [ ] Use one coordinated implementation patch for Tasks 3–5 and the
  reader changes needed by Task 6. Develop test-first in isolation.
  Retain evidence from each step. Never publish an intermediate change
  that pairs new producers with old readers or leaves the suite red.
  Review the integrated patch before the maintainer applies it.
- [ ] Record the base, file list, checksum, verification evidence and
  outstanding prerequisites in handoff. Publish design, code and handoff
  changes separately. Only the maintainer commits and pushes.
- [ ] Run Task 6 acceptance on the integrated tree, then deliver Task 7
  documentation separately against the verified code commit. Repeat
  regression on the final tree for Task 8. Do not mark tasks complete on
  patch generation alone.

## Task 3 — Establish independent failures

From the repository root prepare Python 3.12+ with `bash install.sh --dev`.
Check for nats-server, nats-py, Uvicorn and Google Chrome. Run the focused
commands below before editing to establish a baseline. Record missing
prerequisites separately. All paths below start at the repository root.
D denotes systems/dummy/src/synqaro_dummy/devices, T denotes
systems/dummy/tests and C denotes T/dummy_tests/devices.

- [ ] In tests/synqaro/test_device_publication.py use literal expected JSON
  objects independent of production serializers. Test exactly eight fields,
  string "2", subject identity, positive integer sequence and revision,
  UTC publication time and original session. Cover an object containing
  keys named sequence and session_id, nested nulls, arrays and booleans.
  Reject missing data, flattened callbacks, extra envelope keys and
  invalid revisions including true. Check no malformed wire output or
  sensitive diagnostic data. Keep a separate literal v1 oracle for health,
  operations and configuration. Review tests/synqaro/test_device_framework_only.py
  for callback fixtures and prove no Dummy import is needed.
- [ ] Extend C/test_device_interface_conformance.py and
  T/test_gaia_device_publication.py using existing fixtures. If Gaia needs
  its dedicated lifecycle, share only the assertion helper. Compare decoded
  data against a stable passive HTTP group, using frozen samples and clock
  or an unchanged before/after snapshot. Compare JSON types explicitly
  where Python equates booleans and numbers. Check name, category, group,
  session and revision separately. Do not use publisher output as the oracle.

| Fixture | Required subjects | Independent checks |
| --- | --- | --- |
| Receiver | frequency, status | Scalar and structured values, units, diagnostic nulls |
| Backend | settings, status, diagnostics | Independent member timestamps, quality and codes |
| Mount | position, status | Coherent pair, movement evidence and tracking metadata |
| Gaia | drain_code, gate_code, enabled, drain_current, reference_voltage, adc_temperature, status | Index order and count, mixed availability, null acquired_at, status fault lists and operation IDs |

- [ ] Require 14 distinct model/group cases. Check OpenAPI unit paths where
  applicable. Exercise unchanged republication, threshold crossing using
  the existing monotonic clocks, and a timing-only configuration change
  that advances the snapshot revision without replacing the observation.
  Compare hardware request counters under controlled acquisition schedules.
- [ ] Add reader tests in C/test_mount_device_measurement.py for valid v2,
  old flat v1, unknown versions, numeric version 2 and malformed data.
  Exercise warm-up, steady-state analysis and recovery predicates. Record
  the expected failures against unchanged v1 code. Import errors, skips and
  broker failures do not demonstrate the intended contract failures.

## Task 4 — Framework publisher

- [ ] In src/synqaro/device/publication.py branch on configured state groups
  using the existing subject classification. Require the callback result to
  contain exactly data and configuration_revision. Validate a positive
  non-Boolean integer revision. Serialize the nested data without merging
  model fields into metadata. Reject non-JSON numbers. Keep identity,
  sequence reservation, UTC formatting, deadlines and bounded sends in
  DevicePublisher. Use bounded diagnostics for callback errors. Verify a
  bad sample cannot cause a tight retry loop or leak payloads.
- [ ] Leave event queue, health serialization, reconnect semantics and
  non-state schema "1" unchanged. Update synthetic callbacks including
  timing-only fixtures. Run the framework commands below. Require all
  targeted assertions to pass before adapting Dummy.

## Task 5 — Dummy publishers and readers

- [ ] In D/publication.py obtain one passive snapshot, select the group
  in JSON mode and its revision from that same snapshot. Prefer field
  selection over serializing all Gaia groups for each send. Preserve nulls,
  indices and diagnostics. Reuse DummyPublisher in D/gaia_receiver/publication.py
  with its existing constructor, group list, category and injected connector.
  Check D/{receiver,backend,mount}/publication.py bindings. Keep unchanged
  bindings intact. No new hardware requests or model-specific framework code.
- [ ] Migrate state assertions and mocks in C/test_publication_contract.py,
  C/test_receiver_publication.py, C/test_backend_publication.py,
  C/test_mount_device_read_side.py, C/test_mount_device_processes.py,
  C/test_device_registry_processes.py and T/test_gaia_device_processes.py
  where they consume state. Check the shared assertion helper by subject.
  Keep HTTP, registry integer versions, hardware streams and non-state
  notifications unchanged. Re-scan tools, tests and examples for old access.
- [ ] In systems/dummy/tools/measure_mount_device.py validate the state
  envelope before observation access. Read quality, value and observation
  timestamps from data in dispatch comparison, latency attribution,
  subscriber statistics, warm-up and restart checks. Keep published_at,
  session and sequence at the root. Compare raw delivery bytes unchanged.
  Reject unexpected versions visibly. Preserve operation/configuration
  readers and all existing measurement thresholds. Run Dummy tests below.

## Task 6 — Verification on the integrated tree

Run the applicable blocks from the root with an activated development
environment or the explicit interpreter paths shown. Stop on unexpected
failures. Inspect skip reasons even on exit status zero.

```bash
(
  set -euo pipefail
  .venv/bin/pytest -ra tests/synqaro/test_device_publication.py tests/synqaro/test_device_framework_only.py
  .venv/bin/pytest -ra tests
)
```

```bash
(
  set -euo pipefail
  command -v nats-server
  .venv/bin/python -c 'import nats, uvicorn'
  .venv/bin/pytest -ra systems/dummy/tests/dummy_tests/devices systems/dummy/tests/test_gaia_device_{publication,processes}.py
  .venv/bin/pytest -ra systems/dummy/tests
  report=$(mktemp)
  echo "Mount measurement report at $report"
  PYTHONPATH=src:systems/dummy/src .venv/bin/python systems/dummy/tools/measure_mount_device.py > "$report"
  .venv/bin/python -c 'import json,sys; assert json.load(open(sys.argv[1]))["passed"] is True' "$report"
)
```

- [ ] Require actual Core NATS tests, matching deliveries to independent
  subscribers, no extra polling, independent per-subject counters, gaps
  after loss without replay, same-session reconnect and new-session restart.
  Verify Device HTTP operation during outages and registry independence.
  Preserve the existing Mount nominal 20 Hz criteria for idle/moving,
  one/two subscribers and recovery. Retain raw JSON and environment details.
  Report any unavailable required integration as outstanding.
- [ ] Check v1 rejection by migrated readers and v1 preservation for the
  three other subject families. No State Service reconciliation algorithm,
  hardware protocol, Registry, GUI, dependency or packaging changes.

## Tasks 7–8 — Documentation, regression and release

- [ ] Update docs/device_public_interface.md §5 and relevant current examples
  in docs/device.md, docs/device_infrastructure_design.md and
  systems/dummy/docs/ receiver, backend, mount and Gaia operating references.
  Show one observation, a multi-member object and indexed data. Document
  callback migration, unchanged subjects, configuration reconciliation,
  identity uncertainty and independent time semantics. Mark historical
  examples as superseded where needed. Preserve past approvals and results.
- [ ] Validate example JSON against the approved fields. Review the final
  diff against the base, run `git diff --check` on pending changes and
  `.venv/bin/pytest -ra` at the final revision. Record actual counts,
  warnings, skips, prerequisites and failures. Distinguish opt-in real
  installation runs from the default suite. No physical hardware claims.
- [ ] Obtain maintainer review and approval before merge. Verify the PR,
  merged tree, issue and completion checkpoint. Release publishers, tools
  and readers together. No fallback, dual publication or parallel subjects.
  On failure stop the rollout, retain evidence and restore the previous
  matched release as a unit. For local failures preserve all work, report
  status and diff, and prepare a corrective patch against the verified
  base. Do not reset the checkout or deploy a partial migration.
