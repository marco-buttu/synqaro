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
- Give coherent command blocks rather than unnecessarily separating routine
  actions. A first block may switch/update the branch, verify the clean
  starting state and exact SHA, check/apply the patch, and run the tests.
  Stop safely if checks fail. After the maintainer confirms the tests, a
  second block may stage the exact changed files, check the staged diff,
  commit, push, and verify the local/remote SHA and status.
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
- The maintainer performs code commits, pushes, issue/PR changes, and final
  merges. Do not directly modify the remote repository or issue/PR state
  without explicit authorization. The only potentially permitted exception
  is updating this handoff file on its dedicated branch if the maintainer
  separately grants that authorization and the available tools support it.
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

- **Before starting a task:** record the issue, exact task number, approved scope,
  branch and full remote base SHA, inputs, pending decisions, status
  `IN_PROGRESS`, and first planned verification. Record this on the remote
  handoff branch before beginning implementation so that an interruption is
  recoverable.
- **At a meaningful intermediate checkpoint and on patch delivery:** record
  the last verified step, which artifacts are actually recoverable, patch
  filename, checksum and exact target branch/base SHA, affected scope,
  commands and actual test evidence. Use `PATCH_READY` for a complete
  validated patch awaiting the maintainer's local verification.
- **After local verification:** record the maintainer's confirmation and any
  exceptions with status `TESTED`. Explicitly state whether the change is
  still uncommitted or unpushed and what the next step is.
- **At completion:** independently verify the remote implementation commit
  and relevant issue/PR state; record its full SHA and actual test evidence,
  set the task to `COMPLETED`, and identify the next task or the remaining
  approval gate. Never equate completion of a task with completion of a
  whole issue or a merge.

If direct updates have not been explicitly authorized, or remote write tools
are unavailable, prepare the updated file or a small patch and give the
maintainer a safe command block to publish it using the separate handoff
worktree. Confirm the remote checkpoint was published. Do not claim a
checkpoint is durable when it exists only in a chat or a temporary workspace.
If the remote handoff file changed unexpectedly, reconcile it rather than
overwriting it. Do not put credentials, private links, private storage IDs,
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
  remote HEAD `8c274bf4df37d9633a3fb9b8f65921b4e68f392a`.
- Latest verified implementation commit: same SHA,
  `Implement mount Device provisioning and coherent position acquisition`.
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
The plan still describes its initial proposed status and the issue checklist
is not up to date with actual progress; use the approval evidence, remote
commit history, and this checkpoint to reconcile the facts. Do not silently
rewrite approved design documents or mark issue tasks complete before their
acceptance criteria are met.

### Implementation progress

The following numbers refer to the five **tasks in the approved implementation
plan**, not the broader task checklist in the issue.

| Task | Plan task | Status |
| --- | --- | --- |
| 1 | Provision and run the passive mount Device | `COMPLETED` — remote commit `8c274bf4df37d9633a3fb9b8f65921b4e68f392a`; maintainer confirmed local tests passed before pushing |
| 2 | Admit and track moves, including tracked cancellation | **`PATCH_READY`** — complete patch delivered, awaiting confirmation of maintainer's local verification |
| 3 | Handle untracked motion, explicit stop and reboot | `NOT_STARTED` — wait for verified completion of Task 2 and confirmation before implementation |
| 4 | Verify common interface, real NATS, optional registry and installation | `NOT_STARTED` |
| 5 | Measure real nominal 20 Hz and record final acceptance | `NOT_STARTED` |

### Latest artifact and verification — Task 2

- Patch: `issue-66-mount-device-phase-2.patch` (56,335 bytes), previously
  delivered to the maintainer and saved by filename among their ChatGPT
  Library files. Recover by filename and checksum, or ask the maintainer to
  provide the saved patch. It is not stored on GitHub or available as a
  remote implementation commit yet.
- Target branch: `fix-issue-66`.
- Exact base commit: `8c274bf4df37d9633a3fb9b8f65921b4e68f392a`.
- Corresponding Git tree: `6aa5f923edc52260b698136e45642fb80c637a96`.
- SHA-256:
  `25d76e0626fdbdfdd2e6c8e1f07a29b37517c40f0082d584b0bfabd1374f6e13`.
- Scope: typed move admission and exact coordinate validation, RAM operation
  register, UUID conflict checks, evidence-based outcome tracking, tracked
  cancellation, no command replay after uncertain responses, and associated
  tests. Explicit untracked stop and public reboot commands remain Task 3.
- The patch contains five changed files (982 inserted lines, 11 deleted
  lines). The expected paths are:
  - `systems/dummy/src/synqaro_dummy/devices/mount/api.py`
  - `systems/dummy/src/synqaro_dummy/devices/mount/operations.py`
  - `systems/dummy/src/synqaro_dummy/devices/mount/state.py`
  - `systems/dummy/tests/dummy_tests/devices/test_mount_device_operations.py`
  - `systems/dummy/tests/dummy_tests/devices/test_mount_device_read_side.py`
- The agent applied the patch to an independent clean copy matching the
  verified remote Git tree; `git apply --check` and `git diff --check` passed.
- Focused verification on the patched copy: 54 tests and 8 subtests passed,
  including the 14 new operation tests and the mount provisioning, read-side
  and hardware conformance suites.
- Full-suite agent verification: 1,121 passed, 118 failed, 19 errors,
  6 skipped, 570 subtests passed. The set of 131 unique failed/error test
  nodes was identical to that of the Phase 1 comparison in the agent's
  limited environment. No new failing nodes were detected, but the full
  suite did **not** pass in that environment. Previously identified missing
  infrastructure/prerequisite and process-execution limitations must not
  be treated as passing verification.
- Maintainer's Task 2 test result: **not yet reported at this checkpoint**.
  No Task 2 commit or push was independently verified; do not assume local
  application, successful tests, or staging.

### Open decisions and next action

No new design decision is identified as blocking Task 2 at this checkpoint.
An architectural or scope change still requires separate maintainer approval.
The maintainer has not authorized Task 3 or a final merge in this checkpoint.

1. Verify whether the maintainer already downloaded/applied the Task 2 patch
   and ran the full local test suite. If the patch has not been applied,
   verify the correct branch and exact base SHA and the clean local state,
   validate the patch checksum, run `git apply --check`, apply it and run
   `git diff --check` and `.venv/bin/pytest -ra` from the repository root.
   Follow the plan and applicable repository test prerequisites if setup
   is needed. Do not blindly reapply a patch to a modified worktree.
2. Stop for any test failure or discrepancy. If all required tests pass,
   obtain the maintainer's confirmation, then guide staging of the exact
   five paths and commit/push on `fix-issue-66`. The intended commit message
   from the implementation plan is
   `Implement mount move admission and evidence-based cancellation`.
3. Confirm that the new local and remote implementation commit SHAs match,
   the commit actually contains the intended changes, and the working tree
   is clean. Record the verified Task 2 completion in this handoff file.
4. Before starting Task 3, read that task and its design references, report
   any new blocking inconsistency or decision, get the maintainer's
   confirmation, and publish the new `IN_PROGRESS` checkpoint with the exact
   new remote base SHA.

**Next verification gate:** the maintainer confirms Task 2 local tests pass
and the expected Task 2 implementation commit is present on the remote
`fix-issue-66` branch. Only then is Task 2 `COMPLETED`.
