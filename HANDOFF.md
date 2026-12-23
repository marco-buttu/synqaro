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
  Created by the maintainer following the proposed scope; open with
  tasks 1–2 checked and tasks 3–7 unchecked.
- Default branch `main` is at
  [d0f363a015eb50e2a4af53e4272fe685c67b50fa](https://github.com/marco-buttu/synqaro/commit/d0f363a015eb50e2a4af53e4272fe685c67b50fa).
  Development branch `fix-issue-70` is at
  [c5552b16ab9ebca8bc55eee6744c6465d688320b](https://github.com/marco-buttu/synqaro/commit/c5552b16ab9ebca8bc55eee6744c6465d688320b),
  `Add Gaia receiver Device configuration and lifecycle`.
  Exactly the ten expected new source/test paths in that commit,
  all ten remote blobs match the validated Task-2 patch.
  Previous verified development head
  `5d10854e14ec15d360ffded027fcd23198835a12` recorded the
  approved design and implementation plan.
  The plan-ready checkpoint was published at
  [3271c3a17eac8c45c29a3f6b525a282371430d37](https://github.com/marco-buttu/synqaro/blob/3271c3a17eac8c45c29a3f6b525a282371430d37/HANDOFF.md);
  exact blob verified. The maintainer confirmed plan publication and
  then explicitly checked the first issue item; remote checklist
  independently verified. Marco Buttu (marco-buttu) approved exact
  design revision 0.1 at the draft commit on 2026-12-23 06:43:58 UTC,
  [approval comment](https://github.com/marco-buttu/synqaro/issues/70#issuecomment-7982660118).
  Author, commit, revision and scope independently verified; no shared
  infrastructure or public interface change authorized.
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
and applicable directory-specific instructions before implementation.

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
  launch with an explicit private UDP endpoint is the approved
  approach for #70. It avoids a fake
  TCP bridge and leaves the common simulator manager unchanged.
  The scope does not authorize a simulator-manager redesign.

### Task status

| Issue task | Status |
| --- | --- |
| 1 — Define and approve the Device design | `COMPLETED` (design approval, plan commit, exact blobs and checked issue item verified) |
| 2 — Implement Device configuration and lifecycle | `COMPLETED` (local tests reported successful; commit, exact blobs and checked issue item verified) |
| 3 — Implement typed commands, state and health reporting | `PATCH_READY` |
| 4 — Handle communication failures and unknown write outcomes | `NOT_STARTED` |
| 5 — Integrate NATS publication and Device registry | `NOT_STARTED` |
| 6 — Verify standalone and multi-Device operation | `NOT_STARTED` |
| 7 — Document the implementation and architectural findings | `NOT_STARTED` |

### Task 1 — Completed (approved design and plan)

Design revision 0.1 approved at
`aa4e4b9bb16e90ce6d0266fcde847f31b795cfa9`; approval recorded
in the exact verified subsequent development commit
`5d10854e14ec15d360ffded027fcd23198835a12`.
The maintainer confirmed publication and checked issue task 1.
The previous checkpoint preserves the patch checksum, exact
approval and plan-only changes and review. No runtime code
or behavioral tests changed; no new test run claimed.

- [Approved Device design](https://github.com/marco-buttu/synqaro/blob/5d10854e14ec15d360ffded027fcd23198835a12/systems/dummy/docs/fictitious_gaia_receiver_device_design.md),
  blob `b47a8f2c8bad226ab34069a18209dd77250f9eaa`.
- [Implementation plan](https://github.com/marco-buttu/synqaro/blob/5d10854e14ec15d360ffded027fcd23198835a12/docs/superpowers/plans/2026-12-23-gaia-receiver-device.md),
  blob `4a9d157a580869247ce43db5d93d905d97458292`.

### Task 2 — Configuration and lifecycle (COMPLETED)

- Verified remote implementation commit
  [c5552b16ab9ebca8bc55eee6744c6465d688320b](https://github.com/marco-buttu/synqaro/commit/c5552b16ab9ebca8bc55eee6744c6465d688320b),
  `Add Gaia receiver Device configuration and lifecycle`, exactly ten
  added paths; independently fetched all ten resulting blobs at that
  commit and matched the expected blob hashes. No shared code changed.
- Verified start checkpoint
  [c6728b21bf107ac460ae07057386ae2b56331f1a](https://github.com/marco-buttu/synqaro/blob/c6728b21bf107ac460ae07057386ae2b56331f1a/HANDOFF.md).
  Verified patch-ready checkpoint
  [9844a778024da088a44f30baa019bc4d5d949e27](https://github.com/marco-buttu/synqaro/blob/9844a778024da088a44f30baa019bc4d5d949e27/HANDOFF.md),
  blob `3b209316a96a5af905ef8c1a254dc7e908f0383a`.
  That checkpoint preserves patch checksum, exact expected blobs,
  test-first evidence, independent review and verification limits.
- Assistant verified the final patch in a reconstructed exact-blob
  source environment using Python 3.12.16, unittest, real isolated
  loopback UDP/HTTP, ASGI lifespan and foreground subprocesses:
  54 passed (12 Device tests, 42 existing hardware tests) in
  16.377 s; no failures or ResourceWarning. Independent review
  findings on fatal local client errors and malformed UTF-8 validation
  corrected; no blocking findings. Full checkout, managed pytest,
  real installation and physical hardware were not verified there.
- Maintainer confirmed successful application and execution of both
  planned pytest commands, then explicitly confirmed commit/push and
  checked the second item in issue #70. Local counts and elapsed
  times not separately supplied; distinguish reported local success
  from the assistant's actual 54-test run. No full-repository regression
  claimed for Task 2.
- Implemented strict private settings, shared atomic configuration
  store and lifetime lock, passive typed description/health/state,
  hot timing PATCH, standalone init/run, independent UDP client,
  identity revalidation/recovery and bounded shutdown. This remains
  an intermediate Device interface: no indexed polling, modifying
  operations, NATS publication or registry composition yet.

### Task 3 — Typed commands, observations and operation admission (PATCH_READY)

Verified start checkpoint:
[0ce275ace1293535185f4b5c17a89e9f87c4fc84](https://github.com/marco-buttu/synqaro/blob/0ce275ace1293535185f4b5c17a89e9f87c4fc84/HANDOFF.md),
blob `931641aeea6c32a5069f544d19ecc2ec761cf83d`.
The maintainer confirmed publication; both heads and issue checklist
were independently checked before implementation.

Implementation patch: `issue-70-task3-interface.patch`, SHA-256
`304d4991958eb57d02333792e35c87cfb108bf8327d29b8755ddfc7811dfe130`.
Target exclusively `fix-issue-70` at full base
`c5552b16ab9ebca8bc55eee6744c6465d688320b`.
Recoverable from the maintainer's downloaded patch or saved
conversation deliverable; not yet applied or committed by maintainer.
Exactly seven paths changed (four modified, three added; 1259 insertions
and 81 deletions). Expected resulting Git blobs:

| Path relative to `systems/dummy/src/synqaro_dummy/devices/gaia_receiver/` | Blob |
| --- | --- |
| `api.py` | `d8f2413c214b21f9ad4c9c52c6dde692a4ea4753` |
| `observations.py` | `2359f1ce95bda77fc988533d2175e57255a636b1` |
| `operations.py` | `81b2b9bbc660f8c0e7639dec750f648d81c086e3` |
| `state.py` | `2601cb63b65163a21125cb4c52fe9aa02d79f635` |

| Path relative to `systems/dummy/tests/` | Blob |
| --- | --- |
| `gaia_device_test_support.py` | `73549d8e080d23cf5202bc95460687b62223f2ea` |
| `test_gaia_device_api.py` | `5f68be31dc3d5a80e414f15642f3ab1c2c28db42` |
| `test_gaia_device_operations.py` | `4010c2fbeb93e6f14abc68d4729195fd4ca9c621` |

Approved Task-3 scope implemented: explicit typed read/write paths;
44 independent indexed observations plus identity/name; raw codes/
Boolean values and OpenAPI physical units `mA`, `V`, `Cel`;
passive state and health; individual acquisition deadlines, caching,
hot policy, staggered initial polling; event-loop-local exchange
ownership, periodic priority after HTTP work and a boundary opportunity
for fresh HTTP work after a periodic exchange. One admitted modifying
reservation may wait for the active read only. Register accepted UUID
before transmission, shield the retained task, atomic result/sample/
inhibition updates, duplicate/busy/cancel errors, bounded known-record
retention, protected active and unknown records. Unknown writes latch
the entire channel for the session, never retry or infer outcome from
readback. Known channel faults distinct from last-known observations
and unresolved writes. A reservation rechecks readiness and channel
inhibition before any send. No shared code, approved hardware
contract, protocol/client, simulator, GUI or dependency changes;
no NATS or registry composition until Task 5. No physical Gaia
compatibility or complete integration claim.

**Verification evidence (assistant environment):**

- Reused exact reconstructed Task-2 baseline: previously verified all
  ten remote Task-2 blobs, matched staged diff byte-for-byte with its
  patch; prior source blobs unchanged by that commit. Checked current
  design/plan/root AGENTS blobs and new paths/nested AGENTS absence.
  Worked on a fresh isolated synthetic baseline, not the maintainer
  checkout. Python 3.12.16, Linux-6.18.64-x86_64-with-glibc2.41,
  Pydantic 2.13.4, FastAPI 0.141.1, HTTPX 0.28.1, Uvicorn 0.52.1.
- Test-first red: five initial API and six operation tests failed
  because typed routes and groups did not exist (404/missing members/
  no expected datagrams). Added implementation and ran Task-2 and
  new tests. First run 22/23 passed; manual-clock retention fixture
  advanced into an unintended due poll, so increased fixture-only
  initial periods to isolate the retention behavior. Six initial
  operation tests then passed.
- Independent reviewer found nonfault remote write rejections
  incorrectly invalidated known observations and board/identity
  1100 rejections falsely reported channel faults. Both reproduced
  by literal peer tests, failed first then passed after correction.
  Added periodic-held write reservation priority, read failure
  preventing reserved send, unknown retention under count/age limits.
  Independent run: 70 tests passed in 20.248 s. Independent real
  shutdown probes passed (active uncertain write preserved and
  reserved write rejected without send); no safety blockers.
- Reviewer found overly conservative idle admission rejected HTTP
  work between continuously overdue polls. Added deterministic
  release-boundary test with the actual UDP client and simulator,
  failed BUSY before correction, then passed after periodic-priority
  refinement. Preserve the same atomic operation/inhibition boundary.
  Secondary diagnostic/publisher callback failures must not disrupt
  operation accounting when Task 5 adds publication; avoid introducing
  throwing callbacks during transitions. The initial read failure log
  records safe wire diagnostics, HTTP response carries correlation ID.
- Fresh final patch copy: strict whitespace and application checks,
  staged diff compared byte-for-byte to delivered patch. Actual full
  Gaia regression in available environment: **71 passed** (six new
  API tests, eleven new operation tests, twelve unchanged Task-2
  Device tests, 42 unchanged hardware tests), 20.274 s, exit 0,
  no ResourceWarning, command:
  ```sh
  PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src:systems/dummy/src:systems/dummy/tests python3 -W error::ResourceWarning -m unittest discover -s systems/dummy/tests -p 'test_gaia_*.py' -v
  ```
  Expected warning-level diagnostic events for injected failures
  and asyncio debug slow-task messages are not test failures.
  Pytest unavailable here; used stdlib unittest with actual
  dependencies and real isolated loopback UDP/HTTP. Full repository
  pytest suite, real installation, hardware and later NATS/registry
  integration remain unverified in this environment.

**Next action:** publish this handoff-only patch on `handoff` at
`0ce275ace1293535185f4b5c17a89e9f87c4fc84`, verify publication,
then switch to exact development base above; check/apply the
implementation patch with a clean checkout. Run:
```sh
.venv/bin/pytest -ra systems/dummy/tests/test_gaia_device_api.py systems/dummy/tests/test_gaia_device_operations.py
.venv/bin/pytest -ra systems/dummy/tests/test_gaia_device_configuration.py systems/dummy/tests/test_gaia_device_lifecycle.py
.venv/bin/pytest -ra systems/dummy/tests/test_gaia_simulator.py systems/dummy/tests/test_gaia_client.py systems/dummy/tests/test_gaia_conformance.py
```
Expected 17, 12 and 42 passes respectively. Do not stage or commit
code until the maintainer confirms the tests. On confirmation supply
a fail-fast exact-files commit/push block using
`Implement typed Gaia receiver Device interface`; verify remote
commit and all seven resulting blobs and ask maintainer to check
issue item 3. Only then record Task 3 completion and next authorized
checkpoint. Task 4 verifies adversarial transport/unknown-write
outcomes; do not start it before its remote start checkpoint.
No merge or shared architecture change authorized.
