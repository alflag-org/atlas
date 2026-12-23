Operator reference
==================

Install Atlas as the host-side runtime. Deploy automation packages in its dedicated
package directory or register existing program trees at other paths in host configuration.
Atlas owns runtime links, dependency environments, generated shims, context files, and run records.

Filesystem layout
-----------------

The default layout is:

.. code-block:: text

   /etc/atlas/
   ├── config.yml
   └── host.yml

   /opt/atlas/
   ├── packages/
   ├── runtimes/
   │   ├── python/
   │   └── perl/
   ├── environments/
   │   ├── python/
   │   └── perl/
   ├── shims/
   └── launchers/

   /var/lib/atlas/
   ├── logs/runs.jsonl
   └── runtime-state/

The paths can be redirected for tests with ``ATLAS_HOME``, ``ATLAS_ETC_DIR``,
``ATLAS_VAR_DIR``, ``ATLAS_RUNTIMES_DIR``, ``ATLAS_ENVIRONMENTS_DIR``, ``ATLAS_SHIMS_DIR``,
``ATLAS_LAUNCHERS_DIR``, ``ATLAS_CONFIG_FILE``, and ``ATLAS_HOST_FILE``.

Register programs
-----------------

``config.yml`` contains only runtime selections and local program registrations:

.. code-block:: yaml

   runtime:
     python:
       version: "3.13"
     perl:
       version: "5.40.0"

   programs:
     provisioning:
       root: /srv/provisioning
       runtime:
         type: python
         environment: provisioning
     inventory:
       root: /srv/inventory
       runtime:
         type: perl
         environment: inventory
     image-tool:
       root: /opt/image-tool
       runtime:
         type: native

``root`` must be an absolute path. Python and Perl programs use a named dependency
environment, defaulting to the program name. Environment names are unique within each
language; Python and Perl may use the same name. Native programs run executables directly.
``runtime.version`` on a program overrides its language's host default. If it differs,
Atlas uses the language's version manager instead of the host default executable.

Set ``runtime.python.executable`` or ``runtime.perl.executable`` to an absolute interpreter
path to use an administrator-provisioned installation. Neither the system interpreter nor
a version manager is installed implicitly. The configured version labels an explicit
executable; the executable's actual build identity determines environment compatibility.
The status label ``configured`` is reserved for executable-only selections and cannot be
used as a version name.

Install and update program trees with the program's own packaging or deployment tools.
Atlas uses the local files without managing their versions.

Deploy packages
---------------

Place each complete package at ``/opt/atlas/packages/<name>/``, or below
``$ATLAS_HOME/packages/`` when using an alternate home. The directory supplies
the package name and root. Supply host runtime selections in ``config.yml`` as
usual (an empty mapping ``{}`` is sufficient for native or API-only packages).
Use the normal program name rules, for example ``site-tools``. The deployment
account controls write access to this directory and deploys or removes the trees.

A package that supplies Python commands includes this ``manifest.yml`` at its root:

.. code-block:: yaml

   version: 1
   commands:
     runtime:
       type: python

An API-only package can declare just ``version: 1``. Atlas lists it without
importing its code, exposing executables or requiring a dependency environment.
Install importable libraries into their consumer's environment using the language's
packaging tools. Ordinary dependencies need a manifest only if the host should
discover them as packages.

The :download:`v1 JSON Schema <../src/python/atlas/manifest-v1.schema.json>`
ships with Atlas. The loader accepts one YAML mapping with an integer
``version: 1``. Duplicate keys, unknown keys at any level, unsupported versions
and malformed field values are errors. When present, ``commands`` requires
``runtime.type`` to be ``python``, ``perl``, or ``native``. Python and Perl accept
an optional string ``version`` (quote numeric selectors) and ``environment`` name,
with the same defaults as inline programs. Native accepts only ``type``.
Changes to the accepted fields, types or defaults require a new manifest version.

.. code-block:: console

   $ atlas package list --verbose
   client-lib  /opt/atlas/packages/client-lib  -
   site-tools  /opt/atlas/packages/site-tools  python

``atlas package list`` reads the host configuration and prints discovered package names
in sorted order. Verbose output has three tab-separated fields: name, absolute root,
and declared command runtime (``-`` for none). Listing performs no writes. Invalid
declarations exit 2 with diagnostics on stderr. ``atlas program list`` includes
inline programs and packages with command declarations. Both use the same
checks for duplicate registrations and shared dependency environments.
Commands that write state validate the host configuration and package manifests
before creating Atlas directories.

Only immediate directories with a regular ``manifest.yml`` participate. An
absent packages directory is empty. Atlas rejects symlinks at the packages
directory, its immediate entries and package manifests. Stage new trees outside
the directory. The next invocation observes a placement or removal. Run
``atlas shim generate`` to update the shell commands after the set changes.
Removing a package preserves its dependency environment and run records.

To migrate an inline program, keep its name and runtime settings, coordinate
placement with removal of its entry from ``programs``, and run
``atlas command list --verbose`` and ``atlas check`` after cutover. Registering
the same name in both locations fails. Review source paths in scripts and editable
dependencies when moving the program tree.

