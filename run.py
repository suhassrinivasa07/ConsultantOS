"""Single-command orchestrator and preflight health checker for AI Tech Consultant.

Uses only the Python standard library so `python run.py --check` works cleanly
even before virtual environment dependencies are installed.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent


@dataclass(frozen=True)
class ServiceSpec:
    """Describes how to detect, start, and health-check a managed service."""

    key: str
    name: str
    workdir: Path
    port: int
    health_url: str | None


def load_dotenv(env_path: Path) -> dict[str, str]:
    """Parse a .env file into a dict without printing or mutating secret values."""
    loaded: dict[str, str] = {}
    if not env_path.exists():
        return loaded

    # Use utf-8-sig so Windows UTF-8 BOMs do not corrupt the first variable name.
    for raw_line in env_path.read_text(encoding="utf-8-sig").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        loaded[key] = value
        # Preserve non-empty exported shell variables over .env defaults.
        if not os.environ.get(key):
            os.environ[key] = value
    return loaded


def resolve_python_executable() -> str:
    """Prefer the workspace .venv interpreter so services get pinned dependencies."""
    candidates = [
        ROOT_DIR / ".venv" / "Scripts" / "python.exe",
        ROOT_DIR / ".venv" / "bin" / "python",
    ]
    for candidate in candidates:
        if candidate.exists():
            return str(candidate)
    return sys.executable


def build_service_specs() -> list[ServiceSpec]:
    """Construct service metadata from environment variables and defaults."""
    t1_port = int(os.environ.get("TASK1_PORT", "8001"))
    t2_port = int(os.environ.get("TASK2_PORT", "8002"))
    t3_port = int(os.environ.get("TASK3_PORT", "8003"))
    fe_port = int(os.environ.get("FRONTEND_PORT", "5173"))

    return [
        ServiceSpec(
            key="task1",
            name="Task 1: Knowledge Brain",
            workdir=ROOT_DIR / "task1-knowledge-brain",
            port=t1_port,
            health_url=f"http://127.0.0.1:{t1_port}/health",
        ),
        ServiceSpec(
            key="task2",
            name="Task 2: Inbox Agent",
            workdir=ROOT_DIR / "task2-inbox-agent",
            port=t2_port,
            health_url=f"http://127.0.0.1:{t2_port}/health",
        ),
        ServiceSpec(
            key="task3",
            name="Task 3: Meeting to Scope",
            workdir=ROOT_DIR / "task3-meeting-to-scope",
            port=t3_port,
            health_url=f"http://127.0.0.1:{t3_port}/health",
        ),
        ServiceSpec(
            key="frontend",
            name="Frontend Operations UI",
            workdir=ROOT_DIR / "frontend",
            port=fe_port,
            health_url=f"http://127.0.0.1:{fe_port}",
        ),
    ]


def build_launch_command(spec: ServiceSpec, python_exe: str) -> list[str] | None:
    """Return the startup command for a service if its entrypoint exists, else None."""
    if spec.key == "task1":
        if (spec.workdir / "app" / "main.py").exists():
            return [
                python_exe,
                "-m",
                "uvicorn",
                "app.main:app",
                "--host",
                "127.0.0.1",
                "--port",
                str(spec.port),
            ]
        return None

    if spec.key == "task2":
        pkg_path = spec.workdir / "package.json"
        if (spec.workdir / "src" / "server.ts").exists() and pkg_path.exists():
            npm_exe = shutil.which("npm") or "npm"
            return [npm_exe, "run", "dev"]
        return None

    if spec.key == "task3":
        if (spec.workdir / "app" / "main.py").exists():
            return [
                python_exe,
                "-m",
                "uvicorn",
                "app.main:app",
                "--host",
                "127.0.0.1",
                "--port",
                str(spec.port),
            ]
        return None

    if spec.key == "frontend":
        if (spec.workdir / "package.json").exists() and (spec.workdir / "src" / "main.tsx").exists():
            npm_exe = shutil.which("npm") or "npm"
            return [npm_exe, "run", "dev", "--", "--port", str(spec.port)]
        return None

    return None


def probe_http(url: str, timeout: float = 1.5) -> tuple[bool, str]:
    """Probe an HTTP endpoint and return (is_up, summary)."""
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return True, f"HTTP {resp.status}"
    except urllib.error.HTTPError as exc:
        return False, f"HTTP {exc.code}"
    except Exception as exc:  # noqa: BLE001 - intentional catch-all for offline probe
        return False, f"offline ({type(exc).__name__})"


def is_anthropic_key_configured() -> bool:
    """Return True if a non-placeholder ANTHROPIC_API_KEY is present in env."""
    api_key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    return bool(api_key and api_key != "your_anthropic_api_key_here")


def run_preflight_check(probe_live: bool = True) -> int:
    """Verify toolchain, configuration, service readiness, and optional live health."""
    python_exe = resolve_python_executable()
    py_ver = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    node_exe = shutil.which("node")
    npm_exe = shutil.which("npm")
    git_exe = shutil.which("git")

    env_exists = (ROOT_DIR / ".env").exists()
    key_status = "SET" if is_anthropic_key_configured() else "MISSING"

    print("=== AI Tech Consultant — Preflight Check ===")
    print(f"Workspace     : {ROOT_DIR}")
    print(f"Python        : {py_ver} ({python_exe})")
    print(f"Node.js       : {node_exe or 'NOT FOUND'}")
    print(f"npm           : {npm_exe or 'NOT FOUND'}")
    print(f"Git           : {git_exe or 'NOT FOUND'}")
    print(f".env file     : {'FOUND' if env_exists else 'MISSING (copy .env.example to .env)'}")
    print(f"ANTHROPIC_KEY : {key_status}")
    print("")
    print("Services:")

    specs = build_service_specs()
    ready_count = 0
    for spec in specs:
        cmd = build_launch_command(spec, python_exe)
        impl_state = "READY" if cmd else "NOT_IMPLEMENTED_YET"
        if cmd:
            ready_count += 1
        live_info = ""
        if probe_live and spec.health_url:
            _, summary = probe_http(spec.health_url)
            live_info = f" | probe: {summary}"
        print(f"  - {spec.name:<28} [{impl_state}] port={spec.port}{live_info}")

    print("")
    print(f"Summary: {ready_count}/{len(specs)} services implemented.")
    if sys.version_info < (3, 11):
        print("ERROR: Python 3.11+ is required.", file=sys.stderr)
        return 1
    return 0


def start_all_services() -> int:
    """Start all implemented services and manage graceful shutdown on Ctrl+C."""
    python_exe = resolve_python_executable()
    specs = build_service_specs()
    launchable = [(spec, build_launch_command(spec, python_exe)) for spec in specs]
    active_specs = [(spec, cmd) for spec, cmd in launchable if cmd is not None]

    if not active_specs:
        print("No services have runnable entrypoints yet (Phase 0 scaffolding).")
        print("Running preflight check instead...\n")
        return run_preflight_check(probe_live=True)

    processes: list[tuple[ServiceSpec, subprocess.Popen[bytes]]] = []

    def shutdown_all(*_args: object) -> None:
        print("\nShutting down services...")
        for spec, proc in processes:
            if proc.poll() is None:
                print(f"  Stopping {spec.name} (pid={proc.pid})...")
                proc.terminate()
        deadline = time.time() + 5.0
        for _, proc in processes:
            remaining = max(0.1, deadline - time.time())
            try:
                proc.wait(timeout=remaining)
            except subprocess.TimeoutExpired:
                proc.kill()

    signal.signal(signal.SIGINT, shutdown_all)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, shutdown_all)

    try:
        for spec, cmd in active_specs:
            print(f"Starting {spec.name} on port {spec.port}...")
            proc = subprocess.Popen(cmd, cwd=str(spec.workdir), env=os.environ.copy())
            processes.append((spec, proc))

        print("All implemented services started. Press Ctrl+C to stop.")
        while True:
            for spec, proc in processes:
                code = proc.poll()
                if code is not None:
                    print(f"ERROR: {spec.name} exited unexpectedly with code {code}.", file=sys.stderr)
                    shutdown_all()
                    return code if code != 0 else 1
            time.sleep(0.5)
    except KeyboardInterrupt:
        shutdown_all()
        return 0


def main() -> int:
    """CLI entrypoint for single-command startup and preflight verification."""
    parser = argparse.ArgumentParser(description="AI Tech Consultant single-command runner")
    parser.add_argument(
        "--check",
        action="store_true",
        help="Run preflight toolchain, config, and service health checks without launching servers.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit machine-readable preflight status JSON (with --check).",
    )
    args = parser.parse_args()

    load_dotenv(ROOT_DIR / ".env")

    if args.check and args.json:
        python_exe = resolve_python_executable()
        specs = build_service_specs()
        payload = {
            "python_version": f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
            "env_present": (ROOT_DIR / ".env").exists(),
            "anthropic_key_set": is_anthropic_key_configured(),
            "services": [
                {
                    "key": s.key,
                    "name": s.name,
                    "port": s.port,
                    "implemented": build_launch_command(s, python_exe) is not None,
                }
                for s in specs
            ],
        }
        print(json.dumps(payload, indent=2))
        return 0

    if args.check:
        return run_preflight_check(probe_live=True)

    return start_all_services()


if __name__ == "__main__":
    raise SystemExit(main())
