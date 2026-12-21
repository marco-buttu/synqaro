# Fictitious mount hardware - interface and verification

Issue [#64](https://github.com/marco-buttu/synqaro/issues/64), approved
[contract 0.2](../contracts/models/fictitious_mount.yaml), and the
[review and approval record](fictitious_mount_contract_review.md) define
the scope. The simulator and managed client were reviewed on branch
`fix-issue-64` at
`cf40f108839250ffaf5e26fd65cb312583dbc448`. This verification increment
adds tests and measurement tooling only; it does not revise the contract
or change production behavior.

## Interface

The Dummy model is registered as `fictitious_mount`. Its configuration
accepts an independently configured hardware ID. Use an explicit simulator
instance; no default inventory entry, Device or GUI is added. The implementation
uses the existing Simquaro TCP server and Synqaro Hardware Protocol v1 client.
There is no physical hardware or verified firmware compatibility.

| Operation | Meaning |
| --- | --- |
| `get name=configuration` | Flat descriptor including exact capabilities, limits, speed and transport settings. |
| `get name=position` | One coherent list [azimuth, elevation], unit=deg; optional trustworthy sampled_at. |
| `run name=move, azimuth=20, elevation=55, unit=deg` | Accept one movement, not a completion result. |
| `status name=move` | Current/latest state and applicable timestamps/error code. |
| `status` | General health, activity, active fault codes, boot ID and optional boot timestamp. |
| `cancel name=move` | Any client may stop the active movement; no return to starting position. |
| `reboot` | Freeze at acceptance, reconnect with a new boot ID, retain actual position, clear attempt history. |

The angles have inclusive limits [-180,180] and [0,90] deg, respectively;
there is no wrap. Both coordinates are validated before motion begins.
Each axis travels independently at 10 deg/s and stops at its target.
Targets must be on the exact 0.001-deg grid; measured values round to the
nearest grid point, ties toward positive infinity. A rounded observation
does not establish terminal success. Position at fresh process startup is
(0,45); a firmware reboot within a simulator instance is not a process restart.

Example within an async application, using an already configured endpoint:

```python
from synqaro_protocol.codec import NumericToken
from synqaro_dummy.hardware.fictitious_mount.client import MountClient
from synqaro_dummy.profiles.fictitious_mount import decode_position

client = await MountClient.connect(host, port, expected_hardware_id="mount-a")
try:
    response = await client.request("run", {
        "name": "move",
        "azimuth": NumericToken("20"),
        "elevation": NumericToken("55"),
        "unit": "deg",
    })
    # Check response.verb and fields; accepted is not succeeded.
    status = await client.request("status", {"name": "move"})
    response = await client.request("get", {"name": "position"})
    if response.verb == "ok":
        sample = decode_position(response)
        print(sample.azimuth, sample.elevation, sample.sampled_at)
finally:
    await client.close()
```

A hardware error is a protocol response; a transport or unusable successful
observation raises `LocalFailure`. Do not replay a command merely because the
reply was lost. Reconnect checks the configured identity and profile before
writes; recovery refreshes affected observations. `client.general` is last
bootstrap/recovery evidence, not a live status guarantee. Closing the client
does not stop autonomous motion.

Model fault controls belong to the test harness, not the operational protocol:
`movement_failure`, `completion_unconfirmed`, `position_read_failure` and
`clock_untrusted`. They exercise MOVE_FAILED, MOVE_TIMEOUT, POSITION_READ_FAILED
and CLOCK_UNTRUSTED respectively. Fault activation/clearing is explicit.

## Conformance evidence

Expected values come from contract 0.2, not from the generated profile data.
Deterministic tests control monotonic model time; TCP conformance uses the real
server/client, with raw request frames where appropriate. A separately
implemented literal peer exercises client-side validation and recovery.

| Contract scenario | Evidence |
| --- | --- |
| cold_start, excluded_surface | `test_mount_simulator.py`, `test_mount_client.py` and raw unsupported operations in `test_mount_conformance.py` |
| nominal_motion, boundary_targets, zero_distance | Independent axis/checkpoint, limit, no-wrap, exact-grid, rounding, no-distance and invalid-target tests in simulator; duplicate/malformed/read-only requests over TCP |
| read_independence | Frequent vs sparse observations on independent models with the same monotonic time, and actual coherent positions at matching checkpoints |
| cancellation_and_race | Two clients, BUSY, stop position, cancellation immediately before/after completion, NOT_RUNNING after completion; no separate cancelling interval exists in this instantaneous-stop model |
| disconnect_and_recovery | Actual TCP disconnect, lost/malformed/late acceptance, identity mismatch and refresh; compare boot/actual position and verify exactly one transmitted move |
| uncertain_communication | Timeout, late response, malformed acceptance, incomplete response, failed refresh/reconnect, and no replay; shared recovery suite additionally covers oversized response, failed probe, independent deadlines and foreign/late IDs |
| framing_and_admission | Split/coalesced frames, invalid/repeated/decreasing IDs, duplicate/malformed parameters, fifth outstanding request, oversized/incomplete request and absence of rejected-motion effects |
| reboot | Direct and managed reboot during motion, retained position, cleared attempt history, changed boot ID, retained fault; fresh instance starts at (0,45) |
| movement_failure, deadline, read_fault, clock_fault | Simulator and TCP fault tests, independent observation/motion, no fabricated value or timestamp, fault persistence and explicit clearing, terminal timeout |
| polling_20hz | Explicit real-clock TCP measurement below, separate from deterministic regressions |

The existing shared protocol tests remain applicable, including
`systems/dummy/tests/dummy_tests/simquaro/test_server.py`,
`test_wire_faults.py`, `test_recovery.py`, and
`tests/simquaro/test_protocol_transport.py`. Their implementation is unchanged.
The full suite must pass in the maintainer's checkout; it was not executed
in the isolated verification environment, which contains a partial checkout
and lacks pytest and the full development dependencies.

## Repeatable checks

Run from the repository root with the normal development environment activated:

```sh
.venv/bin/python tools/validate_contracts.py systems/dummy/contracts/models/fictitious_mount.yaml
.venv/bin/python systems/dummy/tools/generate_mount_contract.py --check
.venv/bin/pytest systems/dummy/tests/test_mount_simulator.py systems/dummy/tests/test_mount_client.py systems/dummy/tests/test_mount_conformance.py -v
PYTHONPATH=src:systems/dummy/src .venv/bin/python systems/dummy/tools/measure_mount_polling.py
.venv/bin/pytest
```

The explicit measurement command emits JSON and exits nonzero if the nominal
acceptance condition fails. It is kept separate from the deterministic suite
because OS scheduling and host load are not controlled by the simulator.
It schedules 100 distinct 50-ms slots over five seconds in each of two
conditions: idle and an accepted move from (0,45) toward (180,90).
It observes actual transmission/reception IDs via the existing client evidence
observer, verifies exactly 100 distinct matched position requests/responses,
valid coordinates, timestamped samples, progressing coherent motion, no
unexpected protocol events, one send per slot and responses within 50 ms.
It reports both request-to-validated-response and TX-to-RX latency, transmit
intervals, absolute interval jitter relative to 50 ms, send slot lateness,
sample intervals, counts, errors and the local environment. Measurements
are taken with the real monotonic clock; timestamps use system UTC.

The measurement runs in one process using IPv4 loopback TCP and one managed
client and simulator. This is nominal local hardware-path evidence, not a
distributed deployment, physical pointing accuracy, stop-time, or hard
real-time guarantee. No Device, NATS, astronomical tracking or GUI
capability is claimed. The maintainer repeated the measurement and reported the full regression
result below before final review.

## Isolated verification result (2026-12-21)

All 44 mount-specific unittest cases (19 simulator, 14 client and 11
conformance) passed in 14.183 seconds. Contract structure/consistency and
generated profile freshness checks also passed.

Nominal measurement from the verification checkout: Python 3.12.16,
Linux 6.18.64 x86_64 (glibc 2.41), nine logical CPUs, reported load
averages 0.0/0.0/0.0, asyncio debug disabled. Real monotonic scheduling,
system UTC and IPv4 loopback TCP in one process. Both windows passed.

| Count / duration | Idle | Moving |
| --- | ---: | ---: |
| Scheduled requests | 100 | 100 |
| Transmitted requests | 100 | 100 |
| Received responses | 100 | 100 |
| Valid timestamped samples | 100 | 100 |
| Unanswered requests | 0 | 0 |
| Window duration (s) | 5.000686 | 5.0002 |

All distribution values below are milliseconds; min / median / p95 / max.

| Measurement | Idle | Moving |
| --- | --- | --- |
| Request to validated response | 0.550 / 0.906 / 1.233 / 1.454 | 0.427 / 0.790 / 1.149 / 2.805 |
| TX to RX | 0.293 / 0.506 / 0.793 / 0.939 | 0.229 / 0.458 / 0.664 / 2.115 |
| TX interval | 48.941 / 50.091 / 50.856 / 51.124 | 48.476 / 49.846 / 51.499 / 51.770 |
| Absolute interval jitter | 0.001 / 0.197 / 0.981 / 1.124 | 0.003 / 0.357 / 1.524 / 1.770 |
| Send slot lateness | 0.067 / 0.843 / 1.314 / 2.195 | 0.041 / 0.706 / 1.621 / 2.156 |
| Sample interval | 48.900 / 50.104 / 50.949 / 51.097 | 48.540 / 49.854 / 51.640 / 51.765 |

No missed slots, malformed responses, retries or other measurement failures
were reported. This observed result is not a production timing guarantee.

## Maintainer verification result (2026-12-21)

The maintainer reported successful execution of the contract validation and
full pytest regression suite. The exact test count and elapsed time were
not supplied. The explicit performance measurement was repeated after
setting PYTHONPATH so the standalone script could import the Dummy package.
The first invocation without that path failed at import, before any
measurement; the documented command above includes the correction.

Environment from the maintainer's JSON report: Python 3.12.12,
Linux 6.8.0-139-generic x86_64 (glibc 2.39), twenty logical CPUs, load
averages 0.32470703125 / 0.6083984375 / 0.8037109375, asyncio debug disabled.
IPv4 loopback TCP with one client and simulator in one process;
real monotonic scheduler and system UTC.

| Count / duration | Idle | Moving |
| --- | ---: | ---: |
| Scheduled requests | 100 | 100 |
| Attempted requests | 100 | 100 |
| Transmitted requests | 100 | 100 |
| Received responses | 100 | 100 |
| Valid responses | 100 | 100 |
| Timestamped samples | 100 | 100 |
| Unanswered requests | 0 | 0 |
| Window duration (s) | 5.001189 | 5.001166 |

All distribution values below are milliseconds; min / median / p95 / max.

| Measurement | Idle | Moving |
| --- | --- | --- |
| Request to validated response | 0.543 / 2.258 / 3.374 / 4.047 | 0.989 / 2.171 / 3.270 / 3.886 |
| TX to RX | 0.316 / 1.358 / 2.052 / 2.477 | 0.592 / 1.304 / 2.002 / 2.446 |
| TX interval | 48.661 / 49.946 / 50.925 / 51.202 | 48.301 / 49.890 / 51.472 / 51.921 |
| Absolute interval jitter | 0.012 / 0.342 / 0.944 / 1.339 | 0.000 / 0.440 / 1.629 / 1.921 |
| Send slot lateness | 0.063 / 1.230 / 1.693 / 1.862 | 0.180 / 1.171 / 2.276 / 2.700 |
| Sample interval | 47.807 / 49.931 / 50.966 / 51.753 | 48.097 / 49.940 / 51.725 / 52.286 |

Both windows and the overall report returned passed=true, with empty failure
and error-detail collections. All 200 scheduled requests completed with valid
timestamped samples, distinct matched transmission/reception IDs and no
retries. The largest observed validated-response latency was 4.047 ms,
below the 50-ms nominal criterion. This result and the isolated measurement
support the approved hardware-path objective, not a hard real-time guarantee.
