# Fictitious backend data protocol (SQDP v1)

**Status:** approved as part of the fictitious backend contract revision 0.2 on 2026-12-03, issue #48. This specification belongs to Dummy; it does not extend the shared Synqaro Hardware Protocol. The agreed principles are recorded in the [contract review](fictitious_backend_contract_review.md). Decisions 39–41 confirm the message types, strict validation, cursor semantics, and error/retry policy. See the [formal approval record](fictitious_backend_contract_review.md#formal-approval). Approval is not implementation evidence.

## 1. Transport and framing

One persistent TCP connection per subscription on the port announced by `get configuration` on the separate control connection. Use the same peer host. No authentication, encryption, compression, application checksum, fragmentation, or application-level acknowledgment. Use on a trusted test network only. A TCP stream may split or coalesce arbitrary frames.

| Offset (bytes) | Size | Type | Meaning |
|---:|---:|---|---|
| 0 | 4 | ASCII bytes | `SQDP` |
| 4 | 2 | uint16 | Version = 1 |
| 6 | 2 | uint16 | Message type |
| 8 | 4 | uint32 | JSON metadata length in bytes, 1–4096 |
| 12 | 4 | uint32 | Binary payload length in bytes, 0–16384 |

All numeric header fields use network byte order (big-endian). Immediately after the 16-byte header comes one UTF-8 JSON object, then exactly the declared payload bytes. No terminator or padding. Bound lengths before allocation. A spectrum contains exactly `4 * channels` payload bytes; all other messages have zero payload. Read complete and validate before delivering a frame. Do not scan for a new magic marker following a violation.

Message identifiers:

| Type | Name | Sender |
|---:|---|---|
| 1 | `subscribe` | Client |
| 2 | `subscribed` | Backend |
| 3 | `spectrum` | Backend |
| 4 | `gap` | Backend |
| 5 | `error` | Backend |

All fields shown below are required except where explicitly marked optional. Reject unknown or duplicate keys, invalid UTF-8, non-object JSON, nonfinite JSON values, incorrect field types and out-of-range values. JSON integer fields are integer tokens, not booleans, floats or strings. Validate lengths and field constraints, including the absence of extra fields. `boot_id` is exactly 32 lowercase hexadecimal characters. `acquisition_id` uses canonical lowercase hyphenated UUID representation. These identifiers are not credentials. Sequences and spectrum indices are positive integers; implementations must preserve exact integer values and never wrap or silently reuse them within their scope. No artificial sequence rollover is required for the fictitious model.

## 2. Subscription

The first and only client message is `subscribe`. Allowed metadata objects:

```json
{"mode":"live"}
```

```json
{"mode":"earliest"}
```

```json
{"mode":"resume","boot_id":"11111111111111111111111111111111","sequence":42}
```

At an atomic acceptance point, determine the current boot, next sequence (one plus total spectra produced) and oldest retained sequence (next sequence if empty). Reserve a client slot before accepting. At most four admitted connections, including handshakes, may occupy slots; only fully accepted subscriptions count in `data_clients`. Excess connections receive `MAX_DATA_CLIENTS` if a bounded response is safe, otherwise close; do not queue. Reject further client bytes after the subscription, including a second subscription; never interpret them as commands.

| Mode | Starting cursor |
|---|---|
| live | Next sequence at acceptance; no earlier spectra |
| earliest | Oldest retained, or next sequence if empty |
| resume | Requested sequence, inclusive, provided boot matches and requested sequence is not greater than next sequence |

A successful response is `subscribed` before any gap or spectrum:

```json
{"hardware_id":"backend-a","boot_id":"11111111111111111111111111111111","start_sequence":42}
```

`hardware_id` equals the control descriptor identity. `start_sequence` is the initial requested/logical cursor, even if earlier than retained data. For resume below the oldest, follow `subscribed` with a gap as needed, then the earliest still available spectrum. If further eviction occurs, extend coverage via subsequent gap messages; do not send overlapping or fabricated gaps. Resume at next sequence waits for data, beyond next returns `SEQUENCE_AHEAD`, wrong boot returns `BOOT_MISMATCH` and closes. No automatic conversion to live/earliest. No active acquisition is required to subscribe; the connection may remain idle indefinitely.

