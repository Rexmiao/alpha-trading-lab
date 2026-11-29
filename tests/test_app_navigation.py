"""Global navigation remains visible outside the collapsible parameter sidebar."""
from pathlib import Path
from types import SimpleNamespace
import streamlit as st
from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parents[1]


def test_language_storage_is_tab_only_and_new_visits_open_in_english():
    # Cross-project rule (2026-11-29): Chinese lasts only for this tab; permanent keys are cleared.
    from hf_space import streamlit_app
    js = streamlit_app.LANGUAGE_PREFERENCE_JS
    assert "sessionStorage.setItem(KEY" in js and "sessionStorage.getItem(KEY" in js
    assert "localStorage.setItem" not in js and "localStorage.getItem" not in js
    assert "localStorage.removeItem(KEY)" in js and "localStorage.removeItem('alpha-guide-language')" in js
    guide = (ROOT / "web/main.js").read_text(encoding="utf-8")
    assert "localStorage.setItem" not in guide and "sessionStorage.setItem('alpha-guide-language'" in guide
    assert "localStorage.removeItem('alpha-guide-language')" in guide
    app = AppTest.from_file(str(ROOT / "hf_space/streamlit_app.py"), default_timeout=30).run()
    radio = app.radio(key="hf_language")
    assert radio.value == "English" and radio.options == ["EN", "中"]  # EN | 中 slider, EN on the left


def test_manual_language_is_restored_on_refresh_in_the_same_tab_without_retraining(monkeypatch):
    # The browser component reports the tab's sessionStorage value; a refresh is a new Streamlit session.
    browser = {"language": "zh"}
    writes = []

    def register_preference(name, **kwargs):
        def mount(**arguments):
            selected = arguments["data"]["save"]
            if selected in ("en", "zh"):
                browser["language"] = selected
                writes.append(selected)
            return SimpleNamespace(language=browser["language"])
        return mount

    monkeypatch.setattr(st.components.v2, "component", register_preference)
    first = AppTest.from_file(str(ROOT / "hf_space/streamlit_app.py"), default_timeout=30).run()
    assert not first.exception
    assert first.radio(key="hf_language").value == "中文"
    assert writes == []
    first.radio(key="hf_language").set_value("English").run()
    assert not first.exception
    assert first.title[0].value == "Alpha Trading Research Lab"
    assert browser["language"] == "en"
    second = AppTest.from_file(str(ROOT / "hf_space/streamlit_app.py"), default_timeout=30).run()
    assert not second.exception
    assert second.radio(key="hf_language").value == "English"
    second.radio(key="hf_language").set_value("中文").run()
    assert browser["language"] == "zh"
    third = AppTest.from_file(str(ROOT / "hf_space/streamlit_app.py"), default_timeout=30).run()
    assert not third.exception
    assert third.radio(key="hf_language").value == "中文"
    for app in (first, second, third):
        assert "hf_result" not in app.session_state


def test_invalid_or_delayed_browser_preference_cannot_override_a_manual_choice(monkeypatch):
    stored = {"language": "invalid"}
    seen = []

    def register_preference(name, **kwargs):
        def mount(**arguments):
            seen.append(arguments["data"]["save"])
            return SimpleNamespace(language=stored["language"])
        return mount

    monkeypatch.setattr(st.components.v2, "component", register_preference)
    app = AppTest.from_file(str(ROOT / "hf_space/streamlit_app.py"), default_timeout=30).run()
    assert not app.exception
    assert app.radio(key="hf_language").value == "English"
    app.radio(key="hf_language").set_value("中文").run()
    stored["language"] = "en"
    app.run()
    assert not app.exception
    assert app.radio(key="hf_language").value == "中文"
    assert seen[-1] == "zh"
    assert "hf_result" not in app.session_state


