#!/usr/bin/env python3
'''Exact local benchmark harness for AHC039 (Purse Seine Fishing).
Generates deterministic inputs matching the official Gaussian-cluster generator and
validates/scores polygons with exact 64-bit integer geometry in compiled C++.
'''
import argparse
import concurrent.futures
import json
import math
import os
import random
import shutil
import statistics
import subprocess  # nosec B404
import sys
import time
from pathlib import Path
from typing import Any

CACHE = Path.home() / ".titan-verify/cache"
IN_DIR = CACHE / "ahc039_inputs"
SCORER_CPP = CACHE / "ahc039_scorer.cpp"
SCORER_BIN = CACHE / ("ahc039_scorer.exe" if os.name == "nt" else "ahc039_scorer.bin")

SCORER_SRC = r'''#include <bits/stdc++.h>
using namespace std;

struct Pt { long long x, y; };

static bool seg_intersect_nonadj(Pt a, Pt b, Pt c, Pt d) {
    bool ah = (a.y == b.y), ch = (c.y == d.y);
    if (ah && ch) {
        if (a.y != c.y) return false;
        return max(min(a.x, b.x), min(c.x, d.x)) <= min(max(a.x, b.x), max(c.x, d.x));
    }
    if (!ah && !ch) {
        if (a.x != c.x) return false;
        return max(min(a.y, b.y), min(c.y, d.y)) <= min(max(a.y, b.y), max(c.y, d.y));
    }
    if (!ah && ch) { swap(a, c); swap(b, d); }
    long long x1 = min(a.x, b.x), x2 = max(a.x, b.x), yh = a.y;
    long long y1 = min(c.y, d.y), y2 = max(c.y, d.y), xv = c.x;
    return (x1 <= xv && xv <= x2 && y1 <= yh && yh <= y2);
}

int main(int argc, char** argv) {
    ios::sync_with_stdio(false);
    cin.tie(nullptr);
    if (argc < 3) { cout << "VALID=0 REASON=ARGS\n"; return 0; }

    ifstream fin(argv[1]);
    int N = 0;
    if (!(fin >> N)) { cout << "VALID=0 REASON=BAD_INPUT\n"; return 0; }
    vector<Pt> fish(2 * N);
    for (int i = 0; i < 2 * N; ++i) fin >> fish[i].x >> fish[i].y;

    ifstream fout(argv[2]);
    vector<Pt> poly;
    int m = 0;
    while (fout >> m) {
        if (m < 0 || m > 200000) { cout << "VALID=0 REASON=BAD_M\n"; return 0; }
        vector<Pt> cur(m);
        bool ok = true;
        for (int i = 0; i < m; ++i) {
            if (!(fout >> cur[i].x >> cur[i].y)) { ok = false; break; }
        }
        if (ok) poly = move(cur);
    }
    int M = (int)poly.size();
    if (M < 4 || M > 1000) { cout << "VALID=0 REASON=BAD_M_" << M << "\n"; return 0; }

    unordered_set<long long> seen;
    seen.reserve(M * 2);
    for (auto &p : poly) {
        if (p.x < 0 || p.x > 100000 || p.y < 0 || p.y > 100000) {
            cout << "VALID=0 REASON=OUT_OF_BOUNDS\n"; return 0;
        }
        long long key = p.x * 100001LL + p.y;
        if (!seen.insert(key).second) { cout << "VALID=0 REASON=DUPLICATE_VERTEX\n"; return 0; }
    }

    long long perim = 0;
    for (int i = 0; i < M; ++i) {
        Pt a = poly[i], b = poly[(i + 1) % M];
        long long dx = b.x - a.x, dy = b.y - a.y;
        if ((dx == 0) == (dy == 0)) { cout << "VALID=0 REASON=NOT_AXIS_ALIGNED\n"; return 0; }
        perim += llabs(dx) + llabs(dy);
    }
    if (perim > 400000) { cout << "VALID=0 REASON=PERIMETER_" << perim << "\n"; return 0; }

    // Check no 180-degree collinear fold-back on adjacent edges
    for (int i = 0; i < M; ++i) {
        Pt a = poly[i], b = poly[(i + 1) % M], c = poly[(i + 2) % M];
        long long dx1 = b.x - a.x, dy1 = b.y - a.y;
        long long dx2 = c.x - b.x, dy2 = c.y - b.y;
        if (dx1 * dx2 + dy1 * dy2 < 0) { cout << "VALID=0 REASON=FOLD_BACK\n"; return 0; }
    }

    // Check non-adjacent edge intersections
    for (int i = 0; i < M; ++i) {
        Pt a = poly[i], b = poly[(i + 1) % M];
        for (int j = i + 2; j < M; ++j) {
            if (i == 0 && j == M - 1) continue;
            if (seg_intersect_nonadj(a, b, poly[j], poly[(j + 1) % M])) {
                cout << "VALID=0 REASON=SELF_INTERSECT\n"; return 0;
            }
        }
    }

    struct VEdge { long long x, y1, y2; };
    struct HEdge { long long y, x1, x2; };
    vector<VEdge> vedges;
    vector<HEdge> hedges;
    long long minx = 1e9, maxx = -1, miny = 1e9, maxy = -1;
    for (int i = 0; i < M; ++i) {
        Pt a = poly[i], b = poly[(i + 1) % M];
        minx = min(minx, a.x); maxx = max(maxx, a.x);
        miny = min(miny, a.y); maxy = max(maxy, a.y);
        if (a.x == b.x) vedges.push_back({a.x, min(a.y, b.y), max(a.y, b.y)});
        else hedges.push_back({a.y, min(a.x, b.x), max(a.x, b.x)});
    }

    int mack = 0, sard = 0;
    for (int idx = 0; idx < 2 * N; ++idx) {
        long long px = fish[idx].x, py = fish[idx].y;
        if (px < minx || px > maxx || py < miny || py > maxy) continue;
        bool on_edge = false;
        for (auto &e : hedges) {
            if (e.y == py && e.x1 <= px && px <= e.x2) { on_edge = true; break; }
        }
        if (!on_edge) {
            for (auto &e : vedges) {
                if (e.x == px && e.y1 <= py && py <= e.y2) { on_edge = true; break; }
            }
        }
        bool inside = on_edge;
        if (!on_edge) {
            int cross = 0;
            for (auto &e : vedges) {
                if (e.x > px && e.y1 <= py && py < e.y2) cross ^= 1;
            }
            inside = (cross == 1);
        }
        if (inside) {
            if (idx < N) ++mack;
            else ++sard;
        }
    }
    int score = max(0, mack - sard + 1);
    cout << "VALID=1 SCORE=" << score << " MACK=" << mack << " SARD=" << sard
         << " VERTS=" << M << " PERIM=" << perim << "\n";
    return 0;
}
'''


