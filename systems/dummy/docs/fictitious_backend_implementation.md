# Fictitious backend implementation

Issue [#48](https://github.com/marco-buttu/synqaro/issues/48), approved
[contract revision 0.2](../contracts/models/fictitious_backend.yaml) and
[SQDP v1](fictitious_backend_data_protocol.md). This is an incremental
implementation record, not a declaration of hardware conformance.

## Phase 1: structured definitions and profile

The backend-specific generator projects the approved YAML into Python runtime
definitions. Runtime packages do not load YAML or require authoring dependencies.
The profile provides control descriptor encoding/validation, integer setting
validation, common and model-specific diagnostic codes, and control transport
limits. It does not implement hardware effects or procedure state transitions.
The backend instance settings contain identity, firmware labels and a data port;
operating defaults are taken from the approved contract. Port 9003 is a local
simulator configuration default, not a required protocol port. The eventual
simulator startup must check the distinct control/data endpoints and bind both
before claiming readiness. The configuration helper checks the port bounds,
identity and complete descriptor size. Firmware labels do not establish verified
firmware compatibility.

No model registration is added yet: the existing registry requires a runnable
model factory and fault factory. Register the backend when it can be started
without exposing an incomplete simulator. No framework or receiver changes,
new runtime dependencies, device or GUI implementation are included in this
phase. The remaining client status/recovery adapters, data streaming and faults
belong to later phases. No shared extension is authorized by this work.

From the repository root with development dependencies installed:

```sh
.venv/bin/python tools/validate_contracts.py systems/dummy/contracts/models/fictitious_backend.yaml
.venv/bin/python systems/dummy/tools/generate_backend_contract.py --check
.venv/bin/pytest -q systems/dummy/tests/test_backend_profile.py systems/dummy/tests/test_receiver_contract.py tests/test_contracts.py
```

Regenerate the backend definitions with the same generator without `--check`
after an approved contract change. A stale projection is a test failure. The
profile tests use literal descriptor fixtures and independent setting boundaries,
not only round trips through the generated definitions. They exercise the
structured portions of `configuration_values`, `configuration_wire`,
`descriptor`, `fault_codes` and `control_recovery`; full behavioral scenarios
remain unverified.

### Verification evidence (2026-12-03)

Targeted execution in a reconstructed local checkout (earlier archive and
patches, not a full clone): 77 tests and 170 subtests passed, including 52 new
backend profile tests. The contract validator and generation check passed.
Relevant contract, codec, client, error catalog, receiver generator, receiver
reference, validator and contract-test files were compared by Git blob hash
with `fix-issue-48`. The initially absent generated receiver reference was
regenerated locally and matched the branch blob; it is not part of this patch.
A complete repository regression run, installed-system checks and backend
simulator conformance are not claimed. Re-run the targeted checks in the
actual checkout before committing this phase.
