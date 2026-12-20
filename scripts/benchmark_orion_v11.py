"""Reproducible local repair ablation. All tasks are synthetic trusted fixtures."""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "antigravity_ui"))
from orion_challenge import suite
from orion_evidence import compare
from orion_repair import repair

LIS = """import bisect
input()
tails=[]
for v in map(int,input().split()):
    i=bisect.bisect_left(tails,v)
    tails[i:i+1]=[v]
print(len(tails))
"""
QUADRATIC = """input()
a=list(map(int,input().split()))
dp=[1]*len(a)
for i in range(len(a)):
    for j in range(i):
        if a[j]<a[i]:
            dp[i]=max(dp[i],dp[j]+1)
print(max(dp,default=0))
"""
PACK = """n,cap=map(int,input().split())
dp=[0]*(cap+1)
for _ in range(n):
    w,v=map(int,input().split())
    for c in range(w,cap+1):
        dp[c]=max(dp[c],dp[c-w]+v)
print(dp[cap])
"""
PATHS = """n,m,s=map(int,input().split())
edges=[list(map(int,input().split())) for _ in range(m)]
inf=10**18
d=[inf]*n
d[s]=0
for _ in range(n):
    for a,b,c in edges:
        if d[a]!=inf:
            d[b]=min(d[b],d[a]+c)
print(*(-1 if t==inf else t for t in d))
"""
RANGES = """n,q=map(int,input().split())
a=[0]*n
for _ in range(q):
    op,l,r,*rest=map(int,input().split())
    if op==0:
        for i in range(l,r):
            a[i]+=rest[0]
    else:
        print(sum(a[l:r]))
"""
GREEDY = """n,m,k=map(int,input().split())
left=set()
right=set()
for _ in range(k):
    a,b=map(int,input().split())
    if a not in left and b not in right:
        left.add(a)
        right.add(b)
print(len(left))
"""
TASKS = [
    ("correct_control", "lis_length", LIS),
    ("equal_keys", "lis_length", LIS.replace("bisect_left", "bisect_right")),
    ("strict_and_recurrence", "lis_length", QUADRATIC.replace("]<", "]<=").replace("max(dp[i]", "min(dp[i]")),
    ("reused_items", "knapsack01", PACK),
    ("direction_and_objective", "knapsack01", PACK.replace("max(", "min(")),
    ("relaxation", "shortest_paths", PATHS.replace("min(", "max(")),
    ("relaxation_and_sign", "shortest_paths", PATHS.replace("min(", "max(").replace("d[a]+c", "d[a]-c")),
    ("update_sign", "range_add_sum", RANGES.replace("+=", "-=")),
    ("slice_and_sign", "range_add_sum", RANGES.replace("+=", "-=").replace("[l:r]", "[l:r-1]")),
    ("greedy_needs_redesign", "matching", GREEDY),
]


def benchmark(seed: int, budget: int, public_count: int, hidden_count: int) -> dict[str, Any]:
    start = time.monotonic()
    rows = []
    for i, (name, kind, draft) in enumerate(TASKS):
        public, hidden, meta = suite(
            {"kind": kind, "count": public_count, "holdout_count": hidden_count, "seed": seed + i}
        )
        # Select both artifacts using only public cases. Never tune after scoring.
        runs = {}
        for label, depth in (("single", 1), ("adaptive", 3)):
            t0 = time.monotonic()
            out = repair(draft, public, budget, max_depth=depth, timeout=40)
            runs[label] = {
                "status": out["status"],
                "tested": out["tested"],
                "edits": out["edits"],
                "seconds": round(time.monotonic() - t0, 3),
                "code": out["final_code"],
            }
        blind = compare(
            {"code": runs["adaptive"].pop("code")},
            hidden,
            {"draft": {"code": draft}, "single": {"code": runs["single"].pop("code")}},
            timeout=40,
        )
        scores = {"adaptive": blind["candidate"], **blind["challengers"]}
        if not all(x["status"] == "completed" for x in scores.values()):
            raise RuntimeError(f"Incomplete evaluation for {name}")
        passed = {k: v["passed"] for k, v in scores.items()}
        row = {
            "task": name,
            "kind": kind,
            "suite": meta["sha256"],
            "holdout_passed": passed,
            "artifact_sha256": {k: v["sha256"] for k, v in scores.items()},
            "runs": runs,
            "paired": blind["comparisons"],
        }
        rows.append(row)
        print(name, passed, file=sys.stderr, flush=True)
    summary = {}
    for arm in ("draft", "single", "adaptive"):
        scores_list = [r["holdout_passed"][arm] for r in rows]
        summary[arm] = {
            "tasks_all_holdouts": sum(x == hidden_count for x in scores_list),
            "cases_passed": sum(scores_list),
            "cases": len(rows) * hidden_count,
        }
    return {
        "description": "Handwritten local fixtures. No model or frontier comparison.",
        "seed": seed,
        "public_each": public_count,
        "holdout_each": hidden_count,
        "variant_cap_per_search": budget,
        "model_calls": 0,
        "tasks": len(TASKS),
        "elapsed_seconds": round(time.monotonic() - start, 3),
        "summary": summary,
        "results": rows,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=813724)
    parser.add_argument("--budget", type=int, default=18)
    parser.add_argument("--public", type=int, default=8)
    parser.add_argument("--hidden", type=int, default=12)
    args = parser.parse_args()
    print(json.dumps(benchmark(args.seed, args.budget, args.public, args.hidden), indent=2))
