"""Rubric loading and validation utilities."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .models import Rubric, RubricCriterion

DEFAULT_RUBRIC_PATH = Path(__file__).resolve().parent.parent / "data" / "rubric_ukk_c3.json"


def load_rubric(path: str | Path | None = None) -> Rubric:
    """Load and validate a UKK rubric JSON file."""
    target = Path(path) if path else DEFAULT_RUBRIC_PATH
    with target.open("r", encoding="utf-8") as fh:
        raw = json.load(fh)
    return parse_rubric_dict(raw)


def parse_rubric_dict(raw: dict[str, Any]) -> Rubric:
    """Convert a raw dictionary into a validated Rubric dataclass."""
    if not isinstance(raw, dict):
        raise ValueError("Rubrik harus berupa JSON object.")

    criteria_raw = raw.get("criteria")
    if not isinstance(criteria_raw, list) or not criteria_raw:
        raise ValueError("Rubrik wajib memiliki daftar 'criteria' yang tidak kosong.")

    criteria: list[RubricCriterion] = []
    seen_ids: set[str] = set()
    for item in criteria_raw:
        cid = str(item.get("id", "")).strip()
        if not cid:
            raise ValueError("Setiap kriteria rubrik wajib memiliki 'id'.")
        if cid in seen_ids:
            raise ValueError(f"Duplikat id kriteria rubrik: {cid}")
        seen_ids.add(cid)

        min_score = float(item.get("min_score", 0.0))
        max_score = float(item.get("max_score", 0))
        if max_score <= 0 or max_score < min_score:
            raise ValueError(f"max_score untuk kriteria {cid} harus > 0 dan >= min_score.")

        criteria.append(
            RubricCriterion(
                id=cid,
                name=str(item.get("name", cid)),
                category=str(item.get("category", "hybrid")),
                min_score=min_score,
                max_score=max_score,
                description=str(item.get("description", "")),
                levels={str(k): str(v) for k, v in dict(item.get("levels", {})).items()},
                signals=[str(s) for s in list(item.get("signals", []))],
            )
        )

    aggregation = str(raw.get("aggregation", "average")).lower()
    if aggregation not in {"average", "sum"}:
        aggregation = "average"

    return Rubric(
        rubric_id=str(raw.get("rubric_id", "custom-rubric")),
        title=str(raw.get("title", "Rubrik Penilaian UKK")),
        version=str(raw.get("version", "1.0")),
        passing_score=float(raw.get("passing_score", 75)),
        aggregation=aggregation,
        criteria=criteria,
    )
