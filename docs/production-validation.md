# Validation evidence and production release gate

This is a deployment **reference** and evidence checklist, not an assertion that
a production environment has been installed, audited, or certified.

## Empirical model validation

The optional `train-smoke.yml` workflow executes actual offline local LoRA SFT
and group-relative reinforcement learning on a tiny synthetic causal model. It
does **not** establish gains on a realistic held-out task distribution. For an
empirical release, separately record the local model identity and license,
checksum, GPU/CPU hardware, training data provenance, predeclared development
and protected test splits, baseline test score, adapter test score, confidence
intervals, per-domain failure breakdown, cost/latency, and known regressions.
Run a new independent benchmark only after a candidate is frozen. Never tune
against the test set.

The workflow is automatically scheduled on relevant PRs and can also be
dispatched manually from GitHub Actions. Check its current conclusion and logs
before claiming success; no success should be inferred from the existence of
its YAML definition.

## Docker runtime isolation

`sandbox-validation.yml` pulls a Python image on an ephemeral GitHub runner,
resolves a pinned image digest and executes inside the actual container. Its
probes check *observed* uid, external-network prohibition, read-only root and
source mounts, NoNewPrivs, zero effective capabilities and attempted output floods. A failed probe
fails CI; results are uploaded as artifacts.

GitHub Actions uses a **rootful Docker daemon** for this CI experiment, so the
test explicitly opts out of the production rootless gate. This exemption
**must not** be used when running arbitrary user-submitted code in production.
The CLI `sandbox-python` now requires rootless Docker. It also limits Docker
client host-side output file size, avoids unbounded pipe capture and attempts
to clean up timed-out or failed containers. The CI probe intentionally opts
out of the rootless-only check, using a separate test runner exception. A passing probe is not a
penetration test or container escape assessment. Perform host kernel, image
signature/digest, seccomp/AppArmor, privileged-daemon, data exfiltration,
resource exhaustion, and destructive-input reviews separately.

On a dedicated **rootless Docker** host, use:

```bash
python -m pip install -e .
python scripts/validate_sandbox.py --image 'python@sha256:<real-digest>'
```

Fail closed if Docker, the exact pinned image or rootless mode is missing.
Never mount the Docker socket into the agent service.

## TLS deployment reference

`deploy/agent-factory.service` is a systemd service that runs the
stdlib localhost-only API as a dedicated unprivileged user, with a constrained
filesystem, task/memory limits and a 0700 state directory.
`deploy/nginx-agent-factory.conf` is a TLS reverse proxy with request-size,
connection and rate limits. The container-validation workflow also runs a
real `nginx -t` parser check using a temporary self-signed CI certificate;
this proves syntax, not production certificate provisioning.

Prerequisites that cannot be completed from a GitHub source-code connection:
1. Own a domain; provide valid DNS and ACME or independently managed TLS
   certificates; configure a trusted nginx installation.
2. Provision an isolated Linux server and a dedicated `agentfactory` account,
   deploy a reviewed tag/commit and install pinned dependencies.
3. Generate a fresh random `AGENT_FACTORY_TOKEN` of at least 24 characters;
   set `/etc/agent-factory/api.env` owner-readable, mode 0600, and set
   `AGENT_ALLOWED_ORIGIN` to the exact intended HTTPS origin.
4. Bind the Python backend **only to 127.0.0.1**. Open inbound 443 only
   through the TLS proxy. Restrict outbound traffic by host firewall.
5. Set up secret rotation, backup/restore validation, log retention,
   alerting, metrics, dependency scanning and patch response.
6. Run an independent attack-surface assessment including DoS, concurrency,
   token leakage, CSRF/origin bypass, path traversals and proxy misconfiguration.
7. Create a controlled rollback using a previous signed revision, then exercise
   incident response and recovery before allowing external users.

The nginx rate and connection limits follow the official module documentation:
https://nginx.org/en/docs/http/ngx_http_limit_req_module.html and
https://nginx.org/en/docs/http/ngx_http_limit_conn_module.html .

The HTTP API is still single-tenant and mock/offline-only. Do **not** expose
real LLM execution, training or arbitrary Docker code execution through
public HTTP endpoints without further security design and review.

## Acceptance evidence matrix

| Gate | Machine verification | External validation |
|---|---|---|
| SFT/RL executes and adapters reload | Optional training smoke job | Larger model, fresh held-out comparison |
| Docker restrictions active | Actual CI runtime probes | Rootless production host + independent pen test |
| Auth and request abuse protection | API integration tests | Proxy TLS/edge rate limits, token rotation exercise |
| Deployment | Systemd/nginx reference config | Provisioned domain, live cert, monitoring, backups |
| Scientific self-improvement | Development-only candidate selection | Statistically meaningful held-out gains, no leakage |

Do not mark an item validated without links to the associated run, artifacts
and any human review. The template alone is not proof of operation.
