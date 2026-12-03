# CanaryLab

CanaryLab is a repeatable progressive-delivery experiment. It routes a share of local Kubernetes traffic to a new release, measures that revision with Prometheus, and lets Argo Rollouts make the promotion decision.

## Run the experiment

Requirements are Docker, Go 1.26+, kind, kubectl, Helm, and Python 3. On a machine using Colima, select the Docker context before running the setup script.

```sh
./scripts/setup.sh
python3 scripts/demo.py
```

Setup uses the dedicated `canarylab` kind cluster and a repository-local kubeconfig by default. The demo sends synthetic traffic through a local port-forward and saves results in `build/evidence.json`. These commands create local resources. To remove the lab, run `kind delete cluster --name canarylab` in the same Docker context.

## Decisions the lab exercises

| Candidate | Expected decision |
|---|---|
| Healthy | Promote after the two gates pass |
| One HTTP 500 per three requests | Abort and return traffic to the last stable revision |
| Slow response | Abort on the latency threshold |
| Unavailable candidate metrics | Pause at the current weight for a human decision |

Traefik applies the configured 20% candidate weight. The gate requires at least 15 candidate requests in its 24-second window. It checks a maximum 5% error rate and 250 ms p95, using the candidate revision label on metrics scraped directly from ready pods. The same faulty handler also runs in an isolated direct control that sends every request to the faulty release. Timings and traffic counts vary by machine.

After an inconclusive analysis the controller keeps the staged canary allocation. Reapply the baseline manifests to return to the original template, or remove the local cluster when finished. These thresholds and load rates describe a synthetic lab.

## Recorded run

| Scenario | Measured gate | Decision after release patch | Stable traffic verified after decision |
|---|---:|---:|---:|
| HTTP regression | 33.4% candidate error rate | 29.93 s | 2.49 s |
| Latency regression | 488 ms candidate p95 | 28.87 s | 1.93 s |

The gated HTTP regression produced 128 HTTP 500 responses across 2,260 requests. The direct control produced 40 errors across 120 requests. The slow canary served 212 candidate responses before traffic returned to stable. In the direct slow control, 120 of 120 requests exceeded 250 ms. The controls and canaries use separate observation windows. The direct controls measure client latency and Prometheus measures a server-side histogram.

[Operator runbook](RUNBOOK.md) · [Raw run output](evidence.json)
