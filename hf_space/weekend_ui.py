"""Frozen research page: weekend and closed-market external readings vs. the next US open.

Reads hf_space/assets/weekend_reference.json, which holds aggregate statistics only (counts, rates,
rank correlations, cross-validated error changes, errors in basis points). Nothing here fetches data,
trains a model or connects to a broker; candidate rules are research notes, not trading signals.
"""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import streamlit as st

from hf_space import ui_theme as ui

ASSET = Path(__file__).resolve().parent / "assets" / "weekend_reference.json"

CUTOFF_LABELS = {
    "sun18": ("周日 18:00（期货重开）", "Sun 18:00 (futures reopen)"),
    "sun19": ("周日 19:00", "Sun 19:00"),
    "sun20": ("周日 20:00（美股夜盘开盘）", "Sun 20:00 (US overnight opens)"),
    "sun21": ("周日 21:00", "Sun 21:00"),
    "mon04": ("周一 04:00", "Mon 04:00"),
    "mon09": ("周一 09:00（已有盘前）", "Mon 09:00 (premarket trading)"),
}
FILL_GROUPS = {
    "all_gaps_ge_0.1pct": ("全部跳空（|跳空| ≥ 0.1%）", "All gaps (|gap| ≥ 0.1%)"),
    "perp_strong_ge_0.5pct": ("永续涨跌强（≥ 0.5%）", "Strong perp move (≥ 0.5%)"),
    "perp_weak_lt_0.5pct": ("永续涨跌弱（< 0.5%）", "Weak perp move (< 0.5%)"),
    "perp_agrees_with_gap": ("永续方向与跳空相同", "Perp direction matches gap"),
    "perp_disagrees_with_gap": ("永续方向与跳空相反", "Perp direction opposite to gap"),
}
SYMBOL_ORDER = ("QQQ", "SPY", "DIA", "NVDA", "SNDK", "MU")
CUT_ORDER = tuple(CUTOFF_LABELS)


def _symbols(block):
    """The asset is stored with sorted keys; show symbols and cutoffs in reading order."""
    return [(s, block[s]) for s in SYMBOL_ORDER if s in block]


def _cuts(cutoffs):
    return [(c, cutoffs[c]) for c in CUT_ORDER if c in cutoffs]


PERP_NAMES = {"XYZ100": "xyz:XYZ100", "SP500": "xyz:SP500", "NVDA": "xyz:NVDA", "SNDK": "xyz:SNDK", "MU": "xyz:MU"}


@st.cache_data(show_spinner=False)
def load_reference() -> dict:
    return json.loads(ASSET.read_text(encoding="utf-8"))


def _frame(rows):
    st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True)


def _ratio(k, n):
    return "—" if not n else f"{k}/{n}"


def _num(x, suffix=""):
    return "—" if x is None else f"{x:g}{suffix}"


def _combined(ref, source, group):
    block = ref[source]
    return {**block["etf" if group == "etf" else "stocks"]}


def _sample_note(tr, block):
    first = min(v["first_weekend"] for v in block.values())
    last = max(v["last_weekend"] for v in block.values())
    n = max(v["weekends"] for v in block.values())
    return tr(f"{n} 个周末（周五 {first} 至 {last}）；同一周末的各标的不是独立样本。",
              f"{n} weekends (Fridays {first} to {last}); symbols on the same weekend are not independent samples.")


