from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import yaml

DATA = Path(__file__).parent / "data"


@lru_cache
def bareme() -> dict:
    return yaml.safe_load((DATA / "bareme.yaml").read_text(encoding="utf-8"))


@lru_cache
def referentiel() -> dict:
    return yaml.safe_load((DATA / "referentiel.yaml").read_text(encoding="utf-8"))
