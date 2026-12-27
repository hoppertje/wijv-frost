"""Docker smoke test: start the add-on image against the fake HA and wait for /api/status.

Usage: python -m tools.smoke_test [--build] [--image wijv-frost:smoke] [--port 18099]

Steps: (optionally) build the image from the repo root, start the fake HA on the host,
run the container with /data and /config mounted from a temp folder, wait until
GET /api/status reports "ok" with the expected version and the frontend is served,
check the io.hass.* labels, then stop the container and require a clean exit.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import aiohttp

from tools.check_version import ROOT, check
from tools.fake_ha import FakeHA

TOKEN = "smoke-token"


def _docker(*args: str, check_rc: bool = True) -> subprocess.CompletedProcess[str]:
    print("+ docker " + " ".join(args), flush=True)
    return subprocess.run(
        ["docker", *args], check=check_rc, text=True, capture_output=True, encoding="utf-8"
    )


def build(image: str, version: str) -> None:
    print(f"+ docker build {image}", flush=True)
    subprocess.run(
        [
            "docker",
            "build",
            "-f",
            "addon/wijv-frost/Dockerfile",
            "--build-arg",
            f"BUILD_VERSION={version}",
            "--build-arg",
            "BUILD_ARCH=amd64",
            "-t",
            image,
            ".",
        ],
        cwd=ROOT,
        check=True,
    )


def check_labels(image: str, version: str) -> None:
    out = _docker("image", "inspect", "--format", "{{json .Config.Labels}}", image).stdout
    labels: dict[str, str] = json.loads(out)
    expected = {"io.hass.version": version, "io.hass.type": "app", "io.hass.arch": "amd64"}
    wrong = {k: labels.get(k) for k, v in expected.items() if labels.get(k) != v}
    if wrong:
        raise RuntimeError(f"Wrong image labels: {wrong}, expected {expected}")


async def wait_for_status(port: int, version: str, wait_seconds: float) -> dict[str, Any]:
    url = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + wait_seconds
    last_error = "no response"
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=5)) as session:
        while time.monotonic() < deadline:
            try:
                async with session.get(f"{url}/api/status") as resp:
                    body: dict[str, Any] = await resp.json()
                if body.get("status") == "ok":
                    if body.get("version") != version:
                        raise RuntimeError(f"Version {body.get('version')!r} != {version!r}")
                    async with session.get(f"{url}/") as index:
                        html = await index.text()
                        if index.status != 200 or 'id="app"' not in html:
                            raise RuntimeError(f"Frontend not served (HTTP {index.status})")
                    return body
                last_error = f"status {body!r}"
            except (aiohttp.ClientError, TimeoutError, ValueError) as err:
                last_error = repr(err)
            await asyncio.sleep(1)
    raise RuntimeError(f"/api/status not ok after {wait_seconds:.0f} s: {last_error}")


async def run(image: str, port: int, wait_seconds: float, version: str, tmp: Path) -> None:
    ha = FakeHA(token=TOKEN)
    await ha.set_state("sensor.n_2", "-1.25", {"unit_of_measurement": "°C"})
    ha_url = await ha.start("0.0.0.0", 0)  # all interfaces: the container must reach it
    ha_port = ha_url.rsplit(":", 1)[1]
    container = f"wijv-frost-smoke-{port}"
    docker = asyncio.to_thread  # keep the fake HA serving while docker commands run
    await docker(_docker, "rm", "-f", container, check_rc=False)
    try:
        await docker(
            _docker,
            "run",
            "-d",
            "--name",
            container,
            "-p",
            f"127.0.0.1:{port}:8099",
            "--add-host",
            "host.docker.internal:host-gateway",
            "-e",
            f"SUPERVISOR_TOKEN={TOKEN}",
            "-e",
            f"WIJV_HA_URL=http://host.docker.internal:{ha_port}",
            "-e",
            "WIJV_ALLOW_ANY_CLIENT=1",  # requests come from the host, not the Ingress proxy
            "-v",
            f"{tmp / 'data'}:/data",
            "-v",
            f"{tmp / 'config'}:/config",
            image,
        )
        body = await wait_for_status(port, version, wait_seconds)
        print(f"/api/status: {body}", flush=True)
        await docker(_docker, "stop", "-t", "15", container)
        state = await docker(_docker, "inspect", "--format", "{{.State.ExitCode}}", container)
        if state.stdout.strip() != "0":
            raise RuntimeError(f"Container exited with code {state.stdout.strip()} on stop")
    finally:
        logs = await docker(_docker, "logs", container, check_rc=False)
        print("---- container log ----\n" + logs.stdout + logs.stderr, flush=True)
        await docker(_docker, "rm", "-f", container, check_rc=False)
        await ha.stop()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", default="wijv-frost:smoke")
    parser.add_argument("--build", action="store_true", help="build the image first")
    parser.add_argument("--port", type=int, default=18099)
    parser.add_argument("--timeout", type=float, default=90)
    args = parser.parse_args(argv)
    version = check()
    try:
        if args.build:
            build(args.image, version)
        check_labels(args.image, version)
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "data").mkdir()
            (Path(tmp) / "config").mkdir()
            options = json.dumps({"log_level": "debug"})
            (Path(tmp) / "data" / "options.json").write_text(options, "utf-8")
            asyncio.run(run(args.image, args.port, args.timeout, version, Path(tmp)))
    except (RuntimeError, subprocess.CalledProcessError) as err:
        print(f"Smoke test FAILED: {err}", file=sys.stderr)
        return 1
    print("Smoke test passed", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
