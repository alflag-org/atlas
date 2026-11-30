# admintools

Deploy this optional Atlas package to manage Atlas hosts. Its first command,
`sync-config`, applies one Git-tracked Atlas configuration to the local host or
its known cluster members.

## Install

From this checkout, deploy the package directory to each participating host.
Preserve the executable bit on `commands/sync-config`. For the default Atlas home:

```sh
install -d /opt/atlas/packages
cp -R packages/admintools /opt/atlas/packages/
atlas shim generate
export PATH="/opt/atlas/shims:$PATH"
```

The native shim uses `python3` (3.11 or later) and the installed `atlas` CLI.
Git is needed on the initiator. Cluster operation also uses the system SSH
client and an SSH login on each peer. Make `python3` and `atlas` available in
the non-interactive login's PATH. Configure each participating `host.id` as
an SSH alias or resolvable hostname and provision trusted SSH host keys.
OpenSSH handles the user, port and jump hosts through its normal configuration.

The operating account must be able to replace the managed config file in its
parent directory and preserve its owner, group and permissions. Cluster queries
run as the local daemon's OS account on each participating host. Grant these
permissions through provisioning. The package never invokes sudo.

## Run

Set the source once in the initiating account's environment. Git credentials
come from its normal credential helper or SSH configuration.

```sh
export SYNC_CONFIG_REPOSITORY=ssh://git@git.example.org/ops/atlas-config.git
sync-config --dry-run
sync-config
sync-config --revision <full-commit-id>
```

| Variable | Value |
| --- | --- |
| `SYNC_CONFIG_REPOSITORY` | Required. Git URL or local repository path. Use an absolute path for invocations from any directory. |
| `SYNC_CONFIG_BRANCH` | Source branch. Defaults to the repository's advertised HEAD. An explicit commit takes precedence. |
| `SYNC_CONFIG_PATH` | Regular file within the commit. Defaults to `config.yml` at the repository root. |

The command resolves one commit and reads its file from a temporary bare Git
repository before updating any host. Peers receive the same bytes on SSH stdin.
They do not need the source repository or its credentials. A retry with
`--revision` requires that the source can still serve that commit.

## Target selection and results

| Local observation | Action |
| --- | --- |
| Standalone, or the daemon reports `uninitialized` or `left` | Update the local host directly. |
| Joined | Read the member list once. Update self locally and each other `alive` member over SSH. |
| `suspect`, `unreachable` or `unknown` member | Report the host as `not-applied` and continue. Exclude `left` members. |
| Cluster configured but the daemon cannot answer | Exit before writing any configuration. |

Cluster is configured for this command if `cluster.yml` exists in the Atlas
configuration directory, the default control socket exists, or
`ATLAS_CLUSTER_SOCKET` is explicitly set. With a nonstandard daemon layout,
set `ATLAS_CLUSTER_SOCKET` in the execution environment even while the daemon
is stopped. A cluster result covers the members known at the start of that run.
A peer which has never been observed locally cannot be counted.

The receiver runs directly from `$ATLAS_HOME/packages/admintools/receive_config.py`
(default home `/opt/atlas`), independently of command discovery. It checks the
local host ID, joined cluster ID and payload checksum before applying. On each
host the command compares the actual Atlas config file (default
`/etc/atlas/config.yml`) under an exclusive directory lock. A matching file is
`unchanged`. For a change, it validates a temporary candidate with the receiving
host's `atlas command list` and atomically replaces the file. An existing regular
file keeps its UID, GID, POSIX mode and Linux extended attributes (including ACLs). A missing file is created with mode 0600.
Symlinks are rejected. Dry runs validate changes and print unified diffs.

Output includes the selected commit and one result for each target. A successful
dry run or complete application exits 0. A failure, unconfirmed SSH result or
unapplied target gives a nonzero exit. Fix the reported host and retry the same
commit. A successful update stays in place if another host fails. The lock
serializes writers on each host. Schedule rollouts of different revisions
sequentially when they target the same cluster.

The package keeps no inventory, run history or applied-revision file. Its scope
is the shared config file. Host identity, cluster credentials, packages, runtime
installation and shim generation remain under their existing owners.
