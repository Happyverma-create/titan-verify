"""Cross-platform Kaggle Cloud job runner with multi-file tar.gz bundling."""

from __future__ import annotations

import argparse
import base64
import gzip
import importlib.util
import io
import json
import os
import re
import shlex
import shutil
import subprocess  # nosec B404
import sys
import tarfile
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

EXCLUDED_DIRS: frozenset[str] = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        "__pycache__",
        ".venv",
        "venv",
        ".mypy_cache",
        ".ruff_cache",
        ".pytest_cache",
        ".hypothesis",
        "node_modules",
        "dist",
        "build",
        ".kaggle",
        "current_job",
        ".titan_kaggle_output",
        ".tox",
        ".nox",
    }
)

EXCLUDED_EXACT_FILES: frozenset[str] = frozenset(
    {
        "kaggle.json",
        "access_token",
        "openrouter_key",
        "credentials.json",
        ".env",
    }
)

EXCLUDED_PREFIXES: tuple[str, ...] = (".env.", "secrets.")
EXCLUDED_SUFFIXES: tuple[str, ...] = (
    ".pyc",
    ".pyo",
    ".key",
    ".pem",
    ".p12",
    ".pfx",
    ".secret",
    ".bak",
)


@dataclass(frozen=True)
class KaggleAuth:
    """Resolved Kaggle authentication metadata without storing secret values."""

    username: str
    auth_mode: str  # "kaggle.json", "access_token+username", or "env"
    kaggle_dir: Path


@dataclass(frozen=True)
class BundleResult:
    """Result of deterministic multi-file ``tar.gz`` directory bundling."""

    archive_bytes: bytes
    files: tuple[str, ...]
    raw_bytes: int


@dataclass(frozen=True)
class KaggleJobResult:
    """Outcome of a Kaggle kernel push and polling cycle."""

    returncode: int
    status: str
    kernel_id: str
    output_dir: Path
    log_text: str


def sanitize_slug(title: str) -> str:
    """Normalize a kernel title into a valid Kaggle kernel slug."""
    cleaned = re.sub(r"[^a-z0-9-]+", "-", title.strip().lower()).strip("-")
    if not cleaned:
        return "titan-verify-job"
    return cleaned[:50].rstrip("-") or "titan-verify-job"


_DATASET_SOURCE_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


def validate_dataset_sources(dataset_sources: Sequence[str] | None) -> tuple[str, ...]:
    """Validate Kaggle ``dataset_sources`` entries strictly as ``user/slug`` identifiers."""
    if not dataset_sources:
        return ()
    validated: list[str] = []
    for raw in dataset_sources:
        cleaned = raw.strip()
        if not _DATASET_SOURCE_RE.match(cleaned) or ".." in cleaned:
            raise ValueError(
                f"Invalid dataset source {raw!r}: expected 'user/slug' format."
            )
        if cleaned not in validated:
            validated.append(cleaned)
    return tuple(validated)


def is_excluded_dir(dirname: str) -> bool:
    """Return True if a directory should be pruned during bundle traversal."""
    return dirname in EXCLUDED_DIRS or dirname.endswith(".egg-info")


def is_excluded_file(filename: str) -> bool:
    """Return True if a file is a secret, backup, or compiled cache artifact."""
    lower = filename.lower()
    return (
        lower in EXCLUDED_EXACT_FILES
        or any(lower.startswith(prefix) for prefix in EXCLUDED_PREFIXES)
        or any(lower.endswith(suffix) for suffix in EXCLUDED_SUFFIXES)
    )


