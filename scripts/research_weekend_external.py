"""Weekend external-market readings vs. the next US session (local research only).

Inputs (read-only, never published):
  * US 1m bars from moomoo captures under data/premarket-history/<run>/ (ET bar-end labels,
    session ALL, unadjusted) plus their XNYS calendar.json.
  * Hourly candles written by Trading System under %LOCALAPPDATA%/TradingSystem/runtime/external/
    history/<source>/<id>_1h.csv (UTC candle start; unfinished candle never stored).

Each signal uses only candles that had fully closed by its cutoff. One weekend (a gap of two or
more calendar days between consecutive XNYS sessions) is one independent sample; hours inside a
weekend and symbols on the same weekend are not independent replicates.

Output goes to state/weekend-external/<UTC stamp>/ (report.json, weekends.csv, report.md).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

ROOT = Path(__file__).resolve().parents[1]
ET = "America/New_York"
EXT = Path(os.environ.get("LOCALAPPDATA", "")) / "TradingSystem/runtime/external/history"
US_CAPTURES = [ROOT / "data/premarket-history/20261127T194111274054Z",
               ROOT / "data/premarket-history/20261127T200044460984Z"]

# US symbol -> external readings (None = not available). DIA has no tracker; SP500 perp is a proxy.
CONFIG = {
    "QQQ": {"perp": "hyperliquid/xyz_XYZ100", "token": "binance/QQQBUSDT", "proxy": False},
    "SPY": {"perp": "hyperliquid/xyz_SP500", "token": "binance/SPYBUSDT", "proxy": False},
    "DIA": {"perp": "hyperliquid/xyz_SP500", "token": None, "proxy": True},
    "NVDA": {"perp": "hyperliquid/xyz_NVDA", "token": "binance/NVDABUSDT", "proxy": False},
    "SNDK": {"perp": "hyperliquid/xyz_SNDK", "token": None, "proxy": False},  # no Binance token
    "MU": {"perp": "hyperliquid/xyz_MU", "token": None, "proxy": False},  # no Binance token
}
OKX_PERP = {"QQQ": "okx/QQQ-USDT-SWAP", "SPY": "okx/SPY-USDT-SWAP", "DIA": "okx/SPY-USDT-SWAP",
            "NVDA": "okx/NVDA-USDT-SWAP", "SNDK": "okx/SNDK-USDT-SWAP", "MU": "okx/MU-USDT-SWAP"}
# Cutoffs, as (days before the next session, ET hour). All are on the hour so hourly candles align.
# sun18 = CME futures reopen (US-side known price is still Friday after-hours only);
# sun21 = one hour into the moomoo US overnight session (opens 20:00 ET Sunday).
CUTOFFS = {"sun18": (1, 18), "sun19": (1, 19), "sun20": (1, 20), "sun21": (1, 21), "mon04": (0, 4), "mon09": (0, 9)}
# CME futures baseline (Dec-2026 contract only; see collect_weekend_stock_bars.py). Stocks use NQ as market proxy.
FUT_ROOT = {"QQQ": "NQ", "SPY": "ES", "DIA": "YM", "NVDA": "NQ", "SNDK": "NQ", "MU": "NQ"}
FUT_MIN_SUNDAY_MINUTES = 20  # traded 1m bars after the Sunday reopen, else the reading is stale


def fut_measures(df, anchor_t, cutoff, reopen):
    if df is None:
        return None
    a, c, r = (x.tz_convert(ET) for x in (anchor_t, cutoff, reopen))
    base = df[(df.index <= a) & (df.index > a - pd.Timedelta(minutes=30))]
    win = df[(df.index > a) & (df.index <= c)]
    sunday = win[win.index > r]
    if base.empty or len(sunday) < FUT_MIN_SUNDAY_MINUTES:
        return None
    return {"ret": float(win["close"].iloc[-1]) / float(base["close"].iloc[-1]) - 1, "sunday_minutes": len(sunday)}


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# ---------------------------------------------------------------- loading
def load_us(symbol: str, captures: list[Path]) -> pd.DataFrame | None:
    rows = []
    for folder in captures:
        for page in sorted(folder.glob(f"{symbol}-*.json")):
            data = json.loads(page.read_text(encoding="utf-8"))
            rows.extend(data["s2c"]["kl_list"])
    if not rows:
        return None
    df = pd.DataFrame(rows)
    df = df[(~df["is_blank"]) & (df["volume"] > 0)]
    df["end"] = pd.to_datetime(df["time"]).dt.tz_localize(ET)
    df = df.drop_duplicates("end").set_index("end").sort_index()
    return df[["open_price", "high_price", "low_price", "close_price", "volume"]].rename(
        columns=lambda c: c.split("_")[0])


def load_us_cli(symbol: str, folder: Path) -> pd.DataFrame | None:
    """Bars from scripts/collect_weekend_stock_bars.py. time_key is the bar END in epoch ms
    (verified bar-for-bar against the desktop capture for QQQ 2026-11-20)."""
    rows = []
    for f in sorted(folder.glob(f"{symbol}-*.json")):
        rows.extend(json.loads(f.read_text(encoding="utf-8")).get("data", {}).get("kline_list", []))
    if not rows:
        return None
    df = pd.DataFrame(rows)
    df = df[df["volume"] > 0]
    df["end"] = pd.to_datetime(df["time_key"], unit="ms", utc=True).dt.tz_convert(ET)
    return df.drop_duplicates("end").set_index("end").sort_index()[["open", "high", "low", "close", "volume"]]


def load_us_cli_prefix(folder: Path, root: str) -> pd.DataFrame | None:
    """Futures files are named <ROOT><YYMM>-fut_*-<date>.json; one contract per weekend."""
    return load_us_cli(root + "2*", folder)


def load_calendar(captures: list[Path]) -> list[tuple[pd.Timestamp, pd.Timestamp, str]]:
    sessions = {}
    for folder in captures:
        cal = folder / "calendar.json"
        if cal.exists():
            for day, s in json.loads(cal.read_text(encoding="utf-8"))["sessions"].items():
                sessions[day] = (pd.Timestamp(s["open"]), pd.Timestamp(s["close"]))
    return [(o, c, d) for d, (o, c) in sorted(sessions.items())]


def load_hourly(key: str | None) -> tuple[pd.DataFrame | None, dict | None]:
    if not key:
        return None, None
    csv = EXT / f"{key}_1h.csv"
    meta_path = EXT / f"{key}_1h.json"
    if not csv.exists():
        return None, None
    meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
    actual = sha(csv)
    if meta.get("sha256") and meta["sha256"] != actual:
        raise ValueError(f"sha256 mismatch for {csv.name}")
    df = pd.read_csv(csv)
    df["start"] = pd.to_datetime(df["start"], utc=True)
    df["end"] = df["start"] + pd.Timedelta(hours=1)
    df = df.drop_duplicates("start").set_index("end").sort_index()
    return df, {"file": csv.name, "sha256": actual, "rows": len(df),
                "first": str(df["start"].iloc[0]), "last": str(df["start"].iloc[-1])}


# ---------------------------------------------------------------- per-session US measures
def rth(df: pd.DataFrame, open_: pd.Timestamp, close: pd.Timestamp) -> pd.DataFrame:
    o, c = open_.tz_convert(ET), close.tz_convert(ET)
    return df[(df.index > o) & (df.index <= c)]


def realized_vol(prices: np.ndarray) -> float:
    r = np.diff(np.log(prices))
    return float(np.sqrt(np.sum(r * r))) if len(r) else float("nan")


def session_stats(bars: pd.DataFrame) -> dict | None:
    if len(bars) < 30:
        return None
    o = float(bars["open"].iloc[0])
    closes = bars["close"].resample("5min", label="right", closed="right").last().dropna().to_numpy()
    return {"open": o, "close": float(bars["close"].iloc[-1]),
            "high": float(bars["high"].max()), "low": float(bars["low"].min()),
            "rv5": realized_vol(np.concatenate([[o], closes])), "bars": len(bars)}


def price_at(df: pd.DataFrame | None, t: pd.Timestamp, after: pd.Timestamp | None = None):
    """Close of the last bar that ended at or before t (and after `after`)."""
    if df is None:
        return None
    sel = df[df.index <= t]
    if after is not None:
        sel = sel[sel.index > after]
    return float(sel["close"].iloc[-1]) if len(sel) else None


def window_measures(df: pd.DataFrame | None, start: pd.Timestamp, cutoff: pd.Timestamp,
                    max_gap_hours: float = 1.0) -> dict | None:
    """Hourly reading from `start` (Friday close) through `cutoff`, using closed candles only."""
    if df is None:
        return None
    anchor = df[df.index == start]
    win = df[(df.index > start) & (df.index <= cutoff)]
    if anchor.empty or win.empty:
        return None
    expected = int(round((cutoff - start) / pd.Timedelta(hours=1)))
    closes = np.concatenate([[float(anchor["close"].iloc[0])], win["close"].to_numpy(float)])
    a = closes[0]
    return {"ret": closes[-1] / a - 1, "rv": realized_vol(closes),
            "range": (float(win["high"].max()) - float(win["low"].min())) / a,
            "hours": len(win), "expected_hours": expected,
            "volume": float(win["volume"].sum())}


def us_ext_measures(df: pd.DataFrame, fri_close: pd.Timestamp, cutoff: pd.Timestamp) -> dict | None:
    """US extended/overnight bars (moomoo ALL session) between Friday close and cutoff."""
    fc, ct = fri_close.tz_convert(ET), cutoff.tz_convert(ET)
    win = df[(df.index > fc) & (df.index <= ct)]
    base = df[df.index <= fc]
    if base.empty:
        return None
    c0 = float(base["close"].iloc[-1])
    # Ignore Friday post-market for the "known at cutoff" price only if nothing traded since.
    if win.empty:
        return {"ret": 0.0, "bars": 0, "last_bar": None}
    return {"ret": float(win["close"].iloc[-1]) / c0 - 1, "bars": len(win),
            "last_bar": str(win.index[-1])}


# ---------------------------------------------------------------- panel
def build_panel(symbol: str, us: pd.DataFrame, cal, perp, token, btc, fut=None) -> pd.DataFrame:
    by_day = {}
    for o, c, d in cal:
        st = session_stats(rth(us, o, c))
        if st:
            by_day[d] = {"open_t": o, "close_t": c, **st}
    days = [d for _, _, d in cal if d in by_day]
    out = []
    for i in range(1, len(days)):
        f, m = days[i - 1], days[i]
        gap_days = (pd.Timestamp(m) - pd.Timestamp(f)).days
        if gap_days < 2:
            continue
        F, M = by_day[f], by_day[m]
        trailing = [by_day[d]["rv5"] for d in days[max(0, i - 20):i]]
        row = {"symbol": symbol, "friday": f, "monday": m, "calendar_gap_days": gap_days,
               "fri_close": F["close"], "mon_open": M["open"],
               "gap": M["open"] / F["close"] - 1,
               "mon_rv5": M["rv5"], "mon_range": (M["high"] - M["low"]) / M["open"],
               "mon_oc": M["close"] / M["open"] - 1,
               "fri_rv5": F["rv5"], "trail20_rv5_median": float(np.median(trailing)),
               "trail5_rv5_mean": float(np.mean([by_day[d]["rv5"] for d in days[max(0, i - 5):i]])),
               "trail20_n": len(trailing)}
        # Gap fill / continuation on the next session (RTH, minute OHLC; order inside a bar unknown)
        mbars = rth(us, M["open_t"], M["close_t"])
        g = row["gap"]
        if g > 0:
            hit = mbars[mbars["low"] <= F["close"]]
        elif g < 0:
            hit = mbars[mbars["high"] >= F["close"]]
        else:
            hit = mbars.iloc[:1]
        row["filled"] = bool(len(hit))
        row["fill_minutes"] = (float((hit.index[0] - M["open_t"].tz_convert(ET)) / pd.Timedelta(minutes=1))
                               if len(hit) else None)
        anchor = F["close_t"]
        mon_day = pd.Timestamp(m).tz_localize(ET)
        for name, (back, hour) in CUTOFFS.items():
            cut = (mon_day - pd.Timedelta(days=back) + pd.Timedelta(hours=hour)).tz_convert("UTC")
            for tag, df in (("perp", perp), ("token", token), ("btc", btc)):
                w = window_measures(df, anchor, cut)
                for k in ("ret", "rv", "range", "hours", "expected_hours", "volume"):
                    row[f"{tag}_{name}_{k}"] = None if w is None else w[k]
            reopen = (mon_day - pd.Timedelta(days=1) + pd.Timedelta(hours=18)).tz_convert("UTC")
            fm = fut_measures(fut, anchor, cut, reopen)
            row[f"fut_{name}_ret"] = None if fm is None else fm["ret"]
            row[f"fut_{name}_minutes"] = None if fm is None else fm["sunday_minutes"]
            e = us_ext_measures(us, anchor, cut)
            row[f"usext_{name}_ret"] = None if e is None else e["ret"]
            row[f"usext_{name}_bars"] = None if e is None else e["bars"]
        out.append(row)
    return pd.DataFrame(out)


# ---------------------------------------------------------------- statistics helpers
def wilson(k: int, n: int, z: float = 1.96):
    if n == 0:
        return None
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return [round(c - h, 4), round(c + h, 4)]


def spearman(x, y):
    x, y = np.asarray(x, float), np.asarray(y, float)
    ok = np.isfinite(x) & np.isfinite(y)
    if ok.sum() < 6:
        return {"rho": None, "p": None, "n": int(ok.sum())}
    r = stats.spearmanr(x[ok], y[ok])
    return {"rho": round(float(r.statistic), 3), "p": round(float(r.pvalue), 4), "n": int(ok.sum())}


def loo_compare(y, base_cols, add_cols, seed=7, perms=2000):
    """Leave-one-weekend-out OLS: base features vs base+added. Returns RMSE and permutation p."""
    y = np.asarray(y, float)
    Xb = np.column_stack([np.ones(len(y))] + [np.asarray(c, float) for c in base_cols])
    Xa = np.column_stack([Xb] + [np.asarray(c, float) for c in add_cols])
    ok = np.isfinite(y) & np.isfinite(Xa).all(axis=1)
    y, Xb, Xa = y[ok], Xb[ok], Xa[ok]
    n = len(y)
    if n < 10:
        return {"n": n, "note": "too few weekends"}

    def loo(X, yy):
        err = []
        for i in range(n):
            m = np.ones(n, bool)
            m[i] = False
            beta, *_ = np.linalg.lstsq(X[m], yy[m], rcond=None)
            err.append(yy[i] - X[i] @ beta)
        return float(np.sqrt(np.mean(np.square(err))))

    zero = float(np.sqrt(np.mean(np.square(y - np.array(
        [np.mean(np.delete(y, i)) for i in range(n)])))))
    rb, ra = loo(Xb, y), loo(Xa, y)
    rng = np.random.default_rng(seed)
    gain = rb - ra
    beat = 0
    k = Xa.shape[1] - Xb.shape[1]
    for _ in range(perms):
        Xp = Xa.copy()
        Xp[:, -k:] = Xp[rng.permutation(n)][:, -k:]
        if rb - loo(Xp, y) >= gain:
            beat += 1
    return {"n": n, "rmse_mean_only": round(zero, 5), "rmse_base": round(rb, 5),
            "rmse_with_signal": round(ra, 5), "improvement_vs_base_pct": round(100 * gain / rb, 1),
            "perm_p": round((beat + 1) / (perms + 1), 4)}


def threshold_rule(sig, target_high, burn_in=6, ks=(1.0, 1.25, 1.5, 2.0)):
    """Signal = reading >= k * median of PRIOR weekends' readings (expanding, no lookahead).
    Target = Monday measure above its own trailing-20-session median (known before Monday)."""
    sig = np.asarray(sig, float)
    out = []
    for k in ks:
        on_hit = on_n = off_hit = off_n = 0
        for i in range(len(sig)):
            prior = sig[:i][np.isfinite(sig[:i])]
            if len(prior) < burn_in or not np.isfinite(sig[i]) or target_high[i] is None:
                continue
            fired = sig[i] >= k * np.median(prior)
            if fired:
                on_n += 1
                on_hit += int(target_high[i])
            else:
                off_n += 1
                off_hit += int(target_high[i])
        out.append({"k_times_prior_median": k, "fired_n": on_n, "fired_high": on_hit,
                    "fired_rate": round(on_hit / on_n, 3) if on_n else None,
                    "fired_wilson95": wilson(on_hit, on_n),
                    "not_fired_n": off_n, "not_fired_high": off_hit,
                    "not_fired_rate": round(off_hit / off_n, 3) if off_n else None})
    return out


# ---------------------------------------------------------------- the four questions
def q1(p: pd.DataFrame) -> dict:
    res = {}
    y_rv = np.log(p["mon_rv5"])
    base = [np.log(p["trail20_rv5_median"]), np.log(p["fri_rv5"])]
    high_rv = [bool(a > b) for a, b in zip(p["mon_rv5"], p["trail20_rv5_median"])]
    for c in CUTOFFS:
        rv = p[f"perp_{c}_rv"].astype(float)
        rng = p[f"perp_{c}_range"].astype(float)
        absret = p[f"perp_{c}_ret"].astype(float).abs()
        res[c] = {
            "spearman_perp_rv_vs_mon_rv5": spearman(rv, p["mon_rv5"]),
            "spearman_perp_range_vs_mon_range": spearman(rng, p["mon_range"]),
            "spearman_perp_absret_vs_abs_gap": spearman(absret, p["gap"].abs()),
            "spearman_baseline_trail20_vs_mon_rv5": spearman(p["trail20_rv5_median"], p["mon_rv5"]),
            "spearman_baseline_friday_rv_vs_mon_rv5": spearman(p["fri_rv5"], p["mon_rv5"]),
            "spearman_perp_rv_vs_friday_rv": spearman(rv, p["fri_rv5"]),
            "loo_log_mon_rv5": loo_compare(y_rv, base, [np.log(rv)]),
            "loo_log_mon_rv5_with_absret": loo_compare(y_rv, base, [np.log(rv), np.log(absret + 1e-4)]),
            # Fair benchmark: what the US tape itself already shows at the cutoff (|extended-hours move|)
            "loo_log_mon_rv5_vs_base_plus_us_ext": loo_compare(
                y_rv, base + [np.log(p[f"usext_{c}_ret"].astype(float).abs() + 1e-4)], [np.log(rv)]),
            "rule_perp_rv": threshold_rule(rv.to_numpy(), high_rv),
        }
    return res


def cme_block(p, c, g, r, e) -> dict:
    col = f"fut_{c}_ret"
    if col not in p:
        return {"n": 0}
    f = p[col].astype(float)
    ok = f.notna() & r.notna() & g.notna() & e.notna()
    n = int(ok.sum())
    if n < 6:
        return {"n": n, "note": "too few weekends with traded futures after the Sunday reopen"}
    out = {"n": n, "first_weekend": str(p.loc[ok, "friday"].iloc[0]),
           "mae_gap_minus_fut_bp": round(float((g[ok] - f[ok]).abs().mean() * 1e4), 1),
           "mae_gap_minus_perp_same_rows_bp": round(float((g[ok] - r[ok]).abs().mean() * 1e4), 1),
           "sign_agree_fut": int((np.sign(f[ok]) == np.sign(g[ok])).sum()),
           "sign_agree_perp_same_rows": int((np.sign(r[ok]) == np.sign(g[ok])).sum()),
           "spearman_perp_vs_fut": spearman(r[ok], f[ok])}
    big = ok & (r.abs() >= 0.003)
    out["abs_perp_ge_0.3pct"] = {"n": int(big.sum()),
                                 "perp_agree": int((np.sign(r[big]) == np.sign(g[big])).sum()),
                                 "fut_agree": int((np.sign(f[big]) == np.sign(g[big])).sum())}
    if n >= 10:
        out["perp_adds_beyond_fut_and_usext"] = loo_compare(g[ok], [f[ok], e[ok]], [r[ok]])
        out["fut_adds_beyond_perp_and_usext"] = loo_compare(g[ok], [r[ok], e[ok]], [f[ok]])
    return out


def q2(p: pd.DataFrame) -> dict:
    res = {}
    g = p["gap"].astype(float)
    for c in CUTOFFS:
        r = p[f"perp_{c}_ret"].astype(float)
        e = p[f"usext_{c}_ret"].astype(float)
        ok = r.notna() & g.notna()
        nz = ok & (r.abs() > 0)
        agree = int((np.sign(r[nz]) == np.sign(g[nz])).sum())
        big = nz & (r.abs() >= 0.003)
        agree_big = int((np.sign(r[big]) == np.sign(g[big])).sum())
        slope = (stats.linregress(r[ok], g[ok]) if ok.sum() >= 6 else None)
        ok_e = ok & e.notna()
        eb = ok_e & (e.abs() > 0)
        res[c] = {
            "n": int(ok.sum()),
            "sign_agree": agree, "sign_n": int(nz.sum()), "sign_rate": round(agree / nz.sum(), 3) if nz.sum() else None,
            "sign_wilson95": wilson(agree, int(nz.sum())),
            "sign_agree_when_abs_perp_ge_0.3pct": agree_big, "sign_n_big": int(big.sum()),
            "sign_by_threshold": [
                {"abs_perp_ge": th, "n": int((nz & (r.abs() >= th)).sum()),
                 "agree": int((np.sign(r[nz & (r.abs() >= th)]) == np.sign(g[nz & (r.abs() >= th)])).sum()),
                 "wilson95": wilson(int((np.sign(r[nz & (r.abs() >= th)]) == np.sign(g[nz & (r.abs() >= th)])).sum()),
                                    int((nz & (r.abs() >= th)).sum())),
                 "us_ext_agree_same_rows": int((np.sign(e[nz & (r.abs() >= th)]) == np.sign(g[nz & (r.abs() >= th)])).sum())}
                for th in (0.002, 0.003, 0.005)],
            "mae_gap_minus_perp_bp": round(float((g[ok] - r[ok]).abs().mean() * 1e4), 1) if ok.sum() else None,
            "mae_gap_zero_bp": round(float(g[ok].abs().mean() * 1e4), 1) if ok.sum() else None,
            "slope_gap_on_perp": None if slope is None else round(float(slope.slope), 3),
            "r2": None if slope is None else round(float(slope.rvalue ** 2), 3),
            "baseline_us_extended": {
                "n": int(ok_e.sum()),
                "bars_mean": round(float(p.loc[ok_e, f"usext_{c}_bars"].astype(float).mean()), 1) if ok_e.sum() else None,
                "mae_gap_minus_usext_bp": round(float((g[ok_e] - e[ok_e]).abs().mean() * 1e4), 1) if ok_e.sum() else None,
                "mae_gap_minus_perp_same_rows_bp": round(float((g[ok_e] - r[ok_e]).abs().mean() * 1e4), 1) if ok_e.sum() else None,
                "sign_agree_usext": int((np.sign(e[eb]) == np.sign(g[eb])).sum()), "sign_n_usext": int(eb.sum()),
                "perp_adds_beyond_usext": loo_compare(g, [e], [r]) if ok_e.sum() >= 10 else None,
            },
            "baseline_cme_futures": cme_block(p, c, g, r, e),
        }
    return res


def q3(p: pd.DataFrame, cutoff="sun21") -> dict:
    g = p["gap"].astype(float)
    r = p[f"perp_{cutoff}_ret"].astype(float)
    cont = np.sign(p["mon_oc"].astype(float)) == np.sign(g)
    rows = {}
    masks = {"all_gaps_ge_0.1pct": g.abs() >= 0.001,
             "perp_strong_ge_0.5pct": (g.abs() >= 0.001) & (r.abs() >= 0.005),
             "perp_weak_lt_0.5pct": (g.abs() >= 0.001) & (r.abs() < 0.005),
             "perp_agrees_with_gap": (g.abs() >= 0.001) & (np.sign(r) == np.sign(g)),
             "perp_disagrees_with_gap": (g.abs() >= 0.001) & (np.sign(r) != np.sign(g)) & r.notna()}
    for name, m in masks.items():
        m = m.fillna(False)
        n = int(m.sum())
        f = int(p.loc[m, "filled"].sum())
        cc = int(cont[m].sum())
        rows[name] = {"n": n, "filled_same_session": f, "fill_rate": round(f / n, 3) if n else None,
                      "fill_wilson95": wilson(f, n), "continued_open_to_close": cc,
                      "continue_rate": round(cc / n, 3) if n else None}
    return {"cutoff": cutoff, "groups": rows}


def q4(p: pd.DataFrame) -> dict:
    res = {}
    g = p["gap"].astype(float)
    for c in CUTOFFS:
        r = p[f"perp_{c}_ret"].astype(float)
        t = p[f"token_{c}_ret"].astype(float)
        ok = r.notna() & t.notna() & g.notna()
        n = int(ok.sum())
        if n < 6:
            res[c] = {"n": n, "note": "too few weekends with both readings"}
            continue
        spread = (t - r)[ok]
        res[c] = {"n": n,
                  "spread_bp_mean": round(float(spread.mean() * 1e4), 1),
                  "spread_bp_abs_mean": round(float(spread.abs().mean() * 1e4), 1),
                  "mae_perp_bp": round(float((g[ok] - r[ok]).abs().mean() * 1e4), 1),
                  "mae_token_bp": round(float((g[ok] - t[ok]).abs().mean() * 1e4), 1),
                  "mae_average_bp": round(float((g[ok] - (r[ok] + t[ok]) / 2).abs().mean() * 1e4), 1),
                  "spearman_spread_vs_gap_minus_perp": spearman(spread, (g - r)[ok]),
                  "spearman_abs_spread_vs_mon_rv5": spearman(spread.abs(), p.loc[ok, "mon_rv5"])}
    return res


# ---------------------------------------------------------------- main
def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--symbols", nargs="+", default=["QQQ", "SPY", "DIA"])
    ap.add_argument("--us-captures", nargs="*", type=Path, default=None)
    ap.add_argument("--min-start", default="2026-05-04")
    ap.add_argument("--exclude-fridays", nargs="*", default=[],
                    help="Robustness: drop these weekends (by Friday date)")
    ap.add_argument("--tag", default="")
    ap.add_argument("--perp-source", choices=["hyperliquid", "okx"], default="hyperliquid",
                    help="okx: OKX USDT swaps (history from 2026-03-04; QQQ/SPY swaps track the ETF share price)")
    ap.add_argument("--fut-folder", type=Path, default=None, help="CME futures bars (collect_weekend_stock_bars --futures)")
    ap.add_argument("--us-cli-folder", type=Path, default=None,
                    help="Use bars from collect_weekend_stock_bars.py instead of the desktop captures")
    args = ap.parse_args(argv)
    captures = [c.resolve() for c in (args.us_captures or US_CAPTURES)]
    cal = load_calendar(captures)
    btc, btc_meta = load_hourly("binance/BTCUSDT")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = ROOT / "state/weekend-external" / (stamp + (f"-{args.tag}" if args.tag else ""))
    out_dir.mkdir(parents=True, exist_ok=False)
    report = {"generated_at": stamp, "cutoffs_et": {k: f"{'day before next session' if b else 'next session day'} {h:02d}:00 ET"
                                                    for k, (b, h) in CUTOFFS.items()},
              "inputs": {"us_captures": [c.name for c in captures], "btc": btc_meta},
              "excluded_fridays": args.exclude_fridays,
              "independence": "one row per weekend; symbols on the same weekend are correlated, not replicates",
              "symbols": {}}
    panels = []
    for s in args.symbols:
        cfg = dict(CONFIG[s])
        if args.perp_source == "okx":
            cfg["perp"] = OKX_PERP[s]
            cfg["proxy"] = s == "DIA"
        us = load_us(s, captures) if not args.us_cli_folder else load_us_cli(s, args.us_cli_folder)
        if us is None:
            report["symbols"][s] = {"status": "no_us_minute_data"}
            continue
        perp, pm = load_hourly(cfg["perp"])
        token, tm = load_hourly(cfg["token"])
        if perp is None:
            report["symbols"][s] = {"status": "no_external_perp", "token": tm}
            continue
        fut = load_us_cli_prefix(args.fut_folder, FUT_ROOT[s]) if args.fut_folder else None
        p = build_panel(s, us, cal, perp, token, btc, fut)
        p = p[p["friday"] >= args.min_start].reset_index(drop=True)
        p = p[p["perp_sun18_rv"].notna() & ~p["friday"].isin(args.exclude_fridays)].reset_index(drop=True)
        panels.append(p)
        report["symbols"][s] = {
            "status": "ok", "perp": pm, "token": tm, "perp_is_proxy": cfg["proxy"],
            "weekends": len(p), "holiday_weekends": int((p["calendar_gap_days"] > 3).sum()),
            "first_weekend": p["friday"].iloc[0] if len(p) else None,
            "last_weekend": p["friday"].iloc[-1] if len(p) else None,
            "perp_hours_complete": int((p["perp_sun18_hours"] == p["perp_sun18_expected_hours"]).sum()),
            "q1_volatility": q1(p), "q2_gap_direction": q2(p), "q3_fill_or_continue": q3(p),
            "q4_perp_vs_token": q4(p),
        }
    if panels:
        pd.concat(panels).to_csv(out_dir / "weekends.csv", index=False)
    (out_dir / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    (out_dir / "script-used.py").write_bytes(Path(__file__).read_bytes())
    print(out_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
