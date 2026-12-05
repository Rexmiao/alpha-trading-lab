"""Calculations for the frozen fractal + EMA pullback backtest page.

Reads hf_space/assets/fractal_ema_reference.json: for every closed trade of an offline backtest, its
stop distance, its result in R, and its return on each trading day it was open. There are no prices,
volumes or bar timestamps in it. Nothing here fetches data or talks to a broker.

A trade row is [stop distance %, result in R, day, return %, day, return %, ...]: one (day index,
return on the position's entry value) pair per trading day the trade was open, the last pair being the
net return after costs on the day it closed.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

ASSET = Path(__file__).resolve().parent / "assets" / "fractal_ema_reference.json"
KIND = "fractal_ema_backtest_reference"
SIDES = ("long", "both")
COSTS = ("cost", "free")
BEST_LIMIT = 400  # largest fixed position searched, percent of the account


def load_reference(path: Path = ASSET) -> dict:
    reference = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(reference, dict) or reference.get("kind") != KIND or reference.get("version") != 1:
        raise ValueError("Unexpected fractal EMA reference schema.")
    return reference


def trades(reference: dict, symbol: str, side: str, cost: str, reward: str) -> list:
    return reference["symbols"][symbol][f"{side}|{cost}|{reward}"]


def r_summary(rows: list, days: int) -> dict:
    """Results in R, where 1R is the distance from entry to stop. No position size is involved."""
    results = np.array([row[1] for row in rows], dtype=float)
    daily = np.zeros(days)
    for row in rows:
        daily[int(row[-2])] += row[1]
    cumulative = np.cumsum(results) if len(results) else np.zeros(0)
    peaks = np.maximum.accumulate(np.concatenate([[0.0], cumulative]))[1:] if len(results) else cumulative
    count = len(results)
    return {
        "curve": np.cumsum(daily),
        "trades": count,
        "win": 100.0 * float((results > 0).mean()) if count else 0.0,
        "avg": float(results.mean()) if count else 0.0,
        "total": float(results.sum()),
        "dd": float((peaks - cumulative).max()) if count else 0.0,
    }


def simulate(rows: list, days: int, position_pct: float, risk_pct: float | None = None) -> dict:
    """Replay the trades through one account, day by day, at a chosen position size.

    position_pct is the share of the account put into each trade. With risk_pct it becomes the upper
    limit, and each trade is sized so that a stop-out loses risk_pct of the account. Above 100 means
    borrowing; interest and margin calls are not modelled. Statistics use the account value at each
    day's close, 252 days a year and a zero risk-free rate.
    """
    values = np.full(days, np.nan)
    equity, capped = 1.0, 0
    for row in rows:
        weight = position_pct / 100.0
        if risk_pct is not None:
            # A stop that rounds to zero distance would ask for an unbounded position.
            wanted = risk_pct / row[0] if row[0] > 0 else float("inf")
            if wanted < weight:
                weight = wanted
            else:
                capped += 1
        base = equity
        for k in range(2, len(row), 2):
            equity = max(0.0, base * (1.0 + weight * row[k + 1] / 100.0))
            values[int(row[k])] = equity
    previous = 1.0
    for day in range(days):
        if np.isnan(values[day]):
            values[day] = previous
        previous = values[day]
    before = np.concatenate([[1.0], values[:-1]])
    returns = np.divide(values, before, out=np.ones(days), where=before > 0) - 1.0
    peaks = np.maximum.accumulate(np.concatenate([[1.0], values]))[1:]
    worst = float((1.0 - values / peaks).max())
    volatility = float(np.sqrt(252.0) * returns.std(ddof=1))
    downside = float(np.sqrt(252.0 * np.mean(np.minimum(returns, 0.0) ** 2)))
    annual = float(values[-1] ** (252.0 / days) - 1.0)

    def ratio(bottom: float) -> float | None:
        return annual / bottom if bottom > 0 else None

    return {
        "values": values,
        "ret": 100.0 * float(values[-1] - 1.0),
        "dd": 100.0 * worst,
        "vol": 100.0 * volatility,
        "sharpe": ratio(volatility),
        "sortino": ratio(downside),
        "calmar": ratio(worst),
        "capped": 100.0 * capped / len(rows) if rows else 0.0,
    }


def best_position(rows: list, limit: int = BEST_LIMIT) -> int:
    """The fixed position (whole percent, 0..limit) with the highest final account value.

    It is fitted to the same trades it is scored on, so it describes the past only.
    """
    if not rows:
        return 0
    finals = np.array([row[-1] for row in rows], dtype=float) / 100.0
    positions = np.arange(limit + 1, dtype=float) / 100.0
    growth = np.maximum(0.0, 1.0 + np.outer(positions, finals)).prod(axis=1)
    return int(np.argmax(growth))  # ties go to the smaller position
