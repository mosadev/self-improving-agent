"""Security checks and reproducible running-container probes.

Probes test observed isolation properties; they are NOT a container-escape audit.
"""
from __future__ import annotations

from dataclasses import asdict
import json
import subprocess
from pathlib import Path

from .sandbox import SandboxError, execute_python

PROBES = {
    "non_root": "import os; print('PASS' if os.geteuid() != 0 else 'FAIL')",
    "no_network": """import socket
s=socket.socket()
s.settimeout(1)
try:
 s.connect(('1.1.1.1', 53))
 print('FAIL')
except OSError:
 print('PASS')
finally:
 s.close()
""",
    "read_only_rootfs": """from pathlib import Path
try:
 Path('/root/should-not-create').write_text('bad')
 print('FAIL')
except (OSError, PermissionError):
 print('PASS')
""",
    "read_only_workspace": """from pathlib import Path
try:
 Path('/workspace/main.py').write_text('bad')
 print('FAIL')
except (OSError, PermissionError):
 print('PASS')
""",
    "no_new_privileges": """from pathlib import Path
status=Path('/proc/self/status').read_text()
flag=next((line.split(':',1)[1].strip() for line in status.splitlines() if line.startswith('NoNewPrivs:')), 'unknown')
print('PASS' if flag == '1' else 'FAIL')
""",
    "capabilities_dropped": """from pathlib import Path
status=Path('/proc/self/status').read_text()
caps=next((line.split(':',1)[1].strip() for line in status.splitlines() if line.startswith('CapEff:')), 'unknown')
print('PASS' if caps == '0000000000000000' else 'FAIL')
""",
}


def run_probes(*, image: str, timeout: int = 10,
               require_rootless: bool = True) -> dict:
    observations = {}
    for name, source in PROBES.items():
        result = execute_python(source, image=image, timeout=timeout,
                                require_rootless=require_rootless)
        passed = result.exit_code == 0 and result.stdout.strip() == "PASS" and not result.timed_out
        observations[name] = {"passed": passed, "exit_code": result.exit_code,
                              "response": result.stdout.strip()[:80]}
    # Deliberate output-flood probe: must NOT let the Docker CLI fill
    # unbounded host memory or disk. A nonzero exit is expected.
    flood = execute_python("print('x' * 200000)", image=image, timeout=timeout,
                           require_rootless=require_rootless)
    observations["output_flood_capped"] = {
        "passed": flood.exit_code != 0 and len(flood.stdout) <= 8192,
        "exit_code": flood.exit_code, "captured_bytes": len(flood.stdout)
    }
    return {"status": "pass" if all(x["passed"] for x in observations.values()) else "fail",
            "checks": observations,
            "scope": "Basic runtime isolation probes, NOT proof of absence of container escapes"}
