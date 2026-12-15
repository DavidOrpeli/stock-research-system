"""JSON Schema validation for research memos."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker

from research import MEMO_SCHEMA_PATH

_VALIDATOR: Draft202012Validator | None = None


class MemoValidationError(ValueError):
    """Raised when a memo JSON document is invalid."""


def load_schema() -> dict[str, Any]:
    return json.loads(MEMO_SCHEMA_PATH.read_text(encoding="utf-8"))


def validator() -> Draft202012Validator:
    global _VALIDATOR
    if _VALIDATOR is None:
        _VALIDATOR = Draft202012Validator(load_schema(), format_checker=FormatChecker())
    return _VALIDATOR


def validate_memo(doc: dict[str, Any]) -> list[str]:
    """Return a list of human-readable errors (empty if valid)."""
    errors = sorted(validator().iter_errors(doc), key=lambda e: list(e.path))
    messages = []
    for err in errors:
        loc = ".".join(str(p) for p in err.path) or "(root)"
        messages.append(f"{loc}: {err.message}")
    extra = _semantic_checks(doc)
    return messages + extra


def _semantic_checks(doc: dict[str, Any]) -> list[str]:
    msgs: list[str] = []
    scenarios = doc.get("scenarios") or []
    if scenarios:
        total_p = sum(float(s.get("probability") or 0) for s in scenarios)
        if abs(total_p - 1.0) > 0.02:
            msgs.append(
                f"scenarios: probabilities sum to {total_p:.4f}, expected ~1.00"
            )
        names = [str(s.get("name", "")).strip().lower() for s in scenarios]
        if len(names) != len(set(names)):
            msgs.append("scenarios: duplicate scenario names")
        for s in scenarios:
            if s.get("price") is not None and float(s["price"]) <= 0:
                msgs.append(f"scenarios.{s.get('name')}: price must be positive")
    probs = doc.get("probabilities") or {}
    for key in ("permanent_loss", "gt15pct", "gt25pct"):
        if key in probs and not (0 <= float(probs[key]) <= 1):
            msgs.append(f"probabilities.{key}: must be in [0, 1]")
    return msgs


def load_and_validate(path: Path | str) -> dict[str, Any]:
    raw = Path(path).read_text(encoding="utf-8")
    try:
        doc = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise MemoValidationError(f"Invalid JSON: {exc}") from exc
    if not isinstance(doc, dict):
        raise MemoValidationError("Memo JSON must be an object")
    errors = validate_memo(doc)
    if errors:
        raise MemoValidationError("Memo validation failed:\n- " + "\n- ".join(errors))
    return doc
