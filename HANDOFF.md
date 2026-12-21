# Synqaro — Project Handoff

This document is the current operational checkpoint for transferring Synqaro
development between AI conversations. It is not a specification, an approval
record, or a replacement for the repository instructions, issue descriptions,
approved designs, implementation plans, or actual Git history.

Canonical location: `HANDOFF.md` at the root of the dedicated `handoff` branch.
Repository: <https://github.com/marco-buttu/synqaro>
Maintainer: Marco Buttu.

## 1. Instructions for the incoming agent

Before proposing or implementing anything:

1. Read this file in the remote `handoff` branch. Treat its status as the last
   recorded checkpoint, not as proof that nothing has changed since then.
2. Inspect the repository, identify the default branch and the recorded
   development branch, and verify their current remote full commit SHAs. Read
   `AGENTS.md` from the actual development branch (including applicable
   directory-specific instructions). Follow its instructions and required
   references. If the branch is missing or unreadable, report this and do not
   silently substitute another branch.
3. Read the repository's `README.md` and `docs/ai_project_context.md` for
   project context. Read the authoritative specifications, approved design,
   implementation plan, and relevant source code and tests for the current
   issue, as required by `AGENTS.md`. Do not assume that a historical document
   is still current or that every illustrative example is an approved
   requirement.
4. Inspect the current open issues, the active issue and **all its comments**,
   any related pull requests (including review comments), and relevant commit
   history. Check whether the issue is still open, the recorded branch exists,
   the work was committed or merged, and whether a newer instruction or
   approval supersedes the recorded checkpoint. The active issue is selected
   by the maintainer, not by arbitrary issue ordering.
5. Reconcile the checkpoint with the remote evidence. For uncommitted work,
   obtain the maintainer's local status or the recorded patch if necessary.
   Remote Git state cannot establish whether the maintainer applied an
   uncommitted patch or ran local tests.
6. Perform the limited independent review described below. In the first reply,
   **in Italian**, report the verified state, discrepancies, relevant
   blockers or findings, and the first concrete next action with its
   verification criterion. Wait for the maintainer's confirmation before
   beginning implementation or making repository changes.

Use GitHub links, full commit SHAs, and repository-relative file paths when
referring to evidence. If a required source is unavailable, distinguish the
missing source from a verified fact; say whether work can safely continue
without it. Never invent missing approvals, test results, or Git history.

### Independent consistency review

Review the work relevant to the active issue and the adjacent boundaries.
Look for unnecessary duplication, inconsistent behavior or architecture,
contradictions between code, contracts, approved design, documentation and
issues, violations of repository conventions, and important missing tests.
Compare implementation with existing reusable components before proposing new
abstractions. Consider maintainability and simplicity as well as correctness.

Report concrete findings with their evidence (file/path, relevant lines,
commit or issue/comment), impact, and whether they block the current task or
belong in a separate issue. Avoid speculative or repository-wide redesign
during a routine handoff. Do not silently fix unrelated findings, create new
issues, expand the scope, or implement an architecture change. Ask for the
maintainer's decision when a substantive correction is needed.

## 2. Project context and working agreement

Synqaro is a framework for controlling and monitoring complex systems. A Device
can operate independently, communicates with its hardware, and exposes a
documented interface. The project develops from individual hardware and
Devices toward coordination where needed. Dummy is the demonstration control
system. The approved repository documentation is the source of architectural
and technical requirements.

The technical rules are maintained in `AGENTS.md` and the documents it
references; do not duplicate or override them here. The following records the
maintainer's collaboration preferences and approval boundaries.

- Communicate with the maintainer in Italian, using ASCII apostrophes and
  correct accents. Write all code, comments, strings, scripts, technical
  documentation and Git commit messages in English. Be direct about
  uncertainties and verification limitations.
- Study remote GitHub before preparing changes. Do not write implementation
  code or run implementation experiments before the maintainer authorizes the
  task. Follow the approved design and the explicit scope.
- The maintainer runs Git and tests in the local checkout
  `~/repos/synqaro`. Prepare complete downloadable patches against a verified
  remote branch and its exact full base SHA. Use an isolated working copy when
  preparing and validating a patch; do not modify the maintainer's checkout.