Command discovery and shims
---------------------------

Python ``.py`` files and Perl ``.pl`` files below ``program-root/commands`` are commands
for programs of the matching language. They need no executable bit or shebang; Atlas
invokes the selected interpreter directly. Executable files below
``program-root/commands`` and, for native programs, ``program-root/bin`` are native commands.
Path segments use lowercase letters, digits, and hyphens. Nested paths are joined with hyphens.
Atlas rejects symlinks and duplicate command names.

Generate shims after registering or changing a program:

.. code-block:: console

   $ atlas command list --verbose
   $ atlas shim generate
   $ export PATH="/opt/atlas/shims:$PATH"
   $ host-diff web01

Generated shims invoke ``python -m atlas.cli run`` and forward every argument,
including an initial literal ``--``. From the CLI, ``atlas run host-diff -- -- -n`` passes ``--`` and
``-n`` to ``host-diff``. Regenerate existing shims after upgrading to get this behavior.

Generation checks the command catalog and every target path before updating
the first shim. An unreadable command directory, a command name collision, or
a target occupied by a manually managed file leaves existing shims in place.
Atlas recognizes generated files by their shell shebang and exact second-line
marker ``# atlas-shim: generated``.

Runtimes and dependency environments
------------------------------------

These commands use the host's interpreter settings and registered command runtimes. They do not change
program sources, dependency declarations, lock files, or snapshots:

* ``atlas runtime status`` prints language, selected version (or ``configured``), availability,
  Atlas reference path, and resolved executable. It performs no installation or filesystem writes.
  An unavailable interpreter is shown as ``false``; inspection itself still exits zero.
* ``atlas runtime install`` registers the configured defaults and program overrides under
  ``/opt/atlas/runtimes/<language>/<version>/bin/<language>``. Missing interpreters are installed
  by an existing ``pyenv`` or ``plenv``. plenv needs its ``perl-build`` plugin. Explicit
  executables are referenced without invoking a version manager. Atlas never installs the managers.
* ``atlas env create <program>`` creates or validates one program's environment under
  ``/opt/atlas/environments/<language>/<environment>``. Python delegates creation to ``venv``;
  Perl creates a ``local::lib`` installation base. The selected Perl must already provide
  ``local::lib``. No application dependencies or SDK distributions are installed.
* ``atlas env list`` prints program, language, absolute environment path, and ``ready``,
  ``missing``, or ``invalid``. It does not create environments. Use ``atlas check`` to fail a
  health check when an interpreter or environment is unavailable or invalid.
  Once the configuration and manifests load, the check reports independent
  catalog, host, runtime, and environment errors together on stderr.

Creation and installation exit zero on success and print affected paths. Unknown programs,
native programs passed to ``env create``, invalid configuration, missing tools, failed manager
commands, and incompatible environments exit 2 with diagnostics on stderr. Partially completed
runtime installation may leave earlier successful references in place. A newly created dependency
environment is removed on failure; an existing environment is never silently rebuilt.

.. code-block:: console

   $ atlas runtime status
   $ atlas runtime install
   $ atlas env create provisioning
   $ atlas env create inventory
   $ atlas env list

Install Python dependencies explicitly with the program's existing declarations. Include Atlas
when a program imports ``atlas_core``; Atlas does not expose its host site-packages to commands.
For example, from this checkout::

   /opt/atlas/environments/python/provisioning/bin/python -m pip install ./src/python

Then install the application's requirements::

   /opt/atlas/environments/python/provisioning/bin/python -m pip install -r /srv/provisioning/requirements.txt

Perl dependency installation
~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Use the same selected Perl for dependency installation and execution. For an explicit
``/usr/bin/perl`` selection, activate local::lib in the operator's shell::

   eval "$(/usr/bin/perl -Mlocal::lib=/opt/atlas/environments/perl/inventory)"
   /usr/bin/perl /path/to/cpanm --local-lib /opt/atlas/environments/perl/inventory Module::Name

To install the SDK from this checkout::

   cd src/perl
   /usr/bin/perl Makefile.PL INSTALL_BASE=/opt/atlas/environments/perl/inventory
   make test install

Carton can resolve a program's ``cpanfile`` and maintain its ``cpanfile.snapshot``. Invoke Carton
with the selected Perl and explicitly choose Atlas's environment instead of Carton's default
``local/`` directory::

   cd /srv/inventory
   /usr/bin/perl /path/to/carton install --path /opt/atlas/environments/perl/inventory

cpanm, Carton, and the application own dependency installation, upgrades, and snapshots.
Atlas does not invoke them. Install their executables with the selected interpreter and follow
their own setup instructions.

During Perl execution Atlas removes inherited ``PERL5LIB``, ``PERLLIB``, ``PERL5OPT``,
``PERL_LOCAL_LIB_ROOT``, ``PERL_MM_OPT``, and ``PERL_MB_OPT``. It obtains fresh settings from
``local::lib`` and prepends the program's ``lib/`` directory to ``PERL5LIB``. The environment's
``bin/`` and the selected interpreter's directory precede the caller's ``PATH``. Perl expands
version and architecture directories in its module search path. Interpreter-owned site and core
libraries remain visible: local::lib is not a venv or a security sandbox. Program-provided
search paths, startup code, and native libraries remain the program owner's responsibility.

