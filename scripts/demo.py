"""Record real rollout decisions and request outcomes from an isolated kind cluster."""
import argparse
from collections import Counter
from contextlib import contextmanager
import json
import os
from pathlib import Path
import socket
import subprocess
from threading import Event, Lock, Thread
import time
from urllib.error import HTTPError, URLError
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("KUBECONFIG", str(ROOT / ".kubeconfig"))
NS = ["kubectl", "--context", "kind-canarylab", "-n", "canarylab"]


def kube(*args):
    return subprocess.check_output([*NS, *args], text=True, timeout=65)


def get(resource):
    return json.loads(kube("get", resource, "-o", "json"))


def wait(predicate, deadline=100):
    start = time.monotonic()
    while time.monotonic() - start < deadline:
        if result := predicate():
            return result
        time.sleep(.5)
    raise AssertionError(f"Timed out after {deadline}s: {predicate.__name__}")


def hit(url):
    try:
        request = urlopen(url, timeout=3)
    except HTTPError as error:
        request = error
    except (OSError, URLError):
        return "unreachable", 0
    with request:
        request.read()
        return request.headers.get("X-Release", "router"), request.status


@contextmanager
def port_forward(resource, port):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        local = probe.getsockname()[1]
    process = subprocess.Popen([*NS, "port-forward", resource, f"{local}:{port}"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    url = f"http://127.0.0.1:{local}/"
    try:
        wait(lambda: hit(url)[1], deadline=25)
        yield url
    finally:
        process.terminate()
        process.wait(timeout=10)


def patch(release, profile):
    fields = "/spec/template/spec/containers/0/env"
    changes = [{"op": "replace", "path": fields + "/0/value", "value": release},
               {"op": "replace", "path": fields + "/1/value", "value": profile}]
    kube("patch", "rollout/canarylab", "--type=json", "-p", json.dumps(changes))


def weights():
    routes = get("traefikservice/canarylab-weighted")["spec"]["weighted"]["services"]
    return {item["name"].split("-")[-1]: item.get("weight", 0) for item in routes}


def run_case(url, release, profile, expected):
    before = {run["metadata"]["uid"] for run in get("analysisruns")["items"]}
    state = Counter()
    stop = Event()
    lock = Lock()

    def traffic():
        while not stop.is_set():
            result = hit(url)
            with lock:
                state[result] += 1
            stop.wait(.06)

    started = time.monotonic()
    drivers = [Thread(target=traffic, daemon=True) for _ in range(5)]
    for driver in drivers:
        driver.start()

    def outcome():
        for run in get("analysisruns")["items"]:
            if run["metadata"]["uid"] in before:
                continue
            status = run.get("status", {})
            if status.get("phase") in {"Successful", "Failed", "Inconclusive", "Error"}:
                return status
        return None

    try:
        patch(release, profile)
        result = wait(outcome)
        assert result["phase"] == expected, result
        if expected == "Failed":
            wait(lambda: get("rollout/canarylab")["status"].get("abort") and weights().get("candidate") == 0)
        elif expected == "Successful":
            wait(lambda: get("rollout/canarylab")["status"].get("phase") == "Healthy")
            wait(lambda: hit(url) == (release, 200))
        else:
            wait(lambda: get("rollout/canarylab")["status"].get("phase") == "Paused")
        duration = time.monotonic() - started
    finally:
        stop.set()
        for driver in drivers:
            driver.join()

    metrics = {metric["name"]: metric["phase"] for metric in result.get("metricResults", [])}
    assert sum(n for (rev, _), n in state.items() if rev == release) > 0, state
    return {"release": release, "phase": result["phase"], "metrics": metrics,
            "decision_seconds": round(duration, 2), "weights_after_decision": weights(),
            "traffic": [{"release": release_name, "status": status, "requests": count}
                        for (release_name, status), count in sorted(state.items())]}


def direct_reference():
    name = "canarylab-direct-control"
    try:
        kube("run", name, "--restart=Never", "--image=canarylab-app:1", "--image-pull-policy=Never",
             "--env=RELEASE=direct-broken", "--env=PROFILE=broken", "--env=REVISION=direct")
        kube("wait", "--for=condition=Ready", "pod/" + name, "--timeout=20s")
        with port_forward("pod/" + name, 8080) as url:
            results = Counter(hit(url)[1] for _ in range(120))
            assert results[500] == 40 and results[200] == 80, results
            return {"total": 120, "errors": 40}
    finally:
        kube("delete", "pod/" + name, "--ignore-not-found", "--wait=false")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default=ROOT / "build" / "evidence.json", type=Path)
    args = parser.parse_args()
    # Reset the dedicated lab rollout to reproduce the same starting release.
    kube("delete", "rollout/canarylab", "--ignore-not-found", "--timeout=45s")
    kube("apply", "-f", str(ROOT / "manifests/traffic.yaml"), "-f", str(ROOT / "manifests/rollout.yaml"))
    kube("wait", "rollout/canarylab", "--for=jsonpath={.status.phase}=Healthy", "--timeout=25s")
    def stable_probes(url, release):
        return all(hit(url) == (release, 200) for _ in range(30))

    with port_forward("service/canarylab-router-traefik", 80) as url:
        wait(lambda: hit(url) == ("stable-v1", 200))
        healthy = run_case(url, "healthy-v2", "healthy", "Successful")
        print("Healthy candidate promoted.", flush=True)
        broken = run_case(url, "fault-v3", "broken", "Failed")
        assert broken["metrics"]["error-rate"] == "Failed", broken
        wait(lambda: stable_probes(url, "healthy-v2"), deadline=15)
        print("HTTP regression aborted and traffic returned to the previous release.", flush=True)
        slow = run_case(url, "slow-v4", "slow", "Failed")
        assert slow["metrics"]["tail-latency"] == "Failed", slow
        wait(lambda: stable_probes(url, "healthy-v2"), deadline=15)
        print("Tail latency regression aborted.", flush=True)
        silent = run_case(url, "silent-v5", "silent", "Inconclusive")
        rollout = get("rollout/canarylab")["status"]
        assert rollout["currentPodHash"] != rollout["stableRS"]
        print("Missing candidate metrics paused the rollout.", flush=True)
        reference = direct_reference()
        output = {"router": "Traefik", "cluster": "kind", "canary_weight": 20,
                  "direct_regression_reference": reference, "runs": [healthy, broken, slow, silent],
                  "stable_only_probes_after_each_abort": 30}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(output, indent=2) + "\n")
    print(args.out)


if __name__ == "__main__":
    main()
