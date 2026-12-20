"""Exercise both production entry points over stdio with a loopback model fixture."""

import contextlib
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

root = Path(__file__).resolve().parents[1]
calls: list[tuple[str, str]] = []


class Responder(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        pass

    def do_POST(self) -> None:
        row = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        assert self.path == "/v1/chat/completions"
        assert "99372311" not in json.dumps(row) and "99372312" not in json.dumps(row)
        prompt = row["messages"][-1]["content"]
        role = row["messages"][0]["content"]
        calls.append((row["model"], role))
        if "Return only JSON" in prompt and "claims" in prompt:
            answer = json.dumps(
                {"claims": [{"line": 1, "stdin": "4", "claim": "wrong"}, {"line": 1, "stdin": "5", "claim": "false"}]}
            )
        elif "HOSTILE TEST SUITE MANDATE" in prompt:
            answer = "~~~python\nimport candidate\nassert candidate.add(3,4)==7\nprint('TEX_PASS')\n~~~"
        elif "ISLAND MANDATE" in prompt:
            answer = "~~~python\nprint(22) #2\n~~~"
        elif "Produce one complete" in prompt:
            answer = "~~~python\nprint(int(input())+1)\n~~~"
        elif "ROLE" in prompt or "STRATEGY" in prompt or "MANDATE" in prompt or "complete" in prompt or "code" in role:
            answer = "~~~python\ndef add(a,b): return a+b\n~~~"
        else:
            answer = "fixture response"
        raw = json.dumps(
            {
                "choices": [{"message": {"content": answer.replace("~~~", chr(96) * 3)}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 20},
            }
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


@contextlib.contextmanager
def server(name: str, env: dict[str, str], cwd: Path) -> Iterator[Callable[..., str]]:
    p = subprocess.Popen(
        [sys.executable, "-B", str(root / "antigravity_ui" / name)],
        cwd=cwd,
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )

    stdin, stdout, errors = p.stdin, p.stdout, p.stderr
    assert stdin and stdout and errors

    def req(method: str, **params: Any) -> dict[str, Any]:
        stdin.write(json.dumps(dict(jsonrpc="2.0", id=1, method=method, params=params)) + "\n")
        stdin.flush()
        line = stdout.readline()
        assert line, errors.read(500)
        msg = json.loads(line)
        assert "error" not in msg and not msg["result"].get("isError"), str(msg)[:800]
        result = msg["result"]
        assert isinstance(result, dict)
        return result

    def call(name: str, **args: Any) -> str:
        start = time.monotonic()
        content = req("tools/call", name=name, arguments=args)["content"][0]["text"]
        assert not content.startswith("[ERROR]"), content[:500]
        try:
            obj = json.loads(content)
        except ValueError:
            obj = None
        if isinstance(obj, dict) and "job_id" in obj and obj.get("state") == "submitted":
            identifier = obj["job_id"]
            print("start", name, round((time.monotonic() - start) * 1000, 2), "ms", flush=True)
            assert req("ping") == {}
            for _ in range(3000):
                status = json.loads(
                    req("tools/call", name="orion_job_status", arguments={"job_id": identifier})["content"][0]["text"]
                )
                assert status["state"] != "failed", status
                if status["state"] == "completed":
                    content = status["result"]
                    break
                time.sleep(0.02)
            else:
                raise AssertionError("job deadline")
        print("passed", name, flush=True)
        assert isinstance(content, str)
        return content

    try:
        print(req("initialize", protocolVersion="2024-11-05")["serverInfo"], flush=True)
        tools = req("tools/list")["tools"]
        print(len(tools), "tools", flush=True)
        yield call
    finally:
        stdin.close()
        p.wait(timeout=15)
        stderr = errors.read()
        assert p.returncode == 0 and not stderr, stderr[:500]


def main() -> None:
    if not __debug__:
        raise RuntimeError("These integration tests require assertions enabled.")
    with tempfile.TemporaryDirectory(prefix="orion live ") as temp:
        td = Path(temp)
        ws = td / "example"
        ws.mkdir()
        (ws / "solve.py").write_text("print(int(input())+1)")
        tv = td / ".titan-verify"
        tv.mkdir()
        server_http = ThreadingHTTPServer(("127.0.0.1", 0), Responder)
        threading.Thread(target=server_http.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{server_http.server_port}/v1"
        env = {
            k: os.environ[k]
            for k in (
                "SYSTEMROOT",
                "PATH",
                "PATHEXT",
                "COMSPEC",
                "PROGRAMFILES",
                "PROGRAMFILES(X86)",
                "PROGRAMDATA",
                "RUSTUP_HOME",
                "CARGO_HOME",
                "LIB",
                "LIBPATH",
                "INCLUDE",
                "LD_LIBRARY_PATH",
            )
            if k in os.environ
        }
        env.setdefault("RUSTUP_HOME", str(Path.home() / ".rustup"))
        env.setdefault("CARGO_HOME", str(Path.home() / ".cargo"))
        env.update(
            HOME=temp,
            USERPROFILE=temp,
            APPDATA=temp,
            LOCALAPPDATA=temp,
            TEMP=temp,
            TMP=temp,
            LANG="C.UTF-8",
            PYTHONUTF8="1",
            PYTHONDONTWRITEBYTECODE="1",
            NO_PROXY="127.0.0.1,localhost",
        )
        python = f'"{sys.executable}"'
        (tv / "providers.json").write_text(json.dumps({"fixture": {"api_key": "fixture", "base_url": url}}))
        pool = ["fixture::m" + str(i) for i in range(10)]
        modes = json.dumps(
            {"intelligence": {"primary": pool[0], "active_10": pool, "critics": pool[1:]}, "titan": pool[:1]}
        )
        (tv / "mode_models.json").write_text(modes)
        with server("orion_redteam_mcp.py", env, td) as call:
            assert "active(10)" in call("redteam_status")
            assert "10/10" in call("run_redteam", prompt="panel", max_models=10)
            before = len(calls)
            panel = json.loads(
                call(
                    "run_redteam",
                    prompt="review",
                    efficiency="economy",
                    max_models=6,
                    limits={"max_requests": 2, "rates": {"*": [2, 5]}},
                )
            )
            assert len(calls) - before == panel["usage"]["requests"] == 2
            assert panel["usage"]["reported_cost_usd"] == 0.0006 and "2/6" in panel["report"]
        with server("orion_intelligence_mcp.py", env, td) as call:
            assert "scout_mode=titan" in call("intelligence_status")
            assert "strategies" in call("metacog_plan", task="Optimize AHC014")
            assert json.loads(
                call(
                    "metacog_verify_sandbox",
                    code="input();print(sum(map(int,input().split())))",
                    fuzz={"kind": "array_sum", "count": 5},
                )
            )["verified"]
            assert json.loads(
                call(
                    "metacog_dialectic_solve",
                    task="Implement successor",
                    draft_code="print(0)",
                    expected_outputs={"0": "1", "3": "4"},
                )
            )["verified"]
            assert "pattern_stats" in call("metacog_discipline_memory", action="query")
            assert "solve.py" in call("forge_index_repo", repo_path=str(ws))
            patch = "<<<FILE: b.py>>>\nprint(42)\n<<<END_FILE>>>"
            assert not json.loads(
                call(
                    "forge_apply_and_verify",
                    repo_path=str(ws),
                    patch_text=patch,
                    verify_cmd=f'{python} -c "raise SystemExit(1)"',
                )
            )["committed"]
            assert not (ws / "b.py").exists()
            applied = json.loads(
                call("forge_apply_and_verify", repo_path=str(ws), patch_text=patch, verify_cmd=f"{python} b.py")
            )
            assert applied["committed"], applied
            assert (ws / "b.py").read_text() == "print(42)\n"
            assert json.loads(call("adaptive_solve", task="What is a byte?"))["model_calls"] == 1
            assert (
                json.loads(
                    call(
                        "adaptive_solve", task="Analyze tradeoffs and prove bounds", kind="analysis", repo_path=str(ws)
                    )
                )["model_calls"]
                == 3
            )
            local_start = len(calls)
            assert json.loads(
                call("solve_constraints", weights={"speed": 5, "exact": 7}, clauses=[["!speed", "!exact"]])
            )["selected"] == ["exact"]
            batch = json.loads(call("challenge_cases", kind="shortest_paths", inputs=["3 1 1\n1 2 7\n"]))
            assert batch["expected_outputs"] == {"3 1 1\n1 2 7\n": "-1 0 7"}
            report = json.loads(
                call(
                    "research_evidence",
                    query="solver cache",
                    sources={"note": "Solver cache is 64 MB.", "new": "Solver cache is 32 MB."},
                    answer="64 MB [E1], also [E77]",
                )
            )
            assert report["conflicts"] and report["citations"]["unknown"] == ["E77"]
            draft = "import bisect\ninput()\nt=[]\nfor x in map(int,input().split()):\n i=bisect.bisect_right(t,x)\n t[i:i+1]=[x]\nprint(len(t))"
            fixed = json.loads(
                call(
                    "repair_program", draft_code=draft, challenge={"kind": "lis_length", "count": 6, "holdout_count": 6}
                )
            )
            assert fixed["verified"] and fixed["repair"]["edits"] and not fixed["model_calls"]
            induced = json.loads(
                call(
                    "synthesize_program",
                    expected_outputs={"2 1": "1", "4 9": "5", "0 0": "0", "-9 2": "11"},
                    holdout_outputs={"20 -10": "30"},
                )
            )
            assert induced["verified"] and not induced["model_calls"]
            assert json.loads(
                call(
                    "adaptive_solve", task="sum", synthesis={}, expected_outputs={"2 1": "3", "4 9": "13", "-5 3": "-2"}
                )
            )["verified"]
            assert (
                json.loads(
                    call(
                        "adaptive_solve",
                        task="repair",
                        draft_code="print(0)",
                        expected_outputs={"x": "3"},
                        repair_budget=3,
                    )
                )["verified"]
                is False
            )
            assert len(calls) == local_start
            print("V11 local workflows made zero provider requests", flush=True)
            guided = json.loads(
                call(
                    "adaptive_solve",
                    task="solver cache",
                    kind="analysis",
                    local_only=False,
                    sources={"a": "Solver cache 32.", "b": "Solver cache 64."},
                )
            )
            assert (
                guided["research"]["conflicts"]
                and guided["model_calls"] == 3
                and guided["citations"]["missing_citations"]
            )
            before_compare = len(calls)
            blind = {
                "holdout_outputs": {"99372311": "99372312", "22": "23"},
                "challengers": {"prior": {"outputs": {"99372311": "0", "22": "23"}}},
            }
            report = json.loads(call("compare_solutions", candidate={"code": "print(int(input())+1)"}, **blind))
            assert len(calls) == before_compare and report["verified"] and report["comparisons"]["prior"]["wins"] == 1
            trial = json.loads(
                call(
                    "adaptive_solve",
                    task="Implement and prove correctness of the integer successor",
                    expected_outputs={"1": "2"},
                    **blind,
                )
            )
            assert trial["verified"] and trial["model_calls"] in (1, 2) and trial["holdout"]["candidate"]["passed"] == 2
            start = len(calls)
            first = json.loads(
                call(
                    "adaptive_solve",
                    task="Implement and prove integer successor",
                    efficiency="economy",
                    limits={"rates": {"*": [2, 5]}, "max_requests": 1},
                    reuse_verified=True,
                    expected_outputs={"3": "4"},
                    **blind,
                )
            )
            assert first["usage"]["requests"] == len(calls) - start == 1 and first["verified"]
            assert first["usage"]["reported_cost_usd"] == 0.0003
            repeated = json.loads(
                call(
                    "adaptive_solve",
                    task="Implement and prove integer successor",
                    efficiency="economy",
                    reuse_verified=True,
                    expected_outputs={"3": "4"},
                    **blind,
                )
            )
            assert repeated["reuse"] == "replayed" and repeated["verified"] and len(calls) == start + 1
            blocked = json.loads(call("adaptive_solve", task="What's a byte?", limits={"max_requests": 0}))
            assert blocked["status"] == "resource_limit" and len(calls) == start + 1
            assert json.loads(
                call(
                    "adaptive_solve",
                    task="Implement",
                    drafts=["print(0)", "print(int(input())+1)"],
                    expected_outputs={"0": "1"},
                    **blind,
                )
            )["verified"]
            assert len(calls) == start + 1
            usage = json.loads(call("orion_usage"))
            assert usage["cached_programs"] == 1 and usage["zero_request_solves"] >= 3
            print("V12 budgets, prices, replay, portfolio and usage passed", flush=True)
            before_audit = len(calls)
            report = json.loads(
                call("deep_debate_audit", file_paths=[str(ws / "solve.py")], expected_outputs={"4": "4", "5": "6"})
            )
            assert len(report["reproduced_failures"]) == 1 and report["rejected"] == 6, report
            assert len({model for model, _ in calls[before_audit:]}) == 6
            (ws / "eval.py").write_text(
                "import sys,json\nn=int(open(sys.argv[1]).read().split('#')[-1]);print(json.dumps(dict(valid=True,score=n,case_scores={str(i):i+n for i in range(4)})))"
            )
            call(
                "evolve_init",
                run_id="demo",
                task="fixture",
                eval_cmd=f'{python} eval.py "{{src}}"',
                language="python",
                workdir=str(ws),
                seed_code="print(11) #1",
                islands=[{"name": "one", "strategy": "simple"}],
            )
            result = call("evolve_step", run_id="demo")
            assert '"new_global_best": true' in result, result[:800]
            assert json.loads(call("evolve_forget_epoch", run_id="demo"))["new_epoch"] == 1
            call("evolve_status", run_id="demo")
            before_tex = len(calls)
            assert "PASSED GENERATED TESTS" in (
                tex := call("tex_cross_eval", task="Implement add(a,b)", num_candidates=2, num_test_suites=2, rounds=1)
            ), tex[:900]
            assert len({model for model, _ in calls[before_tex : before_tex + 4]}) == 4
            call("hyperion_solve", task="Identify the invariant.", iterations=1, branch_factor=2)
            call("deep_architect", task="Compare representations", repo_path=str(ws))
            call(
                "best_of_n_tournament",
                task="Write add(a,b)",
                test_code="from candidate import add\nassert add(1,2)==3",
                repo_path=str(ws),
            )
            call("bandit_sync_routing")
        assert (tv / "mode_models.json").read_text() == modes
        server_http.shutdown()
        server_http.server_close()
        print("loopback calls:", len(calls), "independent roles:", len(set(role for _, role in calls)))


if __name__ == "__main__":
    main()