Interpreter consistency
~~~~~~~~~~~~~~~~~~~~~~~

Each environment records the resolved interpreter path and SHA-256 of the executable. Perl also
records its actual version, architecture, and a digest of ``Config::config_sh()``. Before reuse,
``env create``, ``env list``, ``check``, and command execution compare this identity against the
current selection. A changed executable, build configuration, or selection is rejected before
loading environment modules, including XS extensions. This does not protect against concurrent
operator mutations: stop using an environment before modifying its interpreter or dependencies.

Recreate an incompatible environment at the same configured path after stopping its users,
then reinstall dependencies and rebuild XS modules with the selected interpreter. Atlas never
migrates modules, deletes an existing environment automatically, or treats an old environment as
compatible without its identity file. Python command execution preserves the venv interpreter
path and sets ``VIRTUAL_ENV``; it does not resolve that symlink to the base interpreter.

Breaking migration
~~~~~~~~~~~~~~~~~~

The supported CLI is ``atlas env create/list``. ``atlas venv`` is removed. Replace program
runtime fields ``python`` and ``venv`` with ``version`` and ``environment``, respectively.
Install the Python SDK explicitly in each program environment if it imports ``atlas_core``;
the framework no longer injects its own package directory into command module search paths.
Replace ``ATLAS_VENVS_DIR`` with ``ATLAS_ENVIRONMENTS_DIR`` and recreate environments beneath
the language directories; do not copy an old venv or local library tree. Regenerate shims.
Context runtime keys are now ``type``, optional ``version``, and optional absolute
``environment``; use ``ATLAS_RUNTIME_VERSION`` and ``ATLAS_ENVIRONMENT`` for environment fallback.
Update Python consumers of ``ProgramInfo.python_version`` and ``ProgramInfo.venv`` to
``runtime_version`` and ``environment``. Path consumers use ``environments`` instead of ``venvs``
and ``runtime(language, version)`` instead of ``python_runtime(version)``. Replace access to
``python_runtimes`` with ``runtimes / "python"``.

Python distributions now build and install from ``src/python``; the repository root is not a
Python distribution. Perl distributions build and test independently from ``src/perl``.

Execution context
-----------------

``/etc/atlas/host.yml`` identifies only the current host:

.. code-block:: yaml

   version: 1
   host:
     id: control01
     role: control
     site: kanagawa01

During execution Atlas writes a short-lived JSON document and sets ``ATLAS_CONTEXT_FILE``. The
document contains the host, standard paths, program, command, working directory, and
``run_id``, ``parent_run_id``, and ``operation_id``. The same identifiers are available as
environment variables. Python code can call ``atlas_core.get_context()`` and Perl code can call
``Atlas::Context->current``. Install the respective SDK in the application environment.
Other languages can parse the JSON file directly.

The diagnostic command does not require a registered program:

.. code-block:: console

   $ atlas context
   $ atlas status
   $ atlas check

.. _application-logging-operations:

Application diagnostics
-----------------------

Python applications can use :ref:`application-logging-api` for diagnostics in
both stderr and a shared file. The default layout is flat::

   /var/log/atlas/
   ├── atlas.log
   ├── hermes.log
   └── ares.log

Only records explicitly sent through the common logger reach these files.
Command results and JSON data may still use stdout; raw stdout/stderr and
subprocess output are not captured. ``/var/lib/atlas/logs/runs.jsonl`` remains
the separate completed-command metadata log described below.

The destination is selected once per logger namespace, in this order:

1. An absolute ``configure_logging(path=...)`` path.
2. ``/var/log/atlas/<program>.log``, using ``ATLAS_PROGRAM_NAME`` or, when absent,
   the program name from an available execution context.
3. ``/var/log/atlas/<namespace>.log``, using the logger's first name component.

For example, ``hermes.dns`` and ``hermes.worker`` share ``hermes.log`` outside
Atlas, but use ``provisioning.log`` under ``ATLAS_PROGRAM_NAME=provisioning``.
Logger names are not rewritten. Program names used in filenames must match
``[A-Za-z0-9_][A-Za-z0-9_.-]*`` and must not contain ``..``; unsafe names raise
``ValueError`` unless an explicit path is supplied.

Set the initial level through the environment or application API::

   ATLAS_LOG_LEVEL=DEBUG atlas run dns-check

The environment is read at namespace initialization, not on every record. A
running application can change standard Logger levels through Python; Atlas
adds no level-control CLI, signal handler, IPC, or configuration watcher.

File provisioning and permissions
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Provision parent directories through host configuration management. The library
never creates them, changes users, installs ACLs, or changes existing file
ownership or modes. When permitted, it creates the log file on first output
with mode at most ``0640``, further restricted by the process umask. Existing
files are opened for append without truncation. Symlinks in the file or any
parent component and non-regular destinations are rejected, including on reopen.