## 3. Spectrum data

Example metadata (illustrative sequence and timestamps):

```json
{"boot_id":"11111111111111111111111111111111","acquisition_id":"3c14736f-b03b-40ab-b445-1c0515145d1d","sequence":42,"spectrum_index":5,"started_at":"2026-12-02T09:50:00.000000Z","finished_at":"2026-12-02T09:50:01.000000Z","bandwidth":500,"channels":1024,"integration_time":1000}
```

| Field | Semantics |
|---|---|
| boot_id | Current boot; same as subscribed |
| acquisition_id | UUID of accepted acquisition |
| sequence | Global complete-spectrum sequence within this boot |
| spectrum_index | One-based complete-spectrum index within acquisition |
| started_at, finished_at | Actual integration boundaries as UTC with six fractional digits, or both JSON null when untrusted |
| bandwidth | Integer MHz, 100–1000 step 100 |
| channels | One of 128, 256, 512, 1024, 2048, 4096 |
| integration_time | Integer ms, 100–10000 |

The payload comprises `channels` IEEE754 binary32 values in network byte order. Each is finite and nonnegative, an uncalibrated power in arbitrary units. Reject NaN, infinity, negative values and length mismatches. No separate frequency array: relative bin centers are `-bandwidth/2 + (i + 0.5)*bandwidth/channels` MHz for zero-based index `i`. No absolute observing frequency or frequency inversion information is implied. Metadata settings are the immutable snapshot of the acquisition. Timestamp digits do not imply clock accuracy. A client must not infer missing timestamps or substitute receipt time. No real ADC, FFT or noise calibration is required.

## 4. Ring and gap semantics

Commit a complete spectrum and its sequence/counters atomically to the fixed 100-element ring. Evict the oldest on overflow; retain across acquisition starts/stops, not across reboot. Every admitted client owns an independent next-to-send cursor. Do not hold the acquisition lock during network sends. Take a bounded reference or copy of one selected complete frame, so concurrent eviction cannot corrupt transmission. No unbounded per-client queue. A frame already selected for transmission may finish even if its ring entry is evicted. The server advances its cursor only after sending the entire frame; this is not proof of client receipt.

If the cursor is behind oldest retained data, send a `gap` with inclusive endpoints:

```json
{"boot_id":"11111111111111111111111111111111","first_sequence":42,"last_sequence":56}
```

`first_sequence` equals the next cursor, `last_sequence` is the oldest retained sequence minus one at the gap selection point. Advance cursor to `last_sequence + 1` after sending the complete gap. Check the ring again before choosing the next spectrum. The first subsequent spectrum must match the cursor, unless an intervening gap advances it. A client must not silently accept out-of-order sequences, unexplained holes or inconsistent boot IDs. Slow consumers cannot block acquisition or other subscriptions. Gaps report unavailable sequences, not proof of which spectra a client physically received before a disconnected session.

The producer counter is the number of committed spectra since boot; evictions count only capacity-driven removals. Occupancy equals produced minus evicted during a boot. `data_clients` counts subscribed connections, not handshaking sockets. No global lost-spectrum count is meaningful without acknowledgments.

## 5. Errors and deadlines

The `error` frame has a required symbolic `code` (uppercase ASCII identifier matching `[A-Z][A-Z0-9_]*`); optional `description` is a human-readable string. For `BOOT_MISMATCH`, include the current `boot_id`; for `SEQUENCE_AHEAD`, include `next_sequence`; for `MAX_DATA_CLIENTS`, include `limit` = 4. Do not use descriptions for control decisions. Every error terminates this connection. No error delivery is guaranteed when the socket or framing is unusable.

| Code | Meaning |
|---|---|
| UNSUPPORTED_VERSION | Header version is not 1 |
| UNKNOWN_MESSAGE_TYPE | Message type not defined in v1 |
| INVALID_METADATA | Invalid JSON or field constraints |
| INVALID_PAYLOAD | Payload length/type not valid for the requested message |
| INVALID_SUBSCRIPTION | Unknown mode, inappropriate request order or extra client bytes |
| BOOT_MISMATCH | Resume token does not match current boot |
| SEQUENCE_AHEAD | Requested sequence greater than next sequence |
| MAX_DATA_CLIENTS | All four admission slots occupied |

