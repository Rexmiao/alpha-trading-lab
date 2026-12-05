"""Freeze the public fractal + EMA pullback backtest reference for the HF page.

Runs the offline reference engine kept in the strategy folder (outside this repository) over its
local 5-minute bars and writes hf_space/assets/fractal_ema_reference.json. Only dimensionless,
per-trade derived values are written: stop distance as a percent of the entry price, the result in
R, and the trade's return on each trading day it was open. No prices, volumes, bar timestamps,
local paths or account data are copied, and the script refuses anything else.

Usage: python scripts/build_fractal_ema_reference.py --strategy-dir <folder with build_report.py>
A rebuild needs a new field audit and a new pin in scripts/package_hf_space.py.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "hf_space/assets/fractal_ema_reference.json"
KIND = "fractal_ema_backtest_reference"


def build(strategy_dir: Path) -> dict:
    sys.path.insert(0, str(strategy_dir))
    from build_report import collect  # noqa: E402  the strategy folder's own script

    data = collect(strategy_dir / "data")
    symbols = {}
    for symbol, entry in data["symbols"].items():
        symbols[symbol] = {}
        for key, item in entry.items():
            rows, previous = [], 0.0
            if len(item["tr"]) != len(item["curve"]):
                raise SystemExit(f"{symbol} {key}: trade rows and R curve differ in length")
            for trade, (_, cumulative) in zip(item["tr"], item["curve"]):
                rows.append([trade[0], round(cumulative - previous, 2)] + trade[1:])
                previous = cumulative
            symbols[symbol][key] = rows
    meta = data["meta"]
    return {
        "version": 1,
        "kind": KIND,
        "frozen_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "contents": "per-trade derived values only: stop distance %, result in R, and return % per "
                    "trading day held; no prices, volumes or bar timestamps",
        "bar": "5-minute regular-session bars, forward-adjusted",
        "cost_bps_per_fill": 2,
        "first": meta["first"],
        "last": meta["last"],
        "dates": data["dates"],
        "rewards": data["rewards"],
        "holds": data["holds"],
        "symbols": symbols,
    }


def audit(reference: dict) -> None:
    """Refuse anything that is not the documented, dimensionless content."""
    allowed = {"version", "kind", "frozen_at", "contents", "bar", "cost_bps_per_fill", "first", "last",
               "dates", "rewards", "holds", "symbols"}
    if set(reference) != allowed:
        raise SystemExit("unexpected top-level keys")
    days = len(reference["dates"])
    if not all(isinstance(d, str) and len(d) == 8 and d.isdigit() for d in reference["dates"]):
        raise SystemExit("dates must be YYYYMMDD strings")
    for symbol, entry in reference["symbols"].items():
        if not symbol.isalpha():
            raise SystemExit("unexpected symbol name")
        for key, rows in entry.items():
            for row in rows:
                if len(row) < 4 or len(row) % 2:
                    raise SystemExit(f"{symbol} {key}: malformed trade row")
                stop, result, pairs = row[0], row[1], row[2:]
                day_indexes, returns = pairs[0::2], pairs[1::2]
                if not (0 <= stop < 20 and abs(result) < 50):
                    raise SystemExit(f"{symbol} {key}: stop distance or R out of range")
                if any(not isinstance(d, int) or not 0 <= d < days for d in day_indexes):
                    raise SystemExit(f"{symbol} {key}: day index out of range")
                if any(abs(value) >= 60 for value in returns):
                    raise SystemExit(f"{symbol} {key}: a return looks like a price")
    text = json.dumps(reference)
    for banned in ("Dropbox", "Users", "\\\\", '"price"', '"volume"', '"open"', '"close"', "time_key"):
        if banned in text:
            raise SystemExit("banned text in output: " + banned)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--strategy-dir", type=Path, required=True)
    arguments = parser.parse_args()
    reference = build(arguments.strategy_dir.resolve())
    audit(reference)
    OUT.write_bytes((json.dumps(reference, separators=(",", ":")) + "\n").encode("utf-8"))
    import hashlib
    raw = OUT.read_bytes()
    print(OUT.relative_to(ROOT).as_posix(), len(raw), "bytes", hashlib.sha256(raw).hexdigest())


if __name__ == "__main__":
    main()