A root-owned ``/var/log/atlas`` with mode ``0755`` does not let an ordinary
application account create files. Choose a host policy: pre-create each file
owned by its application account, give a designated operational account control
of the log directory, or configure an absolute path in another writable area.
Atlas prescribes no production owner, shared group, ACL, or directory mode for
this flat layout. Account separation and provisioning remain operator decisions.

File failures and rotation
~~~~~~~~~~~~~~~~~~~~~~~~~~

A missing directory, denied access, unsafe destination, or file I/O failure emits
a diagnostic directly to stderr. Application execution and ordinary stderr logs
continue; file failure does not change the command exit status. The warning is
suppressed while the same file remains unavailable. Each subsequent enabled
record retries; successful output clears the failure, so a later outage can
warn again. Failed records are not buffered, replayed, or saved elsewhere.
Partial writes may leave an incomplete record after an I/O failure.

Use host-managed ``logrotate`` or equivalent for rename/create rotation. The
next record detects a different device/inode and safely opens the current path.
If the replacement has not been created, Atlas tries to create it with the same
permission rules; otherwise it warns and retries. Provision rotation ownership
and modes so the application can append to the replacement. Rotation may use
names such as ``hermes.log-20261101`` and compress older generations. Schedule,
size thresholds, compression, naming, and retention are host policy; Atlas
implements none of them.

Multiple processes may append to one file, but strict ordering and completeness
are not guaranteed. These files are not a transactional audit trail. Keep secrets
out of messages and tracebacks; there is no automatic redaction guarantee.

Standalone daemons use the same API and file rules. When systemd starts a daemon,
its journal may also collect stderr; ``atlas daemon logs`` continues to read that
journal. File retention and journald retention are separately managed by the host.

Run records
-----------

Each spawned command appends one JSON object to ``/var/lib/atlas/logs/runs.jsonl``. It records the
UTC timestamp, host id, user, program, command, run identifiers, working directory, duration, and
exit status. Stdout and stderr are not copied into this log.

The executor preserves the child exit status, returns ``124`` for a timeout, and maps a signal
termination to ``128 + signal``. The child is launched with the caller's working directory and
with an exact argument vector; shell interpretation is not used.

Each execution requires Linux with ``/dev/shm`` mounted as tmpfs. Atlas creates
an owner-only directory there and exposes its path as ``ATLAS_RUN_TEMP_DIR``.
Programs can obtain it through ``atlas_core.execution.get_run_directory()``.
Keep subprocesses in the inherited process group when using this storage; do
not start a new session or leave background work running beyond the command.
Nested Atlas executions receive separate subdirectories within the same execution
tree. Atlas registers their process groups before starting command code and
serializes registration with subtree shutdown.

On completion, timeout, SIGINT or SIGTERM, Atlas stops the command's process
group and registered nested groups, including descendants left by an exited
group leader. The outer supervisor deletes the execution tree's directories
after stopping those groups. SIGINT and SIGTERM are forwarded without changing
the signal, with SIGKILL escalation after the grace period. Run records are
written after shutdown. SIGKILL of the Atlas supervisor or host
failure cannot run cleanup. Clear abandoned volatile files before reusing a
recovered host. Disable swap or use encrypted swap for secret-bearing storage.

External secrets
----------------

Programs can retrieve required secrets through ``atlas_core.secrets``. A logical
name has the form ``system.purpose[.detail]``, for example
``mysql.backup.password``. Programs declare these names; the Atlas host owns the
mapping to external identifiers. Values remain in the retrieving process, and
successful reads are cached only for the lifetime of that provider instance.
Create a new instance for each execution to observe subsequent secret updates.

The Bitwarden adapter uses the official Secrets Manager Python SDK.
Install the optional dependencies in every interpreter that retrieves secrets,
including a program's dedicated virtual environment::

    python -m pip install 'atlas[secrets]'

The SDK requires a supported platform wheel. Atlas's core installation does not
require it. ``SecretProvider`` exposes only ``get`` and ``get_many``; provider
configuration, authentication and backend identifiers stay behind the adapter.
Atlas does not modify the secret store or persist resolved values.

Host setup
~~~~~~~~~~

In Bitwarden Secrets Manager Cloud, create a project and a machine account with
read permission on that project. Create an access token for that account. Keep
administrative recovery access outside the infrastructure being rebuilt. Do not
use a production access token in CI.

Place the access token in ``/etc/atlas/credentials/secret-provider`` without
printing it or putting it in shell arguments. The regular file must belong to
the user executing the program, have mode ``0600`` and a single hard link, and
have no symlink components. Each execution account needs its own securely
provisioned credential. Atlas does not change users or grant access.

Create ``/etc/atlas/secrets.yml`` with identifiers, never values:

.. code-block:: yaml

    provider: bitwarden
    config:
      region: us
      credential_file: /etc/atlas/credentials/secret-provider
      project_id: 00000000-0000-4000-8000-000000000001
    mappings:
      mysql.backup.password:
        secret_id: 00000000-0000-4000-8000-000000000002