- Provide complete, self-contained, copy-and-paste-ready Bash command
  blocks, not fragments the maintainer must assemble. Include the working
  directory, safe branch selection and fast-forward updates when necessary,
  clean-state and exact base SHA checks, patch application checks, test
  commands, and verification. Chain dependent commands with `&&` or an
  equivalent safe fail-fast mechanism so an error prevents dependent steps.
  After the maintainer confirms tests, provide the full block for staging
  exactly the intended files, checking the staged diff, committing,
  pushing and verifying the local/remote SHA and status. Group routine steps
  where safe; wait for the result when the next step depends on it.
- Do not require the full output of successful commands by default. A simple
  confirmation is sufficient when it establishes the required result;
  request specific output when it is essential to resolve ambiguity or
  when a failure occurs. Verify the resulting remote commit before preparing
  the next dependent patch.
- Use independent tests and the test commands/prerequisites in `AGENTS.md`
  and the active implementation plan. Distinguish verified success, reported
  success, failures, skips, unrun tests, and missing prerequisites. Never
  report an environmental failure as a passing test. Do not claim success
  solely because a patch applies or a commit exists.
- The maintainer performs all repository writes: code and handoff commits
  and pushes, issue creation/updates, PR creation/updates, and final merges.
  Supply complete patches, test code/commands, Git commands, and ready-to-use
  issue/PR text as applicable; the maintainer executes or publishes them.
  Do not directly modify GitHub. A separately authorized attempt to update
  only HANDOFF.md was rejected by GitHub (403); the maintainer has chosen
  the manual workflow. Do not assume that a GitHub write permission exists.
- Obtain explicit maintainer confirmation before implementing architectural
  changes, expanding the agreed scope, changing approved shared interfaces
  or contracts, selecting a new issue, or proceeding with the final merge.
  GUI work remains out of scope unless the maintainer expressly changes this
  boundary. Existing GUI regression tests may still be applicable.
- Never force-push, reset, discard, or overwrite the maintainer's uncommitted
  work. If the expected branch, SHA or patch state differs, stop and resolve
  the discrepancy before issuing dependent commands.

## 3. Checkpoint lifecycle

The dedicated `handoff` branch is a coordination branch, not a development
branch. Update only its root `HANDOFF.md`; do not merge it into `main` or use it
as a code patch base. Keep the current checkpoint concise, replacing obsolete
operational details rather than appending a growing transcript. Git history
preserves earlier checkpoints.

The agent is responsible for preparing an updated checkpoint:

- **Before starting a task:** record the issue, exact task number, approved
  scope, development branch and full remote base SHA, inputs, pending
  decisions, status `IN_PROGRESS`, and first planned verification. Prepare a
  dedicated handoff patch. The maintainer applies, commits and pushes it
  to the `handoff` branch. Verify that checkpoint on the remote **before
  beginning implementation**; otherwise an interruption cannot reliably
  be distinguished from a task not yet started.
- **At a meaningful intermediate checkpoint and on patch delivery:** record
  the last verified step, which artifacts are actually recoverable, patch
  filename, checksum, exact target branch/base SHA, affected scope, commands
  and actual test evidence. Use `PATCH_READY` for a complete validated
  implementation patch awaiting the maintainer's local verification. Publish
  this handoff checkpoint on the remote **before the maintainer applies the
  implementation patch**, preferably in one fail-fast command block that
  first publishes the handoff patch and then switches back to the correct
  development branch, checks/applies the code patch, and runs tests.
- **After local verification:** record the maintainer's confirmation and any
  exceptions (`TESTED`) and whether the code is still uncommitted or
  unpushed. If the checkout is dirty, do not switch branches or stash just
  to publish an extra checkpoint. The remote `PATCH_READY` checkpoint
  remains a recoverable boundary until the code commit/push and completion
  checkpoint; an incoming agent must reconcile it with actual local and
  remote evidence. If necessary, record `TESTED` when a safe publication
  opportunity exists.
- **At completion:** independently verify the remote implementation commit
  and relevant issue/PR state; record its full SHA and actual test evidence,
  set the task to `COMPLETED`, and prepare the final handoff patch for the
  maintainer to commit and push. Identify the next task or remaining
  approval gate. If the maintainer has already authorized the next task,
  the same handoff patch may record completion of the previous task and
  `IN_PROGRESS` for the next one. Verify publication before starting the
  next implementation. Never equate task completion with issue completion
  or a merge.

