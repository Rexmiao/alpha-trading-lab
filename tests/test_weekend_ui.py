"""The frozen weekend research page renders in both languages and ships aggregates only."""
import hashlib
import json
import re
from pathlib import Path

from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parents[1]
ASSET = ROOT / "hf_space/assets/weekend_reference.json"


def test_weekend_asset_is_pinned_and_aggregate_only():
    from scripts import package_hf_space as pkg
    raw = ASSET.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == pkg.PUBLIC_WEEKEND_SHA256
    text = raw.decode("utf-8")
    ref = json.loads(text)
    assert ref["kind"] == "weekend_closed_market_research_summary"
    for banned in ("Dropbox", "Users", "\\\\", '"price"', '"volume"', '"close"', '"open"'):
        assert banned not in text
    # No absolute price levels: every number is a count, rate, correlation, % or bp error.
    numbers = [abs(float(x)) for x in re.findall(r"(?<![\w.])-?\d+\.\d+", text)]
    assert max(numbers) < 1000


def test_weekend_page_renders_in_both_languages_without_running_anything():
    app = AppTest.from_file(str(ROOT / "hf_space/streamlit_app.py"), default_timeout=60).run()
    assert not app.exception
    app.radio(key="hf_study").set_value("weekend").run()
    assert not app.exception, [e.value for e in app.exception]
    assert app.title[0].value == "Weekend & Closed-Market Readings"
    assert len(app.dataframe) >= 3
    assert not any(b.label.startswith("Run") for b in app.button)
    app.radio(key="weekend_source").set_value("hyperliquid").run()
    assert not app.exception
    app.radio(key="hf_language").set_value("中文").run()
    assert not app.exception
    assert app.title[0].value == "周末与休市读数"
    assert app.radio(key="hf_study").value == "weekend"
