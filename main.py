import argparse, json, os, pathlib, re, urllib.request, urllib.error
from urllib.parse import urlparse
DOMAINS=("engineering","software","research","business","productivity")
DATA=pathlib.Path(__file__).parent/"data"/"tasks.json"
PROMPTS={"baseline":"Answer accurately and concisely.","structured":"Solve carefully; check calculations, edge cases and evidence. Never invent citations. Provide a concise answer."}
def solve(task,provider="mock",prompt="baseline"):
    if prompt not in PROMPTS: raise ValueError("Unknown prompt")
    if provider=="mock": return "MOCK: "+task
    if provider!="openai-compatible": raise ValueError("Unknown provider")
    url=os.getenv("LLM_BASE_URL","").rstrip("/")
    model=os.getenv("LLM_MODEL","")
    key=os.getenv("LLM_API_KEY","")
    parsed=urlparse(url)
    if not all((url,model,key)): raise ValueError("Set LLM_BASE_URL, LLM_MODEL, LLM_API_KEY")
    if parsed.scheme!="https" or not parsed.netloc or parsed.username or parsed.password or parsed.query or parsed.fragment: raise ValueError("HTTPS endpoint required")
    payload=json.dumps({"model":model,"temperature":0,"messages":[{"role":"system","content":PROMPTS[prompt]},{"role":"user","content":task}]}).encode()
    # curl works from GitHub Actions where urllib has returned HTTP 403.
    # Keep credentials out of command-line arguments and diagnostic output.
    import subprocess, tempfile
    with tempfile.TemporaryDirectory() as tmp:
        root = pathlib.Path(tmp)
        config = root / "curl.conf"
        data = root / "request.json"
        response = root / "response.json"
        if any(ord(c) < 33 or ord(c) > 126 or c in ('"', '\\') for c in key):
            raise ValueError("Invalid API key format")
        config.write_text('header = "Authorization: Bearer ' + key + '"\n')
        data.write_bytes(payload)
        os.chmod(config, 0o600)
        os.chmod(data, 0o600)
        command = [
            "curl", "--silent", "--show-error", "--max-time", "45",
            "--config", str(config), "--request", "POST",
            "--header", "Content-Type: application/json",
            "--data-binary", "@" + str(data),
            "--output", str(response), "--write-out", "%{http_code}",
            url + "/chat/completions"
        ]
        # Optional pacing for Groq's requests-per-minute free-tier limit.
        import time
        delay = float(os.getenv("LLM_REQUEST_DELAY_SECONDS", "0"))
        if not 0 <= delay <= 30:
            raise ValueError("LLM_REQUEST_DELAY_SECONDS must be between 0 and 30")
        if delay:
            time.sleep(delay)
        try:
            completed = subprocess.run(command, capture_output=True, text=True, timeout=50)
        except (OSError, subprocess.TimeoutExpired):
            raise RuntimeError("LLM transport failed") from None
        if completed.returncode != 0:
            raise RuntimeError(f"LLM transport failed (curl exit {completed.returncode})")
        if completed.stdout.strip() != "200":
            raise RuntimeError(f"LLM API returned HTTP {completed.stdout.strip()}; check provider permissions and model access.")
        result = json.loads(response.read_text())
    return result["choices"][0]["message"]["content"]