Prepare every handoff update as a separate downloadable patch against the
verified full remote HEAD SHA of the `handoff` branch, touching only the
root `HANDOFF.md`. It must be separate from the implementation patch, which
targets the development branch. Always supply complete Bash commands for
applying, checking, staging, committing, pushing, verifying and returning
to the development branch. The maintainer uses only `~/repos/synqaro`:
switch branches only with a clean checkout, use fast-forward updates, and
do not create additional maintainer worktrees or rely on stashing. Verify
the expected branch and full SHA before applying either patch. If a
checkpoint or branch is unexpectedly changed or the checkout is dirty,
resolve it with the maintainer before proceeding. Confirm the published
remote commit and updated contents. Do not claim a checkpoint is durable
when it exists only in a chat or temporary workspace. The handoff branch
must never be merged into the development branch or main. Do not put credentials, private links, private storage IDs,
machine-specific assistant scratch paths, or secrets into this public
repository.

### Task status definitions and recovery

| Status | Meaning | Incoming agent action |
| --- | --- | --- |
| `NOT_STARTED` | No implementation has begun. | Review the agreed inputs and obtain the go-ahead. |
| `IN_PROGRESS` | Work began but no complete verified patch has been delivered. | Inspect durable artifacts and the recorded step. If unfinished work cannot be recovered, restart this task from its verified base, not the entire issue. |
| `PATCH_READY` | A complete patch was produced and its base identified; the maintainer has not yet confirmed local verification. | Locate/verify the patch, check whether it was already applied locally, and finish local verification. Do not recreate or reapply it blindly. |
| `TESTED` | The maintainer confirmed the required local tests; commit/push or remote verification is pending. | Check the exact local/remote state and finish the agreed commit/push steps. Do not implement a duplicate patch. |
| `COMPLETED` | The task's implementation was pushed and independently verified on the remote. | Review remaining plan tasks and take up the next approved one after confirmation. |

An interruption may occur between the action and the next checkpoint. Always
check current evidence first. If the recorded base SHA is no longer the remote
head, inspect the intervening commits and reconcile before resuming. If the
maintainer already has a patch in their working tree, use precise local
status/diff information rather than assuming it is absent. Unpushed patches
or partially generated code are not recoverable from GitHub merely because
they are described here. If an artifact is missing, ask the maintainer for
the saved patch or restart only the incomplete task after confirmation.

For each checkpoint retain: date (with timezone if a time is recorded),
active issue/PR, development branch, latest verified remote SHA, last
completed implementation commit, current task/status, approved inputs,
artifact details, verification evidence, open decisions/blockers, and the next
action with a concrete verification criterion.

## 4. Current checkpoint — 2026-12-21

### Remote state (checked 2026-12-21)

