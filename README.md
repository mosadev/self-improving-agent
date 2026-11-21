# Multi-domain agent cloud benchmark (smoke test)

Five domain fixtures, 15 toy tasks, seven Python unit tests, and a GitHub Actions workflow. Runs without API keys or paid services.

Run locally:
```bash
python -m unittest discover -s tests -v
python main.py eval --domain engineering --split dev
```

GitHub Actions runs on push, manually, and every Monday. Open **Actions > Agent benchmark** and download the `benchmark-results` artifact.

**Scope:** This is a compact, reproducible cloud smoke-test harness, not the full v0.2 agent. The mock provider echoes task text and cannot reason, use tools, learn, or improve. Keyword verifiers and one dev example per domain cannot establish real-world performance. No API key is needed and no live inference is performed.

Inspired by Stanford CS329A: https://cs329a.stanford.edu/
