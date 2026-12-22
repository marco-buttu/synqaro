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

## 4. Current checkpoint — 2026-12-22

### Verified remote state — issue closed

- Default branch `main` is at
  [d0f363a015eb50e2a4af53e4272fe685c67b50fa](https://github.com/marco-buttu/synqaro/commit/d0f363a015eb50e2a4af53e4272fe685c67b50fa).
  [PR #69](https://github.com/marco-buttu/synqaro/pull/69),
  "Implement and verify a Gaia-inspired UDP receiver", is merged
  and closed; the maintainer confirmed the merge. GitHub independently
  reports the same merge commit. No PR discussion or review comments
  were returned.
- [Issue #68](https://github.com/marco-buttu/synqaro/issues/68) is closed;
  all seven task boxes are checked. All seven tasks are `COMPLETED`.
- Former development branch `fix-issue-68` no longer resolves and
  is absent from remote branch search. Its final reviewed head was
  [e401e1f688122a65524f24ae684b3f55ed1bea83](https://github.com/marco-buttu/synqaro/commit/e401e1f688122a65524f24ae684b3f55ed1bea83).
  Comparing that head with the merge commit shows one commit ahead,
  zero behind and no file differences. All 14 added Git blobs on
  the merge commit match the independently verified development
  blobs. Relative to previous main
  `01318620d349912cc1c2a52bbcfb0c88b97ed185`, the issue added
  14 files (4115 insertions, no deletions), exclusively within
  the approved plan, protocol, contract, verification documentation,
  standalone Dummy hardware implementation and tests.
- No active issue, development branch, or uncommitted implementation
  patch remains in this checkpoint. No new issue or architecture
  change has been selected or authorized. The maintainer's local
  checkout status is not inferred from remote state.

### Completed scope and durable inputs

The maintainer selected issue #68 to exercise an independent hardware
communication protocol before coordinating multiple Devices or adding a
State Service. This is fictitious receiver hardware inspired by the
DISCOS Gaia simulator, not a reproduction of physical Gaia firmware.
The maintainer approved contract and protocol revision 0.1
(wire version 1) in the
[approval comment](https://github.com/marco-buttu/synqaro/issues/68#issuecomment-7944014427).
The standalone IPv4 UDP simulator and typed asynchronous client are
implemented in Dummy; no shared framework, Device, GUI, installation,
registration or management interface was changed.

Read the current authoritative inputs on main:

- [Protocol](https://github.com/marco-buttu/synqaro/blob/main/systems/dummy/docs/fictitious_gaia_receiver_protocol.md).
- [Hardware contract](https://github.com/marco-buttu/synqaro/blob/main/systems/dummy/contracts/models/fictitious_gaia_receiver.yaml).
- [Approved implementation plan](https://github.com/marco-buttu/synqaro/blob/main/docs/superpowers/plans/2026-12-22-fictitious-gaia-receiver.md).
- [Operation and verification record](https://github.com/marco-buttu/synqaro/blob/main/systems/dummy/docs/fictitious_gaia_receiver_verification.md),
  final blob `4614d259c3db6fc9d963e9355bd0329b009f1f16`.
  The document covers launch/cleanup, a runnable client example,
  the twelve commands, errors, transport semantics, differences from
  Gaia, requirement-to-test traceability and verification limits.
- Hardware package:
  `systems/dummy/src/synqaro_dummy/hardware/fictitious_gaia_receiver/`.
  Independent tests: `systems/dummy/tests/test_gaia_{simulator,client,conformance}.py`.

### Completed tasks and evidence

| Issue task | Status |
| --- | --- |
| 1 — Define and document the UDP-based communication protocol | `COMPLETED` |
| 2 — Draft and validate the hardware contract | `COMPLETED` |
| 3 — Obtain explicit hardware contract approval | `COMPLETED` |
| 4 — Implement the hardware simulator | `COMPLETED` |
| 5 — Implement the hardware communication client | `COMPLETED` |
| 6 — Implement and execute independent conformance and fault-injection tests | `COMPLETED` |
| 7 — Document interface, design decisions and verification results | `COMPLETED` |

Development commits, verified before merge:

- Draft: `a68b769e57f1b5f7b1eec8fae09faa587cb563c9`.
- Approval record: `c76666df0e30264b2b68e6d0390ad53f44d79456`.
- Plan: `e6a0689fc03f8de90a5bd0e0ca05dad9dba69463`.
- Simulator: `772433131d1bcdb03802d515c6b10ae411e88eaf`.
- Client: `3e57f8a62fd0c1a1c781bbeff5dea0c8263134c7`.
- Conformance: `2d4307dbfeb319596fbed52aec51da796bfb4802`.
- Verification documentation: `e401e1f688122a65524f24ae684b3f55ed1bea83`.

The maintainer reported the full default regression after Task 6:
**1331 passed, 3 skipped, 1 warning, 281.98 s**.
The three opt-in real pip/venv installation cases were not run;
warning details were not supplied. Maintainer environment:
Python 3.12.12, `Linux-6.8.0-139-generic-x86_64-with-glibc2.39`.
Agent's independent isolated checks used Python 3.12.16 on
`Linux-6.18.64-x86_64-with-glibc2.41` with owned loopback UDP
sockets: 42 Gaia tests passed on each of three runs, 21 existing
contract tests passed, and five contracts validated. The exact
documented client example was executed against the standalone
simulator with an ephemeral endpoint, exact output and clean
SIGINT shutdown/port release; requirement traceability was
independently reviewed. No new full regression was run after
the documentation-only commit or the content-identical merge.
No real installation, physical hardware, or Receiver Device
integration verification is claimed.

The earlier detailed task checkpoints, source evidence, artifact
checksums, approvals, reviews and verification steps remain in
handoff history, including the
[Task 7 patch-ready checkpoint](https://github.com/marco-buttu/synqaro/blob/3bc67b6c3cf70d7323f9c375cf1f6b438789b3be/HANDOFF.md)
and the
[Task 6 completion/Task 7 start checkpoint](https://github.com/marco-buttu/synqaro/blob/6e5c1f6ca489a937310b441af2065566b769b720/HANDOFF.md).
The previous issue #66 closure is preserved at
[a86f1dd0de37abb99327731b3c19c5fa1017da79](https://github.com/marco-buttu/synqaro/blob/a86f1dd0de37abb99327731b3c19c5fa1017da79/HANDOFF.md).
Do not reapply any merged issue #68 patches.

### Next decision — maintainer approval required

Issue #68 establishes that the independently defined UDP hardware
communication can be implemented and verified without changing
shared infrastructure. It does not establish that the existing
Device integration, configuration or lifecycle is protocol-independent.

A useful next candidate is to evaluate and then, if explicitly
approved, integrate a Device for the fictitious Gaia receiver within
Dummy using existing public Device interfaces. First inspect the
existing Receiver Device, configuration and runtime management
contracts; determine how typed hardware operations, errors and
unknown write outcomes, explicit endpoints and simulator lifecycle
can be integrated. Report any concrete incompatibility before
proposing a change. Obtain separate maintainer approval for changes
to shared infrastructure, public interfaces, or the agreed scope.
This is a proposal, not a selected or authorized implementation task.

**Next action:** verify that this merge/closure checkpoint was
published on the dedicated handoff branch, then wait for the
maintainer to select a new issue. No new code or experiments before
authorization. Do not merge handoff into main.
