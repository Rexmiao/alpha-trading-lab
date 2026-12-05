"""The frozen fractal + EMA backtest page: pinned derived asset, position-size maths, both languages."""
import hashlib
import json
from pathlib import Path

import numpy as np
import pytest
from streamlit.testing.v1 import AppTest

from hf_space import fractal_ema as fe

ROOT = Path(__file__).resolve().parents[1]
ASSET = ROOT / "hf_space/assets/fractal_ema_reference.json"


def test_asset_is_pinned_and_holds_only_dimensionless_trade_values():
    from scripts import package_hf_space as pkg
    raw = ASSET.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == pkg.PUBLIC_FRACTAL_EMA_SHA256
    pkg._validate_text(pkg.PUBLIC_FRACTAL_EMA_REFERENCE, raw)
    with pytest.raises(pkg.PackagingError, match="audited hash"):
        pkg._validate_text(pkg.PUBLIC_FRACTAL_EMA_REFERENCE, raw + b"\n")
    text = raw.decode("utf-8")
    ref = json.loads(text)
    assert ref["kind"] == fe.KIND
    for banned in ("Dropbox", "Users", "\\\\", '"price"', '"volume"', '"close"', '"open"', "time_key"):
        assert banned not in text
    days = len(ref["dates"])
    assert days == 252 and set(ref["symbols"]) == {"AAPL", "MU", "NVDA", "QQQ", "SPY", "TSLA"}
    for entry in ref["symbols"].values():
        assert set(entry) == {f"{s}|{c}|{r}" for s in fe.SIDES for c in fe.COSTS for r in ref["rewards"]}
        for rows in entry.values():
            for row in rows:
                # stop distance %, R, then (day index, return %) pairs: no price-sized numbers.
                assert 0 <= row[0] < 20 and abs(row[1]) < 50 and len(row) % 2 == 0
                assert all(isinstance(d, int) and 0 <= d < days for d in row[2::2])
                assert all(abs(v) < 60 for v in row[3::2])


def test_position_size_maths():
    # Two trades: +2% on day 1, then held over days 3-4 (marked -1%, closed -3%). Stop 1% away.
    rows = [[1.0, 2.0, 1, 2.0], [1.0, -3.0, 3, -1.0, 4, -3.0]]
    full = fe.simulate(rows, 6, 100)
    assert np.allclose(full["values"], [1, 1.02, 1.02, 1.02 * 0.99, 1.02 * 0.97, 1.02 * 0.97])
    assert full["ret"] == pytest.approx(100 * (1.02 * 0.97 - 1))
    assert full["dd"] == pytest.approx(3.0)
    half = fe.simulate(rows, 6, 50)
    assert half["values"][-1] == pytest.approx(1.01 * 0.985)
    assert half["dd"] == pytest.approx(1.5)
    # Risk 0.5% with a 1% stop wants 50% of the account; a 20% limit caps both trades.
    assert fe.simulate(rows, 6, 100, 0.5)["values"][-1] == pytest.approx(half["values"][-1])
    capped = fe.simulate(rows, 6, 20, 0.5)
    assert capped["capped"] == 100 and capped["values"][-1] == pytest.approx(1.004 * 0.994)
    # A stop that rounded to zero must not divide by zero; it is simply capped.
    assert fe.simulate([[0.0, -1.0, 0, -0.1]], 2, 100, 0.25)["capped"] == 100
    flat = fe.simulate([], 5, 100)
    assert flat["ret"] == 0 and flat["sharpe"] is None and flat["calmar"] is None
    summary = fe.r_summary(rows, 6)
    assert summary["total"] == -1 and summary["dd"] == 3 and summary["win"] == 50
    assert list(summary["curve"]) == [0, 2, 2, 2, -1, -1]
    # A losing set is best left alone; a winning set is best at the largest size searched.
    assert fe.best_position(rows) == 0 and fe.best_position([]) == 0
    assert fe.best_position([[1.0, 1.0, 0, 1.0], [1.0, 1.0, 1, 2.0]], limit=300) == 300
    mixed = fe.best_position([[1.0, 3.0, 0, 30.0], [1.0, -1.0, 1, -20.0]])
    assert 0 < mixed < fe.BEST_LIMIT


def test_frozen_results_match_the_published_figures():
    ref = fe.load_reference()
    days = len(ref["dates"])
    rows = fe.trades(ref, "MU", "long", "cost", "2")
    account = fe.simulate(rows, days, 100)
    assert (round(account["ret"], 1), round(account["dd"], 1), round(account["vol"], 1)) == (48.1, 20.7, 37.3)
    assert round(account["sharpe"], 2) == 1.29 and fe.best_position(rows) == 325
    assert round(fe.r_summary(rows, days)["total"], 1) == 28.1
    assert fe.best_position(fe.trades(ref, "QQQ", "long", "cost", "5")) == 0


def test_page_renders_in_both_languages_and_recomputes_for_a_typed_position():
    app = AppTest.from_file(str(ROOT / "hf_space/streamlit_app.py"), default_timeout=90).run()
    assert not app.exception
    app.radio(key="hf_study").set_value("fractal").run()
    assert not app.exception, [e.value for e in app.exception]
    assert app.title[0].value == "Fractal & EMA Pullback Backtest"
    assert not any(b.label.startswith("Run") for b in app.button)
    table = app.dataframe[0].value
    assert len(table) == 24 and "Total R" in table.columns and "Return" not in table.columns
    assert not [item for item in app.number_input if item.key == "fe_pos"]
    app.radio(key="fe_view").set_value("account").run()
    assert not app.exception, [e.value for e in app.exception]
    table = app.dataframe[0].value
    assert {"Return", "Max drawdown", "Volatility", "Sharpe", "Sortino", "Calmar", "Best position"} <= set(table.columns)
    mu = table[(table["Symbol"] == "MU") & (table["Reward"] == "2")].iloc[0]
    assert (mu["Return"], mu["Max drawdown"], mu["Best position"]) == ("+48.1%", "20.7%", "325%")
    app.number_input(key="fe_pos").set_value(50.0).run()
    mu = app.dataframe[0].value.query("Symbol == 'MU' and Reward == '2'").iloc[0]
    assert (mu["Return"], mu["Max drawdown"]) == ("+24.0%", "10.6%")
    app.radio(key="fe_size").set_value("risk").run()
    assert not app.exception
    assert "Trades at the limit" in app.dataframe[0].value.columns
    app.radio(key="fe_side").set_value("both").run()
    app.radio(key="hf_language").set_value("中文").run()
    assert not app.exception
    assert app.title[0].value == "分型与 EMA 回调回测"
    assert app.radio(key="hf_study").value == "fractal"
    assert "最大回撤" in app.dataframe[0].value.columns
