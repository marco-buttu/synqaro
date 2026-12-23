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
   development branch, if any, and verify their current remote full commit
   SHAs. Read `AGENTS.md` from the active development branch, or the default
   branch when no task is active (including applicable directory-specific
   instructions). Follow its instructions and required references. If an
   expected active branch is missing or unreadable, report this and do not
   silently substitute another branch.
3. Read the repository's `README.md` and `docs/ai_project_context.md` for
   project context. Read the authoritative specifications, approved design,
   implementation plan, and relevant source code and tests for the current
   issue, if one is active, as required by `AGENTS.md`. Do not assume that a historical document
   is still current or that every illustrative example is an approved
   requirement.
4. Inspect the current open issues, the active or last completed issue and
   **all its comments**, any related pull requests (including review comments),
   and relevant commit history. Check whether the issue is still open, the recorded branch exists,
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

## 4. Current checkpoint — 2026-12-23

### Verified remote state

- Active issue: [#70 — Implement the Gaia-inspired receiver Device](https://github.com/marco-buttu/synqaro/issues/70).
  Created by the maintainer following the proposed scope; open with all
  seven task boxes unchecked and no comments at this checkpoint.
- Default branch `main` is at
  [d0f363a015eb50e2a4af53e4272fe685c67b50fa](https://github.com/marco-buttu/synqaro/commit/d0f363a015eb50e2a4af53e4272fe685c67b50fa).
  Development branch `fix-issue-70` is at
  [aa4e4b9bb16e90ce6d0266fcde847f31b795cfa9](https://github.com/marco-buttu/synqaro/commit/aa4e4b9bb16e90ce6d0266fcde847f31b795cfa9),
  `Draft Gaia-inspired receiver Device design`. Exactly one commit
  ahead of main, zero behind, single expected 607-line document
  addition with verified blob `7ac6d84af99a278b1271df53982bd8e0bf836c7a`.
  The task-1 draft-ready checkpoint was published at
  [3c23ce9219074435d165d967b955c97e6e18d2d1](https://github.com/marco-buttu/synqaro/blob/3c23ce9219074435d165d967b955c97e6e18d2d1/HANDOFF.md);
  exact blob verified. Issue #70 is open; all boxes currently unchecked.
  Marco Buttu (marco-buttu) approved exact revision 0.1 and the
  documented scope at that draft commit on 2026-12-23 06:43:58 UTC,
  [approval comment](https://github.com/marco-buttu/synqaro/issues/70#issuecomment-7982660118).
  Author, commit, revision and scope independently verified; no
  shared infrastructure or public interface change authorized.
- Previous issue [#68](https://github.com/marco-buttu/synqaro/issues/68)
  closed; [PR #69](https://github.com/marco-buttu/synqaro/pull/69)
  merged; all fourteen added blobs independently matched the reviewed
  development head. The exact previous closure checkpoint, including
  approval, source/commit and verification history, is
  [542fdc6db43ac6c3386a48b5125f6c4a78eb451c](https://github.com/marco-buttu/synqaro/blob/542fdc6db43ac6c3386a48b5125f6c4a78eb451c/HANDOFF.md).
  Reported full default regression: 1331 passed, three opt-in
  installation tests skipped, one warning, 281.98 s. No physical
  hardware or Device integration verification was claimed for #68.

### Scope selected by the maintainer

Integrate the fictitious Gaia-inspired receiver in Dummy with the
existing public Device interface and approved UDP communication client.
Keep model-specific hardware details inside the Device. Keep the
UDP simulator independently managed, and exclude GUI changes.
Any change to shared infrastructure, public interfaces or the approved
hardware contract requires a separately approved proposal. Do not
assume physical Gaia compatibility.

### Authoritative inputs and preliminary fit assessment

All the following references were consulted at the exact main base
above during the initial read-only assessment. Recheck current sources
and applicable directory-specific instructions before designing.

- `AGENTS.md`, `README.md`, `docs/ai_project_context.md`,
  `docs/hardware_integration_workflow.md`, `docs/hardware_contract.md`,
  `contracts/README.md`, `contracts/schema-v1.json`.
- `docs/device.md` (blob `f88bcd796fba6da94647e7546bb02c4eaf48e8e7`),
  `docs/device_public_interface.md` (blob
  `9396b62d98af811b77008b70305795796ab3ccd4`),
  `docs/control_system_separation.md`,
  `docs/control_system_installation.md`, `docs/device_registry_design.md`,
  `docs/device_registry.md`, and the applicable Dummy Device
  design/implementation conventions.
- Approved [hardware contract revision 0.1](https://github.com/marco-buttu/synqaro/blob/d0f363a015eb50e2a4af53e4272fe685c67b50fa/systems/dummy/contracts/models/fictitious_gaia_receiver.yaml)
  (blob `f54a98cf296d0f43faf625758939c4058613cf32`),
  [protocol revision 0.1, wire version 1](https://github.com/marco-buttu/synqaro/blob/d0f363a015eb50e2a4af53e4272fe685c67b50fa/systems/dummy/docs/fictitious_gaia_receiver_protocol.md)
  (blob `f4168fe2e40f3148da5cd87adc6fc08491fff423`),
  [operation and verification record](https://github.com/marco-buttu/synqaro/blob/d0f363a015eb50e2a4af53e4272fe685c67b50fa/systems/dummy/docs/fictitious_gaia_receiver_verification.md)
  (blob `4614d259c3db6fc9d963e9355bd0329b009f1f16`).
  Exact approval recorded in
  [issue #68 comment](https://github.com/marco-buttu/synqaro/issues/68#issuecomment-7944014427).
  That approval covered hardware behavior, not the Device design.
- Model-local typed client:
  `systems/dummy/src/synqaro_dummy/hardware/fictitious_gaia_receiver/client.py`
  (blob `47dc043fbad80e992b2e1d7f43f4e678282a3664`).
  One active call per instance, one send attempt, no automatic retry;
  a matching validated ACK confirms execution, a rejected write did
  not change state, and an attempted write lacking terminal evidence
  is unknown. A fresh read cannot attribute execution or exclude a
  subsequently delivered delayed request. No hardware cancellation,
  boot identity, acquisition timestamp, or bulk atomic read exists.
- Existing reusable Device storage, publication, logging and
  registration components are not tied to the hardware wire protocol
  (`src/synqaro/device/`, Dummy `devices/publication.py` and
  `devices/discovery.py`). Existing receiver state and operations
  use default-protocol descriptors, boot IDs, status and evidence;
  do not force those assumptions onto Gaia.
- Concrete operational limitation: Dummy's `devices/cli.py` resolves a
  named registered simulator via `simquaro.configuration.ConfigStore`;
  `src/simquaro/config.py` requires a registered model, and the
  existing `src/simquaro/worker.py` and `server.py` use the default
  protocol's TCP server. Separate Device provisioning/foreground
  launch with an explicit private UDP endpoint is a candidate
  approach for #70, to be designed and approved. It avoids a fake
  TCP bridge and leaves the common simulator manager unchanged.
  The scope does not authorize a simulator-manager redesign.

### Task status

| Issue task | Status |
| --- | --- |
| 1 — Define and approve the Device design | `PATCH_READY` (design approved, plan and approval-record patch ready for review/publication) |
| 2 — Implement Device configuration and lifecycle | `NOT_STARTED` |
| 3 — Implement typed commands, state and health reporting | `NOT_STARTED` |
| 4 — Handle communication failures and unknown write outcomes | `NOT_STARTED` |
| 5 — Integrate NATS publication and Device registry | `NOT_STARTED` |
| 6 — Verify standalone and multi-Device operation | `NOT_STARTED` |
| 7 — Document the implementation and architectural findings | `NOT_STARTED` |

### Task 1 — Approved design and implementation plan (PATCH_READY)

The exact design revision 0.1 has been approved in issue #70.
The draft was committed and verified on the development branch.
The previous draft-ready checkpoint linked above preserves the
patch details, independent design review and decision history.
No change in hardware behavior, public API, scope or the proposed
Device design is made by the approval-record metadata update.

- Patch filename: `issue-70-implementation-plan.patch`.
- SHA-256: `6a7c4f0941f9758bcfb1a88bd4b9597cd39617002bb97673ba256d3ea044299c`.
- Target `fix-issue-70` at exact approved draft commit
  `aa4e4b9bb16e90ce6d0266fcde847f31b795cfa9`.
- Exactly two documentation changes:

  | Path | Expected resulting blob |
  | --- | --- |
  | `systems/dummy/docs/fictitious_gaia_receiver_device_design.md` (approval metadata only) | `b47a8f2c8bad226ab34069a18209dd77250f9eaa` |
  | `docs/superpowers/plans/2026-12-23-gaia-receiver-device.md` (new 648-line plan) | `4a9d157a580869247ce43db5d93d905d97458292` |

  Verified design input blob as above, new plan path absent on
  exact remote base. Plan maps one-to-one to issue tasks 2–7:
  configuration/lifecycle, typed observations/commands,
  transport faults/uncertainty, NATS/registry, mixed-process
  and full default regression, and documentation/fit assessment.
  Each task has concrete file paths, interfaces, independent
  test assertions, red/green checks, and review/commit gate.
  Protective outcome classification and channel inhibition are
  mandatory from Task 3, not deferred to Task 4.
- Self-review against approved design sections 1–10, values,
  actual client and common mechanisms and existing helper/test
  paths. Resolved plan inconsistencies and checked all six issue
  implementation tasks have concrete checks, including strict
  validation, fair scheduling, atomic write outcome updates,
  uncertain writes/recovery/close, independent NATS/registry and
  actual mixed-protocol processes. No shared abstraction or
  dependency change proposed.
- Applied to clean isolated reconstruction containing exact
  approved design blob and absent plan path. Whitespace-error
  application check, application, exact resulting file bytes,
  staged diff/patch byte comparison and staged diff check passed.
  Only these two docs (659 insertions, four deletions). Synthetic
  local commit is not remote Git SHA. No implementation or test
  experiments have been performed for this plan-only change.

### Current gate and next action

The maintainer publishes this handoff checkpoint, then applies and
commits the plan/approval patch on the verified development branch.
Read the plan and confirm its scope and task decomposition; verify
remote one-commit comparison, both exact blobs and issue status.
Mark issue task 1 complete once plan publication/approval is
confirmed. The established execution workflow remains maintainer-run
patch/test/commit/push with independent review at task boundaries.
Do not begin task 2 until the approved plan commit and new
IN_PROGRESS handoff checkpoint are independently verified. No merge
or framework/interface change authorized.