Replace these example UUIDs with the project's and secret's identifiers. The
``region`` is ``us`` or ``eu``. Responses must belong to the configured project.
Duplicate YAML keys, unsupported providers, malformed mappings, missing values,
empty values and retrieval errors fail closed. Configuration errors are distinct
from retrieval errors. A missing SDK is a local configuration error. Provider
error bodies are not included in diagnostics.
The adapter never requests an SDK state file.

``ATLAS_ETC_DIR`` selects a different Atlas configuration directory, as it does
for other Atlas configuration files. Keep this host configuration outside the
Provisioning repository. The bootstrap credential is separate from this mapping
and must not be backed up into Git.

Check the names needed by an execution without displaying their values::

    atlas secret check mysql.backup.password

The command reports the available count and returns zero only if every requested
name resolves. Failure returns status 2. There is no value-printing command.
An empty request is not an authentication check and is rejected by the CLI.

.. _github-app-installation-tokens:

GitHub App installation tokens
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

To read a private release on GitHub.com, install a GitHub App with read-only
Contents permission on the target repository. Store its PEM private key in
the configured Bitwarden project. Add a mapping under ``mappings`` in
``secrets.yml`` with the client ID, installation ID, numeric repository ID
and a reference to the key. For example::

    github.example.release:
      github_app:
        client_id: "example-client-id"
        installation_id: 123
        repository_id: 456
        private_key:
          secret_id: 00000000-0000-4000-8000-000000000003

The nested ``private_key`` uses the provider's usual mapping format. Do not
add a separate logical name for the raw key. Atlas signs the app assertion
in memory and requests an `installation access token
<https://docs.github.com/en/rest/apps/apps#create-an-installation-access-token-for-an-app>`_
for that repository with ``contents: read``. Only the installation token is
returned for this name.

``atlas secret check github.example.release`` issues a real token and reports
only availability. GitHub normally expires the token after one hour. The
provider reuses it within a run and requests a replacement on the next read
within one minute of expiry. A failed refresh stops the read.

Program integration
~~~~~~~~~~~~~~~~~~~

.. code-block:: python

    from atlas_core.secrets import load_provider

    provider = load_provider()
    values = provider.get_many(["mysql.backup.password"])

Resolve the complete required set before starting operations. Do not log values,
returned dictionaries, or local variables containing them. Program output is
outside Atlas's run-record redaction boundary. Consumers must protect all output
channels and use Ansible's ``no_log: true`` for tasks that expose secrets.
The public Python API returns strings; it is not a sandbox for trusted programs.
Tests can supply any object implementing ``get`` and ``get_many`` without loading
the SDK or connecting to a service.

To add a secret, create it in the external project, add its logical-name mapping
on the Atlas host, and declare the logical name in the consuming program. To
rotate a value, update the external secret and coordinate the corresponding
service credential change. A new program execution retrieves the updated value;
Atlas does not rotate the target service credential itself.

Recovery and manual acceptance
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Use a dedicated test project and synthetic values for this acceptance procedure.
Do not copy an existing control host's disk, snapshot, secret cache, or credential
file into the test host.

1. Provision a new Linux control host and install Atlas and its optional secrets
   dependency. Register a clean checkout of the automation program and prepare
   its interpreter and Ansible dependencies.
2. Sign in to Bitwarden using recovery access held outside Proxmox. Issue a new
   access token for the read-only machine account and securely place it in the
   new host's owner-only credential file.
3. Restore the non-secret Atlas configuration and logical-name mappings from
   their independent backup. Restore host identity and program registration.
4. Run ``atlas secret check`` with every name required by the test execution.
5. Start the program against a disposable local Ansible target and verify the
   expected result without displaying the injected value.
6. Change a synthetic value in Bitwarden, start a new execution, and verify it
   observes the change. Revoke the test token and verify a subsequent execution
   fails before Ansible starts. Confirm that logs and persistent directories
   contain neither synthetic values nor the bootstrap token.

A mocked-provider test does not prove this external recovery procedure. Record
live acceptance evidence separately from repository test results. Existing
secret copies must remain recoverable until external storage and recovery have
been verified; remove superseded local or Ansible Vault copies after that check.
A credential committed in plaintext requires rotation, even if removed from HEAD.
History rewriting requires a separately agreed scope.

Changing providers
~~~~~~~~~~~~~~~~~~

Implement the same retrieval contract in another adapter, then migrate data using
that provider's supported tools. Maintain a controlled correspondence between
each logical name, the old identifier, and the new identifier. Keep exported
values out of Git, command output, and persistent plaintext staging files.
Verify destination values and recovery with a test execution before switching
host configuration and retiring old access. Only the adapter, host configuration,
mappings and bootstrap credential change; program declarations and Ansible roles
retain their logical names. Atlas does not currently ship other adapters.

Official setup details are available in the `SDK documentation
<https://bitwarden.com/help/secrets-manager-sdk/>`_ and `machine account guidance
<https://bitwarden.com/help/machine-accounts/>`_.

.. _daemon-environment:

Standalone daemon environment
-----------------------------

Install Atlas in the daemon's Python environment and run its executable or
module directly. See :doc:`api` for the lifecycle API and ``sampled`` example.

The SDK selects state and runtime directories separately:

.. list-table:: Daemon directories
   :header-rows: 1

   * - Purpose
     - Service-manager override
     - Standalone default
   * - Persistent state
     - ``STATE_DIRECTORY``
     - ``$XDG_STATE_HOME/atlas/<name>`` or ``~/.local/state/atlas/<name>``
   * - Runtime files and sockets
     - ``RUNTIME_DIRECTORY``
     - ``$XDG_RUNTIME_DIR/atlas/<name>`` or a random private temporary directory

Set ``name`` when calling ``run()``; it defaults to ``daemon``. Names start with
a lowercase letter and contain lowercase letters, digits, and single separating
hyphens. Use different names or explicit directories for separate instances.
The SDK does not lock instances against concurrent starts.

Each manager override accepts one absolute path, not a colon-separated list.
All directory paths must be absolute, with no parent traversal or symlink
components. Missing directories are created with mode ``0700``. The selected
directories and any XDG runtime base must belong to the caller and have mode ``0700``. Existing permissions are left
unchanged. Invalid paths, ownership, permissions, or filesystem access fail startup.
Empty XDG variables use defaults; empty manager overrides are errors.

State and explicitly selected runtime directories remain after exit. The temporary
runtime fallback is removed when ``run()`` exits. SIGKILL or host failure can leave
temporary files behind. Read the path from ``ctx.runtime_dir``; it changes
between starts.
The fallback may be disk-backed, so do not store secrets there.

For systemd, start the executable directly and set directory modes to ``0700``.
Use ``Type=notify`` and ``NotifyAccess=main`` to wait for readiness. ``ctx.ready()``
sends ``READY=1`` to ``NOTIFY_SOCKET``, which accepts a filesystem path or a Linux
abstract socket address. Without that variable, readiness is recorded locally.
An invalid or unavailable socket raises an error; sending a datagram does not
confirm that the manager accepted it. Readiness reports initialization, not ongoing
health. The SDK provides no health check or watchdog.

The daemon runs as the invoking user. Provision directory ownership and service
permissions for that account; the SDK does not change users.

Managing host daemons
---------------------

An operator declares each service in ``/etc/atlas/daemons.d/<name>.yml``.
``ATLAS_ETC_DIR`` changes this configuration root. Provision the application,
its OS account, and its working directory before installing the service::

    schema: atlas.daemon-instance/v1
    name: sampled
    executable: /opt/sampled/bin/sampled
    arguments: []
    user: sample
    working_directory: /var/lib/sample
    environment_files: []
    restart: on-failure
    restart_delay_seconds: 5
    startup_timeout_seconds: 30
    stop_timeout_seconds: 30
    notify: true

The filename and ``name`` must agree. Names start with a lowercase letter and
contain at most 63 lowercase letters, digits, underscores, or hyphens. Paths
are absolute. Configuration and environment files must be regular files owned
by root or the caller, without group or other write access. Their directory
components must also be owner controlled; symlinks are rejected. Executables
may be native programs or installed Python entry points. No application code
is imported during management.

``restart`` accepts ``no`` (quote it in YAML), ``on-failure``, or ``always``.
Timeouts and restart delays must be positive and finite. Set ``notify: false``
for applications that do not send systemd readiness notifications; these use
``Type=exec``. Unknown fields and invalid types are rejected.

Inspect, install, and start are separate operations::

    atlas daemon list
    atlas daemon inspect sampled --json
    atlas daemon validate sampled
    atlas daemon install sampled
    atlas daemon enable sampled
    atlas daemon start sampled
    atlas daemon status sampled --json
    atlas daemon logs sampled --since today

``install`` atomically writes ``atlas-daemon-sampled.service`` in
``/etc/systemd/system`` and reloads systemd. It restores the previous unit if
reload fails. It does not enable or start the service, and will not overwrite
an unmanaged unit. The system manager runs the executable directly as the
configured user, with private state and runtime directories at
``/var/lib/atlas/sampled`` and ``/run/atlas/sampled``. Arguments are literal;
systemd variable and specifier expansion is escaped. See the upstream
`command-line rules <https://www.freedesktop.org/software/systemd/man/latest/systemd.service.html#Command%20lines>`_.

Use ``stop``, ``restart``, and ``disable`` explicitly. ``remove`` refuses an
active or enabled unit, removes only the managed unit, and retains application
state. Calls use the caller's OS authorization without ``sudo`` or an
interactive privilege prompt. ``status`` and ``stop`` still work when the
configured executable has disappeared.

Status JSON uses ``atlas.daemon-status/v1``. ``active`` and ``enabled`` retain
systemd's state strings; ``installed`` reports a loaded unit. ``ready`` is a
boolean for notify services and ``null`` when readiness is unsupported.
``health`` is ``unknown``: running is not evidence of application health.
``inspect --json`` returns the instance schema. Failures exit 2; JSON diagnostics
use ``atlas.daemon-error/v1`` with ``invalid_configuration`` or
``operation_failed``. ``logs`` returns journalctl's exit code.