def test_language_and_study_navigation_are_in_main_and_preserve_page():
    app = AppTest.from_file(str(ROOT / "hf_space/streamlit_app.py"), default_timeout=30).run()
    assert not app.exception
    assert not any(item.key in {"hf_language", "hf_study"} for item in app.sidebar.radio)
    assert {"hf_language", "hf_study"} <= {item.key for item in app.main.radio}
    assert app.radio(key="hf_language").value == "English"
    assert app.title[0].value == "Alpha Trading Research Lab"
    assert len(app.radio(key="hf_study").options) == 8
    app.radio(key="hf_language").set_value("中文").run()
    assert "支撑与阻力策略" in app.radio(key="hf_study").options
    app.radio(key="hf_study").set_value("beta").run()
    app.radio(key="hf_language").set_value("English").run()
    assert not app.exception
    assert app.radio(key="hf_study").value == "beta"
    assert app.title[0].value == "Beta Measurements & Strategy Comparison"
    assert not any(item.key in {"hf_language", "hf_study"} for item in app.sidebar.radio)
    app.radio(key="hf_study").set_value("ai").run()
    assert app.radio(key="hf_language").value == "English"
    assert "hf_result" not in app.session_state
    assert any(item.label == "Advanced Settings" for item in app.sidebar.expander)


def test_sr_real_navigation_is_lazy_and_keeps_language_outside_sidebar(monkeypatch):
    def forbidden_fetch(*args, **kwargs):
        raise AssertionError("Navigation and language changes must not fetch private prices")
    monkeypatch.setattr("hf_space.support_resistance_ui.fetch_moomoo_snapshot", forbidden_fetch)
    app = AppTest.from_file(str(ROOT / "hf_space/streamlit_app.py"), default_timeout=30).run()
    app.radio(key="hf_study").set_value("sr").run()
    assert not app.exception
    assert app.radio(key="sr_source").value == "moomoo_snapshot"
    assert "sr_result" not in app.session_state
    assert not app.get("plotly_chart")
    app.radio(key="hf_language").set_value("English").run()
    assert not app.exception
    assert app.radio(key="hf_study").value == "sr"
    assert not any(item.key in {"hf_language", "hf_study"} for item in app.sidebar.radio)
    app.radio(key="sr_source").set_value("uploaded_csv").run()
    assert app.button(key="sr_run").disabled
    app.radio(key="hf_study").set_value("beta").run()
    app.radio(key="hf_study").set_value("sr").run()
    assert not app.exception
    assert app.radio(key="sr_source").value == "uploaded_csv"
    assert app.radio(key="hf_language").value == "English"


def test_options_research_route_starts_with_audit_without_auto_calculation():
    app = AppTest.from_file(str(ROOT / "hf_space/streamlit_app.py"), default_timeout=30).run()
    app.radio(key="hf_study").set_value("options").run()
    assert not app.exception
    assert not app.get("plotly_chart")
    assert app.radio(key="hf_language").value == "English"
    assert any("Options Structure" in item.value for item in app.title)
    app.radio(key="hf_language").set_value("中文").run()
    assert any("期权" in item.value for item in app.title)
    app.radio(key="hf_language").set_value("English").run()
    assert not app.exception
    assert app.radio(key="hf_study").value == "options"
    assert not any(item.key in {"hf_language", "hf_study"} for item in app.sidebar.radio)


def test_initial_screen_and_options_navigation_do_not_load_training_or_express(monkeypatch):
    import builtins

    original_import = builtins.__import__

    def without_training(name, *args, **kwargs):
        if name in {"hf_space.engine", "hf_space.history", "plotly.express"}:
            raise AssertionError("Unused training and chart dependencies must stay deferred")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", without_training)
    app = AppTest.from_file(str(ROOT / "hf_space/streamlit_app.py"), default_timeout=30).run()
    assert not app.exception
    app.radio(key="hf_study").set_value("options").run()
    assert not app.exception
    assert not app.get("plotly_chart")


def test_premarket_navigation_is_lazy_and_language_keeps_the_route(monkeypatch):
    from hf_space import premarket_ui
    def forbidden():
        raise AssertionError("Navigation must not load or calculate the research reference")
    monkeypatch.setattr(premarket_ui, "load_reference", forbidden)
    app = AppTest.from_file(str(ROOT / "hf_space/streamlit_app.py"), default_timeout=30).run()
    app.radio(key="hf_study").set_value("premarket").run()
    assert not app.exception
    assert app.title[0].value == "Premarket Gains & Opening Downside"
    assert "premarket_result" not in app.session_state
    app.radio(key="hf_language").set_value("中文").run()
    assert not app.exception and app.radio(key="hf_study").value == "premarket"
    assert app.title[0].value == "盘前涨幅与开盘半小时下探"
    assert "premarket_result" not in app.session_state
    assert app.number_input(key="premarket_threshold").value == 2.5


