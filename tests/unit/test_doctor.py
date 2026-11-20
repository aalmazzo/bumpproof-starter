import sys
import urllib.error
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import doctor  # noqa: E402  # the import needs the sys.path line above


def test_run_check_ok() -> None:
    assert doctor.run_check("py", ["python3", "--version"]).ok


def test_run_check_missing_command() -> None:
    check = doctor.run_check("x", ["no-such-tool-xyz"])
    assert not check.ok


def test_key_check() -> None:
    assert not doctor.key_check({}).ok
    check = doctor.key_check({"BUMPPROOF_API_KEY": "abc123"})
    assert check.ok and "abc123" not in check.detail


def test_prices_check_zero(tmp_path: Path) -> None:
    path = tmp_path / "bumpproof.toml"
    path.write_text('[prices."claude-haiku-5-5"]\ninput_per_mtok = 1.0\noutput_per_mtok = 0.0\n')
    check = doctor.prices_check(path)
    assert not check.ok and "output_per_mtok" in check.detail


def test_base_url_check() -> None:
    assert doctor.base_url_check({}).ok
    assert doctor.base_url_check({"BUMPPROOF_BASE_URL": "https://example.com"}).ok
    assert not doctor.base_url_check({"BUMPPROOF_BASE_URL": "example.com"}).ok
    assert not doctor.base_url_check({"BUMPPROOF_BASE_URL": "ftp://example.com"}).ok
    assert not doctor.base_url_check({"BUMPPROOF_BASE_URL": "http://example.com"}).ok
    assert doctor.base_url_check({"BUMPPROOF_BASE_URL": "http://localhost:8080"}).ok


def test_live_check_survives_a_refused_connection(monkeypatch) -> None:
    def fake(*args, **kwargs):
        raise urllib.error.URLError("refused")

    monkeypatch.setattr(doctor.urllib.request, "urlopen", fake)
    check = doctor.live_check({"BUMPPROOF_API_KEY": "made-up"})
    assert not check.ok and "made-up" not in check.detail
