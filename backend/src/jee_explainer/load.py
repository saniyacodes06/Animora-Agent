"""Stage 0: load and validate question records (master document 3.2, 3.3)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

from . import PACKAGE_DIR, ROOT

Question = dict[str, Any]

_VALIDATOR = Draft202012Validator(json.loads((PACKAGE_DIR / "schemas" / "question.schema.json").read_text()))


class QuestionValidationError(ValueError):
    """Raised with the full list of errors; nothing is sent to an LLM."""

    def __init__(self, errors: list[str]):
        self.errors = errors
        super().__init__(f"{len(errors)} validation error(s):\n" + "\n".join(f"- {e}" for e in errors))


def check_record(record: Any, root: Path = ROOT) -> list[str]:
    """Return every validation error of one record (empty list means valid)."""
    if not isinstance(record, dict):
        return ["record is not a JSON object"]
    errors = [
        f"{'/'.join(map(str, e.absolute_path)) or '(record)'}: {e.message}"
        for e in sorted(_VALIDATOR.iter_errors(record), key=lambda e: list(map(str, e.absolute_path)))
    ]
    answer = record.get("answer") if isinstance(record.get("answer"), dict) else {}
    options = record.get("options") if isinstance(record.get("options"), list) else []
    if options:
        labels = [o.get("label") for o in options if isinstance(o, dict)]
        if answer.get("label") not in labels:
            errors.append(f"answer.label {answer.get('label')!r} is not one of the option labels {labels}")
    elif answer.get("value") is None:
        errors.append("answer.value is required when the question has no options (numerical answer)")
    figure = record.get("figure")
    if isinstance(figure, dict) and figure.get("present") is True:
        path = figure.get("path")
        if not isinstance(path, str) or not (root / path).is_file():
            errors.append(f"figure.path {path!r} does not exist (relative to the repository root)")
    return errors


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        raise QuestionValidationError([f"{path.name}: cannot read JSON: {e}"]) from e


def load_question(path: Path | str, root: Path = ROOT) -> Question:
    path = Path(path)
    record = _read_json(path)
    errors = check_record(record, root)
    if errors:
        raise QuestionValidationError([f"{path.name}: {e}" for e in errors])
    return record


def load_set(folder: Path | str, root: Path = ROOT) -> list[Question]:
    """Load `final.json` if present, else every `*.json` in the folder. Collects all errors."""
    folder = Path(folder)
    final = folder / "final.json"
    if final.is_file():
        data = _read_json(final)
        records = data.get("questions") if isinstance(data, dict) else data
        if not isinstance(records, list):
            raise QuestionValidationError(["final.json: expected a list of records"])
        sources = [(f"final.json[{i}]", r) for i, r in enumerate(records)]
    else:
        files = sorted(folder.glob("*.json"))
        if not files:
            raise QuestionValidationError([f"no question files in {folder}"])
        sources = []
        errors: list[str] = []
        for f in files:
            try:
                sources.append((f.name, _read_json(f)))
            except QuestionValidationError as e:
                errors += e.errors
        if errors:
            raise QuestionValidationError(errors)

    errors = []
    seen: dict[str, str] = {}
    for where, record in sources:
        rid = record.get("id") if isinstance(record, dict) else None
        label = f"{where} ({rid})" if rid else where
        errors += [f"{label}: {e}" for e in check_record(record, root)]
        if isinstance(rid, str):
            if rid in seen:
                errors.append(f"{label}: duplicate id, also in {seen[rid]}")
            seen.setdefault(rid, where)
    if errors:
        raise QuestionValidationError(errors)
    return [r for _, r in sources]


def check_set(folder: Path | str, questions: list[Question], config_of: dict[str, str]) -> list[str]:
    """Consistency of a set stored as final.json plus per-record files. Empty list means consistent.

    - `set.configs` in final.json (if present) must equal the routing (`config_of`: id -> config).
    - Each per-record `<id>.json` next to final.json must equal its record in final.json.
    """
    folder = Path(folder)
    final = folder / "final.json"
    if not final.is_file():
        return []
    errors = []
    data = _read_json(final)
    stored = (data.get("set") or {}).get("configs") if isinstance(data, dict) else None
    if stored is not None:
        routed: dict[str, list[str]] = {}
        for qid, conf in config_of.items():
            routed.setdefault(conf, []).append(qid)
        want = {c: sorted(ids) for c, ids in stored.items()}
        got = {c: sorted(ids) for c, ids in routed.items()}
        if want != got:
            errors.append(f"final.json set.configs {want} does not match the routing {got}")
    by_id = {q["id"]: q for q in questions}
    for f in sorted(folder.glob("*.json")):
        if f.name == "final.json":
            continue
        try:
            record = _read_json(f)
        except QuestionValidationError as e:
            errors += e.errors
            continue
        rid = record.get("id") if isinstance(record, dict) else None
        if rid not in by_id:
            errors.append(f"{f.name}: id {rid!r} is not in final.json")
        elif record != by_id[rid]:
            errors.append(f"{f.name}: differs from its record in final.json (final.json is the one loaded)")
    return errors
