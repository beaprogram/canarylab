#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
export KUBECONFIG="${KUBECONFIG:-$PWD/.kubeconfig}"
kind_image=kindest/node:v1.36.4@sha256:099e049362a1526b2db71494e1947aae99bd16290d7c895f2b7ea312e3cbfaed
if ! kind get clusters | grep -qx canarylab; then
  kind create cluster --name canarylab --image "$kind_image" --kubeconfig "$KUBECONFIG" --wait 120s
else
  kind export kubeconfig --name canarylab --kubeconfig "$KUBECONFIG"
fi
kubectl config use-context kind-canarylab
kubectl create namespace argo-rollouts --dry-run=client -o yaml | kubectl apply -f -
kubectl apply --server-side --force-conflicts -n argo-rollouts -f https://github.com/argoproj/argo-rollouts/releases/download/v1.10.2/install.yaml
kubectl rollout status -n argo-rollouts deployment/argo-rollouts --timeout=240s
helm upgrade --install canarylab-router traefik --repo https://traefik.github.io/charts --version 43.0.0 --namespace canarylab --create-namespace --set service.spec.type=ClusterIP --wait --timeout 240s
mkdir -p build
arch="$(docker info --format '{{.Architecture}}')"
case "$arch" in aarch64|arm64) arch=arm64;; x86_64|amd64) arch=amd64;; *) echo "Unsupported Docker architecture $arch" >&2; exit 1;; esac
CGO_ENABLED=0 GOOS=linux GOARCH="$arch" go build -trimpath -o build/canarylab .
docker build -t canarylab-app:1 .
kind load docker-image canarylab-app:1 --name canarylab
kubectl -n canarylab apply -f manifests/traffic.yaml -f manifests/prometheus.yaml -f manifests/rollout.yaml
kubectl -n canarylab rollout status deployment/canarylab-prometheus --timeout=180s
kubectl -n canarylab wait rollout/canarylab --for=jsonpath='{.status.phase}'=Healthy --timeout=160s
