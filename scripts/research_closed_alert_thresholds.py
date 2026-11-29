"""Alert thresholds for external readings while XNYS is closed (local research only).

For each closed period (RTH close -> next RTH open; weeknights and weekends/holidays separately)
and each perp, measure the move relative to the perp's own price at the US close, using
closed hourly candles only:
  * max |move| over the period from hourly closes (approximates 5-minute snapshots) and from
    hourly high/low (upper bound: intrabar wicks a snapshot can miss);
  * the same restricted to the window in which the perp is the only reading
    (index perps: until CME reopens Sunday 18:00 ET on weekends, none on weeknights;
     single-stock perps: Friday 20:00 to Sunday 20:00 ET on weekends, none on weeknights
     because moomoo US after-hours/overnight/pre-market cover every weeknight hour).
Thresholds for "about one alert every N periods" are the (1 - 1/N) quantiles.
After a trigger (first hourly close beyond the threshold), compare its direction with the
next open gap. GAP: perp vs Binance token divergence on the same move.

Reads the same local inputs as research_weekend_external.py; writes
state/closed-alerts/<stamp>/report.json and periods.csv.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import research_weekend_external as rw  # noqa: E402

PERPS = {  # perp -> (US symbol for the gap, token, kind)
    "XYZ100": ("QQQ", "binance/QQQBUSDT", "index"),
    "SP500": ("SPY", "binance/SPYBUSDT", "index"),
    "NVDA": ("NVDA", "binance/NVDABUSDT", "stock"),
    "SNDK": ("SNDK", None, "stock"),
    "MU": ("MU", None, "stock"),
}
NS = (3, 5, 10, 20)


def q(x, p):
    x = np.asarray([v for v in x if v is not None and np.isfinite(v)], float)
    return None if len(x) == 0 else float(np.quantile(x, p))


def unique_window_end(kind, next_open_et, weekend):
    if not weekend:
        return None
    day_before = next_open_et.normalize() - pd.Timedelta(days=1)
    return day_before + pd.Timedelta(hours=18 if kind == "index" else 20)


def unique_window_start(kind, close_et):
    # stocks: US after-hours trades until 20:00 ET on the closing day
    return close_et if kind == "index" else close_et.normalize() + pd.Timedelta(hours=20)


def periods(us, cal):
    by = {}
    for o, c, d in cal:
        st = rw.session_stats(rw.rth(us, o, c))
        if st:
            by[d] = (o, c, st)
    days = [d for _, _, d in cal if d in by]
    for a, b in zip(days, days[1:]):
        (oa, ca, sa), (ob, cb, sb) = by[a], by[b]
        yield {"close_day": a, "open_day": b, "weekend": (pd.Timestamp(b) - pd.Timestamp(a)).days >= 2,
               "close_t": ca, "open_t": ob, "us_close": sa["close"], "us_open": sb["open"],
               "gap": sb["open"] / sa["close"] - 1}


def excursions(df, anchor_t, start_t, end_t):
    """Moves vs the close of the hourly bar ending at anchor_t, over bars ending in (start_t, end_t]."""
    anchor = df[df.index == anchor_t]
    if anchor.empty:
        # half-days / DST: take the last closed candle at or before the US close
        anchor = df[df.index <= anchor_t].tail(1)
        if anchor.empty or (anchor_t - anchor.index[0]) > pd.Timedelta(hours=1):
            return None
    a = float(anchor["close"].iloc[0])
    win = df[(df.index > start_t) & (df.index <= end_t)]
    if win.empty:
        return None
    mv = win["close"].to_numpy(float) / a - 1
    return {"a": a, "win": win, "moves": mv,
            "max_abs_close": float(np.max(np.abs(mv))),
            "max_up_hl": float(win["high"].max() / a - 1), "max_dn_hl": float(win["low"].min() / a - 1),
            "max_abs_hl": float(max(win["high"].max() / a - 1, 1 - win["low"].min() / a)),
            "end_move": float(mv[-1]), "hours": len(win)}


def first_trigger(moves, th):
    idx = np.where(np.abs(moves) >= th)[0]
    return None if len(idx) == 0 else float(np.sign(moves[idx[0]]))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--us-cli-folder", type=Path, default=ROOT / "data/weekend-stocks/20261129T002508Z")
    ap.add_argument("--min-start", default="2026-05-04")
    args = ap.parse_args(argv)
    cal = rw.load_calendar(rw.US_CAPTURES)
    rows = []
    meta = {}
    for perp_id, (sym, token_key, kind) in PERPS.items():
        perp, pm = rw.load_hourly(f"hyperliquid/xyz_{perp_id}")
        token, tm = rw.load_hourly(token_key)
        us = rw.load_us(sym, rw.US_CAPTURES) if sym in ("QQQ", "SPY") else rw.load_us_cli(sym, args.us_cli_folder)
        meta[perp_id] = {"perp": pm, "token": tm, "us_symbol": sym, "kind": kind}
        for per in periods(us, cal):
            if per["close_day"] < args.min_start:
                continue
            ct, ot = per["close_t"], per["open_t"]
            # perp candles are UTC hour-aligned; the open check uses candles ending at or before the open
            full = excursions(perp, ct, ct, ot)
            if full is None:
                continue
            r = {"perp": perp_id, "kind": kind, **{k: per[k] for k in ("close_day", "open_day", "weekend", "gap")},
                 **{f"full_{k}": full[k] for k in ("max_abs_close", "max_abs_hl", "max_up_hl", "max_dn_hl", "end_move", "hours")}}
            ct_et, ot_et = ct.tz_convert(rw.ET), ot.tz_convert(rw.ET)
            ue = unique_window_end(kind, ot_et, per["weekend"])
            if ue is not None:
                u = excursions(perp, ct, unique_window_start(kind, ct_et).tz_convert("UTC"), ue.tz_convert("UTC"))
                if u:
                    r.update({f"uniq_{k}": u[k] for k in ("max_abs_close", "max_abs_hl", "end_move", "hours")})
                    r["_uniq_moves"] = u["moves"].tolist()
            r["_full_moves"] = full["moves"].tolist()
            if token is not None:
                t = excursions(token, ct, ct, ot)
                if t:
                    jt = full["win"]["close"].to_frame("p").join(t["win"]["close"].to_frame("t"), how="inner")
                    if len(jt):
                        div = (jt["t"] / t["a"] - 1) - (jt["p"] / full["a"] - 1)
                        r["div_max_abs"] = float(div.abs().max())
                        r["div_end"] = float(div.iloc[-1])
                        r["token_end_move"] = float(jt["t"].iloc[-1] / t["a"] - 1)
                        r["perp_end_move_joint"] = float(jt["p"].iloc[-1] / full["a"] - 1)
            rows.append(r)
    df = pd.DataFrame(rows)
    out = ROOT / "state/closed-alerts" / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out.mkdir(parents=True)
    df.drop(columns=[c for c in df.columns if c.startswith("_")]).to_csv(out / "periods.csv", index=False)

    rep = {"inputs": meta, "first_period": str(df["close_day"].min()), "last_period": str(df["close_day"].max()),
           "notes": ["hourly closes approximate snapshots; hourly high/low is an upper bound",
                     "one row per closed period; instruments on the same night are correlated"],
           "instruments": {}}
    for perp_id, g in df.groupby("perp"):
        res = {}
        for label, sub in (("weeknight", g[~g["weekend"]]), ("weekend", g[g["weekend"]])):
            blk = {"n_periods": len(sub)}
            for col in ("full_max_abs_close", "full_max_abs_hl", "uniq_max_abs_close"):
                if col not in sub or sub[col].notna().sum() == 0:
                    continue
                vals = sub[col].dropna().to_numpy()
                blk[col] = {"n": len(vals),
                            "quantiles_pct": {f"p{int(p*100)}": round(q(vals, p) * 100, 2) for p in (.25, .5, .75, .9, .95)},
                            "threshold_pct_for_once_every_N": {
                                str(N): (round(q(vals, 1 - 1 / N) * 100, 2) if len(vals) >= 2 * N else None) for N in NS}}
            # usefulness: thresholds by N (close-based, full period) -> first-trigger direction vs gap
            use = []
            vals = sub["full_max_abs_close"].dropna().to_numpy()
            for N in NS:
                if len(vals) < 2 * N:
                    use.append({"N": N, "note": "too few periods"})
                    continue
                th = q(vals, 1 - 1 / N)
                fired = [(first_trigger(np.array(m), th), gp) for m, gp in zip(sub["_full_moves"], sub["gap"])]
                fired = [(s, gp) for s, gp in fired if s is not None]
                agree = sum(1 for s, gp in fired if np.sign(gp) == s)
                use.append({"N": N, "threshold_pct": round(th * 100, 2), "triggered": len(fired), "gap_same_dir": agree,
                            "wilson95": rw.wilson(agree, len(fired)),
                            "mean_abs_gap_pct_when_triggered": round(float(np.mean([abs(gp) for _, gp in fired])) * 100, 2) if fired else None,
                            "mean_abs_gap_pct_all": round(float(sub["gap"].abs().mean()) * 100, 2)})
            blk["after_trigger"] = use
            if "uniq_max_abs_close" in sub and sub["uniq_max_abs_close"].notna().sum():
                us_ = sub.dropna(subset=["uniq_max_abs_close"])
                uv = us_["uniq_max_abs_close"].to_numpy()
                ut = []
                for N in NS:
                    if len(uv) < 2 * N:
                        ut.append({"N": N, "note": "too few periods"})
                        continue
                    th = q(uv, 1 - 1 / N)
                    fired = [(first_trigger(np.array(m), th), gp) for m, gp in zip(us_["_uniq_moves"], us_["gap"])]
                    fired = [(s, gp) for s, gp in fired if s is not None]
                    agree = sum(1 for s, gp in fired if np.sign(gp) == s)
                    ut.append({"N": N, "threshold_pct": round(th * 100, 2), "triggered": len(fired), "gap_same_dir": agree,
                               "wilson95": rw.wilson(agree, len(fired)),
                               "mean_abs_gap_pct_when_triggered": round(float(np.mean([abs(gp) for _, gp in fired])) * 100, 2) if fired else None})
                blk["after_trigger_unique_window"] = ut
            if "div_max_abs" in sub and sub["div_max_abs"].notna().sum():
                d = sub.dropna(subset=["div_max_abs"])
                closer_token = int(((d["gap"] - d["token_end_move"]).abs() < (d["gap"] - d["perp_end_move_joint"]).abs()).sum())
                big = d[d["div_end"].abs() >= d["div_end"].abs().quantile(.75)] if len(d) >= 8 else d.iloc[0:0]
                blk["perp_token_divergence"] = {
                    "n": len(d),
                    "max_abs_div_quantiles_pct": {f"p{int(p*100)}": round(q(d["div_max_abs"], p) * 100, 2) for p in (.5, .75, .9, .95)},
                    "end_abs_div_quantiles_pct": {f"p{int(p*100)}": round(q(d["div_end"].abs(), p) * 100, 2) for p in (.5, .75, .9, .95)},
                    "token_closer_to_gap_at_end": closer_token,
                    "top_quartile_end_div": {"n": len(big),
                                             "token_closer": int(((big["gap"] - big["token_end_move"]).abs() < (big["gap"] - big["perp_end_move_joint"]).abs()).sum())}}
            res[label] = blk
        rep["instruments"][perp_id] = res
    (out / "report.json").write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "script-used.py").write_bytes(Path(__file__).read_bytes())
    print(out)


if __name__ == "__main__":
    main()