def ensure_scorer() -> None:
    CACHE.mkdir(parents=True, exist_ok=True)
    if not SCORER_BIN.is_file() or (SCORER_CPP.is_file() and SCORER_CPP.read_text() != SCORER_SRC):
        SCORER_CPP.write_text(SCORER_SRC, encoding="utf-8")
        gpp = shutil.which("g++") or shutil.which("clang++")
        if not gpp:
            raise RuntimeError("g++ or clang++ required to build ahc039 scorer")
        # Compiler resolved on PATH, fixed flags and locally generated scorer.
        r = subprocess.run([gpp, "-O3", "-std=gnu++17", str(SCORER_CPP), "-o", str(SCORER_BIN)], capture_output=True, text=True, timeout=45)  # nosec B603
        if r.returncode != 0:
            raise RuntimeError(f"Scorer compile failed: {r.stderr}")


def ensure_input(seed: int) -> Path:
    IN_DIR.mkdir(parents=True, exist_ok=True)
    p = IN_DIR / f"seed_{seed:04d}.txt"
    if p.is_file():
        return p
    # Deterministic benchmark inputs must reproduce across runs.
    rng = random.Random(100003 + seed * 9973)  # nosec B311
    N = 5000
    used = set()
    pts = []
    for _species in range(2):
        nc = rng.randint(10, 25)
        weights = [rng.random() for _ in range(nc)]
        centers = [(rng.randint(20000, 80000), rng.randint(20000, 80000)) for _ in range(nc)]
        sigmas = [rng.randint(1000, 5000) for _ in range(nc)]
        cum = []
        tot = 0.0
        for w in weights:
            tot += w
            cum.append(tot)
        got = 0
        while got < N:
            r = rng.random() * tot
            ci = 0
            while ci < nc - 1 and cum[ci] < r:
                ci += 1
            cx, cy = centers[ci]
            sg = sigmas[ci]
            x = int(round(rng.gauss(cx, sg)))
            y = int(round(rng.gauss(cy, sg)))
            if 0 <= x <= 100000 and 0 <= y <= 100000:
                key = x * 100001 + y
                if key not in used:
                    used.add(key)
                    pts.append((x, y))
                    got += 1
    lines = [str(N)] + [f"{x} {y}" for x, y in pts]
    tmp = p.with_suffix(".tmp")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.replace(tmp, p)
    return p