Application output and service events stay in journald. Successful operator
requests also emit ``atlas.daemon-event/v1`` records through syslog with the
instance, action, and caller UID. No daemon is recorded as a permanent entry
in the completed-command run log.

Cluster membership
------------------

Cluster shares host information between equal ``atlasd`` peers. UDP probes and
gossip disseminate observations; periodic bidirectional TCP exchanges reconcile
membership after lost packets and partitions. No initial host has special
privileges, and no operation requires a majority. Applications own target
selection, execution, locks, retries, and results. Cluster does not execute
commands, check application health, or supervise other services.

Setup and local control
~~~~~~~~~~~~~~~~~~~~~~~

Install ``atlas[cluster]`` in the interpreter that runs ``atlasd``. The extra
provides cryptography for the daemon; normal Atlas commands and the public
Cluster client do not import it. Provision a unique ``host.id`` in
``/etc/atlas/host.yml`` (or ``ATLAS_HOST_FILE``) on each host. Role and site come
from that profile; labels come from Cluster configuration.

Create ``/etc/atlas/cluster.yml`` with strict YAML (duplicate and unknown keys
are rejected)::

    bind: "192.0.2.10:7947"
    advertise: "atlas-a.example.test:7947"
    credentials_file: "/etc/atlas/cluster/credentials.json"
    seeds:
      - "atlas-b.example.test:7947"
    labels:
      environment: lab

``bind`` is an explicit local IP. ``advertise`` is the peer endpoint, reachable
from every other peer. TCP and UDP use the same configured port; a collision
fails startup. 7947 is a project default, not an official allocation. Endpoints
accept FQDN, IPv4, and IPv6. Use brackets for IPv6 with a port, for example
``[2001:db8::10]:7947``; bare IPv6 is a literal with the default port. SSH users,
SSH aliases, URL schemes, scoped IPv6, and wildcard advertise addresses are not
supported. DNS names are retained and resolved again on each attempt. Each TCP
address candidate gets a bounded share of the exchange deadline.

Provision the credential parent directory and daemon state/runtime directories
for the intended OS account; Atlas never grants privileges or switches users.
The first initialization creates the credential file exclusively with mode 0600.
An existing file is never overwritten. Start the daemon in the foreground::

    # Direct launch: use stable, private runtime/state directories prepared by the operator.
    export STATE_DIRECTORY=/var/lib/atlas/cluster
    export RUNTIME_DIRECTORY=/run/atlas/cluster
    export ATLAS_CLUSTER_SOCKET=/run/atlas/cluster/control.sock
    atlasd --config /etc/atlas/cluster.yml

The directories must have mode 0700 and belong to the daemon account. Without
service-manager directory variables, the Daemon SDK uses its documented XDG
state/runtime behavior. Its random temporary-runtime fallback requires an
explicit socket path in clients; use a stable runtime directory for operation.
The Cluster client default remains ``/run/atlas/cluster/control.sock`` even when
``XDG_RUNTIME_DIR`` is set.
An uninitialized daemon only accepts local initialization/join and does not
create a Cluster automatically. In another terminal, as that account::

    atlas cluster init --name homelab

Securely distribute the resulting credential file to the configured path on
other hosts, retaining owner-only access, before joining them::

    atlas cluster join atlas-a.example.test atlas-b.example.test
    atlas cluster members
    atlas cluster status
    atlas cluster leave

CLI operations connect only to the local Unix socket; they never start atlasd.
Use ``atlas cluster --socket /absolute/control.sock ...`` or
``ATLAS_CLUSTER_SOCKET`` to explicitly select another socket. The command-line
option takes precedence over the environment variable.
Results are JSON on stdout; errors use ``atlas.cluster-error/v2`` on stderr and
exit 2. Ordinary Atlas execution works without Cluster configuration or atlasd.
Join tries multiple seeds within a ten-second total deadline and succeeds only
after saving membership and completing an authenticated exchange. It does not
promise propagation to all peers or inbound UDP connectivity. Known local
endpoints are excluded from synchronization candidates, and authenticated node
IDs reject self-connections through address aliases. Self-communication never
updates the last peer contact or counts as acknowledged leave propagation.
A failed request may already have saved membership; inspect local status before retrying.

For systemd operation, use the existing ``atlas daemon`` declaration mechanism
with instance name ``cluster``, an absolute ``atlasd`` executable, and arguments
``["--config", "/etc/atlas/cluster.yml"]``. The generated unit supplies
``/var/lib/atlas/cluster`` and ``/run/atlas/cluster`` with private permissions.
Use an explicitly provisioned OS user and working directory. The generic daemon
manager remains responsible only for the declared process, not Cluster policy.

Lifecycle and observations
~~~~~~~~~~~~~~~~~~~~~~~~~~

SIGTERM/SIGINT stop the service without leaving. Restart advances the local
incarnation before publication and reconnects using configured seeds, saved seed
names, and known peers, including unreachable peers. No reachable seed is needed
to retain existing membership. Changes to the host profile, labels, or advertise
endpoint take effect on restart and propagate with the new incarnation.

