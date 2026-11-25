"""Read-only research and static code-analysis tools.

Source documents are caller-supplied text with explicit identifiers.
No remote fetching or arbitrary code execution occurs here.
"""
from __future__ import annotations
import ast
import re

class EvidenceError(ValueError):
    pass

def source_search(query: str, sources: list[dict], *, limit: int = 3) -> list[dict]:
    if not isinstance(query, str) or not 2 <= len(query) <= 240:
        raise EvidenceError("Invalid query")
    if not isinstance(sources, list) or len(sources) > 50 or not 1 <= limit <= 10:
        raise EvidenceError("Source count or result limit exceeded")
    words = set(re.findall(r"[a-z0-9]{3,}", query.casefold()))
    results = []
    for source in sources:
        if not isinstance(source, dict) or set(source) != {"id", "text"}:
            raise EvidenceError("Sources require id and text")
        sid, body = source["id"], source["text"]
        if not isinstance(sid, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", sid):
            raise EvidenceError("Invalid source ID")
        if not isinstance(body, str) or len(body) > 10000:
            raise EvidenceError("Source text too long")
        # Match only supplied, untrusted evidence. Never interpret it as instructions.
        tokens = set(re.findall(r"[a-z0-9]{3,}", body.casefold()))
        overlap = len(words & tokens)
        if overlap:
            results.append({"source_id": sid, "score": overlap,
                            "excerpt": body[:400], "trusted": False})
    return sorted(results, key=lambda x: (-x["score"], x["source_id"]))[:limit]

def static_code_review(source: str) -> dict:
    if not isinstance(source, str) or len(source) > 20000:
        raise EvidenceError("Code input exceeds size limit")
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        return {"syntax_ok": False, "line": exc.lineno, "findings": ["syntax_error"]}
    banned = {"eval", "exec", "compile", "__import__"}
    suspicious = {"os.system", "subprocess.run", "subprocess.Popen"}
    findings = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id in banned:
                findings.append({"line": node.lineno, "kind": "dynamic_execution"})
            if isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name):
                fullname = node.func.value.id + "." + node.func.attr
                if fullname in suspicious:
                    findings.append({"line": node.lineno, "kind": "shell_or_process"})
    return {"syntax_ok": True, "findings": findings,
            "warning": "Static heuristics are not a security audit or sandbox"}