def resolve_kaggle_credentials(
    kaggle_dir: Path | None = None,
    username_override: str | None = None,
) -> KaggleAuth:
    """Resolve Kaggle credentials from ``kaggle.json``, ``access_token``+``username``, or env."""
    env_cfg = os.environ.get("KAGGLE_CONFIG_DIR")
    resolved_dir = kaggle_dir if kaggle_dir is not None else (
        Path(env_cfg) if env_cfg else Path.home() / ".kaggle"
    )

    override_user = username_override.strip() if username_override else ""
    env_user = os.environ.get("KAGGLE_USERNAME", "").strip()
    env_secret = (
        os.environ.get("KAGGLE_KEY", "").strip()
        or os.environ.get("KAGGLE_API_TOKEN", "").strip()
    )

    kaggle_json_path = resolved_dir / "kaggle.json"
    if kaggle_json_path.is_file():
        try:
            payload = json.loads(kaggle_json_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise RuntimeError(f"Failed to parse {kaggle_json_path}: {exc}") from exc
        if isinstance(payload, dict):
            json_user = str(payload.get("username", "")).strip()
            json_secret = str(payload.get("key") or payload.get("token") or "").strip()
            effective_user = override_user or json_user
            if effective_user and json_secret:
                return KaggleAuth(
                    username=effective_user,
                    auth_mode="kaggle.json",
                    kaggle_dir=resolved_dir,
                )

    access_token_path = resolved_dir / "access_token"
    username_path = resolved_dir / "username"
    if access_token_path.is_file():
        token_present = bool(access_token_path.read_text(encoding="utf-8").strip())
        file_user = (
            username_path.read_text(encoding="utf-8").strip()
            if username_path.is_file()
            else ""
        )
        effective_user = override_user or file_user or env_user
        if token_present and effective_user:
            return KaggleAuth(
                username=effective_user,
                auth_mode="access_token+username",
                kaggle_dir=resolved_dir,
            )
        if token_present and not effective_user:
            raise RuntimeError(
                f"Found {access_token_path} but no username. Create {username_path}, "
                "set KAGGLE_USERNAME, or pass --username."
            )

    effective_env_user = override_user or env_user
    if effective_env_user and env_secret:
        return KaggleAuth(
            username=effective_env_user,
            auth_mode="env",
            kaggle_dir=resolved_dir,
        )

    raise RuntimeError(
        f"No Kaggle credentials found in {resolved_dir}. Provide either "
        "kaggle.json (username + key), access_token + username files, or "
        "KAGGLE_USERNAME + KAGGLE_API_TOKEN/KAGGLE_KEY environment variables."
    )


def find_kaggle_command() -> list[str]:
    """Locate the Kaggle CLI executable across Windows, macOS, and Linux."""
    exe_name = "kaggle.exe" if os.name == "nt" else "kaggle"
    found = shutil.which("kaggle")
    if found:
        return [found]

    candidate_bins = (
        Path(sys.executable).resolve().parent / exe_name,
        Path.home() / ".local" / "bin" / exe_name,
    )
    for candidate in candidate_bins:
        if candidate.is_file():
            return [str(candidate)]

    if importlib.util.find_spec("kaggle") is not None:
        return [sys.executable, "-m", "kaggle"]

    raise FileNotFoundError(
        "Kaggle CLI not found. Install it via: pip install kaggle"
    )


def build_tar_gz_bundle(
    source_dir: Path,
    max_bytes: int = 4 * 1024 * 1024,
    max_files: int = 2000,
) -> BundleResult:
    """Create a deterministic ``tar.gz`` archive of ``source_dir`` excluding secrets/caches."""
    root = source_dir.resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"Bundle directory does not exist: {root}")

    collected_files: list[str] = []
    raw_bytes = 0
    buf = io.BytesIO()

    with (
        gzip.GzipFile(fileobj=buf, mode="wb", mtime=0) as gz_file,
        tarfile.TarFile(fileobj=gz_file, mode="w") as tar,
    ):
        for dirpath, dirnames, filenames in os.walk(root, topdown=True, followlinks=False):
            dirnames[:] = sorted(d for d in dirnames if not is_excluded_dir(d))
            rel_dir = Path(dirpath).relative_to(root)
            for filename in sorted(filenames):
                if is_excluded_file(filename):
                    continue
                full_path = Path(dirpath) / filename
                if full_path.is_symlink() or not full_path.is_file():
                    continue
                rel_path = (rel_dir / filename) if str(rel_dir) != "." else Path(filename)
                arcname = PurePosixPath(*rel_path.parts).as_posix()
                if arcname.startswith("/") or ".." in PurePosixPath(arcname).parts:
                    raise ValueError(f"Unsafe archive path rejected: {arcname!r}")

                data = full_path.read_bytes()
                raw_bytes += len(data)
                if raw_bytes > max_bytes * 4:
                    raise ValueError(
                        f"Uncompressed bundle exceeds limit ({max_bytes * 4} bytes)"
                    )
                if len(collected_files) >= max_files:
                    raise ValueError(f"Bundle file count exceeds limit ({max_files})")

                info = tarfile.TarInfo(name=arcname)
                info.size = len(data)
                info.mode = 0o644
                info.mtime = 0
                info.uid = 0
                info.gid = 0
                info.uname = ""
                info.gname = ""
                tar.addfile(info, io.BytesIO(data))
                collected_files.append(arcname)

    if not collected_files:
        raise ValueError(f"No non-excluded files found to bundle in {root}")

    archive_bytes = buf.getvalue()
    if len(archive_bytes) > max_bytes:
        raise ValueError(
            f"Compressed tar.gz bundle ({len(archive_bytes)} bytes) exceeds max {max_bytes} bytes"
        )
    return BundleResult(
        archive_bytes=archive_bytes,
        files=tuple(collected_files),
        raw_bytes=raw_bytes,
    )


