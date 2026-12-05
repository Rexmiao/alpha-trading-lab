"""Frozen research page: three-bar fractal + EMA20/50/100 pullback, one-year 5-minute backtest.

Reads hf_space/assets/fractal_ema_reference.json (per-trade derived values only). The visitor chooses
the direction, whether costs count, and a position size; the page recomputes the account statistics
from the frozen trades. Nothing here fetches data, runs the strategy or connects to a broker.
"""
from __future__ import annotations

import pandas as pd
import streamlit as st

from hf_space import fractal_ema as fe
from hf_space import ui_theme as ui

NOTE_URL = "https://rexy.levyquant.ai/projects/fractal-ema-backtest/"
# One fixed colour per reward multiple, in the order the asset lists them.
COLORS = ("#257de0", "#f47230", "#00b894", "#f2a600")


@st.cache_data(show_spinner=False)
def load_reference() -> dict:
    return fe.load_reference()


def _signed(value, digits=1, suffix=""):
    if value is None:
        return "–"
    sign = "+" if value > 0 else "−" if value < 0 else ""
    return f"{sign}{abs(value):.{digits}f}{suffix}"


def _date(text):
    return f"{text[:4]}-{text[4:6]}-{text[6:]}"


def _compute(ref, side, cost, position, risk):
    """Per symbol and reward multiple: the R summary, and the account at the chosen size."""
    days = len(ref["dates"])
    result = {}
    for symbol in ref["symbols"]:
        for reward in ref["rewards"]:
            rows = fe.trades(ref, symbol, side, cost, reward)
            result[symbol, reward] = {
                "r": fe.r_summary(rows, days),
                "account": None if position is None else fe.simulate(rows, days, position, risk),
                "best": fe.best_position(rows),
            }
    return result


def _controls(tr):
    first, second, third = st.columns(3)
    side = first.radio(tr("方向", "Direction"), fe.SIDES, horizontal=True, key="fe_side",
                       format_func=lambda v: tr("只做多", "Long only") if v == "long" else tr("多空都做", "Long and short"))
    cost = second.radio(tr("成本", "Costs"), fe.COSTS, horizontal=True, key="fe_cost",
                        format_func=lambda v: tr("含成本", "With costs") if v == "cost" else tr("不含成本", "No costs"))
    view = third.radio(tr("结果显示为", "Show results as"), ("r", "account"), horizontal=True, key="fe_view",
                       format_func=lambda v: tr("R（不设仓位）", "R, no position size") if v == "r"
                       else tr("按我的仓位算的账户", "Account at my position size"))
    position = risk = None
    method = "pos"
    if view == "account":
        first, second, third = st.columns(3)
        method = first.radio(tr("仓位方式", "Position size"), ("pos", "risk"), horizontal=True, key="fe_size",
                             format_func=lambda v: tr("固定仓位", "Fixed position") if v == "pos" else tr("固定风险", "Fixed risk"))
        position = second.number_input(
            tr("仓位上限（% 账户资金）", "Position limit (% of account)") if method == "risk"
            else tr("每笔仓位（% 账户资金）", "Position per trade (% of account)"),
            min_value=0.0, max_value=float(fe.BEST_LIMIT), value=100.0, step=5.0, key="fe_pos")
        if method == "risk":
            risk = third.number_input(tr("每笔风险（% 账户资金）", "Risk per trade (% of account)"),
                                      min_value=0.01, max_value=10.0, value=0.25, step=0.05, key="fe_risk")
    return side, cost, view, method, position, risk


