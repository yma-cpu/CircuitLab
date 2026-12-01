"""Offline, read-only code assist catalog and insertion rules."""

import json
import re
from dataclasses import dataclass
from datetime import datetime
from importlib.resources import files


MAX_CATALOG_BYTES = 512_000
MAX_ITEMS = 500
KINDS = ("COMMAND", "SNIPPET", "TEMPLATE")
TARGETS = ("python", "pi", "arduino")
LANGUAGES = {"python": "python", "pi": "python", "arduino": "arduino_cpp"}
VERIFICATIONS = ("unverified", "software_checked", "hardware_verified")
LEVELS = ("beginner", "intermediate", "advanced")
ID_PATTERN = re.compile(r"^(std|user):[a-z][a-z0-9_.-]{1,79}$")
PLACEHOLDER_PATTERN = re.compile(r"{{[^{}]*}}")


class CatalogError(ValueError):
    pass


@dataclass(frozen=True)
class AssistItem:
    id: str
    name: str
    description: str
    targets: tuple[str, ...]
    language: str
    kind: str
    category_id: str
    tags: tuple[str, ...]
    code: str
    required_libraries: tuple[str, ...]
    required_hardware: tuple[str, ...]
    usage_conditions: str
    related_ids: tuple[str, ...]
    verification: str
    created_at: str
    updated_at: str
    parameters: tuple
    source_id: str | None
    level: str = "beginner"


def _text(value, label, limit=1000, required=False):
    if not isinstance(value, str) or len(value) > limit or (required and not value.strip()):
        raise CatalogError(f"{label} が不正です。")
    return value


def _strings(value, label, limit=20):
    if not isinstance(value, list) or len(value) > limit:
        raise CatalogError(f"{label} が不正です。")
    return tuple(_text(entry, label, 120, required=True) for entry in value)


def validate_catalog(data):
    """Validate a versioned catalog before exposing any records to the UI."""
    if not isinstance(data, dict) or type(data.get("schema_version")) is not int or data["schema_version"] != 1:
        raise CatalogError("未対応の辞書形式です（schema_version 1 が必要）。")
    categories = data.get("categories")
    records = data.get("items")
    if not isinstance(categories, list) or len(categories) > 100 or not isinstance(records, list) or len(records) > MAX_ITEMS:
        raise CatalogError("カテゴリーまたは項目の件数が不正です。")
    names = {}
    for category in categories:
        if not isinstance(category, dict) or set(category) != {"id", "name"}:
            raise CatalogError("カテゴリーの形式が不正です。")
        category_id = _text(category["id"], "カテゴリーID", 80, required=True)
        if not ID_PATTERN.fullmatch(category_id) or category_id in names:
            raise CatalogError("カテゴリーIDが不正または重複しています。")
        names[category_id] = _text(category["name"], "カテゴリー名", 80, required=True)
    required = set(AssistItem.__dataclass_fields__) - {"level"}
    items = []
    ids = set()
    for record in records:
        if not isinstance(record, dict) or not required.issubset(record) or set(record) - required - {"level"}:
            raise CatalogError("項目のフィールドが不足または過剰です。")
        item_id = _text(record["id"], "項目ID", 80, required=True)
        if not ID_PATTERN.fullmatch(item_id) or item_id in ids:
            raise CatalogError("項目IDが不正または重複しています。")
        ids.add(item_id)
        kind = record["kind"]
        if kind not in KINDS:
            raise CatalogError(f"{item_id}: 種類が不正です。")
        targets = _strings(record["targets"], "targets", 3)
        if not targets or len(set(targets)) != len(targets) or any(target not in TARGETS for target in targets):
            raise CatalogError(f"{item_id}: 対象機器が不正です。")
        language = record["language"]
        if not isinstance(language, str) or any(LANGUAGES[target] != language for target in targets):
            raise CatalogError(f"{item_id}: 言語と対象機器が一致しません。")
        category_id = record["category_id"]
        if not isinstance(category_id, str) or category_id not in names:
            raise CatalogError(f"{item_id}: カテゴリーが見つかりません。")
        code = _text(record["code"], "code", 20_000, required=True)
        if PLACEHOLDER_PATTERN.search(code):
            raise CatalogError(f"{item_id}: パラメータ付きコードはVer.0.4.11以降で利用できます。")
        if record["parameters"] != []:
            raise CatalogError(f"{item_id}: パラメータはVer.0.4.11以降で利用できます。")
        verification = record["verification"]
        if verification not in VERIFICATIONS:
            raise CatalogError(f"{item_id}: 検証状態が不正です。")
        level = record.get("level", "beginner")
        if level not in LEVELS:
            raise CatalogError(f"{item_id}: 難易度が不正です。")
        source_id = record["source_id"]
        if source_id is not None and (not isinstance(source_id, str) or not ID_PATTERN.fullmatch(source_id)):
            raise CatalogError(f"{item_id}: 複製元IDが不正です。")
        timestamps = []
        for label in ("created_at", "updated_at"):
            value = _text(record[label], label, 40, required=True)
            try:
                parsed = datetime.fromisoformat(value)
            except ValueError as error:
                raise CatalogError(f"{item_id}: {label} の日時が不正です。") from error
            if parsed.tzinfo is None:
                raise CatalogError(f"{item_id}: {label} にタイムゾーンが必要です。")
            timestamps.append(value)
        item = AssistItem(
            id=item_id,
            name=_text(record["name"], "name", 120, required=True),
            description=_text(record["description"], "description", 2000),
            targets=targets, language=language, kind=kind, category_id=category_id,
            tags=_strings(record["tags"], "tags"), code=code,
            required_libraries=_strings(record["required_libraries"], "required_libraries"),
            required_hardware=_strings(record["required_hardware"], "required_hardware"),
            usage_conditions=_text(record["usage_conditions"], "usage_conditions", 2000),
            related_ids=_strings(record["related_ids"], "related_ids"),
            verification=verification,
            created_at=timestamps[0], updated_at=timestamps[1],
            parameters=(), source_id=source_id, level=level,
        )
        items.append(item)
    for item in items:
        if any(related not in ids for related in item.related_ids):
            raise CatalogError(f"{item.id}: 関連項目が見つかりません。")
    return names, tuple(items)


def load_standard_catalog():
    raw = files("circuit_lab").joinpath("data/assist_catalog.json").read_bytes()
    if len(raw) > MAX_CATALOG_BYTES:
        raise CatalogError("標準辞書が大きすぎます。")
    try:
        return validate_catalog(json.loads(raw))
    except (UnicodeError, json.JSONDecodeError) as error:
        raise CatalogError(f"標準辞書を読み取れません: {error}") from error


def search_items(items, categories, query="", target=None, kind=None, category_id=None, level=None):
    words = query.casefold().split()
    return tuple(item for item in items if
                 (target is None or target in item.targets) and
                 (kind is None or item.kind == kind) and
                 (category_id is None or item.category_id == category_id) and
                 (level is None or item.level == level) and
                 all(word in " ".join((item.name, item.description, item.code,
                     categories[item.category_id], *item.tags)).casefold() for word in words))


def insertion_text(item, mode, line_prefix=""):
    if mode not in TARGETS or mode not in item.targets or LANGUAGES[mode] != item.language:
        raise CatalogError("現在の対象機器・言語ではこの項目を挿入できません。")
    if item.kind == "TEMPLATE":
        return item.code
    indent = line_prefix[:len(line_prefix) - len(line_prefix.lstrip(" \t"))]
    return "\n".join(indent + line if index and line else line
                     for index, line in enumerate(item.code.split("\n"))) if indent else item.code
