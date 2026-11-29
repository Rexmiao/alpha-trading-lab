"""Multi-venue composite readings vs. single venue, for the next US open (local research only).

Members per US symbol follow trading-system/docs/EXTERNAL_MARKETS(.zh-CN).md (verified against each
venue's instrument list). Each member's move is relative to its own price at the US close (close of
the hourly candle ending at the RTH close). At a cutoff a member is "fresh" only if the last closed
hourly candle had volume > 0 (hourly stand-in for the live 300-second staleness rule).

Composites compared on the same periods: largest-notional single venue, equal mean, notional-weighted
mean, median, and median after dropping members > 0.5pp from the median (the Trading System rule).
Error = |next-open gap - reading|. One row per closed period; venues on the same period and symbols on
the same night are not independent. Paired comparison uses a sign-flip permutation on per-period
differences.
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import research_weekend_external as rw  # noqa: E402
import research_closed_alert_thresholds as ra  # noqa: E402

MEMBERS = {
    "QQQ": ["hyperliquid/xyz_XYZ100", "okx/QQQ-USDT-SWAP", "kraken/PF_QQQXUSD", "binance/QQQBUSDT"],
    "SPY": ["hyperliquid/xyz_SP500", "okx/SPY-USDT-SWAP", "okx/US500-USDT-SWAP", "kraken/PF_SPYXUSD", "binance/SPYBUSDT"],
    "NVDA": ["hyperliquid/xyz_NVDA", "hyperliquid/io_NVDA", "okx/NVDA-USDT-SWAP", "kraken/PF_NVDAXUSD", "binance/NVDABUSDT"],
    "MU": ["hyperliquid/xyz_MU", "okx/MU-USDT-SWAP", "kraken/PF_MUUSD"],
    "SNDK": ["hyperliquid/xyz_SNDK", "okx/SNDK-USDT-SWAP", "kraken/PF_SNDKUSD"],
}
KIND = {"QQQ": "index", "SPY": "index", "NVDA": "stock", "MU": "stock", "SNDK": "stock"}
OUTLIER = 0.005


def cutoffs(kind, close_et, open_et, weekend):
    """(name, ET timestamp). Weekend: the alert's own end time; weeknight: 09:00 ET before the open."""
    out = {"pre_open_0900": open_et.normalize() + pd.Timedelta(hours=9)}
    if weekend:
        day_before = open_et.normalize() - pd.Timedelta(days=1)
        out["alert_end"] = day_before + pd.Timedelta(hours=18 if kind == "index" else 20)
        out["sat_1200"] = close_et.normalize() + pd.Timedelta(days=1, hours=12) if close_et.weekday() == 4 else None
    return {k: v for k, v in out.items() if v is not None}


def member_reading(df, anchor_t, cut_t):
    anchor = df[df.index <= anchor_t].tail(1)
    if anchor.empty or (anchor_t - anchor.index[0]) > pd.Timedelta(hours=1):
        return None
    last = df[(df.index > anchor_t) & (df.index <= cut_t)].tail(1)
    if last.empty:
        return None
    fresh = float(last["volume"].iloc[0]) > 0
    stale_hours = float((cut_t - last.index[0]) / pd.Timedelta(hours=1))
    notional = df[(df.index > cut_t - pd.Timedelta(hours=24)) & (df.index <= cut_t)]
    ntl = float((notional["volume"] * notional["close"]).sum())
    return {"move": float(last["close"].iloc[0] / anchor["close"].iloc[0] - 1), "fresh": fresh and stale_hours <= 1.0,
            "notional24h": ntl}


def composites(readings):
    fr = {k: v for k, v in readings.items() if v and v["fresh"]}
    if not fr:
        return None
    mv = np.array([v["move"] for v in fr.values()])
    w = np.array([v["notional24h"] for v in fr.values()])
    med = float(np.median(mv))
    kept = mv[np.abs(mv - med) <= OUTLIER]
    biggest = max(fr, key=lambda k: fr[k]["notional24h"])
    return {"n_fresh": len(fr), "largest": fr[biggest]["move"], "largest_venue": biggest,
            "mean": float(mv.mean()), "wmean": float((mv * w).sum() / w.sum()) if w.sum() > 0 else float(mv.mean()),
            "median": med, "median_trim": float(np.median(kept)) if len(kept) else med,
            "dispersion": float(mv.max() - mv.min()) if len(mv) > 1 else 0.0,
            "dropped": int(len(mv) - len(kept))}


