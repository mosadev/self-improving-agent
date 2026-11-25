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
) -> SandboxResult:
    if not isinstance(source, str) or not source or len(source.encode("utf-8")) > 20000:
        raise SandboxError("Source must be 1–20,000 UTF-8 bytes")
    if runner is None:
        runner = subprocess.run
    with tempfile.TemporaryDirectory(prefix="agent-sandbox-") as temp:
        root = Path(temp).resolve()
        path = root / "main.py"
        path.write_text(source, encoding="utf-8")
        # Read-only workspace file is readable to non-root user inside container.
        os.chmod(root, 0o755)
        os.chmod(path, 0o644)
        argv = docker_command(image, root, timeout=timeout)
        try:
            proc = runner(argv, capture_output=True, text=True,
                          timeout=timeout + 3, check=False,
                          env={"PATH": os.defpath})
        except subprocess.TimeoutExpired:
            return SandboxResult(124, "", "container execution exceeded time budget", True)
        except OSError:
            raise SandboxError("Docker unavailable; refusing host execution") from None
        stdout = str(proc.stdout or "")[:8192]
        stderr = str(proc.stderr or "")[:2048]
        return SandboxResult(int(proc.returncode), stdout, stderr, False)
