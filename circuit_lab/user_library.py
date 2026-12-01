"""Versioned user code library, stored outside the application and settings."""

import copy
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import uuid
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from circuit_lab.code_assist import CatalogError, ID_PATTERN, MAX_CATALOG_BYTES, validate_catalog


SECRET_PATTERN = re.compile(r"-----BEGIN (?:(?:OPENSSH|RSA|EC) )?PRIVATE KEY-----|(?i:password|api[_-]?key|secret|token)\s*[:=]", re.MULTILINE)
EDITABLE_FIELDS = frozenset({"name", "description", "targets", "language", "kind", "category_id", "tags", "code", "required_libraries", "required_hardware", "usage_conditions", "verification", "level"})


def library_path():
    if sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    return base / "CircuitLab" / "library" / "user_library.json"


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _new_id():
    return "user:x" + uuid.uuid4().hex


def _atomic_write(path, raw):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".library-", suffix=".json", delete=False) as file:
            temporary = Path(file.name)
            file.write(raw)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _encode(data):
    raw = (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    if len(raw) > MAX_CATALOG_BYTES:
        raise CatalogError("マイライブラリが512KBの上限を超えます。")
    return raw


def read_payload(path):
    path = Path(path)
    with path.open("rb") as file:
        raw = file.read(MAX_CATALOG_BYTES + 1)
    if len(raw) > MAX_CATALOG_BYTES:
        raise CatalogError("ライブラリファイルが512KBの上限を超えます。")
    try:
        return json.loads(raw), raw
    except (UnicodeError, json.JSONDecodeError) as error:
        raise CatalogError(f"ライブラリのJSONを読み取れません: {error}") from error


class UserLibrary:
    def __init__(self, standard_categories, standard_items, path=None):
        self.path = Path(path) if path is not None else library_path()
        self.backup_path = self.path.with_suffix(".json.bak")
        self.standard_categories = dict(standard_categories)
        self.standard_items = tuple(standard_items)
        self.data = {"schema_version": 1, "categories": [], "items": [], "favorites": []}
        self._fingerprint = None

    def validate(self, payload, extra_items=(), extra_categories=()):
        if not isinstance(payload, dict) or set(payload) != {"schema_version", "categories", "items", "favorites"}:
            raise CatalogError("ユーザー辞書の構成が不正です。")
        categories = payload["categories"]
        items = payload["items"]
        favorites = payload["favorites"]
        if not isinstance(categories, list) or not isinstance(items, list) or not isinstance(favorites, list):
            raise CatalogError("ユーザー辞書の一覧形式が不正です。")
        if any(not isinstance(row, dict) or not isinstance(row.get("id"), str) or not row["id"].startswith("user:") for row in categories + items):
            raise CatalogError("ユーザー辞書にはuser:で始まるIDのみ保存できます。")
        if {row["id"] for row in categories} & {row["id"] for row in items}:
            raise CatalogError("項目とカテゴリーのIDが重複しています。")
        if len(favorites) > 500 or any(not isinstance(item_id, str) or not ID_PATTERN.fullmatch(item_id) for item_id in favorites):
            raise CatalogError("お気に入りのIDが不正です。")
        if len(set(favorites)) != len(favorites):
            raise CatalogError("お気に入りのIDが重複しています。")
        standard_records = [json.loads(json.dumps(asdict(item))) for item in self.standard_items]
        merged = {
            "schema_version": payload["schema_version"],
            "categories": ([{"id": key, "name": value} for key, value in self.standard_categories.items()] + list(extra_categories) + categories),
            "items": standard_records + [json.loads(json.dumps(asdict(item))) for item in extra_items] + items,
        }
        _names, validated = validate_catalog(merged)
        known_ids = {item.id for item in validated}
        if any(item_id not in known_ids for item_id in favorites):
            raise CatalogError("お気に入りが存在しない項目を参照しています。")
        return payload

    def load(self):
        try:
            payload, raw = read_payload(self.path)
        except FileNotFoundError:
            self.data = {"schema_version": 1, "categories": [], "items": [], "favorites": []}
            self._fingerprint = None
            return self
        self.validate(payload)
        self.data = payload
        self._fingerprint = hashlib.sha256(raw).digest()
        return self

    def backup_available(self):
        try:
            payload, _raw = read_payload(self.backup_path)
            self.validate(payload)
            return True
        except (OSError, CatalogError):
            return False

    def restore_backup(self):
        payload, raw = read_payload(self.backup_path)
        self.validate(payload)
        if self.path.exists():
            damaged = self.path.with_name(self.path.name + ".corrupt-" + uuid.uuid4().hex[:8])
            shutil.copy2(self.path, damaged)
        _atomic_write(self.path, raw)
        self.data = payload
        self._fingerprint = hashlib.sha256(raw).digest()

    @property
    def categories(self):
        return {**self.standard_categories, **{row["id"]: row["name"] for row in self.data["categories"]}}

    @property
    def items(self):
        merged = {"schema_version": 1,
                  "categories": [{"id": key, "name": value} for key, value in self.categories.items()],
                  "items": [json.loads(json.dumps(asdict(item))) for item in self.standard_items] + self.data["items"]}
        _categories, all_items = validate_catalog(merged)
        return all_items

    @property
    def favorites(self):
        return frozenset(self.data["favorites"])

    def _save(self, next_data):
        self.validate(next_data)
        raw = _encode(next_data)
        previous_raw = None
        try:
            _previous, previous_raw = read_payload(self.path)
        except FileNotFoundError:
            pass
        if previous_raw is None:
            if self._fingerprint is not None:
                raise CatalogError("別の操作でライブラリが削除されました。再読み込みしてください。")
        elif hashlib.sha256(previous_raw).digest() != self._fingerprint:
            raise CatalogError("別の操作でライブラリが変更されました。再読み込みしてください。")
        if previous_raw == raw:
            self.data = next_data
            return
        if previous_raw is not None:
            self.validate(json.loads(previous_raw))
            _atomic_write(self.backup_path, previous_raw)
        _atomic_write(self.path, raw)
        self.data = next_data
        self._fingerprint = hashlib.sha256(raw).digest()

    def _change(self, change):
        next_data = copy.deepcopy(self.data)
        result = change(next_data)
        self._save(next_data)
        return result

    def validate_draft(self, fields, item_id=None):
        if set(fields) != EDITABLE_FIELDS:
            raise CatalogError("項目の入力欄が不正です。")
        trial = copy.deepcopy(self.data)
        if item_id is None:
            stamp = _now()
            trial["items"].append({**copy.deepcopy(fields), "id": _new_id(), "created_at": stamp,
                                   "updated_at": stamp, "parameters": [], "related_ids": [], "source_id": None})
        else:
            if not item_id.startswith("user:"):
                raise CatalogError("標準辞書の項目は編集できません。")
            match = next((row for row in trial["items"] if row["id"] == item_id), None)
            if match is None:
                raise CatalogError("項目が見つかりません。")
            match.update(copy.deepcopy(fields))
        self.validate(trial)

    def create_item(self, fields, source_id=None):
        if set(fields) != EDITABLE_FIELDS:
            raise CatalogError("項目の入力欄が不正です。")
        item_id = _new_id()
        stamp = _now()
        record = {**copy.deepcopy(fields), "id": item_id, "created_at": stamp, "updated_at": stamp,
                  "parameters": [], "related_ids": [], "source_id": source_id}
        self._change(lambda data: data["items"].append(record))
        return item_id

    def edit_item(self, item_id, fields):
        if set(fields) != EDITABLE_FIELDS:
            raise CatalogError("項目の入力欄が不正です。")
        if not item_id.startswith("user:"):
            raise CatalogError("標準辞書の項目は編集できません。")
        def change(data):
            for record in data["items"]:
                if record["id"] == item_id:
                    record.update(copy.deepcopy(fields))
                    record["updated_at"] = _now()
                    return
            raise CatalogError("項目が見つかりません。")
        self._change(change)

    def clone_item(self, item):
        record = json.loads(json.dumps(asdict(item)))
        fields = {key: value for key, value in record.items()
                  if key not in {"id", "created_at", "updated_at", "parameters", "related_ids", "source_id"}}
        fields["name"] += "（コピー）"
        fields["verification"] = "unverified"
        return self.create_item(fields, source_id=item.id if item.id.startswith("std:") else item.source_id)

    def delete_item(self, item_id):
        if not item_id.startswith("user:"):
            raise CatalogError("標準辞書の項目は削除できません。")
        def change(data):
            old_count = len(data["items"])
            data["items"] = [row for row in data["items"] if row["id"] != item_id]
            if len(data["items"]) == old_count:
                raise CatalogError("項目が見つかりません。")
            data["favorites"] = [value for value in data["favorites"] if value != item_id]
            for row in data["items"]:
                row["related_ids"] = [value for value in row["related_ids"] if value != item_id]
        self._change(change)

    def create_category(self, name):
        category_id = _new_id()
        self._change(lambda data: data["categories"].append({"id": category_id, "name": name}))
        return category_id

    def rename_category(self, category_id, name):
        if not category_id.startswith("user:"):
            raise CatalogError("標準カテゴリーは変更できません。")
        def change(data):
            for row in data["categories"]:
                if row["id"] == category_id:
                    row["name"] = name
                    return
            raise CatalogError("カテゴリーが見つかりません。")
        self._change(change)

    def delete_category(self, category_id, replacement_id=None):
        if not category_id.startswith("user:"):
            raise CatalogError("標準カテゴリーは削除できません。")
        def change(data):
            old_count = len(data["categories"])
            data["categories"] = [row for row in data["categories"] if row["id"] != category_id]
            if len(data["categories"]) == old_count:
                raise CatalogError("カテゴリーが見つかりません。")
            affected = [row for row in data["items"] if row["category_id"] == category_id]
            if affected:
                if replacement_id not in self.categories or replacement_id == category_id:
                    raise CatalogError("このカテゴリーを使う項目の移動先を選んでください。")
                for row in affected:
                    row["category_id"] = replacement_id
        self._change(change)

    def toggle_favorite(self, item_id):
        if item_id not in {item.id for item in self.items}:
            raise CatalogError("項目が見つかりません。")
        def change(data):
            if item_id in data["favorites"]:
                data["favorites"].remove(item_id)
                return False
            data["favorites"].append(item_id)
            return True
        return self._change(change)

    def export_to(self, path):
        self.validate(self.data)
        destination = Path(path)
        if destination.resolve() in {self.path.resolve(), self.backup_path.resolve()}:
            raise CatalogError("使用中の保存ファイルやバックアップへ直接書き出せません。")
        _atomic_write(destination, _encode(self.data))

    def preview_import(self, path):
        incoming, _raw = read_payload(path)
        if not isinstance(incoming, dict):
            raise CatalogError("ユーザー辞書の構成が不正です。")
        existing_ids = {item.id for item in self.items}
        incoming_item_ids = {row.get("id") for row in incoming.get("items", []) if isinstance(row, dict)} if isinstance(incoming.get("items"), list) else set()
        incoming_category_ids = {row.get("id") for row in incoming.get("categories", []) if isinstance(row, dict)} if isinstance(incoming.get("categories"), list) else set()
        extra = tuple(item for item in self.items if item.id.startswith("user:") and item.id not in incoming_item_ids)
        extra_categories = tuple(row for row in self.data["categories"] if row["id"] not in incoming_category_ids)
        self.validate(incoming, extra_items=extra, extra_categories=extra_categories)
        conflicts = [row["id"] for row in incoming["categories"] if row["id"] in self.categories]
        conflicts += [row["id"] for row in incoming["items"] if row["id"] in existing_ids]
        return incoming, tuple(conflicts)

    def import_payload(self, incoming, resolutions):
        # An explicit decision is required for every conflicting ID.
        if not isinstance(incoming, dict) or not isinstance(resolutions, dict):
            raise CatalogError("インポート指定が不正です。")
        incoming_item_ids = {row.get("id") for row in incoming.get("items", []) if isinstance(row, dict)} if isinstance(incoming.get("items"), list) else set()
        incoming_category_ids = {row.get("id") for row in incoming.get("categories", []) if isinstance(row, dict)} if isinstance(incoming.get("categories"), list) else set()
        extra = tuple(item for item in self.items if item.id.startswith("user:") and item.id not in incoming_item_ids)
        extra_categories = tuple(row for row in self.data["categories"] if row["id"] not in incoming_category_ids)
        self.validate(incoming, extra_items=extra, extra_categories=extra_categories)
        existing_items = {row["id"] for row in self.data["items"]}
        conflicts = ({row["id"] for row in incoming["categories"] if row["id"] in self.categories}
                     | {row["id"] for row in incoming["items"] if row["id"] in existing_items})
        if set(resolutions) - conflicts:
            raise CatalogError("重複していない項目に処理指定があります。")
        if any(resolutions.get(item_id) not in {"skip", "duplicate", "overwrite"} for item_id in conflicts):
            raise CatalogError("重複する項目ごとに処理を選んでください。")
        def change(data):
            category_map = {}
            for row in incoming["categories"]:
                new_row = copy.deepcopy(row)
                old_id = new_row["id"]
                action = resolutions.get(old_id)
                if action == "skip":
                    continue
                if action == "duplicate":
                    new_row["id"] = _new_id()
                    category_map[old_id] = new_row["id"]
                if action == "overwrite":
                    data["categories"] = [item for item in data["categories"] if item["id"] != old_id]
                data["categories"].append(new_row)
            item_map = {}
            for row in incoming["items"]:
                if resolutions.get(row["id"]) == "duplicate":
                    item_map[row["id"]] = _new_id()
            for row in incoming["items"]:
                old_id = row["id"]
                action = resolutions.get(old_id)
                if action == "skip":
                    continue
                new_row = copy.deepcopy(row)
                new_row["id"] = item_map.get(old_id, old_id)
                new_row["category_id"] = category_map.get(new_row["category_id"], new_row["category_id"])
                new_row["related_ids"] = [item_map.get(value, value) for value in new_row["related_ids"]]
                if action == "overwrite":
                    data["items"] = [item for item in data["items"] if item["id"] != old_id]
                data["items"].append(new_row)
            for item_id in incoming["favorites"]:
                mapped = item_map.get(item_id, item_id)
                if mapped not in data["favorites"]:
                    data["favorites"].append(mapped)
        self._change(change)