def eval_one(cmd_list: list[str], seed: int, tl_sec: float) -> dict[str, Any]:
    in_path = ensure_input(seed)
    out_path = CACHE / f"tmp_out_{os.getpid()}_{seed}.txt"
    t0 = time.perf_counter()
    try:
        with open(in_path, "rb") as fin, open(out_path, "wb") as fout:
            # The benchmark runner takes an explicit trusted solver path.
            p = subprocess.run(cmd_list, stdin=fin, stdout=fout, stderr=subprocess.PIPE, timeout=tl_sec)  # nosec B603
        ms = (time.perf_counter() - t0) * 1000.0
        if p.returncode != 0:
            return {"seed": seed, "valid": False, "score": 0, "ms": ms, "reason": f"RE(exit={p.returncode})"}
        if ms > tl_sec * 1000.0:
            return {"seed": seed, "valid": False, "score": 0, "ms": ms, "reason": f"TLE({ms:.0f}ms)"}
        # Run the local scorer with the two generated paths as separate arguments.
        sc = subprocess.run([str(SCORER_BIN), str(in_path), str(out_path)], capture_output=True, text=True, timeout=15)  # nosec B603
        kv = dict(tok.split("=", 1) for tok in sc.stdout.strip().split() if "=" in tok)
        if sc.returncode == 0 and kv.get("VALID") == "1":
            return {
                "seed": seed, "valid": True, "score": int(kv["SCORE"]),
                "mack": int(kv["MACK"]), "sard": int(kv["SARD"]),
                "verts": int(kv["VERTS"]), "perim": int(kv["PERIM"]), "ms": ms,
            }
        return {"seed": seed, "valid": False, "score": 0, "ms": ms, "reason": kv.get("REASON", sc.stdout.strip())}
    except subprocess.TimeoutExpired:
        return {"seed": seed, "valid": False, "score": 0, "ms": tl_sec * 1000.0, "reason": "TLE"}
    finally:
        if out_path.is_file():
            out_path.unlink()


def main() -> None:
    ap = argparse.ArgumentParser(description="Exact AHC039 Parallel Benchmark Evaluator")
    ap.add_argument("target", help="Compiled binary or .py script")
    ap.add_argument("--cases", type=int, default=20)
    ap.add_argument("--start-seed", type=int, default=0)
    ap.add_argument("--tl", type=float, default=2.0, help="Per-case time limit in seconds (default 2.0)")
    ap.add_argument("--workers", type=int, default=min(8, os.cpu_count() or 4))
    ns = ap.parse_args()

    if ns.cases < 1 or ns.workers < 1 or not (0 < ns.tl < math.inf):
        ap.error("cases, workers, and time limit must be positive and finite")
    ensure_scorer()
    seeds = list(range(ns.start_seed, ns.start_seed + ns.cases))
    for s in seeds:
        ensure_input(s)

    target = Path(ns.target).expanduser().resolve()
    cmd = [sys.executable, str(target)] if target.suffix == ".py" else [str(target)]

    with concurrent.futures.ThreadPoolExecutor(max_workers=ns.workers) as ex:
        results = list(ex.map(lambda s: eval_one(cmd, s, ns.tl), seeds))

    invalid = [r for r in results if not r["valid"]]
    scores = [r["score"] for r in results]
    mean_sc = statistics.mean(scores) if scores else 0.0
    proj_150 = round(mean_sc * 150.0, 1)
    max_ms = round(max((r["ms"] for r in results), default=0.0), 1)
    avg_ms = round(statistics.mean([r["ms"] for r in results]), 1) if results else 0.0
    avg_verts = round(statistics.mean([r["verts"] for r in results if r["valid"]]), 1) if len(invalid) < len(results) else 0.0
    avg_perim_pct = round(100.0 * statistics.mean([r["perim"] for r in results if r["valid"]]) / 400000.0, 1) if len(invalid) < len(results) else 0.0

    # AtCoder rule: ANY illegal output or TLE invalidates the whole submission -> score=0
    valid_all = (len(invalid) == 0)
    diag = (
        f"proj_150={proj_150} | mean={mean_sc:.1f}/case | min={min(scores)} | max={max(scores)} | "
        f"avg_verts={avg_verts}/1000 | avg_perim={avg_perim_pct}% | avg_ms={avg_ms} | max_ms={max_ms}/{int(ns.tl*1000)}ms"
        if valid_all
        else f"INVALID on {len(invalid)}/{len(results)} cases: " + ", ".join(f"seed{r['seed']}:{r['reason']}" for r in invalid[:5])
    )
    payload = {
        "score": proj_150 if valid_all else 0.0,
        "valid": valid_all,
        "case_scores": {str(row["seed"]): row["score"] for row in results},
        "cases": len(results),
        "valid_cases": len(results) - len(invalid),
        "mean_per_case": round(mean_sc, 1),
        "min_case": min(scores),
        "max_case": max(scores),
        "avg_verts": avg_verts,
        "avg_perim_pct": avg_perim_pct,
        "avg_time_ms": avg_ms,
        "max_time_ms": max_ms,
        "diagnostics": diag,
    }
    print("ORION_EVAL_JSON:" + json.dumps(payload))


if __name__ == "__main__":
    main()
