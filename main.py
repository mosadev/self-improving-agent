import argparse, json, pathlib, re
DOMAINS=("engineering","software","research","business","productivity")
DATA=pathlib.Path(__file__).parent/"data"/"tasks.json"
def solve(task, provider="mock"):
    if provider!="mock": raise ValueError("Only deterministic mock mode is configured; no live LLM is enabled")
    return "MOCK: "+task
def verify(output, case):
    return float(all(re.search(re.escape(term),output,re.I) for term in case["must_contain"]))
def evaluate(domain, split="dev"):
    tasks=json.loads(DATA.read_text())
    cases=[{"id":c["id"],"score":verify(solve(c["input"]),c)} for c in tasks if c["domain"]==domain and c["split"]==split]
    return {"domain":domain,"split":split,"provider":"mock","mean_score":sum(x["score"] for x in cases)/len(cases) if cases else 0,"cases":cases}
def main():
    p=argparse.ArgumentParser()
    sub=p.add_subparsers(dest="cmd",required=True)
    e=sub.add_parser("eval");e.add_argument("--domain",choices=DOMAINS,required=True);e.add_argument("--split",choices=("train","dev","test"),default="dev")
    r=sub.add_parser("run");r.add_argument("task");r.add_argument("--domain",choices=DOMAINS,required=True)
    a=p.parse_args()
    print(json.dumps(evaluate(a.domain,a.split) if a.cmd=="eval" else {"domain":a.domain,"output":solve(a.task)},indent=2))
if __name__=="__main__": main()