def _approach(tr):
    st.subheader(tr("研究思路", "Research Approach"))
    steps = (
        (tr("问题", "Question"),
         tr("美股休市时仍在交易的市场（永续合约、股票代币、股指期货），能否提前告诉我们下一次开盘的跳空方向、幅度与当天波动？",
            "While US stocks are closed, other markets keep trading: perpetual swaps, stock tokens and index futures. Can they tell us in advance about the next open's gap direction and size, and the session's volatility?")),
        (tr("不用未来数据", "No look-ahead"),
         tr("每个读数只用截止时刻前已走完的小时 K 线；截止时刻按真实交易节奏设定：期货周日 18:00 重开、美股夜盘 20:00 开盘、周一 04:00 与 09:00。",
            "Each reading uses only hourly candles closed before its cutoff. Cutoffs follow the real trading clock: futures reopen Sunday 18:00 ET, the US overnight session opens at 20:00, then Monday 04:00 and 09:00.")),
        (tr("一定和基准比", "Always against a baseline"),
         tr("不问“永续有没有用”，而问“比已经知道的多出多少”：周五收盘与盘后价格、CME 期货、美股夜盘与盘前价格。很多看似有用的信号，一和基准比就消失了。",
            "The question is not whether perps are informative, but what they add to what is already known: the Friday close and after-hours price, CME futures, and the US overnight and premarket tape. Many signals that look useful disappear against a baseline.")),
        (tr("诚实的样本", "Honest samples"),
         tr("一个周末只算一个样本；重叠的小时线和同一周末的几只标的都不算独立证据。用留一个周末的交叉验证与置换检验，剔除极端周末看结论是否还在，并考虑多重比较。",
            "One weekend is one sample. Overlapping hours and several symbols on the same weekend are not independent evidence. Leave-one-weekend-out cross-validation and permutation tests are used; the extreme weekend is dropped to check robustness, and multiple comparisons are kept in mind.")),
        (tr("交付", "Deliverable"),
         tr("只交出能写成规则的结论（读数、截止时刻、阈值、历史命中、样本数），或者明确写“没有可用结论”。",
            "Only conclusions that can be written as a rule (reading, cutoff, threshold, historical hits, sample size), or an explicit 'no usable conclusion'.")),
    )
    for number, (title, text) in enumerate(steps, 1):
        st.markdown(f"**{number}. {title}** — {text}")


def _findings(tr, ref):
    st.subheader(tr("主要发现", "Key Findings"))
    okx = ref["okx"]["etf"]
    c = {s: okx[s]["cutoffs"]["sun18"] for s in ("QQQ", "SPY", "DIA") if s in okx}
    cards = (
        (tr("候选规则 · 指数跳空方向", "Candidate rule · index gap direction"),
         tr("周日 18:00 期货重开时，指数永续相对周五收盘涨跌 ≥ 0.3%，下一开盘跳空多数同向：",
            "At Sunday 18:00, when futures reopen, an index perp move of at least 0.3% from the Friday close usually matched the next open's gap direction:")
         + " " + ", ".join(f"{s} {_ratio(v['gap_sign_agree_ge03'], v['gap_sign_n_ge03'])}" for s, v in c.items())
         + tr("（OKX，3 月起）。同样这些周末，只看周五盘后价：", " (OKX, from March). On the same weekends the Friday after-hours price alone gave: ")
         + ", ".join(f"{s} {_ratio(v['gap_usext_agree_ge03'], v['gap_sign_n_ge03'])}" for s, v in c.items()) + tr("。", ".")),
        (tr("期货重开后没有优势", "No edge after futures reopen"),
         tr("CME 期货重开、有成交之后，与指数永续方向完全相同。永续独有的窗口只是期货休市的周末（周五 17:00 至周日 18:00）；周日 20:00 美股夜盘开盘后，美股自身价格也给出同样信息。",
            "Once CME futures reopen and trade, they point the same way as index perps. The perps' unique window is the futures-closed weekend (Friday 17:00 to Sunday 18:00); after the US overnight session opens at 20:00 Sunday, the US tape carries the same information.")),
        (tr("波动幅度：没有可用规则", "Volatility: no usable rule"),
         tr("永续周末波动与周一波动相关，但主要是周五波动的延续；控制周五波动和美股盘外涨跌后，只有 SNDK 在两个数据源上都有稳定增量（候选）。",
            "Weekend perp volatility correlates with Monday's, but mostly echoes Friday's volatility. After controlling for Friday volatility and the US extended-hours move, only SNDK shows a consistent gain across both data sources (candidate).")),
    )
    cols = st.columns(3)
    for col, (title, text) in zip(cols, cards):
        with col, st.container(border=True):
            st.markdown(f"**{title}**")
            st.write(text)