def build_bootstrap_main_py(
    bundle_gz_bytes: bytes | None = None,
    script_code: str | None = None,
    cmd: Sequence[str] | None = None,
    pip_packages: Sequence[str] | None = None,
) -> str:
    """Generate a self-contained Kaggle ``main.py`` wrapper."""
    if bundle_gz_bytes is None and script_code is None and not cmd:
        raise ValueError("Provide a script, a --dir bundle, or a command to execute.")

    lines: list[str] = [
        "from __future__ import annotations",
        "",
        "import base64",
        "import io",
        "import os",
        "import runpy",
        "import subprocess",
        "import sys",
        "import tarfile",
        "import tempfile",
        "from pathlib import Path, PurePosixPath",
        "",
    ]

    if bundle_gz_bytes is not None:
        encoded = base64.b64encode(bundle_gz_bytes).decode("ascii")
        chunks = [encoded[i : i + 100] for i in range(0, len(encoded), 100)]
        lines.append("BUNDLE_B64 = (")
        for chunk in chunks:
            lines.append(f"    {chunk!r}")
        lines.extend(
            [
                ")",
                "",
                "def _extract_bundle(target_dir: Path) -> None:",
                "    raw = base64.b64decode(BUNDLE_B64.encode('ascii'))",
                "    target_resolved = target_dir.resolve()",
                "    with tarfile.open(fileobj=io.BytesIO(raw), mode='r:gz') as tar:",
                "        for member in tar.getmembers():",
                "            rel = PurePosixPath(member.name)",
                "            if rel.is_absolute() or '..' in rel.parts:",
                "                raise RuntimeError(f'Blocked unsafe tar member: {member.name!r}')",
                "            if member.issym() or member.islnk() or member.isdev():",
                "                raise RuntimeError(f'Blocked link/device member: {member.name!r}')",
                "            dest = (target_resolved / Path(*rel.parts)).resolve()",
                "            if dest != target_resolved and target_resolved not in dest.parents:",
                "                raise RuntimeError(f'Blocked path escape: {member.name!r}')",
                "            if member.isdir():",
                "                dest.mkdir(parents=True, exist_ok=True)",
                "            elif member.isfile():",
                "                dest.parent.mkdir(parents=True, exist_ok=True)",
                "                src_stream = tar.extractfile(member)",
                "                if src_stream is None:",
                "                    raise RuntimeError(f'Missing stream for {member.name!r}')",
                "                with src_stream:",
                "                    dest.write_bytes(src_stream.read())",
                "",
            ]
        )

    lines.append("def main() -> None:")
    lines.append("    work_dir = Path.cwd()")
    if bundle_gz_bytes is not None:
        lines.extend(
            [
                "    workspace = work_dir / 'titan_workspace'",
                "    workspace.mkdir(parents=True, exist_ok=True)",
                "    _extract_bundle(workspace)",
                "    os.chdir(workspace)",
                "    sys.path.insert(0, str(workspace))",
                "    prev_pypath = os.environ.get('PYTHONPATH', '')",
                "    os.environ['PYTHONPATH'] = (",
                "        f'{workspace}{os.pathsep}{prev_pypath}' if prev_pypath else str(workspace)",
                "    )",
            ]
        )

    if pip_packages:
        pkg_list = list(pip_packages)
        lines.extend(
            [
                f"    pip_pkgs = {pkg_list!r}",
                "    subprocess.run([sys.executable, '-m', 'pip', 'install', '-q', *pip_pkgs], check=True)",
            ]
        )

    if script_code is not None:
        lines.extend(
            [
                f"    entry_code = {script_code!r}",
                "    with tempfile.NamedTemporaryFile(",
                "        mode='w', encoding='utf-8', suffix='.py', delete=False",
                "    ) as tmp:",
                "        tmp.write(entry_code)",
                "        runner_path = Path(tmp.name)",
                "    try:",
                "        runpy.run_path(str(runner_path), run_name='__main__')",
                "    finally:",
                "        runner_path.unlink(missing_ok=True)",
            ]
        )
    else:
        effective_cmd = list(cmd) if cmd else [sys.executable, "-m", "pytest", "-q", "--tb=short"]
        lines.extend(
            [
                f"    run_cmd = {effective_cmd!r}",
                "    if run_cmd and run_cmd[0] == '__PYTHON__':",
                "        run_cmd = [sys.executable, *run_cmd[1:]]",
                "    subprocess.run(run_cmd, check=True)",
            ]
        )

    lines.extend(["", "if __name__ == '__main__':", "    main()", ""])
    return "\n".join(lines)


