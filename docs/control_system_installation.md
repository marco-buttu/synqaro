# Control-system installation and registration

Implementation guide for [issue #51](https://github.com/marco-buttu/synqaro/issues/51)
and the [approved separation decisions](control_system_separation.md). The
framework and control system are independently packaged; there is no special
installation path for Dummy and no generic plugin manager.

## Install and operate

On Linux with Python 3.12+, from the repository root:

```sh
bash install.sh
synqaro install ./systems/dummy
simquaro list
synqaro gui
```

`bash install.sh` installs the `synqaro` distribution and web dependencies into
its managed environment. `synqaro install DIRECTORY` accepts a local Python
package source directory (including `pyproject.toml`). The `synqaro install` command builds
and installs a wheel into the current environment and registers that system.
The source checkout is not required after installation. No simulator or GUI is
started by installation. Use the existing `simquaro start receiver-a` foreground
command to start the example simulator.

The installer is deliberately restricted to the managed environment created by
`install.sh`. It uses ordinary pip packaging, checks the built distribution name,
requires a version-constrained Synqaro dependency, and runs `pip check` before
activation. The resolver installs missing direct and transitive runtime dependencies
from the wheel metadata and pins the versions of all installed distributions.
Incompatible requirements fail instead of upgrading or downgrading Synqaro or
its installed dependencies. Dummy declares `nats-py`; it is installed automatically
with Dummy, not with the framework. The server
(`nats-server`) is a separate external prerequisite for live publication,
not for HTTP operation. Building a package can require access to its build dependencies.
No untrusted package sandbox is provided; install only reviewed, trusted code.

One associated control system is supported. A second install is refused, including
reinstallation of the same system. To change package versions or replace a
system, stop affected processes, run `bash uninstall.sh`, then install the
framework and desired system again. The uninstaller preserves the user inventory and Device configurations
by default; `--purge` remains an explicit destructive option. `install.sh` refuses
to replace an environment with an associated system. Named installations,
remote-repository installation, independent updates, automatic migrations,
selective removal, and process supervision are not implemented here.

Installation validates the initializer and inventory before publishing the system
association. It attempts to remove only newly installed distributions if installation or activation
fails, and checks that pre-existing versions are preserved. A failed installation is not an active system. After interruption or cleanup
failure, an unassociated package may remain; remove and reinstall the framework
rather than assuming an automatic rollback. Do not launch application processes
concurrently with installation or removal. Existing configuration is preserved.

## Configuration and paths

The environment and shell launchers retain the existing installer layout. The
association is a JSON file named `synqaro-system.json` inside the selected virtual
environment. It records the system name, Python distribution, and initializer
reference. It is independent of the user inventory. The default inventory path
remains `$XDG_CONFIG_HOME/simquaro/instances.json` (when absolute) or
`~/.config/simquaro/instances.json`; the existing `--config PATH` selects another
file. Runtime paths remain managed by Simquaro. Package defaults belong to the
system, not the framework.

Device configuration files are stored separately, in
`$XDG_CONFIG_HOME/synqaro/devices/` (or `~/.config/synqaro/devices/` when
XDG_CONFIG_HOME is unset or not absolute). Ordinary removal and reinstallation
leave these JSON files, their revisions and their lock files untouched. Stop
all affected Devices, GUI and simulators before removal. Installation and removal
reject application directories overlapping the default configuration namespaces,
including resolved symbolic-link paths. The existing v1 installation marker is
unchanged. Keep custom configuration paths outside the application directory.

With `--purge`, the uninstaller lists the managed simulator inventory and lock,
plus default Device files named `NAME.json` or `NAME.json.lock` in the
reserved Device directory. Names follow the initial Device naming rules (1–48
lowercase ASCII letters, digits, hyphens or underscores, excluding `all`). These
names are reserved for Device settings and locks, not unrelated documents.
Removal requires confirmation unless `--yes` is explicitly supplied. It does
not recursively delete the configuration directories, follow Device configuration
symlinks or remove external custom configuration files. A selected Device lock
held by a running process prevents purge. Do not start or edit configurations
concurrently with installation or removal. When an installation marker exists,
purge uses its recorded configuration root (including the sibling Device
directory); otherwise it uses the current XDG configuration root. If you move
configuration to another location, manage those files explicitly.

Installation initializes the default inventory only if no saved file exists.
A valid existing receiver inventory keeps its original JSON representation and
is reused without rewriting. An incompatible or invalid saved inventory is not
silently replaced. Select another file using `synqaro --config PATH install
DIRECTORY` if necessary, and use that same option for subsequent GUI and Simquaro
commands. Back up important configuration before changing systems. No automatic
configuration migration is performed. With no association, the registry and
package defaults are empty; a command needing an unavailable model or frontend
reports that limitation. Existing user files are not deleted.

## Package declaration

A control system declares its identity in its own `pyproject.toml`. For example:

```toml
[project]
name = "example-system"
version = "0.1.0"
requires-python = ">=3.12"
dependencies = ["synqaro>=0.1.0,<0.2"]

[tool.synqaro]
name = "example"
initializer = "example_system.registration:initialize"
```

The usual Python build-system and package discovery configuration is also
required. The installer reads this explicit declaration from the local source;
there is no entry-point scanning or automatic discovery. The initializer is a
parameterless callable in the installed package. Use `simquaro.registry.register_model`
with the existing `ModelDefinition`, `simquaro.instances.register_inventory` with
an inventory factory, and `synqaro.control_system.register_frontend` with the
package's frontend directory (if any). See
[Dummy's initializer](../systems/dummy/src/synqaro_dummy/registration.py) for
an actual implementation.

Initialization takes place once per CLI or simulator-worker process, before
application-specific configuration or bootstrap data is decoded. Programmatic
clients that use registered components call `initialize_system()` before creating
model-specific configurations. Initialization must not start processes, contact
hardware, or write persistent configuration. Duplicate registrations and broken
initializers fail explicitly; registration state is restored after an exception.
There is no runtime reload or system switching.

## Checkout development

The development installer installs framework development and test requirements
and the runtime requirements declared by Dummy (when its source is present),
excluding its dependency on the framework distribution. It installs dependencies
only, in `.venv`:

```sh
bash install.sh --dev
.venv/bin/pytest tests
.venv/bin/pytest systems/dummy/tests
.venv/bin/pytest
```

The Dummy test setup explicitly associates the test process and its children
with the checkout system. Framework-only tests need no Dummy sources. For manual
source-based testing outside pytest, an explicit development association file
can be supplied via `SYNQARO_SYSTEM_FILE` outside managed installations. For
example, create a JSON file in a private development directory:

```json
{"name":"dummy","distribution":"synqaro-dummy","initializer":"synqaro_dummy.registration:initialize"}
```

From the repository root, set `SYNQARO_SYSTEM_FILE` to that file and set
`PYTHONPATH=src:systems/dummy/src` when running the checkout modules. Installed
managed environments use their own association and ignore this development
variable. Use temporary inventories and runtime roots when testing.

New Dummy inventories contain both `receiver-a` and `backend-a`. Existing
saved inventories are preserved, including receiver-only inventories. See the
[backend operating guide](../systems/dummy/docs/fictitious_backend_reference.md)
for explicitly adding the backend to an existing inventory. The installed
backend test continues to use a separate inventory and isolated installation.

## Verification

The hardware contract revision and wire behavior are unchanged. The current
receiver frontend is supplied by Dummy; its Python backend remains in Synqaro.
The GUI evaluation and any generalization proposal are now tracked separately in
[#54](https://github.com/marco-buttu/synqaro/issues/54), following the maintainer
decision of 2026-12-04 to defer them from #48. Run the independent
framework suite, Dummy suite, contract validator and generator stale-artifact
check. Real-browser tests require Google Chrome; the full real shell-installer
integration test is opt-in (`SYNQARO_REAL_INSTALL_TEST=1`) and may require
network access for package builds. Do not treat skipped or unrun tests as passed.

### Implementation verification for issue #51

During development, the independent framework suite passed (36 tests), the
Dummy non-browser suite passed (304 tests), and the targeted registration and
installation tests passed (27 tests, one optional real-installation test
skipped). These are separate development runs, not additive counts from one
final run. Local wheel-based installation was also exercised in an isolated
virtual environment: the framework-only inventory was empty, installation of
Dummy registered `receiver-a`, and the installed simulator answered a frequency
request over TCP and shut down after the package source directory was removed.
The contract and frontend files were checked against their original contents.

The combined suite exposed an outdated configuration-path diagnostic and a
Playwright resource leak when Chrome was unavailable. The diagnostic regression
and the four affected receiver-contract tests passed on targeted reruns after
correction. The 18 browser tests still require an installed Google Chrome.
The opt-in full shell-installer integration test was not run during development.
On 2026-11-30 the maintainer reported that the local test suite passed; PR #52
was merged and #51 closed. The exact final counts, skips, browser execution
and opt-in installer test outcome were not provided separately and are not
independently verified here.