def _gap_tab(tr, ref):
    source = st.radio(tr("永续数据源", "Perp source"), ("okx", "hyperliquid"), horizontal=True, key="weekend_source",
                      format_func=lambda s: tr("OKX（2026-03 起）", "OKX (from 2026-03)") if s == "okx"
                      else tr("Hyperliquid xyz（2026-05 起）", "Hyperliquid xyz (from 2026-05)"))
    block = {**ref[source]["etf"], **ref[source]["stocks"]}
    st.caption(_sample_note(tr, block))
    rows = []
    for sym, v in _symbols(block):
        for c, x in _cuts(v["cutoffs"]):
            rows.append({tr("标的", "Symbol"): sym + (tr("（SP500 代理）", " (SP500 proxy)") if v["perp_is_proxy"] else ""),
                         tr("截止", "Cutoff"): tr(*CUTOFF_LABELS[c]),
                         tr("|永续| ≥ 0.3% 时同向", "Same direction when |perp| ≥ 0.3%"): _ratio(x["gap_sign_agree_ge03"], x["gap_sign_n_ge03"]),
                         tr("同周末美股盘外价同向", "US extended-hours, same weekends"): _ratio(x["gap_usext_agree_ge03"], x["gap_sign_n_ge03"]),
                         tr("全部周末同向", "All weekends, same direction"): _ratio(x["gap_sign_agree"], x["gap_sign_n"]),
                         tr("跳空误差：永续（bp）", "Gap error: perp (bp)"): x["gap_mae_perp_bp"],
                         tr("跳空误差：美股盘外（bp）", "Gap error: US extended (bp)"): x["gap_mae_usext_bp"],
                         tr("跳空误差：猜 0（bp）", "Gap error: zero guess (bp)"): x["gap_mae_zero_bp"]})
    _frame(rows)
    st.caption(tr("跳空 = 下一 RTH 首分钟开盘 ÷ 前一 RTH 收盘 − 1。误差为平均绝对误差（1 bp = 0.01%）。周日 18:00、19:00、20:00 时美股侧只有周五盘后价；21:00 起包含美股夜盘。",
                  "Gap = first RTH minute open ÷ previous RTH close − 1. Errors are mean absolute errors (1 bp = 0.01%). At Sunday 18:00–20:00 the US side has only the Friday after-hours price; from 21:00 it includes the US overnight session."))
    st.markdown("**" + tr("与 CME 期货对比（有成交的周末）", "Against CME futures (weekends with traded futures)") + "**")
    cme = []
    for sym, v in _symbols(block):
        for c in ("sun19", "sun20"):
            x = v["cutoffs"].get(c)
            if x and x["cme_n"]:
                cme.append({tr("标的", "Symbol"): sym, tr("截止", "Cutoff"): tr(*CUTOFF_LABELS[c]),
                            tr("周末数", "Weekends"): x["cme_n"],
                            tr("|永续| ≥ 0.3%：永续同向", "|perp| ≥ 0.3%: perp same direction"): _ratio(x["cme_big_perp_agree"], x["cme_big_n"]),
                            tr("|永续| ≥ 0.3%：期货同向", "|perp| ≥ 0.3%: futures same direction"): _ratio(x["cme_big_fut_agree"], x["cme_big_n"])})
    if cme:
        _frame(cme)
    st.caption(tr("期货用 2026-12 合约（已过期合约无法读取）；9 月换月前它是成交稀少的远月，只保留周日重开后至少 20 分钟有成交的周末。个股用 NQ 作市场代理。",
                  "Futures use the December 2026 contract (expired contracts are not readable); before the September roll it was a thin back month, so only weekends with at least 20 traded minutes after the Sunday reopen are kept. Stocks use NQ as a market proxy."))


def _vol_tab(tr, ref):
    rows = []
    for source in ("okx", "hyperliquid"):
        block = {**ref[source]["etf"], **ref[source]["stocks"]}
        for sym, v in _symbols(block):
            for c in ("sun18", "sun21", "mon04", "mon09"):
                x = v["cutoffs"].get(c)
                if not x:
                    continue
                rows.append({tr("数据源", "Source"): "OKX" if source == "okx" else "Hyperliquid",
                             tr("标的", "Symbol"): sym, tr("截止", "Cutoff"): tr(*CUTOFF_LABELS[c]),
                             tr("ρ 永续周末波动 vs 周一波动", "ρ weekend perp vol vs Monday vol"): x["vol_rho_perp"],
                             tr("ρ 周五波动 vs 周一波动", "ρ Friday vol vs Monday vol"): x["vol_rho_friday"],
                             tr("超出基准的误差下降", "Error reduction beyond baseline"): _num(x["vol_loo_gain_pct"], "%"),
                             tr("置换 p", "Permutation p"): x["vol_loo_p"]})
    _frame(rows)
    st.caption(tr("周一波动 = 周一常规时段 5 分钟已实现波动。基准 = 周五波动、过去 20 日中位波动和截止时美股盘外涨跌幅；误差下降为留一周末交叉验证的 RMSE 变化。共 6 个标的 × 4 个截止时刻，按多重比较校正后没有一项足够显著。",
                  "Monday volatility = 5-minute realized volatility of Monday's regular session. Baseline = Friday volatility, trailing 20-day median volatility and the US extended-hours move at the cutoff; error reduction is the leave-one-weekend-out RMSE change. With 6 symbols × 4 cutoffs, none survives a multiple-comparison correction."))


