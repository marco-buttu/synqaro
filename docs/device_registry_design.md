# Device registry, discovery and logical grouping

- **Issue:** [#60](https://github.com/marco-buttu/synqaro/issues/60)
- **Date:** 2026-12-17
- **Reviewed baseline:** [`617d49f`](https://github.com/marco-buttu/synqaro/commit/617d49f26f66b95e94547c28af0300c14afa361e)
- **Status:** approved by the maintainer on 2026-12-17; implementation and verification remain pending a separate issue.
- **Approved design revision:** [`483a156`](https://github.com/marco-buttu/synqaro/commit/483a1569775f8ba4f9122d614ca1f3ae3fb55e82), confirmed in the design discussion after the documentation push.

## 1. Purpose and agreed direction

Provide a small, explicit directory of Devices for clients, services and future operational agents. Given a logical Device name, category, hardware model or group, a client can discover the configured instances and, where available, their current public HTTP endpoints. It does not need to inspect source files, remember deployment addresses or use a GUI.

The maintainer clarified that the control system need not run every known Device. For example, five receivers may be configured, while a particular operational configuration uses only one. **Knowing a Device does not require it to be running.** Absence of a registration is not inherently a fault.

The maintainer agreed to the following directions:

- Maintain a hybrid directory: declared Device identities and grouping are persistent; current registrations are dynamic.
- Use HTTP registration and renewable, expiring leases, with an independent registration task in each participating Device. A registry or NATS outage must not prevent direct Device operation.
- Organize Devices by a single category, hardware model and zero or more overlapping logical groups; no mandatory hierarchy.
- Keep declarative configuration in JSON; maintain dynamic endpoint, session and lease information only in memory. Reject unknown identities rather than implicitly extending the configured system.
- Expose minimal typed HTTP/JSON discovery interfaces with generated OpenAPI. Clients call Device endpoints directly and obtain passive Device and hardware health from the owning Device, not from the registry.
- Exercise independent real Device processes on one machine. Preserve the architectural ability to use multiple machines; actual multi-host verification is deferred.

The registry is not a supervisor, orchestrator, health aggregator, command proxy, security authority, hardware inventory importer or mandatory common Device runtime. The following sections record the detailed design approved by the maintainer. Examples remain illustrative; details explicitly left to the implementation plan are not frozen contracts. Any material deviation from the approved design requires separate review.

## 2. Existing boundaries and evidence

The existing [Device architecture, section 6](device.md#6-identity-discovery-and-liveness) describes logical identity, endpoint registration, application-level leases, bounded resolution and direct client calls. The [public Device interface](device_public_interface.md#1-identity-discovery-and-boundaries) distinguishes stable names, categories, hardware models and process sessions. Its existing `GET /description` includes `name`, `category`, `hardware_model`, `device_version`, `api_version`, `session_id` and an OpenAPI reference; `GET /health` is passive and distinguishes process/readiness and hardware evidence. At the reviewed revision both Dummy Devices expose these typed endpoints, use a fresh UUID for every process lifetime, and have independent foreground CLIs. See [receiver state/API](../systems/dummy/src/synqaro_dummy/devices/receiver/) and [backend state/API](../systems/dummy/src/synqaro_dummy/devices/backend/).

Three existing concepts must not be confused with the Device directory:

| Existing component | Responsibility | Registry implication |
| --- | --- | --- |
| [Simquaro model registry](../src/simquaro/registry.py) | In-process mapping from hardware model identifiers to implementations supplied by the installed control system. | Do not reuse it as a live Device directory or import model implementations to validate Device names. |
| [Simquaro inventory](../src/simquaro/instances.py), [InstanceConfig](../src/simquaro/config.py) | Named hardware/simulator targets, addresses, ports and model settings. | It is not a list of running Device processes. Hardware target addresses are never Device public endpoints. Do not migrate or rewrite this inventory. |
| [Control-system association](control_system_installation.md) and [Dummy Device CLI](../systems/dummy/src/synqaro_dummy/devices/cli.py) | Load installed system definitions and select one concrete Device using its private configuration and target. | Preserve independent startup, explicit package association, and model-owned configuration. Registry startup must not load Dummy or initialize hardware, simulators or other processes. |

The [#50 reuse decision](device_reuse_evaluation.md#6-agent-oriented-development-and-operation) and [#58 implementation](device_infrastructure_acceptance.md) establish composition, not a mandatory base class/runtime. Reuse the same principle for registration. Core NATS subjects already use category, logical name and session (see [public interface, section 5](device_public_interface.md#5-core-nats-publication)); the registry neither changes those subjects nor consumes NATS messages to infer a registration or hardware health. A NATS observation group is a model-defined set of properties, not a registry group of Devices.

## 3. Considered approaches

| Approach | Benefits | Limitations |
| --- | --- | --- |
| Dynamic registration only | Simple live discovery; no declared inventory. | Cannot distinguish a known but intentionally inactive Device from an unknown name or a missing registration. Group metadata becomes dependent on starting processes. |
| Static endpoint directory and central polling | Known list; possible independent checks of HTTP reachability. | Must manage endpoints independently of the running Device, may retain outdated addresses, probes inactive targets and does not identify process ownership by itself. |
| **Declared inventory plus HTTP leases (selected)** | Known identities and groups survive restarts; participating processes advertise their current endpoints and sessions; bounded liveness without requiring NATS. | Requires an explicit file, an HTTP directory and a small registration task. Registry liveness is not direct reachability; clients still query Devices. |

Use HTTP rather than broker announcements: either could carry structured identity data, but HTTP registration has explicit request/response, validation and conflict handling, and remains possible during a NATS outage. Core NATS announcements alone do not provide an authoritative leased directory. Do not add a database, distributed consensus, broadcast discovery, process scanning or periodic hardware polling for this prototype.

## 4. Identity, metadata and ownership

Separate configured, required and registered Devices:

| Concept | Authoritative owner | Registry representation |
| --- | --- | --- |
| Configured logical Device and expected category/model | Installation maintainer, in declared registry inventory | Always visible, regardless of registration. |
| Logical group membership | Installation maintainer, in the same inventory | Persistent metadata, available even when a member is unregistered. |
| Required or selected for current operation | Future system-specific operational configuration/orchestration | Not implemented, inferred or stored by the registry in this increment. |
| Current registration/session/advertised public HTTP endpoint | Registered Device process, validated by registry | In-memory lease or no valid registration. |
| Direct HTTP reachability | Client's direct communication evidence | Not asserted by the registry. |
| Readiness, hardware connectivity, health, state and operations | Owning Device | Query its existing typed APIs; do not replicate into the registry. |

A Device's logical name is unique across all categories within one installation. Category and model have different meanings. For the prototype, accept the existing Device name grammar (1–48 lowercase ASCII letters, digits, underscores and hyphens; no dots; `all` reserved for Device names); use the same character repertoire and bound for category, model and group identifiers, without restricting them to a built-in domain list. These are proposed validation details consistent with the concrete Device naming rules and identifier conventions; do not change existing model or hardware contracts.

For each Device, category and hardware model are single expected values. Membership is a flat, explicit set of zero or more group identifiers. Groups may cross categories and overlap. A group is not an authorization scope, command endpoint, hardware type, process, or hierarchical controller. Groups are derived from group membership in the inventory; no separately mutable group object, nested groups, empty named groups, automatic grouping rules or per-Device membership overrides are needed in the first increment. Category/model queries already provide implicit selection by those attributes. A future domain policy may use memberships but must not treat membership alone as permission or safe coordinated execution.

### 4.1 Persistent inventory

Proposed version-1 JSON shape (illustrative configured Device names and groups, not Dummy defaults):

```json
{
  "schema_version": 1,
  "devices": [
    {
      "name": "receiver-1",
      "category": "receiver",
      "hardware_model": "fictitious_receiver",
      "groups": ["l-band", "cryogenic"]
    },
    {
      "name": "receiver-2",
      "category": "receiver",
      "hardware_model": "fictitious_receiver",
      "groups": ["cryogenic"]
    },
    {
      "name": "backend-1",
      "category": "backend",
      "hardware_model": "fictitious_backend",
      "groups": ["l-band"]
    }
  ]
}
```

Use one explicitly selected file per registry installation. Read and validate the complete file before starting the service; reject unsupported version, duplicate JSON keys, duplicate logical names, unknown fields, invalid identifiers, duplicate memberships and wrong types rather than silently repairing the file. An empty devices array and empty membership lists are valid. Preserve canonical logical identifiers as written; report deterministic structured validation errors without disclosing arbitrary submitted content or credentials. Define and test reasonable request/file size and string bounds in implementation.

This file is read-only to the registry, not a file that it rewrites or generates from traffic. Edit it explicitly while stopped and restart as the initial configuration workflow. No live editing API, synchronization, automatic enrollment, automatic migration, revision history or database is required. System-specific deployment tooling may later generate this same format from another authoritative source, but the initial service depends on only this declared inventory. Do not merge with the hardware/simulator inventory, per-Device private configuration or installed system association. The registry does not contain hardware credentials, targets, addresses, configuration revisions or desired start/stop state.

## 5. Registration and lease semantics

### 5.1 Explicit opt-in and endpoint ownership

The Device participation settings identify the registry's base URL and its own advertised **public Device HTTP base URL**, distinct from the hardware target, simulator address, registry URL, NATS URL and bind address. They are deployment settings, not hot model settings. Do not derive an advertised endpoint from the registry peer address, a wildcard bind address, or another component's port. Use explicit endpoint configuration even when all processes are on loopback for the prototype.

Choose a small implementation interface that preserves all existing private configuration files without a migration. Recommended initial mechanism: optional foreground Device launch arguments `--registry-url URL` and `--advertise-url URL`, accepted together (neither means standalone mode); no registry options needed to start the current Device as before. Validate endpoint syntax and compatibility with the actual listener scheme/port before starting. Explicit host names or concrete IP addresses and valid explicit ports; reject empty/wildcard/unspecified addresses, userinfo, path beyond root, query, fragment, whitespace, control characters, invalid ports and unsupported schemes. Canonicalize equivalent URL syntax where possible without resolving DNS to infer identity. Plain HTTP on a controlled, trusted network is the initial prototype; TLS and external deployment hardening are separate work. Keep the advertised host independent of the bind host to preserve multi-host capability.

Only advertise after the Device HTTP server can serve its own public description. Starting a registry task during an ASGI startup phase that completes before the listener is available must not falsely imply reachability or block startup waiting for the listener or registry. Use bounded independent readiness/registration attempts; do not block hardware startup, request handling, or shutdown on a remote registry response. A process whose hardware is disconnected can register when its public Device interface is available.

### 5.2 Registration record and admission

A Device advertises its existing public description fields, including its exact logical name, category, hardware model, Device/API versions, fresh process session UUID, relative OpenAPI reference, and the configured public HTTP base URL. The registry checks the name is declared and category/model match expected metadata; schema validation is not hardware identification or authentication. Read-only discovery responses combine the declared metadata with a valid registration for the same identity, if any, and never accept group metadata from the registrant. No new Device capability catalog or hardware descriptor becomes part of the registry.

For a given name, maintain at most one unexpired registration. Each successful new registration creates an opaque unique `lease_id`, independent of the Device's session UUID. The ID fences stale registration mutations only, not hardware execution or security. Do not expose the lease ID in discovery responses or logs. Serialize/atomically check and mutate registration ownership, endpoint reservations, expiry and takeover at the registry. A single registry process/worker owns the in-memory directory; multiple workers with independent memory are not a supported deployment.

- **Initial registration:** accept a valid declared identity with no unexpired registration. Unknown identity or category/model mismatch is a structured rejection, not enrollment. Reject a duplicate active endpoint (normalized URL) assigned to a different name and a session UUID simultaneously claimed under a different name.
- **Retry of the same registration:** the same exact live registration advertisement (same identity, session, endpoint and description) is idempotent, returning the same lease ID and renewing its deadline. This handles a lost registration response. A differing advertisement during the same valid session is rejected; a conforming Device must start a new session for an endpoint change and must never silently replace another live registration. The in-memory registry can enforce that constraint only while the prior lease exists; after release, expiry or registry restart it intentionally has no durable advertisement history with which to detect improper session reuse.
- **Conflicting session:** reject a second process with the same logical name while a first lease is valid. Never overwrite it merely because the second report arrives later or the older process fails one HTTP call. There is no force takeover API.
- **Renewal:** only the current matching name, session and lease ID can renew before expiry. Renewal cannot change metadata. An unknown/expired lease must use normal registration (including all checks); stale owner requests cannot renew another owner's lease.
- **Release:** a matching current owner can release its lease on graceful shutdown (best effort). Missing/expired lease returns a structured not-found result; an old owner cannot release the lease of a newer session. Release is not proof that hardware or a process has stopped.
- **Expiry:** measured solely with the registry's monotonic clock. At or beyond the deadline the lease is invalid, even if background cleanup has not run. All discovery, register, renew and release paths must apply expiry at their operation boundary. Remove expired records and endpoint reservations; never return an expired endpoint as a resolved current endpoint.
- **Restart/endpoint relocation:** following release or expiry, a new process may claim the same logical name with a new session UUID and endpoint, without editing the registry inventory. The old session does not win on the basis of its UUID or timestamps. A stale, expired lease token cannot affect the new lease, including when the recovering Device session UUID is unchanged.

Optional expiry cleanup is an optimization only; read correctness must never depend on its timer. Leases are evidence of registration traffic, not proof the advertised endpoint or its hardware is reachable. Address aliases, process identity, network partitions and concurrent control of physical hardware are not solved by unique logical-name/endpoint admission. The registry must not be represented as a distributed hardware fence.

### 5.3 Timing and recovery

Approved prototype starting defaults: 5 s heartbeat, 15 s lease, 2 s bounded request timeout and 5 s maximum interval between retry attempts, configurable for the prototype and deterministic tests. Server owns the heartbeat/lease policy and returns it with a successful registration; ensure positive bounds, heartbeat shorter than lease, and timeout budget below heartbeat interval. Client uses a bounded local retry policy while no server policy is known. Use monotonic time locally, not cross-host clock comparison; no synchronized UTC clocks are assumed. One in-flight registration/renewal/release attempt per Device and bounded backoff (optionally jitter) avoid a task backlog or tight retry loop. Transport errors, rejected registration, timeouts and registry restarts are visible in structured diagnostics; avoid logging private URLs, tokens or unbounded retry noise.

- Failure to register or renew does not block or change the Device's hardware readiness, operations, public API, NATS publications, or startup and shutdown of peers. Invalid local registration configuration is a configuration error, but a valid remote service being unavailable is not a fatal startup dependency.
- While a registry is running, missing renewals expire leases. The Device renews or attempts to register again in its independent task; no queue grows during an outage. If renewal reports unknown lease (including registry restart), retry full registration. Identity or ownership conflicts remain explicit, with bounded retries; never forcibly evict another owner.
- The registry is started independently and rebuilds only from its declared inventory. Immediately after restart, all dynamic registrations are absent and no endpoint/session/lease is restored from disk. Running Devices re-register, including with their existing process sessions when still running. Old lease IDs cannot affect new leases. No registry epoch value is needed in public Device sessions.
- Registry task shutdown is bounded, stops future renewals, closes owned resources and tries matching release if possible; a failed release is handled by expiry, not by delaying Device shutdown or forcing other Devices to stop. A delayed request is not proof of current physical availability.
- If multiple processes nevertheless have the same identity across hosts, or an old process reconnects before a replacement, lease admission chooses the first eligible full registration received after prior expiry or registry restart; it does not certify which is the intended hardware owner. Separate deployment controls, physical hardware exclusivity, authorization and fencing remain necessary. Expose conflicts and require investigation; no automated hardware takeover.

Keep concrete timing defaults and the transport/task implementation adjustable by the implementation plan where necessary to meet bounded non-blocking behavior; do not promise hard-real-time or exact detection latency beyond lease semantics.

## 6. Proposed public registry and client interfaces

Versioned, typed HTTP/JSON; use generated OpenAPI for the registry itself and for each Device. The interface below records the approved v1 discovery and registration design; precise schema details are assigned to the implementation plan. It does not change model-specific Device APIs or require a generic command dispatcher.

| Method and path | Responsibility |
| --- | --- |
| `GET /devices` | List configured Devices, including those never registered. Optional exact filters `category`, `hardware_model`, `group`, `registered` (true/false). Combine different filters with AND; a group filter matches actual membership, not a name prefix. |
| `GET /devices/{name}` | Return the single configured record by exact logical name, whether registered or not; unknown name returns 404. |
| `GET /groups` | Return derived group identifiers and sorted member names (including unregistered members). No command semantics. |
| `POST /registrations` | Validate and acquire/renew an identical advertisement; return current lease ID, heartbeat interval, lease duration and remaining validity. |
| `POST /registrations/{name}/renew` | Renew current matching session and lease ID; return renewed timing information. |
| `POST /registrations/{name}/release` | Release only the matching owner. No process or hardware command is performed. |

A list or group query with valid but unmatched filters returns an empty result; a syntactically invalid filter or multiple conflicting/repeated values returns validation error. Return deterministic name-sorted results using a consistent monotonic read instant within each request. A record contains declared name/category/model/groups, `registered` boolean and nullable `registration`. It is not required/active-for-observation, healthy, reachable or ready simply because registered. Example:

```json
{
  "name": "receiver-1",
  "category": "receiver",
  "hardware_model": "fictitious_receiver",
  "groups": ["cryogenic", "l-band"],
  "registered": true,
  "registration": {
    "base_url": "http://127.0.0.1:8081",
    "session_id": "811a8295-ad76-40e5-9d66-553867304ec0",
    "device_version": "0.1.0",
    "api_version": "1",
    "openapi": "/openapi.json",
    "expires_in_ms": 12300
  }
}
```

For a configured but unregistered Device, `registered` is false and `registration` is null. Do not return a last-known endpoint as a current resolution, infer a reason for inactivity, or claim hardware status. Use an integer remaining lease duration rounded conservatively down, alongside appropriate response documentation; never serialize or compare another host's monotonic clock value. Expiry can occur between response and use. A client must not use a registration as resolvable when its remaining validity is zero or exhausted. Prevent HTTP/proxy caching of live discovery responses (e.g. `Cache-Control: no-store`). The registry's own unreachability is a failed/unknown discovery result, not an empty directory or an assertion that every Device is offline.

Use stable machine-readable errors with an explanatory message and appropriate status mapping (proposed `UNKNOWN_DEVICE` 404, `IDENTITY_MISMATCH` 409, `REGISTRATION_CONFLICT` 409, `ENDPOINT_CONFLICT` 409, `SESSION_CONFLICT` 409, `LEASE_NOT_FOUND` 404, `LEASE_CONFLICT` 409, malformed inputs 422). Do not change existing Device error schemas or silently convert transport or conflicting evidence into an empty result. Freeze the precise request/response/error-envelope schemas and limits in the implementation plan and generated types/tests while preserving these semantics. No membership-write, supervisor, aggregate health, hardware-control or group-operation routes.

### 6.1 Client behavior and agents

- List/find by exact name or filter; list also includes inactive configured Devices. Count selected devices from the actual declared records, not from a cached list of currently registered instances.
- For a live resolution, retrieve a fresh directory entry (prototype default: no cross-request endpoint cache; if introduced later, its validity must never exceed the observed lease's conservatively reduced remaining duration). Use the endpoint only for the intended direct interaction. Handle expiry or transport failure by refreshing discovery; do not use stale routes as current.
- Before using a resolved endpoint, query its existing passive `GET /description` and verify name/category/model/session match the resolved record; fail closed on mismatch, unknown/unregistered state, invalid endpoint, unexpected redirects, incompatible API or invalid schema. Fetch its existing OpenAPI reference from that same trusted origin, not an arbitrary redirected URL. Use appropriate bounded timeouts and bounded parallelism for groups. No command replay across endpoint or session change, including ambiguous modifying requests. A description check is not an atomic identity precondition on the subsequent request; this prototype does not prove race-free command fencing and adds no new command admission guard.
- Obtain Device and hardware health via its existing passive `GET /health`. Distinguish valid registration, direct reachability, Device readiness and hardware health in client output. For missing/unreachable Devices, report unknown state (not fabricated healthy/unhealthy state). If a future operational configuration designates a Device as required, that external policy can classify the absence as actionable.
- Keep model-specific commands and validation in the Device's typed API; no agent-specific or AI-dependent execution runtime. Selecting a group does not authorize a broadcast, start an orchestration, or grant access to any Device. Existing operation UUID, error, no-replay and independent hardware protections apply unchanged.

The initial discovery client need only list and resolve directory records. A fresh directory resolution alone is not an identity-verified Device interaction: verify the passive identity, health and OpenAPI checks (including mismatch rejection) through an ordinary deterministic client in acceptance tests. Do not introduce a generic command invocation tool, central health collector, or monitoring service solely to demonstrate discovery.

## 7. Package, deployment and trust boundaries

Implement the directory service and optional registration/discovery helpers in the generic Synqaro distribution, not in Dummy and not `simquaro.registry`. Reuse existing HTTP/FastAPI/Pydantic/Uvicorn web dependencies for service and typed schemas rather than introduce a new mandatory dependency. A transport supplied by the caller or existing standard-library networking with bounded, isolated I/O is sufficient for registration/discovery clients; do not turn the development-only httpx dependency into an unconditional runtime dependency without a separate proposal. Framework-only install/import must not import Dummy, initialize a hardware system or require NATS/web extras merely to import pure inventory/lease/client mechanisms.

Keep the first service a separately executable foreground process, one worker, with explicitly selected inventory file and listener (proposed `synqaro registry run --inventory PATH --host HOST --port PORT` or equivalent documented CLI; default local bind). Add an independent registration component used by both Dummy Device models only when opted in; preserve source and installed Device launch paths, older private configurations and hardware APIs. Do not alter the managed installer, automatic start behavior, association metadata or existing simulator inventory format. Document optional web dependency usage and manual invocation without additional packages. The service can later share a Core process if evidence justifies it; it is not that broader Core now.

Advertised network addresses may refer to another machine, so do not assume all systems are localhost-only or use process IDs/local files as distributed identity. Prototype tests explicitly use loopback, independent ports and processes. No external network traversal, multicast, proxy or database is needed.

Use the prototype only on a controlled, trusted network. The declaration/validation of name and model and the lease ID protect consistency from ordinary conflicts; they are not proof of the caller's identity, authorization, confidentiality, exclusive hardware ownership or network reachability. A malicious participant could impersonate a Device or publish a plausible endpoint; do not treat the prototype as production-ready. Do not probe arbitrary advertised targets from the registry or transfer credentials across redirects. Production authentication/TLS, authorization, endpoint trust policy, multi-worker/HA, partition tolerance, hardware fencing and deployment controls require separate approved designs. Never weaken Device or independent hardware protections.

## 8. Verification plan (implementation acceptance, not yet executed)

Use real existing Dummy receiver/backend simulators and ordinary foreground Device processes; one host is sufficient. Where useful use fake monotonic clocks and injected transport for deterministic isolated cases. Test actual HTTP boundaries and process failures in addition to isolated functions. No GUI work or real physical hardware is required.

| Scenario | Observable acceptance evidence |
| --- | --- |
| Inventory validation and ownership | Valid illustrative inventory loads deterministically, including empty inventory/groups. Invalid JSON, duplicate keys/names/groups, wrong types/fields and unknown schema fail before service starts; no mutation of input or existing hardware/Device configurations. |
| Independent framework | Install/import pure library without Dummy or web/NATS dependencies as applicable. Run a registry in an environment with only the framework and existing web extra; it supports arbitrary valid categories/models without a system association. |
| Discovery without startup | A declared but never started receiver and any unregistered group members appear in list/name/group queries with null registration. No process/hardware fault is inferred. |
| Normal registration and renewal | Start two receiver instances with distinct logical names and one backend, plus one declared inactive Device, against independent real simulator targets/ports. Actual HTTP description agrees with each registration. Verify typed schema, filters (category, model, registered, group intersections), group overlaps, name lookup and list order. Query Device health directly without extra hardware acquisition. |
| Admission/conflicts | Reject unknown names, mismatched model/category, invalid endpoint/description, duplicate active endpoint, session collision and a second session for a valid name. Concurrent attempts admit at most one owner. Identical lost-response retry keeps same live lease. |
| Lease lifetime | Test just-before/at/after expiry using a controlled clock; expired records never resolve even without cleanup. Valid renewal extends only its own lease; renew/release with a wrong or expired ID cannot mutate a replacement. Reclaim after release or expiry with fresh session and changed endpoint. |
| Real process termination | Normal shutdown releases the registered entry when the registry is available. SIGKILL one Device; after expiry it is still configured but unregistered. Other Devices retain their sessions and independently perform existing hardware operations. |
| Registry outage/restart | Start a participating Device while registry is absent; direct hardware operations remain available and retries bounded. Terminate registry while peers run and verify direct operations and NATS behavior continue; restart it from unchanged inventory, no old dynamic endpoint/lease, running Devices re-register with same process session and new lease. |
| Separate failure dimensions | With a valid registration, disconnect only that Device's simulator; it still registers while direct `/health` reports a hardware issue. Treat unsuccessful direct HTTP calls as reachability failures, not as proof of lost registration or hardware failure. Confirm independent peer operation. |
| NATS independence | Registration and renewals succeed when broker unavailable; preserve existing publication semantics and hardware operation. Verify actual broker and publication regressions when available. |
| Client safety/identity and API discovery | Use a test-controlled mismatching endpoint/session or invalid schema; identity check rejects, no forwarding or implicit command replay. Direct passive description/health/OpenAPI calls work for correct peers and no never-registered or expired target is treated as resolvable. |
| Configuration and compatibility | Standing-alone Devices without registry flags retain their existing behavior and exact file schemas; reject partial/invalid deployment options. Both models preserve independently tested hardware contracts. Existing unit, integration and installed-system regressions pass. |

Run the existing full regression with explicit real-installation opt-in (`SYNQARO_REAL_INSTALL_TEST=1 .venv/bin/pytest -ra`) after implementation. Record exact revision, counts, prerequisites, skips, failures, limitations and any targeted tests. Do not claim that simulated hardware is physical hardware, that a single host verifies distributed deployment, or that a small multi-process test establishes capacity for dozens of Devices. The design issue has no production or test-code changes and does not itself execute these future acceptance tests.

## 9. Deferred and next steps

No Device auto-start/stop or determination of required Device set, orchestration, state aggregation, telemetry storage, event history, GUI, agent vendor/runtime integration, multi-machine verification, high availability, hardware/production security or scale benchmark. Do not depend on the registry for direct control. Revisit only with evidence and explicit scope approval.

This record documents the maintainer's approval of the complete design. Complete the design issue through the normal review and merge process. Open a separately scoped implementation issue and develop in small increments: (1) declared inventory and lease state with independent tests; (2) typed registry service and discovery; (3) optional compositional registration client and incremental integration into both Device models; (4) real single-host multi-process verification, full regression, installation and documentation. Approval of this design does not authorize implementation until the follow-up scope is opened and explicitly approved.