def perm_p(diff, perms=5000, seed=3):
    diff = np.asarray(diff, float)
    if len(diff) < 5:
        return None
    obs = abs(diff.mean())
    rng = np.random.default_rng(seed)
    signs = rng.choice([-1, 1], size=(perms, len(diff)))
    return round(float(((np.abs((signs * diff).mean(axis=1)) >= obs).sum() + 1) / (perms + 1)), 4)


def main():
    cal = rw.load_calendar(rw.US_CAPTURES)
    cli = ROOT / "data/weekend-stocks/20261129T002508Z"
    rows = []
    meta = {}
    for sym, keys in MEMBERS.items():
        venues = {}
        for k in keys:
            df, m = rw.load_hourly(k)
            if df is not None:
                venues[k] = df
                meta[k] = m
        us = rw.load_us(sym, rw.US_CAPTURES) if sym in ("QQQ", "SPY") else rw.load_us_cli(sym, cli)
        for per in ra.periods(us, cal):
            if per["close_day"] < "2026-03-04":
                continue
            ct, ot = per["close_t"], per["open_t"]
            for cname, cut_et in cutoffs(KIND[sym], ct.tz_convert(rw.ET), ot.tz_convert(rw.ET), per["weekend"]).items():
                cut = cut_et.tz_convert("UTC")
                rd = {k: member_reading(df, ct, cut) for k, df in venues.items()}
                comp = composites(rd)
                if comp is None:
                    continue
                rows.append({"symbol": sym, "close_day": per["close_day"], "weekend": per["weekend"], "cutoff": cname,
                             "gap": per["gap"], **comp,
                             **{f"m_{k.split('/')[1]}": (v["move"] if v and v["fresh"] else None) for k, v in rd.items()}})
    df = pd.DataFrame(rows)
    out = ROOT / "state/multivenue" / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out.mkdir(parents=True)
    df.to_csv(out / "readings.csv", index=False)
    rep = {"members": MEMBERS, "inputs": meta, "outlier_pp": OUTLIER * 100, "results": {}}
    methods = ["largest", "mean", "wmean", "median", "median_trim"]
    for (sym, wk, cname), g in df.groupby(["symbol", "weekend", "cutoff"]):
        multi = g[g["n_fresh"] >= 2]
        blk = {"periods": len(g), "periods_with_2plus_fresh": len(multi),
               "fresh_members_mean": round(float(g["n_fresh"].mean()), 2),
               "largest_venue_counts": g["largest_venue"].value_counts().to_dict()}
        if len(multi) >= 5:
            err = {m: (multi["gap"] - multi[m]).abs() for m in methods}
            blk["mae_bp_2plus"] = {m: round(float(e.mean() * 1e4), 2) for m, e in err.items()}
            blk["vs_largest_p"] = {m: perm_p(err[m] - err["largest"]) for m in methods if m != "largest"}
            blk["sign_agree_2plus"] = {m: int((np.sign(multi[m]) == np.sign(multi["gap"])).sum()) for m in methods}
            d = multi["dispersion"]
            blk["dispersion_pp"] = {f"p{p}": round(float(d.quantile(p / 100) * 100), 3) for p in (50, 75, 90, 95)}
            blk["dropped_by_0.5pp_rule"] = int((multi["dropped"] > 0).sum())
            hi = multi[d >= d.quantile(.75)]
            lo = multi[d < d.quantile(.75)]
            blk["median_error_bp_by_dispersion"] = {
                "top_quartile": round(float((hi["gap"] - hi["median"]).abs().mean() * 1e4), 2) if len(hi) else None,
                "rest": round(float((lo["gap"] - lo["median"]).abs().mean() * 1e4), 2) if len(lo) else None,
                "spearman_dispersion_vs_error": rw.spearman(d, (multi["gap"] - multi["median"]).abs())}
        rep["results"][f"{sym}|{'weekend' if wk else 'weeknight'}|{cname}"] = blk
    (out / "report.json").write_text(json.dumps(rep, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    (out / "script-used.py").write_bytes(Path(__file__).read_bytes())
    print(out)


if __name__ == "__main__":
    main()
