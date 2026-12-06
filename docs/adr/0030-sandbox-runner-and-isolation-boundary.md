# ADR-0030: Sandbox runner and its isolation boundary

- Status: Accepted
- Date: 2026-12-06

## Context

Agents change code and run tests and scanners on it (SDLC-003). That code is untrusted: it comes from a
repository and from a model. The requirements are:

- ephemeral, non-root runtimes with resource and time limits;
- filesystem isolation and no network by default;
- no privileged containers, no host Docker socket in agent-controlled containers, and no host credentials;
- a restricted environment, controlled dependency installation, cleanup, and retained artifacts.

The brief also warns that containers alone are not a sufficient boundary for public multi-tenant use, and that
the additional production boundary must be documented. ARCHITECTURE §16 left the technology open: rootless
Docker-in-Docker, gVisor, Kata, Firecracker, or Kubernetes Jobs.

## Decision

**A dedicated service owns sandboxes.** `sandbox-runner` (`nexus_sandbox`, database `nexus_sandbox`) is the only
component that creates, changes, or removes sandboxes. Agents reach it through the API with their delegation token:

| Permission | Covers |
|---|---|
| `sandbox:execute` | Create, write, patch, run, delete |
| `repository:read` | Read |

Each sandbox belongs to one workspace. The runner keeps at most one live sandbox per execution: creation returns
201, or 200 with the existing sandbox. The snapshot is the repository version the knowledge engine analyzed,
fetched with the caller's credential.

**Docker through a restricted proxy.** The runner talks to the Docker Engine only through `docker-proxy`
(tecnativa/docker-socket-proxy v0.5.0), which:

- is on an internal network shared only with the runner;
- allows containers, exec, write methods, and ping;
- refuses images, volumes, networks, events, version, info, and swarm.

The proxy's own container is read-only, has no capabilities, and has no-new-privileges. Sandboxes never see the
proxy or the socket.

**Every sandbox container gets the same settings, in one place (`backend.py`):**

- **Image:** `nexus/sandbox-python:local` (Python 3.13, git, and the pinned dependencies of the sample repository;
  pip removed).
- **User and filesystem:** user and group 10001. The root filesystem is read-only; `/workspace` (256 MiB) and
  `/tmp` (64 MiB) are tmpfs, mounted `noexec,nosuid,nodev` by Docker.
- **Network and privileges:** `network_mode=none`, `cap_drop=ALL`, `no-new-privileges`.
- **Process isolation:** `init` as PID 1, private IPC.
- **Limits:** PIDs 256, memory 512 MiB without swap, 1 CPU, open files 1024, no core dumps.
- **Environment:** only PATH, HOME, LANG, and git identity. No mounts from the host.
- **Lifetime:** labels `nexus.sandbox=1`, the sandbox ID, the workspace, and the runner instance. The container's
  command is `sleep <TTL>`, so it ends on its own.

**File and command access through exec only.** With a read-only root, Docker's archive API cannot write to tmpfs.
Every file operation therefore runs a fixed helper program inside the sandbox
(`python -I -S -c <helper> <op> …`):

- It uses argv only, never a shell.
- It opens each path component with `O_NOFOLLOW`, which refuses symlinks, FIFOs, devices, `..`, absolute paths,
  and `.git`.
- The snapshot is streamed through stdin with an exact length.

Commands come from an allowlist:

| Command | Runs |
|---|---|
| `tests` | pytest with JUnit XML, parsed into cases |
| `security_scan` | Bandit JSON, parsed into findings; test folders excluded |
| `diff` | `git diff` against the base commit, using a private index |
| `commit` | A local commit, never pushed |

Every git call disables hooks and fsmonitor. Each command runs under `timeout -k` inside the container, plus an
outer deadline. Output is capped per stream, and leftover processes are killed after the run.

**Dependencies** come only from the image. With no network, nothing can be installed at run time.

**Cleanup and retention.** Run records (exit codes, durations, truncated output, parsed results) and file-change
records (paths, sizes, hashes; no contents) are kept in `nexus_sandbox` and audited. A reaper destroys sandboxes
past their TTL. It also removes orphaned containers, but only those carrying both the sandbox label and this
runner's instance label, after a grace period.

**The additional production boundary.** Containers share the host kernel, and the proxy filters API paths, not
request bodies: a compromised runner could still start a privileged container. This setup is therefore meant for
single-tenant and development use. A public multi-tenant deployment must add one of the following:

- a sandboxed runtime (gVisor `runsc`, or Kata Containers with a micro-VM per sandbox);
- Firecracker micro-VMs;
- a dedicated sandbox host or cluster with no access to platform credentials, and the runner moved off the
  platform's Docker host.

In addition, an egress policy for any future networked sandboxes, and per-tenant quotas.

## Alternatives

- **Mounting the Docker socket into the runner directly:** the full Docker API. The proxy removes images,
  volumes, networks, and system calls.
- **Rootless Docker-in-Docker:** needs a privileged container in the stack.
- **gVisor or Kata now:** not available on Docker Desktop for macOS. They remain the production
  recommendation.
- **Kubernetes Jobs:** the right shape for Phase 11, but not available in the Compose environment.
- **Running agent commands in the runner's own container:** no isolation between tenants, and no resource
  limits per sandbox.

## Consequences

- The isolation properties are tested against real containers: identity, read-only root, no network, no
  capabilities, no-new-privileges, no Docker socket inside, and the memory limit enforced. The real sample's 51
  tests pass inside a sandbox, with 0 Bandit findings.
- A sandbox can tamper with its own `.git`, so a diff is only as trustworthy as the code that ran there. Approval
  of the exact patch (ADR-0032) is the control.

## Trade-offs

- Per-sandbox locks are kept in memory, so run one runner replica per Docker host.
- The proxy's 10-minute inactivity timeout caps commands at 540 seconds in Compose.
- File access through exec is slower than the archive API, but it is the only option that keeps the root
  filesystem read-only.

## Current implementation status

Implemented in Phase 6: `services/sandbox-runner`, `infrastructure/docker/sandbox-python`, and the Compose services
`sandbox-image`, `docker-proxy`, `sandbox-migrate`, and `sandbox-runner`. 111 tests, at 93% coverage, run against
the real Docker daemon. CI runs the same tests on ubuntu runners.
