"""Repeatable benchmark for Enterprise 6-agent golden run (cold vs warm worker pool)."""
import statistics
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ORCH = ROOT / "orchestrator"
if str(ORCH) not in sys.path:
    sys.path.insert(0, str(ORCH))

from evals.golden_domains import CASES  # noqa: E402
from gateway import ProcessAdapter  # noqa: E402
from signal_bus import Client  # noqa: E402


def run_enterprise_iteration(client, tag):
    per_agent = {}
    t0 = time.perf_counter()
    for name, (domain, kind, payload, _) in CASES.items():
        a0 = time.perf_counter()
        tid = client.publish(domain, "benchmark", f"{tag}-{name}", kind, payload)
        orch = client.domains[domain]
        assert orch.run_one() == tid
        assert orch.get(tid)["status"] == "review"
        per_agent[name] = (time.perf_counter() - a0) * 1000.0
    total_ms = (time.perf_counter() - t0) * 1000.0
    return total_ms, per_agent


def benchmark_cold(iterations=5):
    totals = []
    per_agent = {name: [] for name in CASES}
    for i in range(iterations):
        with tempfile.TemporaryDirectory(prefix="agents365-bench-cold-") as root:
            client = Client(root, "bench-cold", "enterprise")
            try:
                total_ms, agent_ms = run_enterprise_iteration(client, f"cold-{i}")
                totals.append(total_ms)
                for name, ms in agent_ms.items():
                    per_agent[name].append(ms)
            finally:
                client.close()
    return totals, per_agent


def benchmark_warm(iterations=5):
    totals = []
    per_agent = {name: [] for name in CASES}
    with tempfile.TemporaryDirectory(prefix="agents365-bench-warm-") as root:
        client = Client(root, "bench-warm", "enterprise")
        try:
            # One warmup pass to start pooled workers and cache compiled LangGraph graph.
            run_enterprise_iteration(client, "warmup")
            for i in range(iterations):
                total_ms, agent_ms = run_enterprise_iteration(client, f"warm-{i}")
                totals.append(total_ms)
                for name, ms in agent_ms.items():
                    per_agent[name].append(ms)
        finally:
            client.close()
    return totals, per_agent


def benchmark_adapter_invoke(iterations=5):
    per_agent = {}
    for name, (_, _, payload, _) in CASES.items():
        adapter = ProcessAdapter(name, 30)
        try:
            adapter.invoke(payload, lambda: True)
            vals = []
            for _ in range(iterations):
                t0 = time.perf_counter()
                adapter.invoke(payload, lambda: True)
                vals.append((time.perf_counter() - t0) * 1000.0)
            per_agent[name] = vals
        finally:
            adapter.close()
    return per_agent


def report(label, totals, per_agent):
    print(f"=== {label} ({len(totals)} iterations) ===")
    print(f"Total median: {statistics.median(totals):8.2f} ms  (runs: {[round(x, 2) for x in totals]})")
    for name, vals in per_agent.items():
        print(f"  {name:22s}: median {statistics.median(vals):7.2f} ms  (runs: {[round(x, 2) for x in vals]})")


def main():
    cold_totals, cold_agents = benchmark_cold(5)
    warm_totals, warm_agents = benchmark_warm(5)
    invoke_agents = benchmark_adapter_invoke(5)
    report("Before (Cold Subprocess Spawn - End-to-End)", cold_totals, cold_agents)
    print()
    report("After (Warm Worker Pool - End-to-End)", warm_totals, warm_agents)
    print()
    print("=== After (Warm ProcessAdapter.invoke() Direct, 5 iterations) ===")
    for name, vals in invoke_agents.items():
        print(f"  {name:22s}: median {statistics.median(vals):7.2f} ms  (runs: {[round(x, 2) for x in vals]})")
    speedup = statistics.median(cold_totals) / statistics.median(warm_totals)
    print(f"\nEnd-to-end median speedup: {speedup:.1f}x ({statistics.median(cold_totals):.2f} ms -> {statistics.median(warm_totals):.2f} ms)")


if __name__ == "__main__":
    main()