def test_standalone_app_and_hugging_face_project_have_separate_entries():
    app = AppTest.from_file(str(ROOT / "hf_space/streamlit_app.py"), default_timeout=30).run()
    assert not app.exception
    links = {item.proto.label: item.proto.url for item in app.get("link_button")}
    assert links["Launch Research Lab"] == "https://alphalab.levyquant.ai/"
    assert links["Hugging Face project"] == "https://huggingface.co/spaces/Rexymiao/alpha-trading-lab"
    assert links["Lévy Quant"] == "https://levyquant.ai/"
    app.radio(key="hf_language").set_value("中文").run()
    assert not app.exception
    links = {item.proto.label: item.proto.url for item in app.get("link_button")}
    assert links["进入研究平台"] == "https://alphalab.levyquant.ai/"
    assert links["Hugging Face项目页"] == "https://huggingface.co/spaces/Rexymiao/alpha-trading-lab"
    assert links["Lévy Quant 主站"] == "https://levyquant.ai/"


def test_tab_icon_is_the_levy_quant_icon():
    # Cross-project rule (2026-11-29): byte copy of levyquant-site/docs/assets/favicon.svg everywhere.
    import hashlib
    expected = "427fa90bb76d09b06b7494d0d3b91236c3467fe798c3dc759426d4db060b1a21"
    for path in ("hf_space/assets/favicon.svg", "web/favicon.svg"):
        assert hashlib.sha256((ROOT / path).read_bytes()).hexdigest() == expected
    assert '<link rel="icon" href="favicon.svg" type="image/svg+xml">' in (ROOT / "web/index.html").read_text(encoding="utf-8")
    assert 'assets" / "favicon.svg"' in (ROOT / "hf_space/streamlit_app.py").read_text(encoding="utf-8")
    from hf_space import guide_ui
    assert 'rel="icon"' not in guide_ui.build_guide_html("en")


def test_training_guide_is_a_view_of_the_lab():
    from hf_space import guide_ui
    for lang in ("en", "zh"):
        page = guide_ui.build_guide_html(lang)
        assert f"sessionStorage.setItem('alpha-guide-language','{lang}')" in page
        assert "localStorage.setItem" not in page
        assert 'href="style.css"' not in page and 'src="main.js' not in page
        assert '"assets/' not in page and "`assets/" not in page
        assert guide_ui.ASSET_BASE + "poster-en.png" in page
        assert "illustrative" in page.lower()
    app = AppTest.from_file(str(ROOT / "hf_space/streamlit_app.py"), default_timeout=30).run()
    assert not app.exception
    app.button(key="alpha_guide_open").click().run()
    assert not app.exception
    assert app.query_params.get("view") in ("guide", ["guide"])
    assert app.title[0].value == "Training Guide"
    app.radio(key="hf_language").set_value("中文").run()
    assert not app.exception and app.title[0].value == "训练指南"
    app.button(key="alpha_guide_back").click().run()
    assert not app.exception and "view" not in app.query_params


def test_day_night_toggle_is_client_side_and_bilingual():
    app = AppTest.from_file(str(ROOT / "hf_space/streamlit_app.py"), default_timeout=30).run()
    assert not app.exception
    bodies = [item.proto.body for item in app.get("html")]
    toggle = next(body for body in bodies if "alpha-theme-toggle" in body)
    assert "Switch to night mode" in toggle and "Switch to day mode" in toggle
    assert "stMainMenuItem-theme-" in toggle
    assert "location.reload" not in toggle
    assert "alphaDefaultTheme-v2" in toggle  # one-time default to night; explicit choices kept
    assert "setItem(base" not in toggle and "setItem(k" not in toggle  # never writes Streamlit's key
    app.radio(key="hf_language").set_value("中文").run()
    toggle = next(item.proto.body for item in app.get("html") if "alpha-theme-toggle" in item.proto.body)
    assert "切换到夜间模式" in toggle and "切换到日间模式" in toggle
