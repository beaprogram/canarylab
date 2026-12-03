# Operating the CanaryLab release

Use the `kind-canarylab` context and the `canarylab` namespace. The setup script creates a repository-local kubeconfig.

```sh
./scripts/setup.sh
export KUBECONFIG="$PWD/.kubeconfig"
kubectl --context kind-canarylab -n canarylab get rollout,rs,analysisrun,traefikservice
python3 scripts/demo.py
```

The demo resets the lab to its baseline, generates traffic, and records the rollout decision and the return to stable-only traffic.

## Inspect a decision

The rollout starts with 20% candidate traffic and a 28-second observation step. The gate accepts at least 15 candidate requests in a 24-second window. It checks a 5% error-rate ceiling and a 250 ms server-side p95 ceiling. An empty measurement produces an inconclusive result and leaves the rollout paused.

```sh
kubectl --context kind-canarylab -n canarylab get analysisrun   --sort-by=.metadata.creationTimestamp
kubectl --context kind-canarylab -n canarylab describe analysisrun <run-name>
kubectl --context kind-canarylab -n canarylab get traefikservice canarylab-weighted -o yaml
```

Check the decision in the AnalysisRun, the numeric result in the metric measurement, and the actual routing weights separately. A failed gate should set the candidate weight to zero. Check HTTP responses through the router and verify that their `X-Release` header identifies the previous stable revision. The test records 30 consecutive stable responses after each abort.

## Recover from missing telemetry

Check that candidate pods are Ready, discoverable in Prometheus, and serving metrics. Check incoming traffic and scrape success over the gate window. Abort if the deployment cannot be safely assessed and rerun it after the telemetry issue is fixed. With the Argo Rollouts plugin installed:

```sh
kubectl argo rollouts abort canarylab --context kind-canarylab -n canarylab
kubectl argo rollouts get rollout canarylab --context kind-canarylab -n canarylab
```

Verify that candidate weight returns to zero and the previous stable version is responding. The automated demo intentionally leaves the missing-telemetry example paused so it can be inspected.

[Argo Rollouts abort command](https://argo-rollouts.readthedocs.io/en/stable/generated/kubectl-argo-rollouts/kubectl-argo-rollouts_abort/)
