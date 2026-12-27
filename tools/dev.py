"""Start the full local development stack with one command.

Usage: python -m tools.dev [--seed [--days N]] [--ha-history-days N] [--scenario PATH]
                            [--local DIR] [--no-frontend]

Starts the fake HA (port 8123), the backend (port 8099, data in .local/) and the
Vite dev server (http://localhost:5173) as child processes that share this console.
Ctrl+C, or any child exiting, stops all of them.

The fake HA simulates the 30 sensors of tools/dev_data/meetpunten-dev.json in real time,
unless --scenario gives a scenario file; it first records --ha-history-days (default 10) days
of their HA history, for the HA history import. --seed first replaces .local/data and
.local/config with those meetpunten, dev dashboards and N days of history (see
tools/dev_seed.py); the previous ones are moved to .local/previous/.

--local DIR runs the backend on DIR/data and DIR/config instead of .local/data and
.local/config, for example a kept copy of a real import in .local/real-import/.
"""

from __future__ import annotations

import argparse
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

from tools.check_version import ROOT
from tools.dev_seed import seed

HA_PORT = 8123
TOKEN = "dev-token"
FRONTEND_DIR = ROOT / "src" / "frontend"


def _backend_env(local: Path) -> dict[str, str]:
    return {
        **os.environ,
        "WIJV_DATA_DIR": str(local / "data"),
        "WIJV_CONFIG_DIR": str(local / "config"),
        "WIJV_HA_URL": f"http://localhost:{HA_PORT}",
        "WIJV_HA_TOKEN": TOKEN,
        "WIJV_ALLOW_ANY_CLIENT": "1",
    }


def _start(name: str, args: list[str], **kwargs: object) -> subprocess.Popen[bytes]:
    print(f"[dev] starting {name}: {' '.join(args)}", flush=True)
    return subprocess.Popen(args, **kwargs)  # type: ignore[call-overload,no-any-return]


def _stop(procs: dict[str, subprocess.Popen[bytes]]) -> None:
    for proc in procs.values():
        if proc.poll() is None:
            if sys.platform == "win32":
                # npm runs Vite in a grandchild process; kill the whole tree.
                subprocess.run(
                    ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                    capture_output=True,
                    check=False,
                )
            else:
                proc.send_signal(signal.SIGINT)
    for name, proc in procs.items():
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            print(f"[dev] {name} did not stop, killing it", flush=True)
            proc.kill()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--seed", action="store_true", help="seed .local/ with dev data first")
    parser.add_argument("--days", type=int, default=30, help="days of history for --seed")
    parser.add_argument(
        "--ha-history-days",
        type=float,
        default=10,
        help="days of HA history the simulating fake HA records (0 = none)",
    )
    parser.add_argument("--scenario", help="fake HA scenario file instead of the simulation")
    parser.add_argument(
        "--local",
        type=Path,
        default=ROOT / ".local",
        help="folder with data/ and config/ for the backend (default .local)",
    )
    parser.add_argument("--no-frontend", action="store_true", help="do not start Vite")
    args = parser.parse_args(argv)

    local = args.local.resolve()
    if args.seed and local != (ROOT / ".local").resolve():
        parser.error("--seed always seeds .local/; leave out --local")
    if args.local != parser.get_default("local") and not (local / "config").is_dir():
        parser.error(f"{local / 'config'} does not exist")
    if args.seed:
        seed(args.days)

    fake_ha = [sys.executable, "-m", "tools.fake_ha", "--port", str(HA_PORT), "--token", TOKEN]
    if args.scenario:
        fake_ha += ["--scenario", args.scenario, "--repeat"]
    else:
        fake_ha += ["--simulate", "--history-days", str(args.ha_history_days)]

    procs: dict[str, subprocess.Popen[bytes]] = {}
    try:
        procs["fake HA"] = _start("fake HA", fake_ha, cwd=ROOT)
        time.sleep(1)  # let the fake HA listen before the backend connects
        procs["backend"] = _start(
            "backend", [sys.executable, "-m", "wijv_frost"], cwd=ROOT, env=_backend_env(local)
        )
        if not args.no_frontend:
            npm = shutil.which("npm")
            if npm is None:
                print("[dev] npm not found; start the frontend yourself", flush=True)
            else:
                procs["frontend"] = _start("frontend", [npm, "run", "dev"], cwd=FRONTEND_DIR)
                print("[dev] open http://localhost:5173 (Ctrl+C stops everything)", flush=True)
        while True:
            for name, proc in procs.items():
                code = proc.poll()
                if code is not None:
                    print(f"[dev] {name} exited with code {code}; stopping", flush=True)
                    return code or 1
            time.sleep(0.5)
    except KeyboardInterrupt:
        print("\n[dev] stopping", flush=True)
        return 0
    finally:
        _stop(procs)


if __name__ == "__main__":
    sys.exit(main())
