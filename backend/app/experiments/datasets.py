"""Dataset ingestion. Datasets are content-addressed (sha256) so experiments can cite them exactly."""
from __future__ import annotations

import csv
import hashlib
import io
import json
from dataclasses import dataclass
from pathlib import Path

MAX_BYTES = 5_000_000
QUERY_KEYS = ("query", "question", "prompt", "input", "text")
GOLD_KEYS = ("answer", "gold", "label", "target", "output")


class DatasetError(ValueError):
    pass


@dataclass(frozen=True)
class DatasetItem:
    index: int
    query: str
    gold: str | None


@dataclass(frozen=True)
class DatasetInfo:
    sha256: str
    name: str
    n_items: int
    n_labelled: int


def _pick(row: dict, keys: tuple[str, ...]) -> str | None:
    lowered = {k.lower().strip(): v for k, v in row.items() if k}
    for k in keys:
        v = lowered.get(k)
        if v is not None and str(v).strip() != "":
            return str(v)
    return None


def parse_dataset(content: str, fmt: str) -> list[DatasetItem]:
    if len(content.encode()) > MAX_BYTES:
        raise DatasetError(f"Dataset exceeds {MAX_BYTES // 1_000_000} MB limit")
    rows: list[dict] = []
    try:
        if fmt == "jsonl":
            for ln, line in enumerate(content.splitlines(), 1):
                if line.strip():
                    obj = json.loads(line)
                    if not isinstance(obj, dict):
                        raise DatasetError(f"Line {ln}: expected a JSON object")
                    rows.append(obj)
        elif fmt == "csv":
            rows = list(csv.DictReader(io.StringIO(content)))
        else:
            raise DatasetError("format must be 'jsonl' or 'csv'")
    except json.JSONDecodeError as e:
        raise DatasetError(f"Invalid JSON on line {e.lineno}") from e
    items = []
    for i, row in enumerate(rows):
        q = _pick(row, QUERY_KEYS)
        if q is None:
            raise DatasetError(f"Row {i + 1}: missing query field (one of {', '.join(QUERY_KEYS)})")
        items.append(DatasetItem(i, q, _pick(row, GOLD_KEYS)))
    if not items:
        raise DatasetError("Dataset is empty")
    return items


def _canonical_jsonl(items: list[DatasetItem]) -> str:
    return "\n".join(json.dumps({"query": it.query, "answer": it.gold}, ensure_ascii=False) for it in items)


def save_dataset(data_dir: str, name: str, content: str, fmt: str) -> DatasetInfo:
    items = parse_dataset(content, fmt)
    canon = _canonical_jsonl(items)
    sha = hashlib.sha256(canon.encode()).hexdigest()
    folder = Path(data_dir) / "datasets"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{sha}.jsonl").write_text(canon, encoding="utf-8")
    info = DatasetInfo(sha, name, len(items), sum(1 for i in items if i.gold is not None))
    (folder / f"{sha}.meta.json").write_text(json.dumps(info.__dict__))
    return info


def user_data_dir(user_id: str) -> str:
    """Each account's datasets live in its own folder."""
    from app.core.config import get_settings
    return str(Path(get_settings().data_dir) / "users" / user_id)


def _safe_sha(sha: str) -> str:
    if not (len(sha) == 64 and all(c in "0123456789abcdef" for c in sha)):
        raise DatasetError("Invalid dataset id")
    return sha


def list_datasets(data_dir: str) -> list[DatasetInfo]:
    folder = Path(data_dir) / "datasets"
    if not folder.exists():
        return []
    return [DatasetInfo(**json.loads(p.read_text())) for p in sorted(folder.glob("*.meta.json"))]


def load_dataset(data_dir: str, sha: str) -> tuple[DatasetInfo, list[DatasetItem]]:
    sha = _safe_sha(sha)
    folder = Path(data_dir) / "datasets"
    f, meta = folder / f"{sha}.jsonl", folder / f"{sha}.meta.json"
    if not f.exists() or not meta.exists():
        raise DatasetError("Dataset not found")
    return DatasetInfo(**json.loads(meta.read_text())), parse_dataset(f.read_text(encoding="utf-8"), "jsonl")