def _collect_logs(out_dir: Path) -> str:
    """Read available ``.log`` and ``.txt`` outputs from a Kaggle output directory."""
    chunks: list[str] = []
    for log_file in sorted(out_dir.glob("*.log")):
        chunks.append(log_file.read_text(encoding="utf-8", errors="replace"))
    if not chunks:
        for txt_file in sorted(out_dir.glob("*.txt")):
            chunks.append(txt_file.read_text(encoding="utf-8", errors="replace"))
    return "\n".join(chunks).strip()


def run_kaggle_job(
    script_path: Path | None = None,
    *,
    bundle_dir: Path | None = None,
    cmd: Sequence[str] | None = None,
    pip_packages: Sequence[str] | None = None,
    gpu: bool = False,
    title: str = "titan-verify-job",
    kaggle_dir: Path | None = None,
    username: str | None = None,
    job_dir: Path | None = None,
    output_dir: Path | None = None,
    poll_interval: int = 10,
    gpu_queue_timeout: int = 150,
    max_wait: int = 1200,
    script_code_override: str | None = None,
    dataset_sources: Sequence[str] | None = None,
    async_push: bool = False,
) -> KaggleJobResult:
    """Push a script and/or ``--dir`` ``tar.gz`` bundle to Kaggle and optionally poll outputs."""
    validated_sources = validate_dataset_sources(dataset_sources)
    auth = resolve_kaggle_credentials(kaggle_dir=kaggle_dir, username_override=username)
    kaggle_cmd = find_kaggle_command()
    slug = sanitize_slug(title)

    resolved_job_dir = (
        job_dir
        if job_dir is not None
        else Path.home() / ".cache" / "titan-verify" / "jobs" / slug
    )
    resolved_out_dir = output_dir if output_dir is not None else resolved_job_dir / "output"
    if resolved_out_dir.exists():
        shutil.rmtree(resolved_out_dir)
    resolved_job_dir.mkdir(parents=True, exist_ok=True)
    resolved_out_dir.mkdir(parents=True, exist_ok=True)

    bundle_bytes: bytes | None = None
    bundle_count = 0
    if bundle_dir is not None:
        bundle = build_tar_gz_bundle(bundle_dir)
        bundle_bytes = bundle.archive_bytes
        bundle_count = len(bundle.files)

    script_code: str | None = script_code_override
    if script_code is None and script_path is not None:
        resolved_script = script_path.resolve()
        if not resolved_script.is_file():
            raise FileNotFoundError(f"Script not found: {resolved_script}")
        script_code = resolved_script.read_text(encoding="utf-8")

    if bundle_bytes is None and script_code is not None and not cmd and not pip_packages:
        main_py = script_code
    else:
        effective_cmd = cmd
        if effective_cmd is None and script_code is None and bundle_bytes is not None:
            effective_cmd = ["__PYTHON__", "-m", "pytest", "-q", "--tb=short"]
        main_py = build_bootstrap_main_py(
            bundle_gz_bytes=bundle_bytes,
            script_code=script_code,
            cmd=effective_cmd,
            pip_packages=pip_packages,
        )

    (resolved_job_dir / "main.py").write_text(main_py, encoding="utf-8")
    kernel_id = f"{auth.username}/{slug}"
    metadata: dict[str, object] = {
        "id": kernel_id,
        "title": slug,
        "code_file": "main.py",
        "language": "python",
        "kernel_type": "script",
        "is_private": "true",
        "enable_gpu": "true" if gpu else "false",
        "enable_tpu": "false",
        "enable_internet": "true",
    }
    if validated_sources:
        metadata["dataset_sources"] = list(validated_sources)
    (resolved_job_dir / "kernel-metadata.json").write_text(
        json.dumps(metadata, indent=2) + "\n",
        encoding="utf-8",
    )

    env = os.environ.copy()
    env["KAGGLE_CONFIG_DIR"] = str(auth.kaggle_dir)

    mode_desc = "GPU T4 x2" if gpu else "CPU"
    bundle_desc = f" + {bundle_count}-file tar.gz" if bundle_bytes else ""
    ds_desc = f" + {len(validated_sources)} dataset(s)" if validated_sources else ""
    print(f"Pushing {kernel_id} to Kaggle ({mode_desc}{bundle_desc}{ds_desc}, auth={auth.auth_mode})...")
    push_proc = subprocess.run(  # nosec B603
        [*kaggle_cmd, "kernels", "push", "-p", str(resolved_job_dir)],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    if async_push:
        push_log = (push_proc.stdout or push_proc.stderr or "Kernel pushed asynchronously.").strip()
        return KaggleJobResult(
            returncode=0,
            status="pushed_async",
            kernel_id=kernel_id,
            output_dir=resolved_out_dir,
            log_text=push_log,
        )

    queued_secs = 0
    elapsed_secs = 0
    while True:
        time.sleep(poll_interval)
        elapsed_secs += poll_interval
        res = subprocess.run(  # nosec B603
            [*kaggle_cmd, "kernels", "status", kernel_id],
            env=env,
            capture_output=True,
            text=True,
        )
        status = (res.stdout or res.stderr).strip()
        print(f"Status: {status}")
        status_lower = status.lower()

        if "queued" in status_lower:
            queued_secs += poll_interval
            if gpu and queued_secs >= gpu_queue_timeout:
                print(
                    f"WARN: Kaggle GPU queue busy (>={gpu_queue_timeout}s). Switching to CPU fallback.",
                    file=sys.stderr,
                )
                subprocess.run(  # nosec B603
                    [*kaggle_cmd, "kernels", "delete", kernel_id, "--yes"],
                    env=env,
                    capture_output=True,
                    text=True,
                )
                return KaggleJobResult(
                    returncode=2,
                    status="gpu_queue_timeout",
                    kernel_id=kernel_id,
                    output_dir=resolved_out_dir,
                    log_text="",
                )

        if "complete" in status_lower:
            break

        if "error" in status_lower or "cancel" in status_lower:
            subprocess.run(  # nosec B603
                [*kaggle_cmd, "kernels", "output", kernel_id, "-p", str(resolved_out_dir)],
                env=env,
                capture_output=True,
                text=True,
            )
            log_text = _collect_logs(resolved_out_dir)
            if log_text:
                print(log_text[:4000], file=sys.stderr)
            return KaggleJobResult(
                returncode=1,
                status=status,
                kernel_id=kernel_id,
                output_dir=resolved_out_dir,
                log_text=log_text,
            )

        if elapsed_secs >= max_wait:
            return KaggleJobResult(
                returncode=1,
                status=f"timeout_after_{max_wait}s",
                kernel_id=kernel_id,
                output_dir=resolved_out_dir,
                log_text="",
            )

    subprocess.run(  # nosec B603
        [*kaggle_cmd, "kernels", "output", kernel_id, "-p", str(resolved_out_dir)],
        env=env,
        check=True,
    )
    log_text = _collect_logs(resolved_out_dir)
    print(f"Done! Clean outputs saved to: {resolved_out_dir}")
    return KaggleJobResult(
        returncode=0,
        status="complete",
        kernel_id=kernel_id,
        output_dir=resolved_out_dir,
        log_text=log_text,
    )


def build_parser() -> argparse.ArgumentParser:
    """Build CLI parser for ``titan-run`` / ``run_on_kaggle.py``."""
    parser = argparse.ArgumentParser(
        description="Offload Python scripts or --dir tar.gz bundles to Kaggle Cloud."
    )
    parser.add_argument(
        "script",
        nargs="?",
        type=Path,
        default=None,
        help="Optional path to local .py script to execute.",
    )
    parser.add_argument(
        "--dir",
        dest="bundle_dir",
        type=Path,
        default=None,
        help="Directory to bundle as tar.gz and extract into remote workspace.",
    )
    parser.add_argument(
        "--cmd",
        default=None,
        help="Command to execute inside extracted --dir workspace (when script is omitted).",
    )
    parser.add_argument(
        "--pip",
        nargs="*",
        default=None,
        help="Optional pip packages to install on Kaggle before execution.",
    )
    parser.add_argument("--gpu", action="store_true", help="Enable Dual T4 GPUs.")
    parser.add_argument(
        "--title",
        default="titan-verify-cloud-job",
        help="Kaggle kernel slug/title.",
    )
    parser.add_argument(
        "--kaggle-dir",
        type=Path,
        default=None,
        help="Override Kaggle credential directory (default: ~/.kaggle).",
    )
    parser.add_argument(
        "--username",
        default=None,
        help="Optional Kaggle username override.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help="Directory to download Kaggle kernel outputs.",
    )
    parser.add_argument(
        "--poll-interval",
        type=int,
        default=10,
        help="Seconds between Kaggle kernel status polls (default: 10).",
    )
    parser.add_argument(
        "--gpu-queue-timeout",
        type=int,
        default=150,
        help="Max seconds to wait in GPU queue before returning exit code 2 (default: 150).",
    )
    parser.add_argument(
        "--dataset",
        action="append",
        dest="datasets",
        default=None,
        help="Kaggle dataset source (user/slug) to mount under /kaggle/input; repeatable.",
    )
    parser.add_argument(
        "--async-push",
        action="store_true",
        help="Push kernel to Kaggle and return immediately without polling.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint for ``titan-run``."""
    args = build_parser().parse_args(argv)
    if args.script is None and args.bundle_dir is None:
        raise SystemExit("Error: provide a script path, --dir <directory>, or both.")

    parsed_cmd = shlex.split(args.cmd) if args.cmd else None
    result = run_kaggle_job(
        script_path=args.script,
        bundle_dir=args.bundle_dir,
        cmd=parsed_cmd,
        pip_packages=args.pip,
        gpu=args.gpu,
        title=args.title,
        kaggle_dir=args.kaggle_dir,
        username=args.username,
        output_dir=args.output_dir,
        poll_interval=args.poll_interval,
        gpu_queue_timeout=args.gpu_queue_timeout,
        dataset_sources=args.datasets,
        async_push=args.async_push,
    )
    if result.log_text:
        print("\n--- KAGGLE LOG OUTPUT ---")
        print(result.log_text)
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
