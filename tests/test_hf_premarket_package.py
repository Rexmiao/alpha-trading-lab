"""The public reference is a single reviewed exception, not a raw-data bundle."""
import pytest

from scripts import package_hf_space as package


def test_reviewed_references_are_the_only_packaged_json_inputs():
    # Three audited, hash-pinned derived references are authorized for publication; nothing else.
    json_sources = [src for src, _ in package.SOURCES if src.endswith(".json")]
    assert json_sources == [package.PUBLIC_PREMARKET_REFERENCE, package.PUBLIC_WEEKEND_REFERENCE,
                            package.PUBLIC_FRACTAL_EMA_REFERENCE]
    assert all(not src.startswith(("data/", "state/", "runs/")) for src, _ in package.SOURCES)
    assert not any(word in src for src, _ in package.SOURCES
                   for word in ("collect_premarket", "build_premarket", "build_weekend", "collect_weekend", "build_fractal", "scripts/research_"))


def test_docker_context_admits_every_packaged_path_and_no_extra_paths():
    lines = [line.strip() for line in (package.ROOT / "deploy/huggingface/.dockerignore").read_text().splitlines()
             if line.strip() and not line.startswith("#")]
    assert lines[0] == "**"
    expected = {"!" + path for path in package.ALLOWED_FILES}
    expected |= {"!" + path + "/" for path in package.ALLOWED_DIRECTORIES}
    assert set(lines[1:]) == expected


def test_reviewed_reference_passes_and_modified_data_fails():
    raw = (package.ROOT / package.PUBLIC_PREMARKET_REFERENCE).read_bytes()
    package._validate_text(package.PUBLIC_PREMARKET_REFERENCE, raw)
    with pytest.raises(package.PackagingError, match="audited hash"):
        package._validate_text(package.PUBLIC_PREMARKET_REFERENCE, raw + b"\n")
    with pytest.raises(package.PackagingError, match="audited hash"):
        package._validate_text(package.PUBLIC_PREMARKET_REFERENCE, b'{"open": 100, "volume": 50}')
