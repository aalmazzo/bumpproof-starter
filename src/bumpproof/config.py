# src/bumpproof/config.py
"""Read bumpproof.toml: the model names and what each model costs."""

import tomllib
from pathlib import Path

from pydantic import BaseModel, model_validator


class Prices(BaseModel):
    """Dollars per million tokens for one model."""

    input_per_mtok: float
    output_per_mtok: float
    cache_write_per_mtok: float
    cache_read_per_mtok: float


class Config(BaseModel):
    """The contents of bumpproof.toml."""

    models: dict[str, str]
    prices: dict[str, Prices]
    evals: dict[str, float] = {}

    @model_validator(mode="after")
    def refuse_zero_prices(self) -> "Config":
        """Raise ValueError for any price that is still 0.0 or below."""
        for model, prices in self.prices.items():
            for field, value in prices.model_dump().items():
                if value <= 0.0:
                    raise ValueError(f"price {field} for {model} is {value}; fill it from the pricing page")
        return self


def load_config(path: Path = Path("bumpproof.toml")) -> Config:
    """Read and validate the config file at path."""
    return Config.model_validate(tomllib.loads(path.read_text(encoding="utf-8")))
