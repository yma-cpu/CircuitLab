"""Offline, read-only code assist catalog and insertion rules."""

import json
import keyword
import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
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
TEMPLATE_NAME = re.compile(r"[A-Z][A-Z0-9_]{0,31}\Z")
IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")
INTEGER = re.compile(r"[+-]?[0-9]+\Z")
DECIMAL = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?\Z")
PARAMETER_TYPES = ("integer", "float", "boolean", "identifier", "string", "choice")
CPP_KEYWORDS = frozenset("auto break case char class const constexpr continue default delete do double else enum extern false float for goto if inline int long namespace new nullptr operator private protected public return short signed sizeof static struct switch template this throw true try typedef typename union unsigned using virtual void volatile while".split())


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


def _number(text, integer=False):
    if not isinstance(text, str) or len(text) > 80 or not (INTEGER if integer else DECIMAL).fullmatch(text):
        raise CatalogError("数値の形式が不正です。")
    try:
        value = Decimal(text)
    except InvalidOperation as error:
        raise CatalogError("数値の形式が不正です。") from error
    if not value.is_finite() or abs(value) > Decimal("1e12") or (value and abs(value) < Decimal("1e-12")):
        raise CatalogError("数値は絶対値で1e-12〜1e12の範囲にしてください。")
    return value


def _parameter_value(parameter, raw, language):
    name = parameter["name"]
    kind = parameter["type"]
    if not isinstance(raw, str) or len(raw) > 200 or (kind != "string" and not raw.strip()):
        raise CatalogError(f"{name}: 値を入力してください（最大200文字）。")
    if kind in {"integer", "float"}:
        try:
            number = _number(raw, kind == "integer")
        except CatalogError as error:
            raise CatalogError(f"{name}: {error}") from error
        if parameter["min"] is not None and number < Decimal(str(parameter["min"])):
            raise CatalogError(f"{name}: 最小値は{parameter['min']}です。")
        if parameter["max"] is not None and number > Decimal(str(parameter["max"])):
            raise CatalogError(f"{name}: 最大値は{parameter['max']}です。")
        result = str(int(number)) if kind == "integer" else format(number.normalize(), "f")
        return result + ".0" if kind == "float" and "." not in result else result
    if kind == "boolean":
        if raw not in {"true", "false"}:
            raise CatalogError(f"{name}: true または false を選んでください。")
        return ("True" if raw == "true" else "False") if language == "python" else raw
    if kind == "identifier":
        if not IDENTIFIER.fullmatch(raw) or keyword.iskeyword(raw) or (language == "arduino_cpp" and raw in CPP_KEYWORDS):
            raise CatalogError(f"{name}: 識別子には英数字と_を使い、先頭を数字にしないでください。")
        return raw
    if kind == "choice" and raw not in parameter["choices"]:
        raise CatalogError(f"{name}: 選択肢から選んでください。")
    if language == "python":
        return json.dumps(raw, ensure_ascii=True)
    # Fixed-width octal escapes preserve UTF-8 bytes without C++ hex-escape ambiguity.
    escaped = ''.join(chr(byte) if 32 <= byte < 127 and byte not in (34, 92)
                      else '\\"' if byte == 34 else '\\\\' if byte == 92 else f"\\{byte:03o}"
                      for byte in raw.encode("utf-8"))
    return '"' + escaped + '"'


def validate_parameters(parameters, code, kind, language):
    if not isinstance(parameters, (list, tuple)) or len(parameters) > 20:
        raise CatalogError("パラメータは20件以下の一覧にしてください。")
    if kind != "TEMPLATE" and parameters:
        raise CatalogError("パラメータはひな形だけで使用できます。")
    tokens = PLACEHOLDER_PATTERN.findall(code)
    if code.count("{{") != len(tokens) or code.count("}}") != len(tokens):
        raise CatalogError("置換名は{{NAME}}の形式で入力してください。")
    names = set()
    for parameter in parameters:
        if not isinstance(parameter, dict) or set(parameter) != {"name", "label", "description", "type", "default", "min", "max", "choices", "unit"}:
            raise CatalogError("パラメータ定義の項目が不足または過剰です。")
        name = parameter["name"]
        if not isinstance(name, str) or not TEMPLATE_NAME.fullmatch(name) or name in names:
            raise CatalogError("パラメータ名が不正または重複しています。")
        names.add(name)
        for field, limit in (("label", 80), ("description", 300), ("unit", 30)):
            _text(parameter[field], f"{name}: {field}", limit, required=field == "label")
        if parameter["type"] not in PARAMETER_TYPES:
            raise CatalogError(f"{name}: 型が不正です。")
        choices = parameter["choices"]
        if not isinstance(choices, list) or len(choices) > 20 or any(not isinstance(value, str) or not value or len(value) > 80 for value in choices) or len(set(choices)) != len(choices):
            raise CatalogError(f"{name}: 選択肢が不正です。")
        if (parameter["type"] == "choice") != bool(choices):
            raise CatalogError(f"{name}: 選択式だけに1件以上の選択肢を設定してください。")
        bounds = (parameter["min"], parameter["max"])
        if parameter["type"] not in {"integer", "float"} and any(value is not None for value in bounds):
            raise CatalogError(f"{name}: 範囲は数値型だけに設定できます。")
        for bound in bounds:
            if bound is not None and (type(bound) not in {int, float} or not Decimal(str(bound)).is_finite() or abs(Decimal(str(bound))) > Decimal("1e12")):
                raise CatalogError(f"{name}: 範囲の値が不正です。")
            if bound is not None and parameter["type"] == "integer" and type(bound) is not int:
                raise CatalogError(f"{name}: 整数の範囲は整数で指定してください。")
        if all(value is not None for value in bounds) and bounds[0] > bounds[1]:
            raise CatalogError(f"{name}: 最小値が最大値を超えています。")
        _parameter_value(parameter, parameter["default"], language)
    token_names = {token[2:-2] for token in tokens}
    if token_names != names:
        raise CatalogError("コード内の置換名とパラメータ定義を一致させてください。")
    return tuple(parameters)


def render_template(item, values):
    if item.kind != "TEMPLATE":
        raise CatalogError("ひな形だけが値の置換に対応します。")
    if not isinstance(values, dict) or set(values) != {parameter["name"] for parameter in item.parameters}:
        raise CatalogError("入力項目が不足または過剰です。")
    replacements = {parameter["name"]: _parameter_value(parameter, values[parameter["name"]], item.language)
                    for parameter in item.parameters}
    return PLACEHOLDER_PATTERN.sub(lambda match: replacements[match.group()[2:-2]], item.code)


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
        parameters = validate_parameters(record["parameters"], code, kind, language)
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
            parameters=parameters, source_id=source_id, level=level,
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
        if item.parameters:
            raise CatalogError("パラメータの値を確認してから新規ファイルを作成してください。")
        return item.code
    indent = line_prefix[:len(line_prefix) - len(line_prefix.lstrip(" \t"))]
    return "\n".join(indent + line if index and line else line
                     for index, line in enumerate(item.code.split("\n"))) if indent else item.code
