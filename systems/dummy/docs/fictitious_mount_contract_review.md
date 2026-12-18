# Fictitious mount hardware contract - draft review 0.1

**Issue:** [#64](https://github.com/marco-buttu/synqaro/issues/64).
**Date:** 2026-12-18. **Status:** draft, not approved for implementation.
The [YAML contract](../contracts/models/fictitious_mount.yaml) is the versioned
candidate. The hardware-team interview decisions below are confirmed; technical
formalization remains proposed. Confirmation of an interview answer does not
constitute approval of the complete contract revision.

## Sources and review boundary

The repository was reviewed at
`8a6dbd3ddf7cc094be9672427d4df48376ed6e6a` on `main`. The repository tree
contains no mount-specific contract or specification, and the issue introduces
a fictitious model only. There is no physical hardware, board, firmware release,
or existing apparatus to probe. Firmware compatibility remains an empty list.

The following materials were consulted at that revision:

| Source | Revision / blob |
| --- | --- |
| Repository instructions, `AGENTS.md` | `86781ada3085470c75368e3af7952f89d7e893a2` |
| `README.md`, overview | `36e8856884ad8b60d7d5976f1183a826c27f6702` |
| `docs/hardware_integration_workflow.md` | `967b992a9555c41d2d4acca4510b4d1116f3f30a` |
| `docs/hardware_contract.md` | `dd54462a85d3b72d2847e4db5832faf494502186` |
| `contracts/README.md` | `3e37a5f1101191991d6f2e3e033638121ec37e75` |
| `contracts/schema-v1.json` | `b11eb1ff8eda606335903077a6423e064c78daa3` |
| `tools/validate_contracts.py` | `c68651621a1d349f7965d2f85daef97d59efa308` |
| `docs/hardware_protocol.md`, v1 common rules and relevant examples | `ce04fb587cacd6c3a9df7336442e9d2d9fcfa635` |
| `docs/device.md`, position observation and acceptance | `f88bcd796fba6da94647e7546bb02c4eaf48e8e7` |
| `docs/device_public_interface.md`, position group and model boundary | `9396b62d98af811b77008b70305795796ab3ccd4` |
| `docs/ai_project_context.md`, prototype roadmap | `bd75f7c286f47f91f675aa3939cf5e81652b611f` |
| `docs/control_system_separation.md`, ownership | `5a103efeecd9358c0e3f32b0eea00d6414229d65` |
| Receiver and backend YAML contracts, revision 0.2 (precedent, not mount requirements) | `fe8cc157058c53c01fe353d37055979655704628`, `2d6555684b91dcd7d1eee59880c2135450098123` |
| `systems/dummy/docs/fictitious_backend_contract_review.md`, profile precedent | `35373b929082a8e4d14bd9a5ffc88b07a707083b` |
| `src/simquaro/model.py`, simulator boundary | `590068ce2c2802e17e8669063244a1d389f06a25` |
| `src/synqaro_protocol/client.py`, generic client boundary and limits | `d67325175e6ff6bb59df2b7b037f2f560033541f` |
| Dummy backend client/model, relevant boundaries | `877b287d7588735410ae639b548553255f029172`, `4e503840ac0606e72219301214c9d9f884b6e89e` |
| Issue #64 | Retrieved 2026-12-18; last updated 2026-12-18T11:11:02Z |

Recheck these sources on resume. The interview below records the maintainer's
individual confirmations in the development conversation on 2026-12-18. It
does not claim that GitHub currently contains a separate approval comment.

## Confirmed interview decisions

| Decision | Confirmed behavior |
| --- | --- |
| 1 | Fictitious altazimuth hardware, azimuth and elevation axes; position command, actual-position reading, movement interruption. No astronomical tracking, individual motor control, or detailed physical mechanics. |
| 2 | One positioning operation commands both coordinates. Axes move independently and simultaneously when displacement is required; each stops upon reaching its target. Overall success when both arrive. Actual coordinates remain readable while moving. |
| 3 | Azimuth -180 to +180 deg; elevation 0 to 90 deg, inclusive. Mechanical bounds; no automatic wrap. Entire target validated before movement of either axis. |
| 4 | Fixed speed 10 deg/s per axis, no acceleration, deceleration or inertia. Movement depends on elapsed time, never on the number of reads. |
| 5 | Conflicting move rejected with BUSY. Cancel at any active phase, stop both axes where they are, no return. No queue or replacement; new move only after previous move or interruption ends. Read position and status where valid. |
| 6 | Fresh simulator starts at [0,45], stationary. Simulated firmware reboot interrupts motion, preserves position, changes boot_id, clears old procedure history; no automatic resumption. |
| 7 | Read-only position supplies both coordinates from one acquisition in deg; simulated 0.001 deg resolution; sampled_at when UTC trustworthy. |
| 8 | TCP disconnection does not stop motion; reconnection inspects actual state without replay. Movement fault stops both axes and fails movement; read failure makes position unavailable; untrusted clock omits new timestamps but coordinates remain readable. No physical protection or interlock simulation. |

The issue additionally sets the hardware-stage scope: representative 20 Hz polling
and conformance/fault tests. Device design, NATS publication, registration,
orchestration and GUI are separate activities.

## Fit assessment

The required outcome is coherent, frequently sampled supervisory position while
the hardware executes an independent finite movement. The shared protocol
already supports a single flat list, typed named procedure parameters, standard
acceptance/status/cancellation, descriptors and recovery. One flat list is sufficient
for a coherent pair; two independent property reads could observe different
instants. Push telemetry or a second data plane would add unnecessary framing
and lifecycle concerns. This is not a scientific stream or a deterministic
feedback loop. The 20 Hz target requires measurement rather than a protocol
extension or an assumed real-time guarantee.

The existing simulator boundary (start, handle, snapshot, reboot, close) and
profile-driven ProtocolClient are plausible reuse points. The backend precedent
demonstrates model-specific integration. The shared client currently supports
4096-byte framing and four pending requests; the proposed mount descriptor fits
that profile. This is a fit assessment from specifications and interface
inspection, not implementation or performance evidence. A model-specific
profile, simulator and client in Dummy are recommended, without new shared
dependencies, framework abstractions or protocol changes. If implementation
reveals a shared limitation, pause affected work and obtain separate approval
for a versioned proposal, including compatibility and verification impact.

## Technical formalization proposed for review

These details are **not yet approved**. They complete the agreed behavior using
the existing protocol and should be decided before an approved revision is
prepared:

1. Fixed coordinate convention (north=0, positive clockwise; elevation above
   horizon), distinct mechanical azimuth endpoints; target grid of 0.001 deg,
   reject off-grid target rather than silently changing it. Readings round to the
   nearest grid, ties toward positive infinity. Internal motion remains
   time-based; rounded position is not completion evidence.
2. One read-only property `position` and read-only `configuration`; one procedure
   `move`. Required named `azimuth`, `elevation`, `unit=deg`; no unit conversion.
   The descriptor declares model, identity, property and procedure capability
   sets, profile parameters, UTC support and frame/motion limits. Use the YAML
   descriptor's exact fields; units of coordinate fields are declared by
   `position_unit`, speed is deg/s, and time suffixes identify milliseconds.
3. Shared 4096-byte frame ceiling, 2 s incomplete-frame, response and connect
   deadlines, four requests pending per connection, 5 s failed reconnect pause,
   500 ms default procedure-status polling. Use the existing bootstrap,
   correlation, framing and staged recovery rules. Distinguish uncertain execution
   from hardware-reported failure; never automatically replay a modifying request.
   Identity confirms expected apparatus, not authorization. This simulator is
   limited to trusted test deployments.
4. Use the common procedure and health/status vocabulary, retain latest named
   invocation within a boot across transport reconnect, distinguish
   `never_started` from `unknown` after firmware restart. Permit any admitted
   client to cancel, with actual completion/cancellation race outcome and
   idempotent pending cancellation. Model stop is instantaneous, not a physical
   guarantee. No extra procedure execution ID or progress field is needed.
   A reboot accepted during motion freezes the reached position, sends
   acceptance before closing, and establishes new boot evidence on reconnect.
   There is no durable procedure or position persistence across process startup.
5. Nominal move duration is the longer axis travel divided by 10 deg/s, at most
   36 s; proposed execution deadline 40 s (including margin). Failure to establish
   completion by that limit stops both axes and reports MOVE_TIMEOUT.
   Representative hardware-path verification uses 100 scheduled reads at
   50 ms intervals over 5 s each while idle and moving. On the documented
   nominal local test environment, require all requests to complete validly
   within 50 ms each, without retries; report latency, interval jitter, losses
   and environment. This is a test objective, not a real-time guarantee. The
   ordinary control timeout remains 2 s. No Device or NATS rate is verified here.
6. Proposed explicit model diagnostics: MOVE_FAILED active fault halts both axes
   and blocks new move until cleared; MOVE_TIMEOUT is a terminal failure but
   alone is not proof of a continuing fault; POSITION_READ_FAILED is an isolated
   observation-path failure (not encoder loss), so it does not by itself stop
   autonomous movement; CLOCK_UNTRUSTED remains explicit without blocking
   UTC-independent movement. Independent faults can coexist. Injection and
   removal are test-harness controls outside the operational wire protocol;
   an ordinary success or simulated reboot does not blindly clear active faults.

For example, the following independent illustrative exchanges use the proposed
profile (each wire message ends in LF):

```text
#get <id=1>: name=position
#ok <id=1>: value=[0,45], unit=deg, sampled_at=2026-12-18T11:00:00.123Z
#run <id=2>: name=move, azimuth=20, elevation=55, unit=deg
#accepted <id=2>
#status <id=3>: name=move
#ok <id=3>: name=move, state=running, started_at=2026-12-18T11:00:01Z
#cancel <id=4>: name=move
#accepted <id=4>: name=move
```

All wire details are subject to the draft review. A hardware-specific profile
must specify which fields are required or optional and reject unknown request
parameters. Responses are correlated by connection-local request ID; an
accepted response never proves completed movement. Sample and event timestamps
are UTC only when reliable; motion/timeout logic uses a monotonic clock.

## Verification and approval gates

The draft includes scenario references for normal motion, grid/limits,
coherence, time-based evolution, concurrent requests, cancellation, disconnect
and recovery, reboot, faults, malformed/framing/admission problems, 20 Hz
measurements, and scope exclusion. Conformance tests must derive expected results
from the approved contract, not from simulator code. Where practical use a
controlled monotonic clock for deterministic state/timing tests and actual TCP
for framing, recovery and nominal performance evidence. Do not infer physical
accuracy, stop-time or interlock guarantees from a simulator.

The draft must pass the schema-v1 structure and consistency checks, and the
hardware team must review the four blocking proposal groups in open_items
before the contract can be approved. Record exact validation commands/results
and the subsequent review and approval evidence against an exact revision.
As of this draft, no production implementation, behavioral tests or GUI changes
are authorized, and no real-hardware or 20 Hz result is claimed. Approval for
this hardware contract does not authorize a shared-framework change.