- Default branch: `main`, HEAD
  `498cc2257c5d7ada6c74049dfd56bfa38cac11cb`
  (merge of PR #65 for issue #64).
- Current issue: [#66 — Define and implement the fictitious mount Device](https://github.com/marco-buttu/synqaro/issues/66),
  **open**.
- Active development branch: [fix-issue-66](https://github.com/marco-buttu/synqaro/tree/fix-issue-66),
  remote HEAD `8812046bd7eec5f72c0477395bc35d459bb210ef`.
- Latest verified commit: same SHA,
  `Eliminate periodic publication drift and verify nominal 20 Hz`.
  Verified tree `2733d20d9adbb02c12a44e0862c907c0d373cc9c`; actual
  corrected real NATS acceptance passed. Documentation and final
  regression remain pending.
- Pull request: no PR for the `fix-issue-66` head was returned by GitHub at
  this check.
- Other open issues at the time of this check: #22, #31, #43 and #54.
  Do not switch to one of them without the maintainer's direction.
- Issue #62's Device registry and issue #64's fictitious mount hardware were
  completed before work on #66. The current issue's dependency references and
  acceptance criteria are recorded in the issue itself.

### Approved inputs for issue #66

Read these from the active development branch and review associated approval
evidence; prefer their exact recorded versions when verifying the baseline.

| Input | Authoritative reference |
| --- | --- |
| Repository instructions | `AGENTS.md`, and all applicable instructions/references it identifies |
| Project context | `README.md`, `docs/ai_project_context.md` |
| Device architecture and interface | `docs/device.md`, `docs/device_public_interface.md` |
| Hardware integration workflow | `docs/hardware_integration_workflow.md` |
| Hardware contract | `systems/dummy/contracts/models/fictitious_mount.yaml` (contract 0.2) |
| Hardware verification | `systems/dummy/docs/fictitious_mount_verification.md` (issue #64) |
| Approved mount Device design | `systems/dummy/docs/fictitious_mount_device_design.md`, revision 0.1; design commit `39c7a266c09d010757db8b9fcf53f3abceb06b81`, blob `081cba3e94f0e66b40c0628e66751c43c969a766`; [approval comment](https://github.com/marco-buttu/synqaro/issues/66#issuecomment-7901213366) |
| Implementation plan | `docs/superpowers/plans/2026-12-21-fictitious-mount-device.md`; plan commit `d82f62c4b19fe60083180583fc24f3f13649a29c`, blob `86f4c159e12159799afcf58b252e0ee9e8afaebb`; maintainer reviewed and authorized execution in the previous conversation |

The approved scope is in issue #66, its comment, the approved design, and
the plan. It is a simulator-only Dummy mount Device problem, not a GUI,
astronomical-tracking, physical hardware or shared-framework redesign.
Consult the design's full source record for additional referenced documents,
protocol and implementation precedents. Do not infer missing capabilities
or change the approved contract.

Discrepancies to keep visible: the versioned design still labels itself a
draft, while the exact revision is explicitly approved in the issue comment.
The plan still describes its initial proposed status. The maintainer has
checked the first four issue checklist items as of the last remote check.
Task 4 verification now supports checking provisioning/process lifecycle/
optional registry and independent conformance/integration/fault/regression
tests. The nominal 20 Hz measurement and final usage/verification record
remain open for Task 5. Reconcile the checklist on the next remote check. Use the approval
evidence, remote commit history, and this checkpoint to reconcile the facts. Do not silently
rewrite approved design documents or mark issue tasks complete before their
acceptance criteria are met.

### Implementation progress

The following numbers refer to the five **tasks in the approved implementation
plan**, not the broader task checklist in the issue.

| Task | Plan task | Status |
| --- | --- | --- |
| 1 | Provision and run the passive mount Device | `COMPLETED` — remote commit `8c274bf4df37d9633a3fb9b8f65921b4e68f392a`; maintainer confirmed local tests passed before pushing |
| 2 | Admit and track moves, including tracked cancellation | `COMPLETED` — remote commit `9c752814b6c0b282a4b36edca7ebdf9fa1b186b1`; maintainer confirmed local tests passed |
| 3 | Handle untracked motion, explicit stop and reboot | `COMPLETED` — remote commit `083c1cb3067c96d40038e57644f9a16e8461978a`; maintainer confirmed local tests passed |
| 4 | Verify common interface, real NATS, optional registry and installation | `COMPLETED` — remote commit `19404b84ef7b31a1e2403931abc6b215bb549af7`; maintainer confirmed required local tests passed |
| 5 | Measure real nominal 20 Hz and record final acceptance | **`PATCH_READY`** — actual corrected NATS acceptance passed; final usage document prepared; final regression and commit pending. |

### Last completed task — Task 4

- Remote commit: `19404b84ef7b31a1e2403931abc6b215bb549af7`,
  parent `083c1cb3067c96d40038e57644f9a16e8461978a`.
  Its tree `e174fa7b0790122a0333be38dfb2f9e03f33b7b7` exactly matches
  the independently validated implementation patch applied to the Task 3
  base tree `583e7818b39e0bd9f4df072c7917b84c40d24f2c`.
- Authority: Task 4 of the approved implementation plan and design.
  The `IN_PROGRESS` checkpoint was published in handoff commit
  `c20fed834f4de2863acdd3aed8d590753afb7c90`; the `PATCH_READY`
  checkpoint was published in handoff commit
  `c805b5bd2d14a5b6eab2ca31837033c4c32d5db8`.
- Delivered patch: `issue-66-mount-device-phase-4.patch`, SHA-256
  `08121d94d85f11ba32d95d1d689e7bc89f8ac5fccc4d974bf0e046a9268745a0`.
  The committed work is recoverable from GitHub; do not reapply the patch.
  Four test files changed (917 insertions, 10 deletions):
  - `systems/dummy/tests/dummy_tests/devices/test_device_interface_conformance.py`
  - `systems/dummy/tests/dummy_tests/devices/test_mount_device_processes.py`
  - `systems/dummy/tests/mount_device_installation_probe.py`
  - `systems/dummy/tests/test_backend_installation.py`
- Scope: add mount to the existing four common conformance cases while
  preserving receiver/backend checks; test typed two-axis units, ranges and
  tracking; real NATS fanout, passive versus fresh reads, fixed equivalent
  acquisition slots and outage/recovery without replay; standalone/opt-in
  registry, independent Device and hardware-process restart/shutdown;
  installed mount CLI, motion, ownership and uninstall preservation within
  the existing opt-in installation test. No production code, shared
  interfaces, architecture, hardware contract or GUI changed.
- Test decisions: retain the exported receiver/backend `CASES` tuple and
  use `CONFORMANCE_CASES` for all three models. The process tests run a real
  simulator in a separate owned Python process and the actual Device CLI;
  the installed end-to-end test uses the installed simulator CLI. Test
  both broker-absent and real-broker variants; the latter require
  `nats-server` and `nats-py`. For deterministic no-amplification checks,
  drive equal explicit acquisition slots while the real publisher and
  broker operate, not a nominal-rate benchmark (Task 5). In the real
  reconnect test, gate the next connection until observers subscribe
  without replacing the NATS transport. The installed probe deliberately
  edits its private broker URL before startup and checks exactly one
  revision/hash reconciliation, then preservation of the normalized file.
- Agent verification:
  - Clean application and staged diff checks passed. On an independent
    clean application of the delivered patch, common conformance and
    process tests plus the default installation test: 8 passed, 4 skipped
    (three actual NATS variants; one opt-in installation), 12 subtests
    passed. No failures in this focused run.
  - Real broker prerequisite `nats-server` was absent in the agent
    environment. `nats-py` was importable. Three actual broker tests were
    therefore skipped, not passed.
  - The enabled end-to-end installation test failed on the existing
    backend simulator startup, before reaching the mount. The same
    failure was reproduced on the exact Task 3 base: `RUNTIME_FAILURE`,
    `[Errno 1] Operation not permitted` accessing runtime directory or
    /proc. The isolated package installation itself reached the probe.
    A separate package-only smoke with the installed interpreter, actual
    installed mount Device CLI, and independently started real TCP
    simulator (not the installed simulator supervisor) passed after
    correcting the test's expectation of configuration normalization.
    Source checkout removed, imports verified inside installed site,
    move (0,45) to (1,45) succeeded, HTTP port released, uninstall preserved
    normalized configuration and default inventory. This is partial
    installed evidence, not a passing real end-to-end installation test.
  - Intermediate Device suite: 246 passed, 1 failed, 6 skipped, 18
    subtests passed. The failed receiver foreground startup test is also
    among Task 3's limited-environment failures.
  - Full regression with the final common/process cases: 1,142 passed,
    118 failed, 19 errors, 9 skipped, 1 warning. The set of 131 unique
    failed/error nodes exactly matches the Task 3 sandbox baseline.
    No new failing nodes detected. The ordinary full suite skipped
    the opt-in installation; the final installed probe normalization
    assertion was verified separately as described above.
- Maintainer verification: the maintainer was given a fail-fast local
  command block requiring the NATS prerequisites, common and real mount
  process tests, enabled real installation test, and full regression.
  The maintainer confirmed successful completion without reporting a
  required skip or failure, then committed and pushed the exact validated
  tree. Exact local counts were not supplied. GitHub commit, parent,
  message and tree were independently verified. The limited agent run
  remains distinct from the maintainer's reported local results.
- Issue #66 is open and no related PR was returned by GitHub. The nominal
  performance and final documentation gates remain open.

### Current task — Task 5 (PATCH_READY — final documentation and regression)

- Task: measure real nominal 20 Hz and record final acceptance using the
  approved Task 5 section of the implementation plan. The maintainer
  explicitly authorized Task 5 on 2026-12-21 after Task 4 completion.
- Development branch: `fix-issue-66`.
- Development HEAD: `8812046bd7eec5f72c0477395bc35d459bb210ef`,
  parent `c02b941df895876198a16a942afdfbbe68daf510`, tree
  `2733d20d9adbb02c12a44e0862c907c0d373cc9c`. Both tool and approved
  correction are committed and verified on GitHub. Do not reapply
  either patch. The final documentation patch targets this exact HEAD.
- Authority: approved design and Task 5 of the versioned implementation
  plan, blob `86f4c159e12159799afcf58b252e0ee9e8afaebb`. The
  maintainer explicitly authorized a bounded shared scheduler correction
  on 2026-12-21, after reviewing the real NATS measurement failure.
  This approval supersedes the original Dummy-only boundary for this
  specific correction, not for unrelated framework changes.
- Handoff history: initial Task 5 checkpoint `9b61b0eb82536406cf1fe0c53c8b3389014a5702`,
  measurement patch-ready checkpoint `e5873c8486f163842d5684021fe3fabb45a770d6`.
  Issue #66 remains open, first four checklist items checked, items 5–8
  unchecked; no related PR was returned by GitHub. Final merge not
  authorized.

#### Verified measurement evidence before correction

- Measurement tool: `systems/dummy/tools/measure_mount_device.py`;
  file SHA-256 `2b30e1b572cd21d1bc962797eb16f34d1aeb5b2de20b7aa0389b390d8c93371a`.
  Maintainer ran it with actual NATS and actual Device/hardware transport,
  from base `19404b84ef7b31a1e2403931abc6b215bb549af7`, with only
  that untracked tool. The reported commit and tool hash match those
  independently verified from the patch and its committed tree.
- Raw evidence: the maintainer attached the complete terminal output
  as `Pasted text(7).txt`, saved in their ChatGPT Library, SHA-256
  `222faa2df91dd4ecd433618cfa7b8083ed07a4401f13a8ecd2d52795715d54cc`.
  JSON stdout was also saved on the maintainer host at
  `/tmp/synqaro-mount-device-measurement.json`; that temporary file may
  be overwritten by a rerun, so retain the attachment. Ask for the raw
  output if the attachment cannot be retrieved. Do not invent results.
- Environment: Linux 6.8.0-139, Python 3.12.12, 20 logical CPUs, real
  NATS Server 2.10.7, nats-py 2.17.0, Uvicorn 0.54.0; IPv4 loopback,
  one Python process running hardware simulator TCP, Mount Device HTTP
  and independent subscriber connections, separate owned broker process,
  real monotonic scheduler and system UTC. Measured 2026-12-21
  10:54:28–10:54:53 UTC.
- For idle and moving conditions, each with one or two subscribers,
  all 100 expected acquisition slots were attempted/transmitted/received/
  validated with distinct hardware timestamps and zero missed slots.
  All 100 actual consecutive publication dispatches were flushed and
  every subscriber received all 100 in sequence with zero missing or
  duplicate sequences. No additional polling with two subscribers.
  Publication reference window was fixed independently to five seconds.

| Condition | Subscribers | Acquisition Hz | Dispatch Hz | Dispatches in 5 s | Span of 100 dispatches (s) | Distinct published observations |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| idle | 1 | 19.998549 | 19.584314 | 98 | 5.055066 | 99 |
| idle | 2 | 19.995206 | 19.553819 | 98 | 5.062950 | 97 |
| moving | 1 | 19.998734 | 19.608282 | 99 | 5.048887 | 97 |
| moving | 2 | 20.000524 | 19.587677 | 98 | 5.054198 | 99 |

- Only `nominal_window_publication_count_mismatch` failed (all four
  conditions; overall `passed: false`). Acquisition checks, stationary
  and coherent two-axis moving checks including elevation clamp,
  one-versus-two acquisition comparisons, and outage/restart passed.
  Eleven hardware position requests while broker offline; offline move
  succeeded, no replay, same session recovered (observed sequence gap
  zero), new Device session after restart with sequence 1 and unchanged
  hardware boot, old operation absent, configuration revision 2
  persisted. Connection-refused diagnostics occurred during broker
  startup probes and outage recovery. All real delivery checks passed.
  This is actual failed nominal acceptance, not an unrun test or proof
  of any message-loss failure.
- Agent pre-correction verification: isolated patch application,
  compilation and missing-prerequisite check passed; focused mount
  tests 29 passed/3 skipped (agent lacks `nats-server`); scratch
  diagnostic with substituted broker observed 99 dispatches in all
  strict reference windows. The maintainer's real measurements above
  are separately verified evidence. Keep final regression and enabled
  installation gate open.

#### Approved bounded scheduler correction and measurement refinement

- Root cause: `src/synqaro/device/publication.py`,
  `DevicePublisher._serve` schedules the next period relative to the
  prior actual dispatch (`last[kind] = now`). Scheduler lateness
  therefore accumulates, even though no full interval is missed.
  Shared Receiver, Backend and Mount use the same component.
- Implement independent absolute monotonic periodic deadlines per
  publication kind. Ordinary lateness must not accumulate; skip
  expired instants rather than sending catch-up bursts. Evaluate
  configuration changes with explicit, tested period-change semantics;
  preserve connected-only events, current passive snapshots, health
  behavior, sequence/session envelopes, outage/reconnect/retry,
  bounded queues and no replay. No change to public API, contract,
  hardware acquisition, GUI or architecture, and no new mandatory
  runtime or generic abstraction. Do not loosen the nominal gate.
- The initial scheduler-only candidate implemented the fixed deadline
  policy and six deterministic tests (all six failed on the previous
  code and passed after correction). It was saved as
  `issue-66-shared-publication-scheduler.patch` (SHA-256
  `d3c6898e9cbf782a3cbbc1891d7df6e4078dafbd2355d5397b470213a300e697`);
  **do not apply it**. It is superseded by the combined patch below.
- The candidate revealed a measurement boundary flaw: the old tool
  anchored its five-second publication window to the first actual
  dispatch, rather than its nominal deadline. With the corrected
  scheduler, three of four scratch diagnostic windows included 101
  dispatches without a missing or duplicate subscriber sequence.
  The old check could also hide a missing slot by counting the extra
  dispatch. This was not real broker evidence. The maintainer
  explicitly authorized a simple correction of the measurement tool
  on 2026-12-21. Do not change the nominal target or add a production
  telemetry API.
- The combined implementation keeps the last actual dispatch only
  for rebasing explicit period changes. A private periodic send
  method encapsulates the existing send and deadline advancement;
  the measurement tool observes its actual deadline, period and
  dispatch without replacing scheduling. The tool anchors the
  publication window to the measured scheduler phase after warm-up,
  independently of acquisition. Require 100 actual dispatches
  and 100 publish calls in the fixed five-second reference, exactly
  one dispatch per expected due slot, no missing or duplicate slots,
  each dispatch within its own slot, and the existing quality,
  correlation, subscriber, outage and restart checks. Preserve
  interval/jitter distributions, report actual slot lateness
  separately from interval-minus-period, and retain diagnostic
  consecutive-dispatch measurements without stretching the window.
  Four independent timing tests specifically reject an incorrectly
  shifted window, a hidden missing slot, a duplicate due slot, and a
  dispatch outside its due slot. All four failed on the old tool
  and passed after the correction.

#### Verified correction and real acceptance

- Combined correction patch `issue-66-phase-5-scheduler-and-measurement.patch`
  (SHA-256 `a93b891d8d225ada6b182cd3a87d40b892b5a21701fccc13995270969c3f20fa`)
  is committed remotely as `8812046bd7eec5f72c0477395bc35d459bb210ef`.
  Verified parent, message, and complete tree match the independently
  applied combined patch. Do not reapply it or the superseded candidate.
  Four modified/new files: shared publisher, publisher tests,
  `systems/dummy/tools/measure_mount_device.py` and
  `systems/dummy/tests/dummy_tests/devices/test_mount_device_measurement.py`.
- Agent verification of that exact tree: staged diff check and
  compilation passed; 17 timing tests passed; expanded publication/
  process regression 27 passed, 5 actual broker tests skipped
  (`nats-server` unavailable). Full sandbox regression: 1,152 passed,
  118 failed, 19 errors, 9 skipped, 1 warning, 574 subtests passed.
  All 131 unique failed/error nodes match Task 4's sandbox baseline;
  this is not a passing full suite. Missing-broker invocation failed
  with the expected JSON/exit 1. Substituted-broker diagnostics are
  not actual Core NATS evidence.
- Maintainer reported the focused regression passed; exact pytest
  count not supplied. Real NATS measurement then ran successfully
  on 2026-12-21 at 14:21:08–14:21:32 UTC from base
  `c02b941df895876198a16a942afdfbbe68daf510`, with precisely the
  four correction files modified/new. Tool SHA-256
  `2fb3d68102d411d7b7bb1e5398391ab8b233dc2abecf0f2f5ae09557b583c24c`.
  Python 3.12.12, NATS Server 2.10.7, nats-py 2.17.0, Uvicorn 0.54.0,
  Linux 6.8.0-139, 20 logical CPUs, real TCP, IPv4 loopback, independent
  real subscriber connections and a separate owned broker process.
- Complete raw output: maintainer attachment `Pasted text(8).txt`,
  SHA-256 `f1d2b56c8447a1ccf59ee6a687db6479c54fcccae4616b454844a18aee3efdc7`;
  stdout saved locally as
  `/tmp/synqaro-mount-device-measurement-corrected.json`.
  Retain both original and corrected raw evidence; attach to the
  issue or PR verification record. If missing, ask the maintainer.
  Overall `passed: true`; all four conditions and comparisons passed.

| Condition | Subscribers | Acquisition Hz | Dispatch Hz | Dispatches in 5 s | Distinct published observations |
| --- | ---: | ---: | ---: | ---: | ---: |
| idle | 1 | 19.999510 | 19.999285 | 100 | 100 |
| idle | 2 | 20.003689 | 20.002160 | 100 | 100 |
| moving | 1 | 20.002714 | 20.001022 | 100 | 99 |
| moving | 2 | 20.001859 | 20.002016 | 100 | 99 |

- In every condition: 100 acquisition scheduled/attempted/transmitted/
  validated and distinct hardware timestamps; 100 publication due
  slots, dispatches, actual publish calls in the fixed window, flushes
  and deliveries per subscriber. Zero missed/duplicate slots, unanswered
  requests, gaps or duplicate sequences; all observations valid.
  No extra hardware acquisition with two subscribers. The moving cases
  each had one legitimate repeated publication and 12 elevation-clamped
  samples (coherence passed). Separate outage/restart passed: 10 wire
  position requests offline, offline move succeeded, no replay, same
  session recovered, sequence 2→3, gap zero. After restart new session
  sequence 1, first valid 2, unchanged hardware boot, old operation
  absent, configuration revision 2 persisted.

#### Final documentation patch

- Filename `issue-66-mount-device-phase-5-documentation.patch`,
  SHA-256 `0f43d517dd759d39bfe3ac0ea74c0cbb3c2076e045e9b6219356cfa64937b424`.
  Target `fix-issue-66` at exact remote HEAD
  `8812046bd7eec5f72c0477395bc35d459bb210ef`; expected staged tree
  `64e2d3f1301801b9bd93c96c5c0976e173ef5fef`.
  One new file `systems/dummy/docs/fictitious_mount_device_operation.md`
  (450 lines), no other changes. Downloadable in the conversation
  and Library; not yet applied on the maintainer host. If not
  recoverable, obtain the artifact or recreate from verified evidence.
- The guide documents exact inventory, explicit HTTP and registry
  examples, config defaults, observation semantics, motion and restart
  boundaries, publication/diagnosis, real measurements including full
  timing distributions, and outstanding final regression. It was
  independently applied against the verified complete development
  tree; staged diff check, local links and shell syntax passed.
  The inventory example passed the actual CLI validation, and Device
  init created the expected private settings file (0600) in an isolated
  config root. Run help verified registry flags. The agent did not
  claim an installed supervisor or new full regression result from this
  documentation-only check.
- No API, code, contract, architecture or GUI changes in this patch.
  Task 5 is not complete until final maintainer regression and
  documentation commit are verified. Issue #66 remains open, four
  checklist items checked, remaining four unchecked; no related PR
  found. Final merge is not authorized.

### Next action and verification gate

1. Apply and publish this `PATCH_READY` checkpoint on the remote
   `handoff` branch (base
   `03c503cc0475d85d76ead5000533b0aae37a8d3e`). Return to the clean
   `fix-issue-66` branch, fast-forward, verify exact base
   `8812046bd7eec5f72c0477395bc35d459bb210ef`, verify the
   documentation patch checksum, check/apply it and verify the diff.
2. Require real NATS, nats-py and Google Chrome for the applicable
   tests. From repository root run:
   ```sh
   .venv/bin/pytest -ra tests
   .venv/bin/pytest -ra systems/dummy/tests
   SYNQARO_REAL_INSTALL_TEST=1 .venv/bin/pytest -ra
   git diff --check
   ```
   All applicable tests must pass, including real broker and real
   installation gates. Report errors or skipped required prerequisites;
   on success send the three pytest result summaries for final evidence.
   Existing GUI regression is allowed, but GUI implementation is out of
   scope. Review the issue branch diff against the baseline.
3. On verified results, stage only the documentation file, check staged
   diff and expected tree, commit `Record mount Device nominal 20 Hz
   acceptance and usage`, push, and independently verify remote
   revision. Publish Task 5 completion on `handoff`, reconcile the
   issue checklist and prepare the PR text with actual final evidence.
   Do not merge without explicit maintainer confirmation.

**Next verification gate:** publish this checkpoint, apply the
final documentation patch, and obtain the final full regression on
the maintainer host.