def _charts(tr, ref, computed, view):
    import plotly.graph_objects as go
    from plotly.subplots import make_subplots

    symbols = list(ref["symbols"])
    dates = pd.to_datetime(ref["dates"], format="%Y%m%d")
    columns = 3
    grid_rows = -(-len(symbols) // columns)
    unit = "R" if view == "r" else "%"
    figure = make_subplots(rows=grid_rows, cols=columns, shared_yaxes=True, subplot_titles=symbols,
                           horizontal_spacing=0.04, vertical_spacing=0.14)
    for index, symbol in enumerate(symbols):
        for color, reward in zip(COLORS, ref["rewards"]):
            item = computed[symbol, reward]
            values = item["r"]["curve"] if view == "r" else 100.0 * (item["account"]["values"] - 1.0)
            figure.add_trace(
                go.Scatter(x=dates, y=values, mode="lines", line=dict(color=color, width=2),
                           name=tr("盈亏比 ", "Reward ") + reward, legendgroup=reward, showlegend=index == 0,
                           hovertemplate="%{x|%Y-%m-%d}<br>%{y:+.1f}" + unit + "<extra>" + symbol + " · " + reward + "</extra>"),
                row=index // columns + 1, col=index % columns + 1)
    figure.add_hline(y=0, line_width=1, line_color="#8a8f98")
    figure.update_yaxes(ticksuffix=unit, zeroline=False)
    figure.update_layout(template="plotly_white", height=300 * grid_rows + 60, margin=dict(l=12, r=12, t=60, b=12),
                         legend=dict(orientation="h", y=1.12, x=0, title_text=""), hovermode="closest")
    st.plotly_chart(figure, use_container_width=True)
    st.caption(tr("所有小图共用同一个纵轴刻度。四条线是同一套规则分别把止盈设在止损距离的 1.5、2、3、5 倍。",
                  "All panels share one vertical scale. The four lines are the same rule with the target at 1.5, 2, 3 or 5 times the stop distance."))


def _table(tr, ref, computed, view, method):
    rows = []
    for symbol in ref["symbols"]:
        for reward in ref["rewards"]:
            item = computed[symbol, reward]
            summary = item["r"]
            row = {tr("标的", "Symbol"): symbol, tr("盈亏比", "Reward"): reward, tr("交易次数", "Trades"): summary["trades"]}
            if view == "r":
                row.update({tr("胜率", "Win rate"): f"{summary['win']:.1f}%",
                            tr("平均 R", "Average R"): _signed(summary["avg"], 3),
                            tr("累计 R", "Total R"): _signed(summary["total"]),
                            tr("最大回撤（R）", "Max drawdown (R)"): f"{summary['dd']:.1f}"})
            else:
                account = item["account"]
                row.update({tr("收益", "Return"): _signed(account["ret"], 1, "%"),
                            tr("最大回撤", "Max drawdown"): f"{account['dd']:.1f}%",
                            tr("波动率", "Volatility"): f"{account['vol']:.1f}%",
                            tr("夏普比率", "Sharpe"): _signed(account["sharpe"], 2),
                            tr("索提诺比率", "Sortino"): _signed(account["sortino"], 2),
                            tr("卡玛比率", "Calmar"): _signed(account["calmar"], 2)})
                if method == "risk":
                    row[tr("触及上限的交易", "Trades at the limit")] = f"{account['capped']:.0f}%"
                else:
                    best = item["best"]
                    row[tr("最佳仓位", "Best position")] = ("≥" if best == fe.BEST_LIMIT else "") + f"{best}%"
            rows.append(row)
    st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True)


def _findings(tr, ref):
    days = len(ref["dates"])
    rewards = ref["rewards"]
    combos = len(ref["symbols"]) * len(rewards)

    def positive(side, cost):
        return sum(fe.r_summary(fe.trades(ref, symbol, side, cost, reward), days)["total"] > 0
                   for symbol in ref["symbols"] for reward in rewards)

    winners = [symbol for symbol in ref["symbols"]
               if all(fe.r_summary(fe.trades(ref, symbol, "long", "cost", reward), days)["total"] > 0 for reward in rewards)]
    zero_best = sum(fe.best_position(fe.trades(ref, symbol, "long", "cost", reward)) == 0
                    for symbol in ref["symbols"] for reward in rewards)
    holds = ", ".join(f"{symbol} {_signed(value, 0, '%')}" for symbol, value in ref["holds"].items())
    winner_text = ", ".join(winners) if winners else tr("没有", "none")
    cards = (
        (tr("扣除成本后大多亏损", "Mostly losses after costs"),
         tr(f"只做多、含成本时，{combos} 个组合里只有 {positive('long', 'cost')} 个累计 R 为正；不计成本是 {positive('long', 'free')} 个；多空都做、含成本是 {positive('both', 'cost')} 个。四个盈亏比全部为正的标的：{winner_text}。",
            f"Long only with costs, {positive('long', 'cost')} of {combos} combinations ended above zero in R; without costs, {positive('long', 'free')}; long and short with costs, {positive('both', 'cost')}. Symbols positive at all four reward multiples: {winner_text}.")),
        (tr("先看标的自身的涨跌", "Check the symbol's own move first"),
         tr(f"同一时期各标的自身的涨跌幅：{holds}。只做多的规则在单边大涨的标的上赚钱，不能说明规则本身有优势。",
            f"Over the same period the symbols themselves moved: {holds}. A long-only rule making money on a stock that rose sharply is not evidence that the rule has an edge.")),
        (tr("仓位不改变结论", "Position size does not change the conclusion"),
         tr(f"回撤和收益随仓位等比例缩放，夏普和索提诺几乎不变。{combos} 个组合里有 {zero_best} 个的“最佳仓位”是 0%；最佳仓位用同一批交易拟合，只描述过去。",
            f"Drawdown and return scale together with the position, and Sharpe and Sortino barely move. In {zero_best} of {combos} combinations the best position is 0%. The best position is fitted to the same trades, so it only describes the past.")),
    )
    for column, (title, text) in zip(st.columns(3), cards):
        with column, st.container(border=True):
            st.markdown(f"**{title}**")
            st.write(text)


def _rule(tr):
    for number, text in enumerate((
        tr("**趋势。**做多要求 EMA20 高于 EMA50、EMA50 高于 EMA100，且收盘高于 EMA100；做空对称。",
           "**Trend.** For longs, EMA20 is above EMA50, EMA50 is above EMA100, and the close is above EMA100. Shorts mirror this."),
        tr("**回调。**整根K线离开 EMA20 之后再次触及；此后形成的第一个三根K线分型就是信号。",
           "**Pullback.** Price touches EMA20 after a full bar away from it. The first three-bar fractal that forms afterwards is the signal."),
        tr("**入场。**分型确认后下一根K线的开盘。", "**Entry.** The open of the bar after the fractal is confirmed."),
        tr("**止损。**信号K线上的 EMA50；回调穿过 EMA50 时改用 EMA100。此后固定不动。",
           "**Stop.** EMA50 at the signal bar, or EMA100 if the pullback went through EMA50. It stays fixed."),
        tr("**止盈。**实际成交价加上盈亏比乘以到止损的距离；做多和做空用同一个盈亏比。",
           "**Target.** The actual entry price plus the reward multiple times the distance to the stop. Long and short trades use the same multiple."),
    ), 1):
        st.markdown(f"{number}. {text}")


def _method(tr):
    for text in (
        tr("**R** 是结果的单位：1R 等于入场价到固定止损的距离，不涉及投入多少本金。",
           "**R** is a unit for results: 1R is the distance from the entry price to the fixed stop. It involves no position size."),
        tr("**固定仓位**：每笔投入账户的固定比例。100% 表示每次都用整个账户；超过 100% 表示借钱，计算不含利息和追加保证金。",
           "**Fixed position**: the same share of the account goes into every trade. 100% means the whole account each time; above 100% means borrowing, and interest and margin calls are left out."),
        tr("**固定风险**：每笔按“打到止损时亏掉账户的这个比例”定仓位，但不超过仓位上限。止损越近，仓位越大。",
           "**Fixed risk**: each trade is sized so that a stop-out loses that share of the account, up to the position limit. A closer stop gives a larger position."),
        tr("每只标的一个账户，逐笔复利，允许零碎股。收益、最大回撤、波动率和夏普、索提诺、卡玛比率用每个交易日收盘时的账户净值计算，未平仓交易按当日最后价格估值，按 252 个交易日年化，无风险利率取零。",
           "One account per symbol, compounded trade by trade, with fractional shares. Return, maximum drawdown, volatility and the Sharpe, Sortino and Calmar ratios use the account value at each day's close, with open trades valued at that day's last price, annualised with 252 trading days and a zero risk-free rate."),
        tr(f"**最佳仓位**是在 0% 到 {fe.BEST_LIMIT}% 之间期末资金最多的固定仓位，用同一批交易拟合，不能用来定以后的仓位。",
           f"**Best position** is the fixed position between 0% and {fe.BEST_LIMIT}% with the highest final account value. It is fitted to the same trades and should not be used to set a future position."),
    ):
        st.markdown("- " + text)


def _limits(tr):
    for text in (
        tr("假设止损和止盈按设定价成交，跳空按开盘价成交；实盘用市价单出场只会更差。",
           "Stops and targets are assumed to fill at their set prices, and gaps fill at the open. Market-order exits in live trading would do worse."),
        tr("持仓可以过夜；隔夜跳空造成了一部分超过 1R 的亏损。",
           "Positions can stay open overnight. Overnight gaps caused some losses larger than 1R."),
        tr("止损离入场价很近时，成本会占每笔风险的很大比例，累计 R 对这些交易很敏感。",
           "When the stop is very close to the entry, costs take a large share of the trade's risk, and total R is sensitive to those trades."),
        tr("只覆盖一年、一个周期、少数几只标的，使用前复权价格，没有做样本外检验。",
           "The test covers one year, one bar size and a few symbols, with forward-adjusted prices and no out-of-sample check."),
        tr("本页是离线回测的研究记录，不是账户业绩或交易建议，也不接入任何下单。",
           "This page is a research record of an offline backtest. It is not account performance or trading advice, and it is not connected to any order flow."),
    ):
        st.markdown("- " + text)


def render_fractal_ema_page(tr):
    st.markdown("<div class='alpha-eyebrow'>" + tr(*ui.STUDIES["fractal"]["group"]) + "</div>", unsafe_allow_html=True)
    st.title(tr("分型与 EMA 回调回测", "Fractal & EMA Pullback Backtest"))
    ui.study_meta(tr, "fractal")
    try:
        ref = load_reference()
    except (OSError, ValueError, KeyError):
        st.error(tr("冻结研究结果文件缺失或损坏，本页无法显示。", "The frozen research file is missing or damaged, so this page cannot be shown."))
        return
    symbols = ", ".join(ref["symbols"])
    st.write(tr(f"一条“三根K线分型加 EMA20/50/100 回调”的入场规则，在 {symbols} 上用一年 5 分钟盘中K线做的离线回测。可以切换方向和成本，输入自己的仓位，查看账户的收益、最大回撤和风险比率。",
                f"An offline backtest of a three-bar fractal entry with EMA20/50/100 pullbacks on {symbols}, using one year of 5-minute regular-session bars. Switch direction and costs, type your own position size, and read the account's return, maximum drawdown and risk ratios."))
    st.caption(tr(f"冻结于 {ref['frozen_at'][:10]}，区间 {_date(ref['first'])} 至 {_date(ref['last'])}，{len(ref['dates'])} 个交易日。只含逐笔派生值（止损距离、R、按日收益率），不含价格或成交量；不是实时行情。成本为每次成交 {ref['cost_bps_per_fill']} 个基点。",
                  f"Frozen on {ref['frozen_at'][:10]}; {_date(ref['first'])} to {_date(ref['last'])}, {len(ref['dates'])} trading days. Per-trade derived values only (stop distance, R, daily returns), with no prices or volumes; not a live feed. Costs are {ref['cost_bps_per_fill']} basis points per fill."))
    st.subheader(tr("主要发现", "Key Findings"))
    _findings(tr, ref)
    st.subheader(tr("结果", "Results"))
    side, cost, view, method, position, risk = _controls(tr)
    computed = _compute(ref, side, cost, position, risk)
    _charts(tr, ref, computed, view)
    _table(tr, ref, computed, view, method)
    tabs = st.tabs([tr("规则", "The Rule"), tr("仓位与指标算法", "Position Size & Metrics"), tr("局限", "Limits")])
    with tabs[0]:
        _rule(tr)
    with tabs[1]:
        _method(tr)
    with tabs[2]:
        _limits(tr)
    st.markdown(tr(f"完整说明和策略代码下载见[研究笔记]({NOTE_URL}?lang=zh)。", f"The full write-up and the strategy code are in the [research note]({NOTE_URL})."))
