"""Run the fake HA: `python -m tools.fake_ha --port 8123 --token dev-token --scenario FILE`.

With `--simulate` it plays the generator's 30 sensors in real time instead of a scenario;
`--history-days N` first records N days of their history (for the HA history import).
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import logging
import time
from pathlib import Path

from tools.fake_ha.scenario import apply_initial_states, load_scenario, run_steps
from tools.fake_ha.server import FakeHA
from tools.fake_ha.simulated import play, record_history, set_initial_states
from tools.generator.simulate import DAY

DEFAULT_SCENARIO = Path(__file__).parent / "scenarios" / "dev.json"


async def _serve(args: argparse.Namespace) -> None:
    ha = FakeHA(token=args.token)
    if args.simulate:
        now = int(time.time())
        if args.history_days > 0:
            count = record_history(ha, now - int(args.history_days * DAY), now - 3600)
            logging.info("Recorded %d history states (%s days)", count, args.history_days)
        await set_initial_states(ha, now)
        url = await ha.start(args.host, args.port)
        logging.info("Fake HA listening on %s (token %r), simulating", url, args.token)
        try:
            await play(ha, now)
            await asyncio.Event().wait()
        finally:
            await ha.stop()
        return
    scenario = load_scenario(args.scenario)
    await apply_initial_states(ha, scenario)
    url = await ha.start(args.host, args.port)
    logging.info("Fake HA listening on %s (token %r)", url, args.token)
    try:
        while True:
            await run_steps(ha, scenario.steps)
            if not args.repeat or not scenario.steps:
                await asyncio.Event().wait()
    finally:
        await ha.stop()


def main() -> None:
    parser = argparse.ArgumentParser(description="Fake Home Assistant for development")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8123)
    parser.add_argument("--token", default="dev-token")
    parser.add_argument("--scenario", type=Path, default=DEFAULT_SCENARIO)
    parser.add_argument("--repeat", action="store_true", help="repeat the steps forever")
    parser.add_argument(
        "--simulate",
        action="store_true",
        help="play the generator's 30 sensors in real time (ignores --scenario)",
    )
    parser.add_argument(
        "--history-days",
        type=float,
        default=0,
        help="with --simulate: record this many days of history before now",
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(_serve(args))


if __name__ == "__main__":
    main()
