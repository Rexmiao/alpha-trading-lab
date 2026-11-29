"""Freeze the public weekend / closed-market research summary for the HF page.

Reads local result folders (state/weekend-external, state/closed-alerts, state/multivenue) and writes
hf_space/assets/weekend_reference.json with aggregate statistics only: counts, rates, rank
correlations, LOO error changes and errors in basis points. No prices, volumes, timestamps of
individual bars, per-weekend rows, local paths or account data are copied. The script refuses keys
it does not know so new fields cannot leak in silently.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "hf_space/assets/weekend_reference.json"
CUTS = ("sun18", "sun19", "sun20", "sun21", "mon04", "mon09")


def load(folder: Path) -> dict:
    return json.loads((folder / "report.json").read_text(encoding="utf-8"))


def digest(folder: Path) -> str:
    return hashlib.sha256((folder / "report.json").read_bytes()).hexdigest()


def r(x, n=4):
    return None if x is None else round(float(x), n)


def weekend_block(rep: dict) -> dict:
    out = {}
    for sym, x in rep["symbols"].items():
        if x.get("status") != "ok":
            continue
        q1, q2 = x["q1_volatility"], x["q2_gap_direction"]
        cuts = [c for c in CUTS if c in q2]
        row = {"weekends": x["weekends"], "first_weekend": x["first_weekend"], "last_weekend": x["last_weekend"],
               "perp_is_proxy": x["perp_is_proxy"], "cutoffs": {}}
        for c in cuts:
            a, b = q1[c], q2[c]
            be, cme = b["baseline_us_extended"], b.get("baseline_cme_futures") or {}
            th = {t["abs_perp_ge"]: t for t in b["sign_by_threshold"]}
            fair = a.get("loo_log_mon_rv5_vs_base_plus_us_ext") or {}
            big = cme.get("abs_perp_ge_0.3pct") or {}
            row["cutoffs"][c] = {
                "vol_rho_perp": a["spearman_perp_rv_vs_mon_rv5"]["rho"],
                "vol_rho_friday": a["spearman_baseline_friday_rv_vs_mon_rv5"]["rho"],
                "vol_loo_gain_pct": fair.get("improvement_vs_base_pct"), "vol_loo_p": fair.get("perm_p"),
                "gap_sign_agree": b["sign_agree"], "gap_sign_n": b["sign_n"],
                "gap_sign_agree_ge03": th[0.003]["agree"], "gap_sign_n_ge03": th[0.003]["n"],
                "gap_usext_agree_ge03": th[0.003]["us_ext_agree_same_rows"],
                "gap_mae_perp_bp": b["mae_gap_minus_perp_bp"], "gap_mae_usext_bp": be["mae_gap_minus_usext_bp"],
                "gap_mae_zero_bp": b["mae_gap_zero_bp"],
                "cme_n": cme.get("n", 0), "cme_big_n": big.get("n"), "cme_big_perp_agree": big.get("perp_agree"),
                "cme_big_fut_agree": big.get("fut_agree"),
            }
        g = x["q3_fill_or_continue"]["groups"]
        row["fill"] = {k: {"n": v["n"], "filled": v["filled_same_session"], "continued": v["continued_open_to_close"]}
                       for k, v in g.items()}
        q4 = x["q4_perp_vs_token"]
        row["token"] = {c: {"n": v["n"], "mae_perp_bp": v.get("mae_perp_bp"), "mae_token_bp": v.get("mae_token_bp"),
                            "mae_avg_bp": v.get("mae_average_bp"),
                            "rho_spread_resid": (v.get("spearman_spread_vs_gap_minus_perp") or {}).get("rho")}
                        for c, v in q4.items() if v.get("n", 0) >= 6}
        out[sym] = row
    return out


def alerts_block(rep: dict) -> dict:
    out = {}
    for inst, v in rep["instruments"].items():
        out[inst] = {}
        for lab, b in v.items():
            e = {"n_periods": b["n_periods"]}
            for col in ("full_max_abs_close", "uniq_max_abs_close"):
                if col in b:
                    e[col] = {"quantiles_pct": b[col]["quantiles_pct"],
                              "threshold_pct_for_once_every_N": b[col]["threshold_pct_for_once_every_N"]}
            e["after_trigger_unique_window"] = [
                {k: u.get(k) for k in ("N", "threshold_pct", "triggered", "gap_same_dir")}
                for u in b.get("after_trigger_unique_window", []) if "threshold_pct" in u]
            d = b.get("perp_token_divergence")
            if d:
                e["divergence"] = {"n": d["n"], "end_abs_div_quantiles_pct": d["end_abs_div_quantiles_pct"],
                                   "max_abs_div_quantiles_pct": d["max_abs_div_quantiles_pct"],
                                   "token_closer": d["token_closer_to_gap_at_end"]}
            out[inst][lab] = e
    return out


def multivenue_block(rep: dict) -> dict:
    out = {}
    for key, b in rep["results"].items():
        if "mae_bp_2plus" not in b:
            continue
        out[key] = {"periods": b["periods_with_2plus_fresh"], "fresh_members_mean": b["fresh_members_mean"],
                    "mae_bp": b["mae_bp_2plus"], "p_vs_largest": b["vs_largest_p"],
                    "dispersion_pp": b["dispersion_pp"], "dropped_by_rule": b["dropped_by_0.5pp_rule"]}
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--hl-etf", type=Path, required=True)
    ap.add_argument("--hl-stocks", type=Path, required=True)
    ap.add_argument("--okx-etf", type=Path, required=True)
    ap.add_argument("--okx-stocks", type=Path, required=True)
    ap.add_argument("--okx-etf-ex", type=Path, required=True)
    ap.add_argument("--okx-stocks-ex", type=Path, required=True)
    ap.add_argument("--alerts", type=Path, required=True)
    ap.add_argument("--multivenue", type=Path, required=True)
    a = ap.parse_args(argv)
    folders = {k: v.resolve() for k, v in vars(a).items()}
    ref = {
        "version": 1, "kind": "weekend_closed_market_research_summary",
        "frozen_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "contents": "aggregate statistics only; no prices, volumes, per-bar timestamps or per-weekend rows",
        "sources": {"us": "moomoo 1-minute history (desktop capture and official CLI, read-only)",
                    "external": "Hyperliquid xyz perps, OKX USDT swaps, Binance stock tokens, Kraken Futures (1h, read-only public endpoints)",
                    "futures": "CME ES/NQ/YM Dec-2026 contract via moomoo CLI (thin back month before the September roll)"},
        "source_report_sha256": {k: digest(v) for k, v in folders.items()},
        "hyperliquid": {"etf": weekend_block(load(folders["hl_etf"])), "stocks": weekend_block(load(folders["hl_stocks"]))},
        "okx": {"etf": weekend_block(load(folders["okx_etf"])), "stocks": weekend_block(load(folders["okx_stocks"])),
                "etf_ex1120": weekend_block(load(folders["okx_etf_ex"])),
                "stocks_ex1120": weekend_block(load(folders["okx_stocks_ex"]))},
        "alerts": alerts_block(load(folders["alerts"])),
        "multivenue": multivenue_block(load(folders["multivenue"])),
    }
    text = json.dumps(ref, ensure_ascii=False, indent=1, sort_keys=True)
    for banned in ("C:\\", "D:\\", "Users", "Dropbox", "price\"", "volume\""):
        if banned in text:
            raise SystemExit(f"refusing to write: found {banned!r}")
    OUT.write_bytes((text + "\n").encode("utf-8"))  # LF on every OS so the pinned hash matches Git
    print(OUT, hashlib.sha256(OUT.read_bytes()).hexdigest(), len(text))


if __name__ == "__main__":
    main()