Invalid magic, impossible/oversized declared lengths, incomplete-frame deadline or unsafe error transmission: close without waiting for additional bytes. For a known magic and safely parsed header, send bounded version-1 error and close on unsupported version/type. Malformed metadata or disallowed client request yields a bounded error if safe. The client does not respond with an error frame; on invalid server frames it records a local protocol error, closes and delivers no malformed frame. Unexpected error codes are preserved and reported rather than interpreted as success.

Deadlines use monotonic time:

- Initial subscription: complete valid request within 2000 ms of TCP admission (also subject to incomplete-frame deadline).
- Incomplete frame: 2000 ms from first byte, not reset by partial progress; enforce on both ends.
- Send: entire frame must be accepted by the local transport within 5000 ms of start, not reset by partial progress. This is not proof of delivery or remote consumption. No independent send queue that defeats the bound.
- Client handshake: 2000 ms response deadline after complete subscribe transmission; failure closes and enters retry policy. If slower valid handshakes are observed, revise deliberately instead of silently changing limits.
- No idle read timeout after successful subscription. Detect EOF, transport failure or extra client bytes even when no spectra are produced. No heartbeat/watchdog is introduced; a silently partitioned idle TCP connection may remain undetected until transport reports failure. Closing a data connection never cancels acquisition.

## 6. Client recovery

The model-specific library receives expected hardware ID and boot ID from a successfully validated control descriptor/status. Verify both on `subscribed` before delivering data; do not require a simultaneous successful control exchange during data recovery. New boot or different apparatus stops automatic recovery and reports a distinct reason; caller explicitly chooses a new subscription after obtaining consistent identity. No implicit restart of acquisition or replay of control requests.

Keep one cursor per logical subscription. Initialize it from the first validated `subscribed`. After delivering a fully validated spectrum advance by one; after delivering a gap advance past its inclusive end. Delivery here means handoff to the caller, not persistence or processing success. Keep no unbounded client-side queue. If the caller is slow, transport backpressure may lead to disconnection or gaps. Reconnection sends `resume` with the stored boot and next cursor; a recovered `subscribed` must match the requested cursor. Do not deliver duplicates or advance on incomplete frames. If initial subscribed was never received, repeat the original mode and explicitly report initial outcome uncertainty; no claim of recovering data between an unobserved live acceptance and the later one.

Client defaults: one 2000 ms connection attempt at a time, immediate first reconnect, 5000 ms pause after failed attempts; continue transient transport recovery while requested, and stop promptly when caller closes. Capacity rejection is retryable with the same pause; an initial or recovery connection that receives MAX_DATA_CLIENTS waits before the next attempt. Explicit boot/identity mismatch, invalid subscription, sequence ahead or incompatible protocol are terminal for that logical subscription; no blind retry. A complete invalid server frame or a detected framing violation (such as bad magic or oversized lengths) is a local protocol fault: close, notify, and stop automatic recovery. An incomplete frame caused by EOF or expiry of the incomplete-frame deadline is a transient interruption: discard the partial frame and resume from the last delivered cursor. Unknown error codes are terminal for the logical subscription and are preserved for diagnostics; no blind retry. A new connection must never weaken validation. Data-plane recovery and control-plane recovery are independent. Neither can establish physical hardware health solely from TCP connectivity.

## 7. Verification boundary

Use independent raw-byte fixtures and a separately checked state model, not only a codec round trip. Verify byte order, length bounds, split/coalesced frames, malformed JSON, direction and state violations, exact floats/count, clock nulls, cursor boundaries, gaps during eviction, four-client admission, blocked send, reconnect after gap/partial frame and boot or hardware identity mismatch. Test that no data-plane error changes the acquisition, other clients, or control connection. Verify only simulator behavior; no physical throughput, security, synchronization or firmware compatibility certification.
