# Run the Device registry and discover Devices

The registry answers two questions: which Devices belong to this installation, and which of them currently advertise a public HTTP endpoint? The installation operator declares names, categories, hardware models and groups in a JSON file. Participating Device processes renew short-lived registrations in memory. Operators and applications send commands directly to the owning Device.

## Start a directory

On Linux with Python 3.12 or later, `bash install.sh` installs the framework with its `web` extra into the managed environment. This is sufficient to run a registry, including at a site with no associated control system. A plain framework wheel supports the inventory, lease and client libraries using the standard library. Serving the HTTP API requires the `web` extra. See the [installation guide](control_system_installation.md).

Save the following as `declared-devices.json`:

```json
{
  "schema_version": 1,
  "devices": [
    {"name": "receiver-one", "category": "receiver", "hardware_model": "fictitious_receiver", "groups": ["cold", "science"]},
    {"name": "receiver-spare", "category": "receiver", "hardware_model": "fictitious_receiver", "groups": ["cold"]},
    {"name": "backend-one", "category": "backend", "hardware_model": "fictitious_backend", "groups": ["science"]}
  ]
}
```

Start the foreground service in its own terminal:

```sh
synqaro registry run --inventory ./declared-devices.json --host 127.0.0.1 --port 8090
```

The default listener is `127.0.0.1:8090`. Run one registry process with one worker. It validates the entire file at startup and reads it without writing to it. To change declarations, stop the registry, edit the file and restart. New registrations can only use declared identities. Names are unique across categories. Identifiers use 1–48 lowercase ASCII letters, digits, hyphens or underscores. The name `all` is reserved for Devices. Each Device has one category, one model and zero or more distinct groups. Groups may overlap and are derived from their members. Unknown fields, duplicate JSON keys or memberships and unsupported versions are rejected.

## Register a Dummy Device

With Dummy installed (`synqaro install ./systems/dummy` for a fresh managed installation), its default simulator inventory contains the target `receiver-a`. Start the simulator in its own terminal to exercise hardware operations:

```sh
simquaro start receiver-a
```

Provision the Device once, then start it in another terminal:

```sh
synqaro device init receiver-one --target receiver-a --http-port 8081
synqaro device run receiver-one \
  --registry-url http://127.0.0.1:8090 \
  --advertise-url http://127.0.0.1:8081
```

For an existing Device, use its configured HTTP port. Supply both flags together. The advertised origin is the Device's public plain-HTTP host and explicit listener port. A concrete host can differ from the bind host. Credentials, wildcard addresses, URL paths beyond the root, queries and fragments are rejected. Omit both flags to run standalone. Registration starts after the local listener serves the expected process description. The Device can start before the registry and register later.

Three files serve different purposes. Registry `--inventory` declares Device identities. The optional global `synqaro --config PATH device …` selects the simulator target inventory. Device `--device-config PATH` selects the instance's private settings. Registry URLs are deployment arguments and are never written into these files.

## Query the directory

```sh
directory=http://127.0.0.1:8090
curl -fsS "$directory/devices"
curl -fsS "$directory/devices/receiver-spare"
curl -fsS "$directory/groups"
curl -fsS "$directory/devices?category=receiver&hardware_model=fictitious_receiver&group=cold&registered=true"
curl -fsS "$directory/openapi.json"
```

The never-started spare has a record even while inactive:

```json
{"name":"receiver-spare","category":"receiver","hardware_model":"fictitious_receiver","groups":["cold"],"registered":false,"registration":null}
```

A registered record includes `base_url`, `session_id`, `device_version`, `api_version`, the Device's `openapi` path and `expires_in_ms`. List and group responses use `schema_version: 1` with a `devices` or `groups` array. Device names, group names and member lists are sorted. Filters use exact values and combine with AND. Supply each filter at most once. An unknown logical name returns HTTP 404:

```json
{"error":{"code":"UNKNOWN_DEVICE","message":"Device is not declared"}}
```

The registry sets `Cache-Control: no-store`. An unavailable registry leaves discovery unknown. A successful empty query reports that no declaration matches its filters.

## Use a resolved endpoint

1. Obtain a fresh resolution for the intended logical name. The framework's `RegistryClient.resolve(name, api_version="1")` checks availability and API compatibility. Its local monotonic deadline includes elapsed request time. Zero remaining validity or an expired deadline precludes use.
2. Check the deadline, then read the resolved origin's passive `GET /description` with a bounded timeout and redirects disabled. Compare name, category, hardware model, session UUID, versions and OpenAPI path with the record. Reject a mismatch or invalid response.
3. Fetch the advertised OpenAPI path from that same origin and inspect the intended typed operation. Read `GET /health` directly for process readiness, hardware connectivity and NATS status. A failed direct request leaves those dimensions unknown. Recheck the resolution deadline after verification and before use.
4. Send an independently selected operation directly to the verified Device. If resolution expires or the endpoint/session changes, resolve and verify again before any new action. An ambiguous outcome requires reconciliation with the Device's operation evidence. Never automatically replay a modifying request.

The directory supplies neither authorization nor an atomic identity check on command execution. A declared Device may remain inactive indefinitely. Which Devices are required for a particular observation belongs to the control system's operational policy. A group selects records and has no command or launch endpoint. See the [Device public interface](device_public_interface.md).

## Lease and failure behavior

| Registry operation | Result |
| --- | --- |
| `POST /registrations` | Accepts a declared name with its expected category/model, process description and advertised origin. Returns a private lease ID and timing policy. Retrying the identical live advertisement renews the same lease. |
| `POST /registrations/{name}/renew` | Extends the live lease for the matching session and lease ID. |
| `POST /registrations/{name}/release` | Releases that owner's registration and returns HTTP 204. The declaration stays visible. |

Mutation bodies use JSON. Discovery never returns the lease ID. Invalid requests normally return 422. Unknown Devices and missing leases return 404. Conflicting names, sessions, endpoints, owners or declared metadata return 409 with a machine-readable error code. Use the running registry's `/openapi.json` for typed requests and responses.

| CLI option | Default (ms) |
| --- | ---: |
| `--heartbeat-ms` | 5000 |
| `--lease-ms` | 15000 |
| `--request-timeout-ms` | 2000 |
| `--retry-max-ms` | 5000 |

Durations are integers from 1 through 300000 ms. Request timeout must be shorter than heartbeat, heartbeat shorter than lease, and maximum retry interval at least the request timeout. The worker retries independently with bounded backoff.

Graceful exit attempts release. After a crash, the registry expires the lease on its monotonic clock. A restarted registry reloads declarations with no live endpoints. Running Devices acquire fresh leases with the same process sessions. A restarted Device has a new session and can advertise a new port after release or expiry. A stale owner cannot renew or release the replacement. Direct Device operation continues during registry or broker outages. A registered Device can also report disconnected hardware.

Use this prototype on a controlled, trusted network. Plain HTTP and lease ownership provide no authentication, confidentiality or exclusive hardware control. Verification covers independent processes on one host with simulated hardware. Multi-host operation, high availability, physical hardware and capacity limits under operational load require separate evidence. See the [approved design](device_registry_design.md).
