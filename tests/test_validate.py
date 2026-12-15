from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from research import MEMOS_DIR
from research.validate import MemoValidationError, load_and_validate, validate_memo

TTMI = MEMOS_DIR / "TTMI-2026-12-15.json"
CLS = MEMOS_DIR / "CLS-2026-12-15.json"


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def test_seed_memos_validate():
    for path in (TTMI, CLS):
        doc = load_and_validate(path)
        assert doc["ticker"] in {"TTMI", "CLS"}
        assert 0 <= doc["alpha_potential"] <= 100
        assert len(doc["scenarios"]) >= 3


def test_missing_ticker_fails():
    doc = _load(TTMI)
    del doc["ticker"]
    errors = validate_memo(doc)
    assert any("ticker" in e for e in errors)


def test_bad_classification_fails():
    doc = _load(TTMI)
    doc["classification"] = "Hot take"
    errors = validate_memo(doc)
    assert errors


def test_alpha_out_of_range_fails():
    doc = _load(CLS)
    doc["alpha_potential"] = 140
    errors = validate_memo(doc)
    assert any("alpha_potential" in e for e in errors)


def test_scenario_probabilities_must_sum():
    doc = _load(TTMI)
    doc["scenarios"][0]["probability"] = 0.99
    errors = validate_memo(doc)
    assert any("probabilities sum" in e for e in errors)


def test_load_and_validate_raises(tmp_path: Path):
    bogus = tmp_path / "bogus.json"
    bogus.write_text("{not json", encoding="utf-8")
    with pytest.raises(MemoValidationError):
        load_and_validate(bogus)
    empty = tmp_path / "empty.json"
    empty.write_text("[]", encoding="utf-8")
    with pytest.raises(MemoValidationError):
        load_and_validate(empty)


def test_copy_stays_valid():
    doc = copy.deepcopy(_load(CLS))
    assert validate_memo(doc) == []