def _fill_tab(tr, ref):
    block = {**ref["okx"]["etf"], **ref["okx"]["stocks"]}
    rows = []
    for sym, v in _symbols(block):
        for g, x in [(g, v["fill"][g]) for g in FILL_GROUPS if g in v["fill"]]:
            rows.append({tr("标的", "Symbol"): sym, tr("条件（周日 21:00 永续）", "Condition (perp at Sun 21:00)"): tr(*FILL_GROUPS[g]),
                         tr("周末数", "Weekends"): x["n"],
                         tr("当日回补到周五收盘", "Filled to Friday close same session"): _ratio(x["filled"], x["n"]),
                         tr("开盘到收盘延续", "Continued open to close"): _ratio(x["continued"], x["n"])})
    _frame(rows)
    st.caption(tr("回补以分钟 high/low 是否触及周五收盘判断，不推定同一根 K 线内的先后。永续方向与跳空相反时回补更常见，但每个标的只有几次，属于候选。",
                  "A fill means minute highs or lows touched the Friday close; the order inside a bar is not inferred. Fills are more common when the perp pointed against the gap, but each symbol has only a few such weekends, so this remains a candidate."))


def _venues_tab(tr, ref):
    st.markdown("**" + tr("永续 vs 股票代币（Hyperliquid 样本）", "Perp vs stock token (Hyperliquid sample)") + "**")
    rows = []
    for sym, v in _symbols({**ref["hyperliquid"]["etf"], **ref["hyperliquid"]["stocks"]}):
        for c, x in _cuts(v["token"]):
            rows.append({tr("标的", "Symbol"): sym, tr("截止", "Cutoff"): tr(*CUTOFF_LABELS[c]), tr("周末数", "Weekends"): x["n"],
                         tr("误差：永续（bp）", "Error: perp (bp)"): x["mae_perp_bp"],
                         tr("误差：代币（bp）", "Error: token (bp)"): x["mae_token_bp"],
                         tr("误差：两者平均（bp）", "Error: average (bp)"): x["mae_avg_bp"]})
    if rows:
        _frame(rows)
    st.markdown("**" + tr("多平台合成读数", "Multi-venue composite reading") + "**")
    rows = []
    order = {s: i for i, s in enumerate(SYMBOL_ORDER)}
    for key, x in sorted(ref["multivenue"].items(),
                         key=lambda kv: (order.get(kv[0].split("|")[0], 99), kv[0].split("|")[1] == "weekend")):
        sym, kind, cut = key.split("|")
        if cut not in ("pre_open_0900", "alert_end"):
            continue
        rows.append({tr("标的", "Symbol"): sym,
                     tr("时段", "Period"): tr("平日夜间", "Weeknight") if kind == "weeknight" else tr("周末", "Weekend"),
                     tr("截止", "Cutoff"): tr("开盘前 09:00", "09:00 before open") if cut == "pre_open_0900" else tr("提醒失效时刻", "Alert end time"),
                     tr("时段数", "Periods"): x["periods"],
                     tr("单家最大（bp）", "Largest venue (bp)"): x["mae_bp"]["largest"],
                     tr("等权平均（bp）", "Equal mean (bp)"): x["mae_bp"]["mean"],
                     tr("中位数（bp）", "Median (bp)"): x["mae_bp"]["median"],
                     tr("各家离散度 p95（百分点）", "Venue dispersion p95 (pp)"): x["dispersion_pp"]["p95"]})
    _frame(rows)
    st.caption(tr("成员：Hyperliquid xyz、OKX、币安代币、Kraken（按各平台合约列表核对）。合成读数的精度与成交额最大的一家几乎相同；等权平均在平日夜间更差。价值在于防单一平台异常，不在提高精度。",
                  "Members: Hyperliquid xyz, OKX, Binance tokens and Kraken, matched against each venue's instrument list. The composite is about as accurate as the largest venue; the equal mean is worse on weeknights. Its value is resilience to one venue failing, not extra accuracy."))


