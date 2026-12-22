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

### Remote state (checked 2026-12-22)

- Default branch `main` was the development base
  [01318620d349912cc1c2a52bbcfb0c88b97ed185](https://github.com/marco-buttu/synqaro/commit/01318620d349912cc1c2a52bbcfb0c88b97ed185).
  The development branch `fix-issue-68` is now at
  [a68b769e57f1b5f7b1eec8fae09faa587cb563c9](https://github.com/marco-buttu/synqaro/commit/a68b769e57f1b5f7b1eec8fae09faa587cb563c9)
  (verified one commit ahead of that base, zero behind).
- Active issue: [#68 — Define and implement the fictitious Gaia-inspired receiver hardware](https://github.com/marco-buttu/synqaro/issues/68),
  open; the first two checklist boxes are checked, the remaining five
  are unchecked. Tasks 1 and 2 are complete. Formal approval is
  recorded in the issue comment below; the approval-record patch has
  not yet been committed. No production implementation exists.
- Previous issue [#66](https://github.com/marco-buttu/synqaro/issues/66)
  is closed, [PR #67](https://github.com/marco-buttu/synqaro/pull/67)
  merged. The complete closure checkpoint and evidence, including the
  real NATS 20 Hz measurements and the maintainer's final regression
  (1292 passed, 1 warning, no failures or skips), are preserved at
  [a86f1dd0de37abb99327731b3c19c5fa1017da79](https://github.com/marco-buttu/synqaro/blob/a86f1dd0de37abb99327731b3c19c5fa1017da79/HANDOFF.md).
  Receiver, Backend and Mount Devices are already implemented in Dummy.
- The separate `handoff` branch remains a coordination branch. Other
  open issues #22, #31, #43 and #54 are not part of #68.

### Approved scope and inputs

The maintainer selected this issue to exercise hardware communication
using a protocol independent of Synqaro Hardware Protocol v1 before
integrating multiple Devices or adding a State Service. The hardware
and protocol are fictitious and Gaia-inspired; compatibility with
physical Gaia boards or firmware is explicitly not required. No
original Gaia specification is available. The maintainer authorized
the agent to derive behavior from the DISCOS simulator and propose
reasonable missing details, documenting differences and assumptions.
This authorizes protocol and contract drafting, not the exact final
contract or unapproved implementation. The maintainer approved the
issue scope by creating #68 and authorized proceeding in the project
conversation.

Inputs (read and refresh applicable instructions/references before
drafting):

- Repository `AGENTS.md`, `README.md`, and
  `docs/hardware_integration_workflow.md` at the verified base above.
- `docs/hardware_contract.md`, `contracts/README.md`,
  `contracts/schema-v1.json`, and the applicable system conventions,
  existing contracts, protocol and simulator/client precedents at
  that base.
- DISCOS simulator revision
  [c3d05c83fc3de2e5b5f99aeb68602ddc95d5cc0e](https://github.com/discos/simulators/commit/c3d05c83fc3de2e5b5f99aeb68602ddc95d5cc0e):
  [Gaia simulator](https://github.com/discos/simulators/blob/c3d05c83fc3de2e5b5f99aeb68602ddc95d5cc0e/simulators/gaia/__init__.py)
  (blob `ef44563d016bc1dc5a57689843c5ef9baa78e2b3`) and
  [tests](https://github.com/discos/simulators/blob/c3d05c83fc3de2e5b5f99aeb68602ddc95d5cc0e/tests/test_gaia.py)
  (blob `fe9a7615ce942a0bdfe4327ba1af3c0423097ec2`).
  Evidence: UDP port 12400, textual request/response framing with
  `#` and newline, request identifier echoed in successful replies,
  ten channels in the simulator, partial hardware behavior and
  structured errors. Several commands are stubs, so their actual
  effects cannot be inferred from the simulator.
- The legacy DISCOS
  [command library](https://github.com/discos/discos/tree/2b2975e3d9255c932cce26d1d1f770605ce2ab9f/SRT/Libraries/GAIABoardCommandLibrary)
  is additional evidence, not the authoritative protocol. It differs
  in identification command, generated command identifiers and test
  channel numbering. Its
  [implementation commit](https://github.com/discos/discos/commit/16df094082b6c69b67ca161020ec81dd051b0a2f)
  deliberately excludes potentially damaging commands. Record the
  chosen fictitious semantics rather than claiming real compatibility.

Issue boundaries: keep production implementation in Dummy. Exclude
GUI, Receiver Device implementation, real hardware verification,
and unapproved changes to shared infrastructure or existing interfaces.
Assess existing simulator registration/transport conventions explicitly
before proposing any changes; do not assume that TCP infrastructure
supports UDP. No real hardware tests are authorized.

### Current task — approval record (PATCH_READY)

Issue checklist tasks 1 and 2 are complete. No production code,
simulator or behavioral test changes have been prepared. Marco Buttu
(`marco-buttu`) explicitly approved both exact draft revisions and
the standalone Dummy scope in
[issue #68, approval comment](https://github.com/marco-buttu/synqaro/issues/68#issuecomment-7944014427)
on 2026-12-22 at 08:48:13 UTC. Approval targets draft commit
`a68b769e57f1b5f7b1eec8fae09faa587cb563c9`, protocol specification
revision 0.1 (wire version 1), and hardware contract revision 0.1.
The comment's author, exact commit, revision and scope were verified
independently. Only the versioned approval record remains pending.

| Issue task | Status |
| --- | --- |
| 1 — Define and document the UDP-based communication protocol | `COMPLETED` (draft commit below) |
| 2 — Draft and validate the hardware contract | `COMPLETED` (draft commit below) |
| 3 — Obtain explicit hardware contract approval | `PATCH_READY` (approved in issue; approval record awaiting local verification and commit) |
| 4 — Implement the hardware simulator | `NOT_STARTED` |
| 5 — Implement the hardware communication client | `NOT_STARTED` |
| 6 — Implement and execute independent conformance and fault-injection tests | `NOT_STARTED` |
| 7 — Document interface, design decisions and verification results | `NOT_STARTED` |

#### Verified draft commit and artifact

- Patch filename: `issue-68-protocol-contract-draft.patch`.
- SHA-256: `905b23688fa828585eb5cde71135134759c87225c6363684744206c930ceb2e5`.
- Target: `fix-issue-68` at full remote base
  `01318620d349912cc1c2a52bbcfb0c88b97ed185`. Both new paths were
  confirmed absent from the remote tree. Patch adds only:
  - `systems/dummy/docs/fictitious_gaia_receiver_protocol.md`,
    spec revision 0.1, proposed Gaia-inspired UDP wire version 1,
    blob `7c9bfea716b985819a4cabbfa4b86549b709faac`.
  - `systems/dummy/contracts/models/fictitious_gaia_receiver.yaml`,
    draft contract revision 0.1, blob
    `b3cd29d43e59c11097ae86615de539a2b8b6f1a0`.
- The maintainer applied the patch, confirmed the fail-fast local
  validation block succeeded, then committed and pushed both files.
  The independently verified remote commit is
  [a68b769e57f1b5f7b1eec8fae09faa587cb563c9](https://github.com/marco-buttu/synqaro/commit/a68b769e57f1b5f7b1eec8fae09faa587cb563c9),
  message `Draft Gaia-inspired UDP protocol and receiver hardware contract`.
  Remote comparison against the exact base shows one new commit and
  only the two expected additions (340 and 635 lines respectively).
  Both remote blob SHAs exactly match the validated draft artifacts.
  The patch has been applied and must not be reapplied.
  [Protocol draft](https://github.com/marco-buttu/synqaro/blob/a68b769e57f1b5f7b1eec8fae09faa587cb563c9/systems/dummy/docs/fictitious_gaia_receiver_protocol.md);
  [hardware contract draft](https://github.com/marco-buttu/synqaro/blob/a68b769e57f1b5f7b1eec8fae09faa587cb563c9/systems/dummy/contracts/models/fictitious_gaia_receiver.yaml).

#### Approved decisions and architectural finding

The draft selects ten independent bias channels with raw drain/gate
codes (0–1023), enabled state and deterministic simulated current,
reference voltages and ADC temperatures; no physical voltage conversion
for raw codes or physical firmware compatibility. It adds observable
enable readback, excludes unused configuration/memory commands and
long-running procedures, and defines ASCII UDP datagrams with strict
framing, UUID-size correlation, explicit error codes, no automatic
retry and a bounded 1024-entry per-process duplicate cache. A write
without valid terminal evidence is unknown; readback only observes
current state. These are approved requirements for the fictitious model,
not claims about real GAIA or implementation conformance.

At the verified base, `src/simquaro/server.py` uses TCP
(`asyncio.start_server`), `src/simquaro/worker.py` unconditionally
constructs that server, and `src/simquaro/model.py` uses the default
Request/Response types. The approved scope is a standalone foreground
UDP simulator/client in Dummy, with explicit endpoint configuration.
No shared-interface, inventory/registration/lifecycle or GUI changes,
and no Device implementation in #68. Common integration will be
evaluated subsequently. The protocol document records alternatives
and trade-offs. Any shared change needs separate maintainer approval.

#### Verification completed for this draft

- Independent review of the draft identified two ambiguities: malformed
  response framing versus correlation, and replay precedence across
  channel fault transitions. Both were clarified in the specification,
  requirements and independent scenario list before final validation.
- Used a local isolated checkout containing seven necessary validation
  inputs materialized from the exact remote base. Each input's Git
  blob SHA was independently checked against remote evidence. No full
  repository clone or full regression is claimed. Both files were
  absent from the full remote tree listing.
- Applied the final two-file patch to a clean reconstruction of those
  inputs using `git apply --check` and `git apply`; checked exact
  output bytes against the draft. `git diff --check` passed.
- On Python 3.12.16 with PyYAML/jsonschema, using the actual unchanged
  validator from the remote base:
  ```sh
  python3 tools/validate_contracts.py contracts/examples/indicator.yaml systems/dummy/contracts/models/*.yaml
  python3 -m unittest discover -s tests -p test_contracts.py -q
  ```
  All five explicitly selected contracts passed structure/consistency
  validation; all **21** existing unittest cases in
  `tests/test_contracts.py` passed on the applied patch. Pytest was
  unavailable in the assistant environment (`No module named pytest`);
  the maintainer subsequently confirmed the exact local fail-fast
  verification block succeeded (explicit validation of all five
  contracts, `.venv/bin/pytest -ra tests/test_contracts.py`, and
  `git diff --check`). The maintainer did not supply individual counts
  or detailed test output, so no exact local pytest count is claimed.
  No simulator or real hardware conformance tests were run. No
  production code was changed.
- Separately checked all eight wire error codes/symbols match between
  specification and contract; all 14 proposed requirements have at
  least one scenario (16 scenarios, 8 properties). The historical draft
  has `approval: null`; its approval was subsequently recorded in the
  verified issue comment, not inferred from schema validation.

#### Approval-record artifact and verification

- Patch: `issue-68-contract-approval.patch`.
  SHA-256 `c589a1be6743afb37f1ada6d9dbd39c5019ecc31574eedad25051e76c2ab1898`.
  Target branch `fix-issue-68`, exact remote base
  `a68b769e57f1b5f7b1eec8fae09faa587cb563c9`.
- Only the two draft files change. New expected blobs:
  - `systems/dummy/docs/fictitious_gaia_receiver_protocol.md`:
    `f4168fe2e40f3148da5cd87adc6fc08491fff423`.
  - `systems/dummy/contracts/models/fictitious_gaia_receiver.yaml`:
    `f54a98cf296d0f43faf625758939c4058613cf32`.
- Contract revision remains 0.1: status becomes approved, all 14
  requirements become confirmed, and the approval metadata names the
  maintainer, date, exact reviewed draft SHA and approval-comment URL.
  Protocol document states the same evidence and approved scope. A
  structural equality check proves the parsed contract is unchanged
  except for the above status/approval fields. No substantive
  protocol/contract behavior, sources, properties, requirements,
  scenarios, exclusions or firmware compatibility changes.
- Validated the patch against an isolated reconstruction of the exact
  draft blobs and previously verified validator/schema inputs. The
  final patch applies cleanly and reproduces the approved files byte
  for byte. `git diff --check` passed. All five contracts validated,
  and all 21 existing contract-validation unittest cases passed.
  Pytest is unavailable in the assistant environment; no full
  repository, simulator, production code or hardware tests were run.
  No implementation plan or production implementation has begun.

**Next action:** publish this PATCH_READY checkpoint on `handoff`
before applying the approval-record patch. On the clean
`fix-issue-68` branch at the exact remote draft SHA, check and apply
the approval patch and run:

```sh
.venv/bin/python tools/validate_contracts.py contracts/examples/indicator.yaml systems/dummy/contracts/models/*.yaml
.venv/bin/pytest -ra tests/test_contracts.py
git diff --check
```

After local verification, stage exactly those two files, check their
expected blobs, commit, push and verify the remote commit. Then mark
issue task 3 complete and prepare the implementation plan for tasks
4–7, obtaining maintainer review before starting any production work.
The maintainer executes all repository writes. Keep all shared
infrastructure/interface, real hardware, GUI and Device changes
outside this issue. Verify the next checkpoint on `handoff` before
implementation.
