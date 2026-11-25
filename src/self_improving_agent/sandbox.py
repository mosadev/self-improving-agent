"""Fail-closed OCI/Docker execution boundary for untrusted Python snippets.

Requires a separately installed Docker daemon and a pre-pulled, digest-pinned
image. Never executes submitted Python on the host. Production deployments
need additional isolation assessment (rootless daemon/VM and supply-chain policy).
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
import os
import re
import subprocess
import tempfile
from typing import Callable
import json


class SandboxError(ValueError):
    pass


_IMAGE = re.compile(r"^[a-zA-Z0-9._/-]+(?:[:][a-zA-Z0-9._-]+)?@sha256:[a-f0-9]{64}$")


@dataclass(frozen=True)
class SandboxResult:
    exit_code: int
    stdout: str
    stderr: str
    timed_out: bool
    isolation: str = "docker-restricted"


def _docker_env() -> dict[str, str]:
    """Minimal local-Docker environment (never pass LLM credentials)."""
    env = {"PATH": os.defpath, "HOME": str(Path.home())}
    socket = os.getenv("DOCKER_HOST", "")
    runtime = os.getenv("XDG_RUNTIME_DIR", "")
    if socket and not re.fullmatch(r"unix:///run/user/[0-9]+/docker\.sock", socket):
        raise SandboxError("Only a local rootless Unix Docker socket is allowed")
    if runtime and not re.fullmatch(r"/run/user/[0-9]+", runtime):
        raise SandboxError("Invalid XDG_RUNTIME_DIR")
    if socket:
        env["DOCKER_HOST"] = socket
    if runtime:
        env["XDG_RUNTIME_DIR"] = runtime
    return env


def docker_command(image: str, workspace: Path, *, timeout: int = 10) -> list[str]:
    if not isinstance(image, str) or not _IMAGE.fullmatch(image):
        raise SandboxError("Docker image must be pinned by sha256 digest")
    if type(timeout) is not int or not 1 <= timeout <= 30:
        raise SandboxError("Sandbox timeout must be 1 to 30 seconds")
    if not workspace.is_absolute():
        raise SandboxError("Workspace path must be absolute")
    return [
        "docker", "run", "--rm", "--pull", "never",
        "--network", "none", "--read-only", "--user", "65534:65534",
        "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
        "--pids-limit", "32", "--memory", "256m", "--memory-swap", "256m",
        "--cpus", "0.5", "--ulimit", "nofile=64:64", "--ulimit", "fsize=1048576:1048576",
        "--tmpfs", "/tmp:rw,nosuid,noexec,size=16m,mode=1777",
        "--mount", f"type=bind,src={workspace},dst=/workspace,readonly",
        "--workdir", "/workspace", "--env", "PYTHONDONTWRITEBYTECODE=1",
        "--env", "PYTHONNOUSERSITE=1",
        image, "python", "-I", "-B", "/workspace/main.py",
    ]


def execute_python(
    source: str, *, image: str, timeout: int = 10,
    runner: Callable | None = None,
    require_rootless: bool = True,
) -> SandboxResult:
    if not isinstance(source, str) or not source or len(source.encode("utf-8")) > 20000:
        raise SandboxError("Source must be 1–20,000 UTF-8 bytes")
    if runner is None:
        runner = subprocess.run
        if require_rootless:
            try:
                check = subprocess.run(
                    ["docker", "info", "--format", "{{json .SecurityOptions}}"],
                    capture_output=True, text=True, timeout=5, check=True,
                    env=_docker_env())
                options = json.loads(check.stdout)
                if not isinstance(options, list) or not any(
                    "rootless" in str(item).lower() for item in options
                ):
                    raise SandboxError("Rootless Docker daemon required")
                # Rootless mode without usable cgroups silently ignores key
                # resource limits. Reject such hosts rather than accepting an
                # ineffective memory/PID budget.
                cgroup = subprocess.run(
                    ["docker", "info", "--format", "{{.CgroupDriver}}"],
                    capture_output=True, text=True, timeout=5, check=True,
                    env=_docker_env())
                if cgroup.stdout.strip().lower() in ("", "none"):
                    raise SandboxError("Rootless Docker requires cgroup resource enforcement")
            except SandboxError:
                raise
            except (OSError, subprocess.TimeoutExpired, subprocess.CalledProcessError,
                    ValueError, TypeError):
                raise SandboxError("Cannot verify rootless Docker daemon") from None
    with tempfile.TemporaryDirectory(prefix="agent-sandbox-") as temp:
        root = Path(temp).resolve()
        path = root / "main.py"
        path.write_text(source, encoding="utf-8")
        # Read-only workspace file is readable to non-root user inside container.
        os.chmod(root, 0o755)
        os.chmod(path, 0o644)
        argv = docker_command(image, root, timeout=timeout)
        cid = root / 'container.cid'
        argv[2:2] = ['--cidfile', str(cid)]
        try:
            if runner is subprocess.run:
                # Fail closed on non-Linux rather than silently removing the
                # Docker client's host-side stdout/stderr limits.
                import sys
                if sys.platform != "linux":
                    raise SandboxError("Sandbox output limits require Linux")
                import resource
                def limit_output():
                    resource.setrlimit(resource.RLIMIT_FSIZE, (65536, 65536))
                with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
                    proc = subprocess.run(
                        argv, stdout=out, stderr=err,
                        stdin=subprocess.DEVNULL, timeout=timeout + 3,
                        check=False, preexec_fn=limit_output, env=_docker_env())
                    out.seek(0)
                    err.seek(0)
                    stdout = out.read(8193).decode("utf-8", "replace")
                    stderr = err.read(2049).decode("utf-8", "replace")
                    proc.stdout, proc.stderr = stdout, stderr
            else:
                # Test doubles only. Never route untrusted production calls
                # through the uncapped branch.
                proc = runner(argv, capture_output=True, text=True,
                              timeout=timeout + 3, check=False,
                              env=_docker_env())
        except subprocess.TimeoutExpired:
            if runner is subprocess.run and cid.exists():
                identifier = cid.read_text().strip()
                if re.fullmatch(r"[a-f0-9]{12,64}", identifier):
                    try:
                        subprocess.run(["docker", "rm", "-f", identifier],
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                       env=_docker_env(), timeout=5, check=False)
                    except (OSError, subprocess.TimeoutExpired):
                        pass
            return SandboxResult(124, "", "container execution exceeded time budget", True)
        except OSError:
            raise SandboxError("Docker unavailable; refusing host execution") from None
        stdout = str(proc.stdout or "")[:8192]
        stderr = str(proc.stderr or "")[:2048]
        if runner is subprocess.run and cid.exists() and proc.returncode != 0:
            identifier = cid.read_text().strip()
            if re.fullmatch(r"[a-f0-9]{12,64}", identifier):
                try:
                    subprocess.run(["docker", "rm", "-f", identifier],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   env=_docker_env(), timeout=5, check=False)
                except (OSError, subprocess.TimeoutExpired):
                    pass
        return SandboxResult(int(proc.returncode), stdout, stderr, False)
