# Device state publication schema 2

Draft 0.2 for [issue #72](https://github.com/marco-buttu/synqaro/issues/72), Task 1.
Review base [fix-issue-72](https://github.com/marco-buttu/synqaro/tree/5be6cafe88421fb497b7862969ec648e8c772e24).
This proposal requires maintainer approval. The implementation plan is a separate gate.

## Contract

Publish one complete UTF-8 JSON object per state publication on the existing
`state.<category>.<device_name>.<group>` subject. Apply the naming rules in
docs/device_public_interface.md §5 and its identity section. Derive the group
from the final token. Use exactly these eight top-level fields in schema 2.

| Field | Required meaning |
| --- | --- |
| schema_version | String "2" for state only |
| category, device_name | Strings matching the subject and verified Device identity |
| session_id | Device process UUID, opaque and independent of hardware boot identity |
| sequence | Positive JSON integer, starting at 1 per subject per session |
| configuration_revision | Positive integer from the same passive snapshot |
| published_at | UTC publication timestamp in the existing ISO 8601 format |
| data | Complete JSON representation of the corresponding HTTP state group |

Example for `state.receiver.pippo.frequency`:

```json
{
  "schema_version": "2",
  "category": "receiver",
  "device_name": "pippo",
  "session_id": "811a8295-ad76-40e5-9d66-553867304ec0",
  "sequence": 15,
  "configuration_revision": 43,
  "published_at": "2026-12-01T10:00:00.150Z",
  "data": {
    "value": 8.0,
    "quality": "valid",
    "acquired_at": "2026-12-01T10:00:00.100Z",
    "received_at": "2026-12-01T10:00:00.120Z",
    "reason": null
  }
}
```

For a single passive snapshot S, require JSON equality of message.data and
S[group], preserving types, nulls, array order, indices, diagnostics and all
nested fields. Require matching session and revision. Two separate live
reads can observe different samples. No new HTTP acquisition is required.
Resolve schema and units through the verified Device's typed HTTP description
and OpenAPI representation of the group. The envelope version does not
identify a hardware model. Never infer units from field names.

## Coverage and migration map

| Device | Subject suffixes | Shape inside data | v1 access to migrate |
| --- | --- | --- | --- |
| Receiver | frequency, status | Single observation with scalar or structured value | Root observation fields move under data |
| Backend | settings, status, diagnostics | Named observations with independent times | Root members move under data |
| Mount | position | One observation of a coherent azimuth/elevation pair | Root observation fields move under data |
| Mount | status | General and move observations plus tracking and operation metadata | Root members move under data |
| Gaia | drain_code, gate_code, enabled, drain_current, reference_voltage, adc_temperature | Ordered arrays of indexed observations | Replace message[group] with message.data |
| Gaia | status | Identity and board observations plus fault and operation metadata | Replace message.status with message.data |

Keep each group's structure intact. Never synthesize a group quality, time
or coherent sampling instant for independent members. An observation with
a null value still carries its diagnostic fields.

## Ownership

- src/synqaro/device/publication.py owns subject selection, envelope version,
  identity, per-subject counters, publication time and serialization. For
  configured state groups only, require the snapshot callback to supply
  exactly data and configuration_revision. Reject malformed callback results
  without sending mislabelled v1 content. Surface the error through existing
  bounded diagnostics without dumping sensitive payloads. Keep model fields
  wholly inside data, including any keys named sequence or session_id.
- systems/dummy/src/synqaro_dummy/devices/publication.py selects the requested
  group from one passive snapshot and serializes it in HTTP JSON mode. Support
  models and arrays. Prefer selecting only the requested field when serializing.
  Reuse this path in gaia_receiver/publication.py if parity is demonstrated.
  Keep scheduling and group selection model-local. Preserve the existing
  health, operations and configuration envelopes and string version "1".
- Do not change HTTP models, hardware traffic, registry, packaging, GUI,
  broker, queue policy or retry behavior. No State Service implementation.

## Consumer rules

Validate subject, schema, types and identity before accepting state. Unknown
versions, malformed messages or mismatches cannot advance the accepted sequence
or overwrite a known observation. Never guess a version from payload shape.
A v2-only reader rejects v1 explicitly. Discard messages from unverified
sessions as current-state candidates until identity is confirmed.

Use a valid registry resolution and bounded passive GET /description checks
as specified in docs/device_registry.md. Recheck lease validity and reject
superseded verification results. A new UUID alone proves no ordering.
On a verified session change invalidate every old group and its counters
before exposing the new session. Delayed older messages cannot reactivate
a prior session. Loss of verification makes retained data unverified.
Registry unavailability alone does not establish Device failure. Registry
checks are non-atomic and do not authenticate individual NATS messages.

Compare sequence only within a session and subject. Reject duplicates and
regressions. Accept a newer complete sample after a gap and report the gap.
The first observed number may exceed 1. A failed send can consume a number.
Reconnect within the same Device session preserves counters. Core NATS
provides no replay or guarantee that every publication reaches a reader.

## Time and configuration

Preserve source quality and acquisition and Device receipt timestamps.
Gaia acquisition time remains null. The four current Devices age valid
samples using local monotonic elapsed time since Device receipt, marking
them stale at or beyond stale_after_ms. Publication time measures a different
event. Repetition does not renew a sample. Consumers track stream silence
from local monotonic receipt and the effective publication period plus their
own policy. No universal timeout or transferable monotonic epoch exists.
If clock trust or transit delay prevents a reliable age determination, expose
uncertainty separately from source quality. No new age field.

Revision denotes effective configuration at snapshot construction. A timing
change can advance it while the sample and its timestamps remain unchanged.
Monitoring clients subscribe to configuration notifications, obtain the
effective configuration via GET /configuration and refresh on revision
mismatch. Revalidate session and revision before applying a delayed response.
Do not infer acquisition-time settings or apply a newer policy retroactively
as proof of historical validity.

## Compatibility and release

The maintainer confirmed that all consumers are in this development
repository and selected direct migration. Replace v1 for state in one
coordinated release on unchanged subjects. Update producers, snapshot
callbacks, test fixtures and measurement tools together. Publish only v2
state and require readers to reject v1 and unknown state versions before
using any observation. No fallback decoding, dual publication, compatibility
switch or parallel subjects. Keep v1 for health, operations and configuration.
A rollback restores the entire previous revision.

Deploy matching framework and Dummy versions together. Stop affected readers
and publishers, upgrade, restart publishers and verify representative state,
then resume compatible readers with empty session caches. Reject unexpected
versions visibly. On failure stop the affected processes, restore the previous
matched set, restart and verify v1 with fresh sessions. No replay is assumed.

## Inventory and acceptance evidence required

Paths below are relative to the review base. Review conditional assertions
by subject. Registry schema integers and hardware subscriptions are unrelated.

- tests/synqaro/test_device_publication.py and test_device_framework_only.py
  in the same directory: check callback fixtures, exact envelope, nested
  metadata collisions, arrays, invalid callback rejection, scheduling,
  reconnect and unchanged non-state messages without Dummy.
- Under systems/dummy/tests/dummy_tests/devices/ review test_publication_contract.py,
  test_device_interface_conformance.py, test_receiver_publication.py,
  test_backend_publication.py, test_mount_device_read_side.py,
  test_mount_device_processes.py and test_device_registry_processes.py.
  Select expectations by subject. Check all 14 groups against independently
  captured, stable HTTP fixtures, including missing and stale values.
- systems/dummy/tests/test_gaia_device_publication.py and
  test_gaia_device_processes.py: replace keyed state lookups, verify per-index
  quality, null acquisition times, account for status and mixed receivers.
- systems/dummy/tools/measure_mount_device.py (especially lines 548–648,
  715–718 and 788–859) and test_mount_device_measurement.py in the Device
  suite: migrate schema checks, observation comparisons, subscriber statistics,
  warm-up and recovery. Keep raw delivery comparisons, sequence and session
  checks, independent acquisition evidence and existing performance criteria.
- Revise docs/device_public_interface.md §5 and check docs/device.md,
  docs/device_infrastructure_design.md and current Dummy operating guides
  and references. Mark superseded examples clearly. Preserve historical
  designs and measurement results as evidence for their original versions.
- Require independent framework checks, real NATS subscriber tests, unchanged
  hardware request counts, configuration changes with repeated observations,
  restarts, broker outages and full regression per AGENTS.md. Include positive
  v2 and negative v1/unknown-version fixtures for migrated readers. Report
  prerequisites, failures and skips. No runtime results are claimed here.
