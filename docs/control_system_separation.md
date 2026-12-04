# Synqaro framework and control-system separation

**Status:** Approved design decisions for [issue #51](https://github.com/marco-buttu/synqaro/issues/51), recorded before implementation. This document specifies the agreed target, not features already available in the current release. See the [implementation guide](control_system_installation.md) for the concrete conventions and verification requirements. This design record is not a claim that all verification is complete.

## 1. Purpose and boundaries

Synqaro is a domain-independent framework. A control system is a separate application developed using that framework. It provides the hardware-specific implementations, contracts, simulators, configurations, Device implementations, domain conventions, and, eventually, orchestration and user-facing operational interfaces appropriate to the installation.

The fictitious control system is called `dummy`. It is a normal consumer of Synqaro, used to demonstrate and verify the engineering workflow. It initially contains the existing fictitious receiver hardware integration. The receiver Device and subsequent backend hardware and Device will be added in later issues. It must not receive special treatment in the framework or installer.

The dependency direction is from the control system to Synqaro, not from Synqaro to a particular control system. The framework must be installable and usable for its independent capabilities without Dummy or any other control system. It must not import, enumerate, or hardcode Dummy's hardware models. It must not require the Synqaro source checkout at runtime.

### Ownership

| Synqaro | Dummy |
| --- | --- |
| Generic hardware communication protocol, codec, transport, client, recovery, and common errors | Receiver-specific communication profile, model-specific errors and checks, and generated contract data |
| Hardware-contract schema and generic validator | Approved receiver contract and receiver-specific artifact generator |
| Simquaro runtime, server, generic fault and verification infrastructure, and model registry | Receiver simulator, model-specific faults, verification procedures and example inventory |
| Reusable Python GUI backend, including session and request handling | Existing hardware-console frontend and receiver-specific controls and validation |
| Generic packaging, configuration and lifecycle mechanisms | System-specific configuration defaults, documentation, domain conventions and integration tests |
| Independent framework tests and generic documentation | Receiver-specific behavior and contract tests, system integration tests and model-specific documentation |

A control system may use Synqaro's protocol and library or provide an adapter for existing hardware using another protocol. Moving existing receiver components must not change approved contract semantics or protocol behavior. The fictitious receiver remains a simulator-based integration; this reorganization is not evidence of physical firmware conformance.

## 2. Repository and package structure

Keep a single Git repository for now, with two independently installable Python distributions and separate `pyproject.toml` files. Synqaro remains the `synqaro` distribution, with its existing `synqaro`, `synqaro_protocol` and `simquaro` import packages. Dummy is the `synqaro-dummy` distribution, using the `synqaro_dummy` import package. Dummy declares its dependency on a compatible Synqaro version. The distributions can evolve separately even while they share a repository.

Target organization (illustrative filenames and internal subdirectories; create only what is needed):

```text
synqaro/
  install.sh
  uninstall.sh
  pyproject.toml
  src/
    synqaro/
    synqaro_protocol/
    simquaro/
  contracts/
  tools/
  tests/
  docs/
  systems/
    dummy/
      pyproject.toml
      src/
        synqaro_dummy/
          hardware/
          devices/          # Added as Device work proceeds
          web/
          configuration/
      contracts/
      tools/
      tests/
      docs/
```

The package boundary, ownership and dependency direction are requirements; the detailed module layout may follow existing code where that minimizes changes. The framework distribution must exclude Dummy. Runtime resources supplied by Dummy, including its frontend, must be available from the installed system package rather than through paths into a source checkout. Keep contract artifacts traceable to their approved source, and update generator paths, documentation links, and tests when moving files.

## 3. Association and explicit registration

One Synqaro installation is associated with at most one control system. A framework-only installation is valid. A control system can contain multiple hardware models and Device instances. Multiple independent installations and orchestration between independent control systems are possible future directions, not requirements for the initial installer or runtime.

During system installation, record the association and the reference to a Python initialization module supplied by the system. Use explicit registration rather than automatic Python entry-point discovery, directory scanning, or a general plugin manager. Synqaro loads the selected system's initialization module and the system registers its components through minimal framework interfaces. Reuse the existing `ModelDefinition` and model registry where practical; do not build a second generic framework.

Initialization takes place before commands requiring application components. It must be deterministic and must not start processes, connect to hardware, or change persistent configuration. Register model definitions (including simulator factories, profile/client factories, errors, checks and model-specific settings), initial inventory and the existing frontend resources as needed. Do not define registration interfaces for future Devices or orchestrations in #51. Duplicate model identifiers must not silently overwrite definitions. A missing system is a supported state; operations requiring one must report that clearly. An installed system that fails to initialize must report an explicit error rather than silently falling back to an empty or different system. Installation and recovery commands must remain usable when initialization fails.

The precise association metadata format, module/function contract and resource access details are implementation choices, not a new public extension standard. Document the implemented conventions and test initialization both with and without a system installed. The initialization reference identifies trusted installed application code; this is not a sandbox or a mechanism for loading untrusted code.

## 4. Installation and lifecycle: initial scope

Keep installation deliberately simple. Install Synqaro independently in an isolated Python environment using the existing installer. Install the control system separately, from a local package source directory, into that environment using normal Python packaging. Use the same generic procedure for Dummy and any user-created system.

Target usage after #51 is implemented:

```sh
bash install.sh
synqaro install ./systems/dummy
synqaro gui
simquaro start receiver-a
```

Run the install example from the repository root; any appropriate local system package source path can be supplied instead. `synqaro install dummy` is not a special command or alias. Do not bundle or preinstall Dummy in the framework environment, automatically download it, or require publication to a package index. Once installed, the system must not depend on the continued existence of its source directory.

Validate the system identity, initialization reference and compatibility with the installed framework. The approved #47 refinement installs missing Python dependencies automatically, while retaining all installed package versions and rejecting incompatible requirements. External services such as the NATS broker are provisioned separately. Do not silently replace an already associated system or implicitly upgrade the framework while installing a system. Create the initial configuration without overwriting existing user data. Installation must not start the GUI, simulators, Devices or other processes. Preserve the existing installer's safeguards; a failed installation must not be presented as successful or leave an activated partial system. Stop affected running processes before replacing or removing their installation. Do not introduce an advanced process supervisor to accomplish this.

For development, keep `bash install.sh --dev` distinct from application installation. Update development/test setup as needed so the framework-only tests and tests exercising the separately packaged system are reproducible. Do not make framework independence tests accidentally depend on Dummy being importable from the checkout.

Use the existing full removal mechanism (`bash uninstall.sh`), preserving user configuration by default. Keep explicit destructive removal (`--purge`) distinct from ordinary removal, with the existing safeguards. Document the simple remove-and-reinstall workflow for replacing or updating packages in this phase. Do not promise independent in-place upgrades, migration, rollback of a complete system upgrade, or selective system removal. Preserve existing installer safety behavior rather than weaken it in the name of simplicity.

### Paths and configuration

Centralize or pass explicitly the installation, configuration and runtime path resolution needed by the framework. Preserve existing configurable paths where applicable, without introducing named-instance selection now. Keep persistent user configuration outside installed package code; package-supplied defaults are distinct from user configuration. The framework must not create the receiver inventory when no control system is installed. Dummy supplies its example inventory; it must not silently overwrite or discard existing configuration. Document how the existing inventory is retained or explicitly reused after the separation. Automated configuration migration is out of scope.

The initially supported workflow is a single local installation. Do not implement `--name` / `-n`, a `default` named-instance abstraction, multiple-instance launchers, or a named-installation manager as part of #51. Avoid scattering assumptions about globally unique installation paths through hardware or runtime logic, so that future isolation of multiple installations can be handled at the installation and path-resolution boundaries.

## 5. Hardware console

Keep the existing receiver hardware console working. Move its current HTML/JavaScript frontend, including the generated receiver contract data, into Dummy. Retain the reusable Python GUI backend in Synqaro. Provide only the minimal mechanism required for the backend to serve the selected system's frontend. When no system or frontend is installed, report its absence clearly rather than depending on Dummy assets.

Do not redesign or generalize the frontend in #51. Preserve the current controls, exact numeric handling, manual and managed sessions, fault injection, read-only physical-target policy and verification behavior. Do not weaken existing safeguards or change the hardware contract during relocation. Evaluate common frontend requirements only after the second hardware model has been implemented; do not assume that a generic frontend is necessary. The original #48 GUI evaluation was deferred by the maintainer on 2026-12-04 to [#54](https://github.com/marco-buttu/synqaro/issues/54), without changing the approved #51 architecture.

## 6. Device and orchestration scope

Future Device implementations specific to Dummy belong to Dummy. Initial Devices run as independent foreground processes with controlled shutdown; background execution, process supervision, restart policies and production deployment are deferred. This decision does not change existing simulator lifecycle behavior. Do not implement a Device as part of #51 or define speculative common Device registration/runtime abstractions.

Dummy's radio-astronomy-specific category and unit conventions belong to the system, not to the framework. Retain the requirement to define and document those conventions for the first Device in #47. Evaluate a common Device framework only after the receiver and backend Devices have been implemented, in #50.

Orchestration within a system and orchestration between independent systems are distinct future concerns. Do not introduce either in this issue or predefine a multi-system hierarchy.

## 7. Verification and completion

Use the current approved receiver contract, existing tests and independent behavioral oracles as the baseline. Maintain their coverage rather than replacing it with checks that merely assert the relocated code's own behavior. Relocate system-specific tests and split mixed tests where needed. Keep framework-level fixtures independent of Dummy where they verify generic behavior.

Verify at least the following before closing #51:

- The framework can be installed and imported without Dummy; the generic registry and inventory do not require a receiver, and appropriate framework commands work without a system.
- Installing Dummy through the generic local installation procedure makes its components available to the CLI, GUI backend and simulator worker processes; the installation works after the original package source directory is unavailable.
- Registration is explicit, no receiver-specific implementation is required by the framework, and a broken or absent system is handled as specified.
- Existing configuration is preserved; no system-specific defaults are imposed by a framework-only installation; unsuccessful installation does not activate an incomplete system; full removal follows the existing configuration-preservation policy.
- Receiver simulation, communication, GUI operations, fault injection, generated artifacts, and verification retain their existing behavior. Run the existing contract/conformance and integration tests, including real-browser tests where prerequisites are available, and report skipped, failed and unrun tests honestly.
- Framework-only and Dummy-dependent test paths are independently identifiable and reproducible. Update installation documentation, agent instructions, current architecture references, and the references in dependent issues after moving files. Do not rewrite historical evidence as if it referred to an already verified new layout.

Complete #51 before starting [#47](https://github.com/marco-buttu/synqaro/issues/47). The subsequent sequence is #47 (receiver Device), #48 (backend hardware), #49 (backend Device), then #50 (evaluation of a common Device framework). GUI assessment is tracked independently in #54 and does not block the Device work.

## 8. Decisions revised or deferred

| Earlier proposal | Approved initial direction |
| --- | --- |
| Discover components via Python entry points | Explicitly initialize the one associated control system |
| Special `synqaro install dummy` shortcut or bundled system distribution | Install Dummy through the same local-source procedure as other systems |
| Named installations, `--name` / `-n`, a transparent `default` name and shared launchers | Defer named installations and launcher selection; centralize path resolution |
| Separate in-place package updates and selective system uninstallation | Use a simple installation and full removal/reinstallation workflow for now |
| Generalize the frontend before adding the second hardware model | Preserve the receiver frontend in Dummy; evaluate after backend hardware implementation |
| Support Device background start/stop and a process manager now | Initial Device foreground execution; revisit supervision later |

Also deferred: remote-repository installation, package distribution services, automatic upgrades and configuration migrations, a general-purpose plugin system, and orchestration of independent installations. Revisit these only when concrete implementation experience or operational needs justify them. The goal of #51 is a genuine framework/application boundary, not a comprehensive deployment platform.