``leave`` saves the local leave intent and a new tombstone before attempting
bounded propagation. ``propagated_to_peer=false`` means local leave completed
without an acknowledged peer exchange. Restart alone does not rejoin; explicitly
``join`` to publish an incarnation above the observed tombstone. Other peers can
still fetch the tombstone through TCP synchronization. There is no forced removal
or permanent revocation of a shared-key holder.

Records merge by incarnation, then by ``alive < suspect < unreachable < left``.
Conflicting metadata at the same ID/incarnation is rejected. A running owner
refutes suspect/unreachable with a durably increased incarnation. Old acks and
old alive gossip never roll back suspicion or leave. Restored alive peers are
reported as local ``unknown`` until a correlated UDP probe confirms them.

Probes run every two seconds with one-second direct and indirect waits, up to
three helpers, and a ten-second suspicion grace. Repeated suspicion does not
extend that grace. Gossip runs every half second to up to three peers; TCP sync
tries a rotating reconnect candidate every ten seconds. DNS/send failures do not
delete records. CPU stalls or network delay can cause false suspicions. These
are conservative failure-detection heuristics, not proof of a crash or liveness.
TCP reachability alone does not count as a successful UDP probe.

Members are local observations with a retrieval timestamp, not globally fresh
inventory. Status reports only local membership and the last peer communication
in this boot. Membership status gives no execution authorization or resource
ownership. A healthy Unix socket says nothing about remote application health.

Security, limits, and recovery
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Restrict both TCP and UDP to the management network in the host/network firewall.
Every peer must be mutually reachable. NAT traversal, proxies, mDNS, DNS SRV,
automatic interface selection, and multiple Clusters per daemon are unsupported.

Credentials contain a random Cluster ID and a 256-bit shared key. AES-GCM protects
both transports; version, Cluster ID, and message type are authenticated. Every
envelope uses an independent 256-bit OS-random nonce, with negligible collision
probability across senders and restarts. TCP uses a fresh server challenge and
request ID; UDP acks match a pending random probe ID and target incarnation.
Old gossip may be replayed but is merged monotonically, never counted as fresh
communication. Encryption alone does not establish freshness or node identity.
All key holders and the executing OS account are trusted. Metadata is descriptive,
not authentication evidence. A compromised participant is outside this boundary.

The daemon accepts at most 16 concurrent TCP exchanges, each with a three-second
deadline and a 1 MiB frame limit. UDP datagrams are at most 1,200 bytes, with a
256-packet receive queue and at most 16 indirect-probe tasks. Incoming gossip
uses a separate 256-record queue so waiting for storage does not block ping/ack
handling. Gossip arriving when that queue is full is dropped; TCP synchronization
repairs missed updates. Each member record is at most 700 JSON bytes, including
at most 16 labels. The outgoing gossip queue holds only the latest changed record
per ID. Larger exchanges use TCP, with at most 256 records including tombstones. There is no fragmentation, automatic tombstone
GC, or silently truncated snapshot. Capacity exhaustion requires an explicit
operator decision to reconfigure; leave does not recover a record slot.

State is an owner-only ``membership.json`` under the Daemon SDK state directory.
A local process lock prevents two daemons from sharing it. Writes fsync the
file and parent directory around atomic replacement. Writes run off the network
event loop. Membership transitions are serialized from reading the current state
through durable storage and publication; readers see only the last committed
state while a write is pending. Storage failure blocks further publication;
repair storage and restart. State contains membership, latest records/tombstones,
local incarnation/leave intent, credential fingerprint, and seed names. It
contains neither execution output nor probe history.

An in-flight write finishes before cancellation releases the update lock, even
when a request times out or shutdown starts. A timed-out init, join, or leave can
therefore still commit locally. Query local status and members before retrying;
a pending write may initially leave the previous committed state visible.
Shutdown retains the state lock until the storage worker finishes, including
after the SDK cancels tasks at its shutdown deadline. Waiting for that worker
can exceed the deadline; the service manager owns hard termination if storage
remains stuck. SIGKILL or host failure cannot guarantee
completion.

Stop the daemon before backing up state. Reuse the directory only for the same
host identity and credential. Do not clone one host's ID/state onto simultaneously
running hosts. Do not restore old snapshots while another copy is active; old
incarnations can collide with already distributed records. Corrupt or mismatched
state is rejected, not reset. Credential mismatch also rejects startup. Key
changes require a planned stop and explicit reconfiguration of all peers; there
is no online rotation or key distribution protocol.

Migration from SSH Registry
~~~~~~~~~~~~~~~~~~~~~~~~~~~

The SSH Registry, ``_registry``, ``--via``, ``user@host``, ``--cached``,
``--directory``, ``join --abort``, ``leave --member``, revision/registration cache,
and the old SDK are removed. Existing external callers must adopt the local IPC
API in :doc:`api`; the old ``address``, ``stale``, and ``registry_reachable`` fields
have no aliases. Reconfigure every host with endpoints, credentials, and atlasd.

Old ``atlas.membership/v1`` state is rejected with
``legacy_state_requires_reconfiguration``. Stop the old tooling and explicitly
archive its state before preparing an empty state directory. Atlas does not
migrate, overwrite, or delete old membership automatically.
