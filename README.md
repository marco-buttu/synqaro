# synqaro
Synqaro is a framework for controlling and monitoring complex systems, with AI agents helping develop, test, and maintain the control system.

## Overview

Synqaro represents each hardware unit through a software component called a **Device**. A Device communicates with its hardware and exposes its commands, measurements, and current state through a documented interface.

Devices can be coordinated to operate a subsystem—for example, several servomechanisms working together to position a receiver. Higher-level orchestrations can then coordinate multiple subsystems to prepare and operate the complete installation.

These coordination layers are added where needed: a Device can also be used independently, without requiring a hierarchy of managers.

Synqaro’s development approach is **bottom-up and AI-driven**: it starts with integrating individual hardware units, then builds the coordination and user interfaces needed to operate the system. AI agents carry out development work at the user’s request, against agreed specifications and explicit acceptance criteria.

### Development workflow

1. **[Define the hardware contract](docs/hardware_contract.md).** Hardware developers work with Synqaro’s development agent to define the specifications for hardware to be built, or clarify the behavior of existing hardware. The contract covers commands, measurements, states, timing, errors, and operating constraints.

2. **[Implement and verify hardware communication](systems/dummy/docs/getting_started.md).** At the user’s request, the agent develops the firmware where applicable, a hardware simulator, reusable communication libraries, and automated tests. The user can explore the simulator through the CLI, communication library or an available GUI, while automated tests systematically exercise the specified behavior and failure scenarios. Tests are checked against the agreed contract; real firmware and hardware are also verified when available and safe to test.

3. **Implement the Device.** The agent builds the Device using the communication libraries and the agreed [Device public interface](docs/device_public_interface.md), and verifies its commands, state handling, and error reporting. The Device can be exercised independently against the simulator and, subsequently, the real hardware.

4. **Add coordination where needed.** The agent implements or extends the software that coordinates the Device with other Devices and subsystems, according to the user’s operational requirements.

5. **Create or extend user interfaces.** The agent develops the graphical interfaces requested by the user, supporting both operational tasks and technical diagnostics.

Existing firmware does not have to adopt Synqaro’s [proposed communication protocol](docs/hardware_protocol.md). When it uses another protocol, a dedicated adapter handles communication, and the simulator reproduces that existing interface. The Device still exposes a consistent interface to the rest of Synqaro, keeping hardware-specific protocols out of higher-level coordination logic.

## Framework and control systems

The [approved control-system separation design](docs/control_system_separation.md)
(issue #51) distinguishes Synqaro from the independently installable `dummy`
demonstration system. The framework distribution is independent of the system distribution. See the
[installation and registration guide](docs/control_system_installation.md) for
implementation details and limitations.

## Installation

### Download and install

1. [Download Synqaro](https://github.com/marco-buttu/synqaro/archive/refs/heads/main.zip).
2. Extract the ZIP archive, open a terminal in the extracted folder, and run:

   ```sh
   bash install.sh
   ```

3. To use the demonstration system, install it separately from the extracted repository:

   ```sh
   synqaro install ./systems/dummy
   ```

   This is the same local-source installation mechanism used for any control system.
   It installs missing Python dependencies without changing existing package versions.
   The NATS server itself is provisioned separately.
   It does not start processes or overwrite saved configuration. See the
   [installation guide](docs/control_system_installation.md) for replacement and configuration.

### Development dependencies

From the repository root:

```sh
bash install.sh --dev
source .venv/bin/activate
pytest
# Framework only:
pytest tests
# Demonstration system:
pytest systems/dummy/tests
```

`--dev` installs development, test and Dummy runtime dependencies in the checkout's `.venv`,
without installing the application or changing the user-local installation.
See [developer verification](systems/dummy/docs/getting_started.md#scope-and-developer-verification)
for test selection, browser prerequisites and contract checks.

### Remove

Open a terminal in the same extracted folder and run:

```sh
bash uninstall.sh
```

Your simulator inventory and Device configurations are preserved. To remove
managed default configuration files as well, run:

```sh
bash uninstall.sh --purge
```

The script lists the selected files and asks for confirmation before deleting
them. Keep custom configuration files outside the installation directory and
the reserved default configuration filenames. See the
[configuration and removal policy](docs/control_system_installation.md#configuration-and-paths).

## Getting Started

Start with the first two steps of the development workflow:

1. [Define the hardware contract](docs/hardware_contract.md): describe the hardware and agree on its behavior and communication protocol.
2. Implement and verify hardware communication: explore the [fictitious receiver](systems/dummy/docs/getting_started.md) through the GUI or the [fictitious backend](systems/dummy/docs/fictitious_backend_reference.md) through the CLI and communication library, send requests, inject faults, and run checks.

## Documentation

### Project

- [Project Vision](docs/project_vision.md)
- [AI Project Context](docs/ai_project_context.md)

### Architecture

- [Hardware Protocol](docs/hardware_protocol.md)
- [Device Architecture](docs/device.md)
- [Device public interface](docs/device_public_interface.md)
- [Device registry design](docs/device_registry_design.md)
- [Control-system separation](docs/control_system_separation.md)
- [Control-system installation and registration](docs/control_system_installation.md)

### Development and testing

- [Hardware integration workflow](docs/hardware_integration_workflow.md)
- [Contract format and validation](contracts/README.md)
- [Fictitious receiver contract application and verification](systems/dummy/docs/fictitious_receiver_contract_application.md)
- [Fictitious backend operation and communication](systems/dummy/docs/fictitious_backend_reference.md)
- [Fictitious backend contract-conformance matrix](systems/dummy/docs/fictitious_backend_conformance.md)
- [Developer verification](systems/dummy/docs/getting_started.md#scope-and-developer-verification)
- [Run the Device registry and discover Devices](docs/device_registry.md)
- [Simquaro operator guide](docs/simquaro.md)