def _alerts_tab(tr, ref):
    rows = []
    for inst, v in [(i, ref["alerts"][i]) for i in PERP_NAMES if i in ref["alerts"]]:
        w = v.get("weekend", {})
        u = w.get("uniq_max_abs_close")
        if not u:
            continue
        t = u["threshold_pct_for_once_every_N"]
        rows.append({tr("永续", "Perp"): PERP_NAMES.get(inst, inst),
                     tr("生效时段（ET）", "Active window (ET)"): tr("周五收盘 → 周日 18:00", "Fri close → Sun 18:00") if inst in ("XYZ100", "SP500")
                     else tr("周五 20:00 → 周日 20:00", "Fri 20:00 → Sun 20:00"),
                     tr("约每 3 个周末一次", "About once per 3 weekends"): _num(t.get("3"), "%"),
                     tr("约每 5 个周末一次", "About once per 5 weekends"): _num(t.get("5"), "%"),
                     tr("约每 10 个周末一次", "About once per 10 weekends"): _num(t.get("10"), "%"),
                     tr("周末数", "Weekends"): w["n_periods"]})
    _frame(rows)
    st.caption(tr("阈值是窗口内最大 |涨跌|（相对周五美股收盘）的分位数，用小时 K 线近似 5 分钟快照，约有 ±10–20% 的不确定性。平日夜间期货与美股盘外交易覆盖每个小时，永续提醒没有独有信息。",
                  "Thresholds are quantiles of the largest |move| in the window, measured from the Friday US close, using hourly candles as a stand-in for 5-minute snapshots (about ±10–20% uncertainty). On weeknights, futures and US extended-hours trading cover every hour, so perp alerts add nothing unique."))


def _limits(tr):
    for text in (
        tr("样本很少：OKX 约 38 个周末，Hyperliquid 约 29 个；Hyperliquid 的起点受接口“最近 5000 根”上限限制，不是合约上市日。",
           "Small samples: about 38 weekends with OKX and 29 with Hyperliquid. The Hyperliquid start is set by the API's 'latest 5,000 candles' limit, not by the listing date."),
        tr("永续和代币只是跟踪价格的合约或代币，不是股票本身；指数永续是指数点位，比较时只用收益率。",
           "Perps and tokens track prices; they are not the stocks themselves. Index perps quote index points, so only returns are compared."),
        tr("CME 期货只有成交稀少的远月合约可读，有效周末 11–18 个。",
           "Only a thin back-month CME contract was readable, leaving 11–18 usable weekends."),
        tr("阈值与截止时刻是事先列出的少数几档，仍有多重比较；p 值不能当作已证实。历史 K 线是事后取得的，当时的实际可得延迟未验证。",
           "Thresholds and cutoffs come from a short pre-listed grid, but multiple comparisons remain; p-values are not proof. Bars were retrieved after the fact, and real-time availability delays were not verified."),
        tr("本页是研究记录，不是交易建议，也不接入任何下单。",
           "This page is a research record, not trading advice, and it is not connected to any order flow."),
    ):
        st.markdown("- " + text)


def render_weekend_page(tr):
    st.markdown("<div class='alpha-eyebrow'>" + tr(*ui.STUDIES["weekend"]["group"]) + "</div>", unsafe_allow_html=True)
    st.title(tr("周末与休市读数", "Weekend & Closed-Market Readings"))
    ui.study_meta(tr, "weekend")
    try:
        ref = load_reference()
    except (OSError, ValueError):
        st.error(tr("冻结研究结果文件缺失或损坏，本页无法显示。", "The frozen research file is missing or damaged, so this page cannot be shown."))
        return
    st.write(tr("美股周末休市约 49 小时，而永续合约、股票代币和股指期货仍在交易。本页记录一项研究：这些读数能否帮助判断下一次开盘，以及它们比已知信息多出多少。",
                "US stocks close for about 49 hours over a weekend while perpetual swaps, stock tokens and index futures keep trading. This page records a study of whether those readings help anticipate the next open, and how much they add to what is already known."))
    st.caption(tr(f"冻结于 {ref['frozen_at'][:10]}，只含汇总统计，不含价格或逐周末数据；不是实时行情。",
                  f"Frozen on {ref['frozen_at'][:10]}. Aggregate statistics only, with no prices or per-weekend rows; not a live feed."))
    _approach(tr)
    _findings(tr, ref)
    tabs = st.tabs([tr("跳空方向", "Gap Direction"), tr("波动幅度", "Volatility"), tr("回补与延续", "Fill or Continue"),
                    tr("代币与多平台", "Tokens & Venues"), tr("提醒阈值", "Alert Thresholds"), tr("局限", "Limits")])
    with tabs[0]:
        _gap_tab(tr, ref)
    with tabs[1]:
        _vol_tab(tr, ref)
    with tabs[2]:
        _fill_tab(tr, ref)
    with tabs[3]:
        _venues_tab(tr, ref)
    with tabs[4]:
        _alerts_tab(tr, ref)
    with tabs[5]:
        _limits(tr)