def verify(output,case):
    """Evaluate structured numerical answers and engineering verdicts.

    Nonengineering tasks retain their original lexical proxy.
    """
    if "expected_number" in case:
        from decimal import Decimal, InvalidOperation
        # Require a single explicit final result, not a number copied from the question.
        matches = re.findall(
            r"(?im)^[ \t]*FINAL ANSWER:[ \t]*"
            r"([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)"
            r"[ \t]+([A-Za-z0-9/^²³]+)[ \t]*[.]?[ \t]*$", output)
        if len(matches) != 1:
            return 0.0
        number, unit = matches[0]
        # Equivalent unit glyphs, but not conversions to different units.
        normalize_unit = lambda u: u.replace("²", "^2").replace("³", "^3")
        if normalize_unit(unit) != normalize_unit(case["expected_unit"]):
            return 0.0
        try:
            actual = Decimal(number)
            expected = Decimal(case["expected_number"])
            allowed = Decimal(case["abs_tolerance"])
        except (InvalidOperation, ValueError):
            return 0.0
        return float(actual.is_finite() and abs(actual - expected) <= allowed)
    if case.get("domain") == "engineering" or case.get("id", "").startswith("engineering-"):
        expected = next((x.upper() for x in case["must_contain"] if x.upper() in ("PASS", "FAIL")), None)
        if expected:
            negation = re.search(
                r"\b(?:fail(?:s|ed)?|outside|out of tolerance|exceeds|"
                r"not within|isn't within|does not (?:meet|fall within))\b", output, re.I)
            # Strip negative expressions before looking for positive verdicts.
            sanitized = re.sub(
                r"\b(?:not within|isn't within|does not (?:meet|fall within))\b",
                "", output, flags=re.I)
            positive = bool(re.search(
                r"\b(?:pass(?:es|ed)?|within|meets|satisfies)\b", sanitized, re.I))
            negative = bool(negation)
            context = bool(re.search(r"\b(?:tolerance|range|limits?)\b", output, re.I))
            if context and re.search(r"\byes\b", output, re.I):
                positive = True
            if context and re.search(r"\bno\b", output, re.I):
                negative = True
            # Mixed conclusions are ambiguous and must not score as correct.
            return float(positive != negative and
                         ((expected == "PASS" and positive) or
                          (expected == "FAIL" and negative)))
    return float(all(re.search(re.escape(term),output,re.I) for term in case["must_contain"]))
def evaluate(domain,split="dev",provider="mock",prompt="baseline"):
    tasks=json.loads(DATA.read_text())
    cases=[{"id":c["id"],"score":verify(output:=solve(c["input"],provider,prompt),c),"output":output} for c in tasks if c["domain"]==domain and c["split"]==split]
    return {"domain":domain,"split":split,"provider":provider,"prompt":prompt,"mean_score":sum(c["score"] for c in cases)/len(cases) if cases else 0.0,"cases":cases}
def improve(domain,provider="mock"):
    """Select on dev, report held-out test. No model-weight training."""
    dev={p:evaluate(domain,"dev",provider,p) for p in PROMPTS}
    selected=max(PROMPTS,key=lambda p:dev[p]["mean_score"])
    test=evaluate(domain,"test",provider,selected)
    return {"domain":domain,"provider":provider,"selected_prompt":selected,"dev_scores":{p:r["mean_score"] for p,r in dev.items()},"test_score":test["mean_score"],"test_cases":test["cases"]}
def main():
    p=argparse.ArgumentParser();sub=p.add_subparsers(dest="cmd",required=True)
    e=sub.add_parser("eval");e.add_argument("--domain",choices=DOMAINS,required=True);e.add_argument("--split",choices=("train","dev","test"),default="dev");e.add_argument("--provider",choices=("mock","openai-compatible"),default="mock");e.add_argument("--prompt",choices=tuple(PROMPTS),default="baseline")
    r=sub.add_parser("run");r.add_argument("task");r.add_argument("--domain",choices=DOMAINS,required=True);r.add_argument("--provider",choices=("mock","openai-compatible"),default="mock")
    i=sub.add_parser("improve");i.add_argument("--domain",choices=DOMAINS,required=True);i.add_argument("--provider",choices=("mock","openai-compatible"),default="mock")
    a=p.parse_args()
    result=evaluate(a.domain,a.split,a.provider,a.prompt) if a.cmd=="eval" else improve(a.domain,a.provider) if a.cmd=="improve" else {"domain":a.domain,"output":solve(a.task,a.provider)}
    print(json.dumps(result,indent=2))
if __name__=="__main__": main()
