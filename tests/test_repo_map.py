"""TDD tests for fast AST symbol and dependency mapping (titan-map)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from titan_verify import repo_map


def test_python_ast_symbols_imports_and_call_edges(tmp_path: Path) -> None:
    """Extracts Python definitions, imports, and call edges while excluding cache dirs."""
    pkg = tmp_path / "app"
    pkg.mkdir()
    (tmp_path / ".venv").mkdir()
    (tmp_path / ".venv" / "ignored.py").write_text("def should_ignore():\n    pass\n", encoding="utf-8")

    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "math_ops.py").write_text(
        "def clamp(val: float, lo: float, hi: float) -> float:\n"
        "    return max(lo, min(hi, val))\n",
        encoding="utf-8",
    )
    (pkg / "runner.py").write_text(
        "from app.math_ops import clamp\n\n"
        "class Engine:\n"
        "    def step(self, x: float) -> float:\n"
        "        return clamp(x, 0.0, 1.0)\n\n"
        "def run_once() -> float:\n"
        "    eng = Engine()\n"
        "    return eng.step(2.0)\n",
        encoding="utf-8",
    )

    rmap = repo_map.build_repo_map(tmp_path)
    paths = {f.path for f in rmap.files}
    assert "app/math_ops.py" in paths
    assert "app/runner.py" in paths
    assert ".venv/ignored.py" not in paths

    defs = repo_map.find_definitions(rmap, "clamp")
    assert len(defs) == 1
    assert defs[0].file == "app/math_ops.py"
    assert defs[0].kind == "function"
    assert defs[0].line == 1
    assert defs[0].signature == "(val, lo, hi) -> float"

    # Boundary check: return annotation length == 40 kept, > 40 omitted
    (pkg / "ret_bounds.py").write_text(
        "def keep_40() -> " + ("A" * 40) + ":\n    pass\n"
        "def drop_41() -> " + ("B" * 41) + ":\n    pass\n",
        encoding="utf-8",
    )
    rmap_ret = repo_map.build_repo_map(tmp_path)
    assert repo_map.find_definitions(rmap_ret, "keep_40")[0].signature == f"() -> {'A' * 40}"
    assert repo_map.find_definitions(rmap_ret, "drop_41")[0].signature == "()"

    callers = repo_map.find_callers(rmap, "clamp")
    assert any(edge.caller == "Engine.step" and edge.file == "app/runner.py" for edge in callers)

    runner_idx = next(f for f in rmap.files if f.path == "app/runner.py")
    assert any("app.math_ops:clamp" in imp for imp in runner_idx.imports)


def test_polyglot_regex_extractors_ts_rust_cpp_go_sql(tmp_path: Path) -> None:
    """Indexes TS/JS, Rust, C++, Go, and SQL files without external parsers."""
    (tmp_path / "ui.ts").write_text(
        "import { render } from './dom';\n"
        "export function updateView(id: string): void { render(id); }\n",
        encoding="utf-8",
    )
    (tmp_path / "core.rs").write_text(
        "use std::cmp::min;\n"
        "pub struct State { pub count: usize }\n"
        "pub fn advance(s: &mut State) { helper(s.count); }\n",
        encoding="utf-8",
    )
    (tmp_path / "sim.cpp").write_text(
        "#include <vector>\n"
        "struct Particle { double x; };\n"
        "double step_sim(double dt) { return clamp_dt(dt); }\n",
        encoding="utf-8",
    )
    (tmp_path / "srv.go").write_text(
        'import "fmt"\n'
        "type Config struct { Port int }\n"
        "func StartServer(c Config) { fmt.Println(c.Port) }\n",
        encoding="utf-8",
    )
    (tmp_path / "metrics.sql").write_text(
        "\nCREATE TABLE orders (id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL);\n"
        "CREATE VIEW user_orders AS SELECT o.id FROM orders o JOIN users u ON o.user_id = u.id;\n",
        encoding="utf-8",
    )

    rmap = repo_map.build_repo_map(tmp_path)
    by_path = {f.path: f for f in rmap.files}

    ts_sym = next(s for s in by_path["ui.ts"].symbols if s.name == "updateView")
    assert ts_sym.line == 2
    assert any(c.callee == "render" and c.line == 2 for c in by_path["ui.ts"].calls)
    rs_adv = next(s for s in by_path["core.rs"].symbols if s.name == "advance")
    assert rs_adv.line == 3
    assert any(s.name == "State" and s.line == 2 for s in by_path["core.rs"].symbols)
    assert any(s.name == "step_sim" and s.line == 3 for s in by_path["sim.cpp"].symbols)
    assert any(s.name == "StartServer" and s.line == 3 for s in by_path["srv.go"].symbols)
    assert any(s.name == "orders" and s.kind == "table" and s.line == 2 for s in by_path["metrics.sql"].symbols)
    assert any(s.name == "user_orders" and s.kind == "view" and s.line == 3 for s in by_path["metrics.sql"].symbols)


def test_repo_map_speed_budget_and_cli_json(tmp_path: Path) -> None:
    """Indexes 80 synthetic files under 0.2s and supports --json and --symbol CLI flags."""
    for i in range(80):
        (tmp_path / f"mod_{i}.py").write_text(
            f"def fn_{i}(x: int) -> int:\n    return x + {i}\n",
            encoding="utf-8",
        )
    (tmp_path / "entry.py").write_text(
        "from mod_0 import fn_0\n\ndef main() -> int:\n    return fn_0(1)\n",
        encoding="utf-8",
    )

    rmap = repo_map.build_repo_map(tmp_path)
    assert len(rmap.files) == 81
    assert rmap.elapsed_ms < 200.0

    proc = subprocess.run(
        [sys.executable, "-m", "titan_verify.repo_map", str(tmp_path), "--json", "--symbol", "fn_0"],
        capture_output=True,
        text=True,
        check=True,
    )
    payload = json.loads(proc.stdout)
    assert payload["symbol"] == "fn_0"
    assert len(payload["definitions"]) == 1
    assert len(payload["callers"]) == 1
