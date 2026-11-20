from pathlib import Path

import pytest
from typer.testing import CliRunner

from bumpproof.cli import app
from bumpproof.config import load_config

GOOD = (
    '[models]\nexplain = "m"\n[prices.m]\n'
    "input_per_mtok = 1.0\noutput_per_mtok = 2.0\ncache_write_per_mtok = 1.0\ncache_read_per_mtok = 1.0\n"
)


def write(tmp_path: Path, text: str) -> Path:
    p = tmp_path / "b.toml"
    p.write_text(text)
    return p


def test_valid(tmp_path: Path) -> None:
    assert load_config(write(tmp_path, GOOD)).prices["m"].output_per_mtok == 2.0


def test_zero_output(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="output_per_mtok"):
        load_config(write(tmp_path, GOOD.replace("2.0", "0.0")))


def test_text_price(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        load_config(write(tmp_path, GOOD.replace("2.0", '"cheap"')))


def test_missing(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        load_config(tmp_path / "nope.toml")


def test_version() -> None:
    assert CliRunner().invoke(app, ["--version"]).exit_code == 0
