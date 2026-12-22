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

### Verified remote state

- Default branch `main` remains
  [01318620d349912cc1c2a52bbcfb0c88b97ed185](https://github.com/marco-buttu/synqaro/commit/01318620d349912cc1c2a52bbcfb0c88b97ed185).
- Development branch `fix-issue-68` is at
  [3e57f8a62fd0c1a1c781bbeff5dea0c8263134c7](https://github.com/marco-buttu/synqaro/commit/3e57f8a62fd0c1a1c781bbeff5dea0c8263134c7),
  `Implement typed Gaia-inspired UDP communication client`. Exactly
  one commit ahead of simulator commit
  [772433131d1bcdb03802d515c6b10ae411e88eaf](https://github.com/marco-buttu/synqaro/commit/772433131d1bcdb03802d515c6b10ae411e88eaf),
  zero behind. Both added file blobs and 836 insertions match
  the verified task-5 patch. The simulator commit was one commit
  ahead of the plan commit
  [e6a0689fc03f8de90a5bd0e0ca05dad9dba69463](https://github.com/marco-buttu/synqaro/commit/e6a0689fc03f8de90a5bd0e0ca05dad9dba69463),
  zero behind; all seven added blobs and 822 insertions matched
  the task-4 patch. The earlier approval record and draft history
  are preserved in the previous checkpoints.
- [Issue #68](https://github.com/marco-buttu/synqaro/issues/68) is open.
  First five checklist boxes checked; tasks 6 and 7 unchecked.
  Task-4 and task-5 commits independently verified. The approved
  implementation plan blob is unchanged; issue comments contain
  no subsequent change of scope.
- Previous issue #66 closed, PR #67 merged; previous closure checkpoint
  [a86f1dd0de37abb99327731b3c19c5fa1017da79](https://github.com/marco-buttu/synqaro/blob/a86f1dd0de37abb99327731b3c19c5fa1017da79/HANDOFF.md).
  Receiver, Backend and Mount Devices already exist in Dummy.
- The previous issue #68 checkpoint, including full source evidence,
  draft/approval artifacts, exact decisions and validation history,
  is preserved at
  [f1f1010f3c081ae83711d778054e7b5d604b6937](https://github.com/marco-buttu/synqaro/blob/f1f1010f3c081ae83711d778054e7b5d604b6937/HANDOFF.md).
  The subsequent plan-ready checkpoint is preserved at
  [b6047b8346cba573c8129124f0d34c577ad51682](https://github.com/marco-buttu/synqaro/blob/b6047b8346cba573c8129124f0d34c577ad51682/HANDOFF.md).
  Do not reapply committed patches.

### Approved scope and decisions

The maintainer chose this issue to exercise a different hardware
communication protocol before integrating multiple Devices or adding
a State Service. This is fictitious hardware inspired by the DISCOS
Gaia simulator, not an implementation of physical Gaia firmware.
No original hardware specification or real hardware verification.
Marco Buttu (marco-buttu) explicitly approved contract and protocol
revision 0.1 (wire version 1) and the standalone Dummy scope at
draft commit a68b769e57f1b5f7b1eec8fae09faa587cb563c9 in the
[approval comment](https://github.com/marco-buttu/synqaro/issues/68#issuecomment-7944014427)
on 2026-12-22 at 08:48:13 UTC. Author, exact revision, commit and
scope verified.

Authoritative approved inputs at the approval commit:
- [Protocol](https://github.com/marco-buttu/synqaro/blob/c76666df0e30264b2b68e6d0390ad53f44d79456/systems/dummy/docs/fictitious_gaia_receiver_protocol.md),
  blob `f4168fe2e40f3148da5cd87adc6fc08491fff423`.
- [Hardware contract](https://github.com/marco-buttu/synqaro/blob/c76666df0e30264b2b68e6d0390ad53f44d79456/systems/dummy/contracts/models/fictitious_gaia_receiver.yaml),
  blob `f54a98cf296d0f43faf625758939c4058613cf32`.
- Repository `AGENTS.md`, `docs/hardware_integration_workflow.md`
  and their required references. Read current sources at each task.

Ten independent bias channels, raw codes 0–1023, enabled state,
deterministic simulated current/reference/temperature. Strict ASCII
IPv4 UDP datagram framing and correlation, bounded 1024-entry
per-process FIFO deduplication, no automatic retry, unknown write
outcome without valid terminal evidence, local-only fault controls.
Only standalone simulator and typed communication client, with
explicit endpoints and independent loopback tests, inside Dummy.
No Device, GUI, shared infrastructure/interfaces, registration,
inventory/lifecycle changes or physical hardware verification.
The current simquaro server/worker/model are coupled to TCP and
the default protocol; no generic abstraction is authorized. The
approved documents are authoritative for exact behavior.

### Task status

| Issue task | Status |
| --- | --- |
| 1 — Define and document the UDP-based communication protocol | `COMPLETED` |
| 2 — Draft and validate the hardware contract | `COMPLETED` |
| 3 — Obtain explicit hardware contract approval | `COMPLETED` |
| 4 — Implement the hardware simulator | `COMPLETED` (remote commit and all seven blobs verified; checklist checked) |
| 5 — Implement the hardware communication client | `COMPLETED` (remote commit and both blobs verified; checklist checked) |
| 6 — Implement and execute independent conformance and fault-injection tests | `IN_PROGRESS` (start checkpoint; no implementation yet) |
| 7 — Document interface, design decisions and verification results | `NOT_STARTED` |

### Approval record completion

- Maintainer confirmed the fail-fast application/verification block
  succeeded: all five selected contracts validated,
  `.venv/bin/pytest -ra tests/test_contracts.py` and
  `git diff --check` succeeded. Exact local test count was not
  supplied. Then confirmed commit/push. Remote comparison and both
  blob checks verified the approval commit above.
- Agent's prior isolated reconstruction applied and verified the
  patch exactly, all five contracts validated, 21 existing
  contract-validation unittest cases passed; pytest was not
  available in the agent environment. No full regression,
  simulator tests or real hardware tests have been run. No
  production code changes. Revision 0.1 unchanged; 14 requirements
  confirmed, approval metadata recorded, no substantive behavior
  changes. See the preceding checkpoint for exact patch SHA-256
  and detailed verification.

### Implementation plan (COMPLETED)

The maintainer confirmed the application of the plan patch, and then
confirmed completion of the commit/push after being explicitly asked
to execute it if approving the plan. The remote commit and exact
file blob were independently verified. The approved scope is the
plan covering issue tasks 4–7; no production or shared-interface
changes outside it. The issue's third checklist item is now checked.

- Plan:
  [docs/superpowers/plans/2026-12-22-fictitious-gaia-receiver.md](https://github.com/marco-buttu/synqaro/blob/e6a0689fc03f8de90a5bd0e0ca05dad9dba69463/docs/superpowers/plans/2026-12-22-fictitious-gaia-receiver.md).
  Blob `3a048f4ed2338eae2f6fe393ded8189441902c28`; verified expected
  plan-only addition (458 lines).
- Plan patch SHA-256
  `f922989a498f15f74bb9a6062e8677a7d6eeb3d405642e1c8c16e6c48cf392bd`.
  It was verified in the previous checkpoint against the approved
  inputs, with a scenario/error coverage and plan consistency review.
  The maintainer confirmed staged diff check and commit/push.
  No runtime verification was applicable to this documentation-only
  change.

### Hardware simulator task 4 (COMPLETED)

Verified implementation commit: [772433131d1bcdb03802d515c6b10ae411e88eaf](https://github.com/marco-buttu/synqaro/commit/772433131d1bcdb03802d515c6b10ae411e88eaf).
Development base was `e6a0689fc03f8de90a5bd0e0ca05dad9dba69463`. The task-4
start checkpoint was published and verified at
[3d76ca94b4f16e1f558a827246ec10716e01d789](https://github.com/marco-buttu/synqaro/blob/3d76ca94b4f16e1f558a827246ec10716e01d789/HANDOFF.md)
before implementation. Patch-ready checkpoint was published at
[9daa9a16a195c91ff624ac3af544b12ff19225b7](https://github.com/marco-buttu/synqaro/blob/9daa9a16a195c91ff624ac3af544b12ff19225b7/HANDOFF.md).
Follow the approved plan and contract; the following is evidence,
not a new specification.

#### Artifact and implemented scope

- Patch filename: `issue-68-task4-simulator.patch`.
- SHA-256: `c4380af37ed4547680b0d4c95f13f8ba9b72feb2093048f8a56df49d6d5b2c63`.
- Target: `fix-issue-68` at exact full remote base above.
- Only seven new files (822 insertions), all absent from the
  verified base tree; actual committed Git blobs independently verified:

  | Repository-relative path | Blob SHA |
  | --- | --- |
  | `systems/dummy/src/synqaro_dummy/hardware/fictitious_gaia_receiver/__init__.py` | `3e48fb502ea110624ce577e07b20e0622db33408` |
  | `systems/dummy/src/synqaro_dummy/hardware/fictitious_gaia_receiver/__main__.py` | `610923301b65771b4bdaae1c206c3311b6698206` |
  | `systems/dummy/src/synqaro_dummy/hardware/fictitious_gaia_receiver/model.py` | `e2bf3642c8b212aa1b8d970b972611ce2fc431a7` |
  | `systems/dummy/src/synqaro_dummy/hardware/fictitious_gaia_receiver/protocol.py` | `9f87fd378aeb7882e3ba4a9b5e220e116e94ed70` |
  | `systems/dummy/src/synqaro_dummy/hardware/fictitious_gaia_receiver/server.py` | `dda53589bd4b016c209cb475b03681278dfa6ed3` |
  | `systems/dummy/tests/gaia_test_support.py` | `cf2f399e0ff482374cff1f82cb8bbd84da46811c` |
  | `systems/dummy/tests/test_gaia_simulator.py` | `98064d56b07450caa49e43a0079824b673917dd3` |

- Strict complete-datagram framing and canonical integer parsing;
  12 commands, ten independent stateful bias channels, exact eight
  error pairs and validation precedence; deterministic board readings;
  local fault control, atomic execution and bounded peer/ID FIFO
  replay; standalone IPv4 UDP listener, foreground module/cleanup.
  No change to approved spec, contract, shared framework, Device,
  GUI/registration/management, or real hardware. The separate client
  and full end-to-end transport fault suite remain later tasks.

#### Independent review and ruling

A fresh independent read-only code reviewer inspected the seven-file
candidate, ran all 13 original simulator tests successfully, and
independently reproduced one Important issue (no Critical or Minor
findings): a wildcard or directed-broadcast bind on Linux accepted
broadcast datagrams and could execute a simulated write. Unicast is
an approved contract constraint, so fix rather than broaden the
scope. Two new negative tests reproduced wildcard and directed-
broadcast acceptance before the fix; a third verified a concrete
nondefault loopback endpoint and broadcast isolation. The listener
now requires a concrete IPv4 unicast bind address (no wildcard,
multicast or limited broadcast); checks the OS's directed-broadcast
classification using a temporary local UDP socket bound to the
selected address, with broadcast disabled and no datagram sent,
closed before listening. Verified on Linux; other OS kernel behavior
is not claimed. All 16 final tests passed after the fix; no shared
interface or approved protocol/contract changes. Reviewer declined
to judge the planned later client/transport-failure tests, real
hardware (excluded), full regression (unrun) and historical
test-first evidence (independently not observable from diff).
All remain accurately scoped; no deferred review defects.

#### Verification evidence and limits

- Work in an isolated reconstructed Git repository on a local
  `fix-issue-68` branch containing 19 current inputs (approved
  protocol/contract, plan, instructions, package initializers,
  pyprojects, conftest, validator/schema and existing tests/contracts);
  each reconstructed input blob verified against the exact remote
  development tree. No full repository clone, no maintainer checkout
  mutation. The agent's synthetic Git commit is not the remote SHA.
  Compared full remote tree: all seven patch paths absent.
- Python 3.12.16, Linux, real owned loopback UDP sockets. pytest
  is unavailable in the agent environment; `python3 -m pytest -ra`
  actually fails with `No module named pytest`, not evidence of a
  suite pass. Test implementation uses stdlib unittest compatible
  with the repository's pytest collection (no new dependency or
  plugin). Existing validator tests were green before new work.
- TDD: wrote 11 independent tests first; expected red was missing
  simulator package, then all 11 passed. Wrote CLI tests before
  foreground module, red with missing `__main__`, then all 13
  passed. Independent reviewer reproduced the unicast defect;
  added two failing tests and nondefault loopback regression,
  fixed the defect and all 16 passed. Tests use literal request
  and expected reply bytes, not production codec as oracle for
  server behavior. CLI subprocess confirmed readiness, actual
  UDP exchange, SIGINT exit, port release and bind errors.
- Final patch checked and applied in a fresh clean copy of the
  isolated reconstructed base. Staged diff exactly matches patch,
  only expected seven additions, `git diff --cached --check`
  passed. Fresh verification on the applied bytes:
  ```sh
  PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=systems/dummy/src:systems/dummy/tests python3 -W error::ResourceWarning -m unittest discover -s systems/dummy/tests -p test_gaia_simulator.py -v
  python3 tools/validate_contracts.py contracts/examples/indicator.yaml systems/dummy/contracts/models/*.yaml
  python3 -m unittest discover -s tests -p test_contracts.py -q
  ```
  **16 simulator tests passed** (2.188 s) with no failures or
  skips; **five contracts validated**; **21 existing contract
  tests passed** (1.030 s). The full repository and browser
  regression suite was not executed, because no full checkout
  or pytest/dependencies here; final issue acceptance requires
  the applicable maintainer full suite. No physical verification.
- Maintainer confirmed the fail-fast local block succeeded:
  `.venv/bin/pytest -ra systems/dummy/tests/test_gaia_simulator.py tests/test_contracts.py`,
  all five selected contract validations and whitespace check.
  No exact local pytest test count or timing was supplied; do not
  invent one. Then confirmed commit/push. Independently verified
  the exact remote development SHA, comparison against the plan
  base (one commit ahead, zero behind, only the seven additions,
  822 insertions) and all seven expected blob hashes. Task 4
  is complete; issue checklist item 4 now checked. The full repository
  regression remains pending for issue acceptance.

### Typed asynchronous UDP client task 5 (COMPLETED)

Verified implementation commit:
[3e57f8a62fd0c1a1c781bbeff5dea0c8263134c7](https://github.com/marco-buttu/synqaro/commit/3e57f8a62fd0c1a1c781bbeff5dea0c8263134c7).
Development base was
`772433131d1bcdb03802d515c6b10ae411e88eaf` on `fix-issue-68`.
The maintainer confirmed task-4 completion and the task-5 start
checkpoint, published and independently verified before client work:
[9ea98bd5df3c280943138c887c787d22caa4af1f](https://github.com/marco-buttu/synqaro/blob/9ea98bd5df3c280943138c887c787d22caa4af1f/HANDOFF.md).
Patch-ready checkpoint was published and verified at
[0585876d06fc21a220623679957eb3892177d857](https://github.com/marco-buttu/synqaro/blob/0585876d06fc21a220623679957eb3892177d857/HANDOFF.md).
The approved plan and protocol govern behavior; this is verification
evidence, not a new specification.

#### Artifact and implemented scope

- Patch filename: `issue-68-task5-client.patch`.
- SHA-256: `94e3f9209a74ef67cf14ef55e79aac4727cd99cefc6cbb66b70b74d89fcc2283`.
- Target: `fix-issue-68` at the exact full development base above.
- Only two new files (836 insertions), both absent from the
  verified base tree. Actual committed Git blobs independently verified:

  | Repository-relative path | Blob SHA |
  | --- | --- |
  | `systems/dummy/src/synqaro_dummy/hardware/fictitious_gaia_receiver/client.py` | `47dc043fbad80e992b2e1d7f43f4e678282a3664` |
  | `systems/dummy/tests/test_gaia_client.py` | `5468ebeb33eeb5c105efd2c88fb4a81b7177b452` |

- Twelve typed async methods, exact local argument validation,
  configured IPv4 unicast peer, owned nonblocking ephemeral UDP
  socket, no discovery/handshake, one admitted exchange and
  one transmission, UUID4 request IDs, fixed monotonic deadline
  including send, complete-datagram peer/ID correlation and
  command-specific validation. All eight exact remote error pairs,
  distinct failure/cancellation classes, correct write-outcome
  metadata; no retry or implicit reconnection. Explicit failed-socket
  reopen, permanent idempotent close, cancellation cleanup.
  A temporary local route probe without SO_BROADCAST checks
  kernel-directed broadcast classification without sending any
  datagram; verified on Linux, other OS behavior unverified.
- Client reuses only the model-local wire codec, not the simulator
  server/model or shared control stack. Test-owned literal UDP peer
  is independent of production codec and simulator execution.
  No approved contract/protocol, Device, GUI, interface, registry
  or shared infrastructure changes. No real hardware traffic;
  full end-to-end delivery fault conformance remains task 6.

#### Independent review and verification evidence

- Isolated reconstruction of 26 relevant files verified against
  exact remote tree blobs (including seven task-4 files); no full
  checkout or maintainer checkout mutation. Confirmed both new
  paths absent from the remote base. The synthetic local Git
  commit is not the remote SHA.
- Python 3.12.16/Linux. pytest unavailable in agent environment
  (`No module named pytest`); tests are stdlib unittest
  compatible with repository pytest collection.
- TDD: first wrote 14 independent scripted-peer cases. Expected
  red: all failed at the setup import because the client did
  not exist. Implemented client; all 14 client and 16 existing
  simulator cases passed.
- A fresh independent read-only reviewer ran all 30 tests and
  identified an Important lifecycle defect: external cancellation
  pending before admission could be mistaken for local close
  when both occurred concurrently. Added deterministic failing
  regression for the race plus two coverage cases (local close
  before send and timeout during suspended send). The race test
  reproduced the original erroneous GaiaClosedError. Fixed by
  independently awaiting inner-task completion, distinguishing
  caller cancellation from cancelled inner task, explicitly
  cancelling/awaiting owned task on external cancellation and
  allowing pending cancellation before transmission. All 17
  client and 16 simulator cases then passed.
- The same independent reviewer re-reviewed the corrected
  staged diff, independently ran all 33 Gaia tests with
  ResourceWarning promoted to error (3.988 s, OK), and checked
  staged whitespace. Approved the correction and final diff;
  no remaining important or blocking findings. No reviewer
  writes or scope expansion.
- Fresh clean copy of reconstructed base: patch apply check
  with whitespace errors enabled, application, exact staged
  diff/patch byte comparison and staged diff check passed.
  Two expected additions only. Fresh verification on applied bytes:
  ```sh
  PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=systems/dummy/src:systems/dummy/tests python3 -W error::ResourceWarning -m unittest discover -s systems/dummy/tests -p 'test_gaia_*.py' -v
  python3 tools/validate_contracts.py contracts/examples/indicator.yaml systems/dummy/contracts/models/*.yaml
  PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p test_contracts.py -q
  ```
  **33 Gaia tests passed** (4.037 s; 17 client, 16 simulator),
  **five contracts validated**, **21 existing contract tests
  passed** (1.084 s); no failures or skips in these runs.
  No full regression or browser tests here, no physical
  verification, and no task-6 fault-conformance claim.

#### Maintainer verification and completion

The maintainer confirmed the fail-fast local application and test
block succeeded: targeted pytest cases in `test_gaia_client.py`,
`test_gaia_simulator.py` and `tests/test_contracts.py`, all five
selected contract validations and whitespace check. Exact local
pytest count/timing was not supplied. The first remote verification
after checklist updates showed the code commit absent; the maintainer
then performed the commit/push. Independently verified the resulting
remote development SHA above, exactly one commit ahead of the
simulator, zero behind, exactly two additions/836 insertions, and
both exact expected blobs. Issue checklist items 4 and 5 are
checked. Task 5 is complete, not the whole issue. The full repository
regression remains pending.

### Current task — 6, independent conformance and transport faults (IN_PROGRESS)

Development base: verified remote `fix-issue-68` at
`3e57f8a62fd0c1a1c781bbeff5dea0c8263134c7`. The maintainer
explicitly authorized proceeding and confirmed task-5 commit/push.
Follow Task 6 of the approved implementation plan, protocol and
contract; read the actual current inputs and applicable repository
instructions before implementing.

Scope: add `systems/dummy/tests/test_gaia_conformance.py` (absent
from current base); extend `systems/dummy/tests/gaia_test_support.py`
only if needed for a test-owned real UDP forwarding endpoint.
Production changes only to correct a confirmed approved-spec defect
with an independent failing regression and separate review, not to
relax expectations or expand contract scope. No Device, GUI, shared
framework, approved contract, or physical hardware changes.

Implement real loopback UDP tests integrating the server/model and
typed client with a test-owned route, literal wire observations,
recorded source and direction, explicit event barriers, and
independently controlled request/response delivery. Verify all
12 methods and raw readbacks; state isolation and channel faults;
lost request versus lost acknowledgement, delayed execution after
readback, foreign peer/wrong ID/malformed/noisy frames with absolute
deadline, delayed/duplicate/corrupt replies, replay using original
cached response, cancellation/close/recovery and independent
concurrent clients. Never infer definitive write success/failure
from a timeout or later read alone; no automatic retry. Verify
the full 16 contract scenarios and 14 requirements against actual
assertions across simulator, client and conformance tests, including
all eight wire errors. Task 7 will document the traceability map
and actual verification results.

First planned verification: run the new independent integration
tests with the existing simulator/client suites, then three
separate target-suite invocations, contract validation/tests,
independent review, and the applicable full repository regression
(`.venv/bin/pytest -ra`) including browser and NATS prerequisites.
Expect green if the implementation already conforms; diagnose
failures and record actual evidence, without masking a flaky test
or claiming skipped/unrun tests passed. The agent environment
previously lacked pytest/full checkout; arrange maintainer execution
where necessary, and distinguish independent unittest verification
from maintainer pytest results.

**Next action:** publish this combined task-5 completion/task-6
start checkpoint on handoff against verified HEAD
`0585876d06fc21a220623679957eb3892177d857`, then independently
verify its remote commit/blob before writing conformance tests.
Follow the mandatory PATCH_READY/local verification/commit
and completion checkpoint workflow. No task-6 tests or production
changes have been started.
