"""Parsing and validation for official OKPD2 exports (CSV, XLS, XLSX, JSON, XML)."""
from __future__ import annotations

import csv
import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

CODE_RE = re.compile(r"^\d{2}(?:\.\d{1,2}){0,3}(?:\.\d{1,3})?$")


def _normalise_key(value: Any) -> str:
    return re.sub(r"[^a-zа-я0-9]", "", str(value or "").lower())


def _pick(row: dict, aliases: set[str]) -> str:
    for key, value in row.items():
        if _normalise_key(key) in aliases and value is not None:
            result = str(value).strip()
            if result and result.lower() != "nan":
                return result
    return ""


def _record(row: dict) -> dict | None:
    code = _pick(row, {"код", "code", "okpd2", "кодокпд2"})
    name = _pick(row, {"наименование", "name", "caption", "название"})
    notes = _pick(row, {"примечание", "пояснение", "notes", "description"})
    code = re.sub(r"\s+", "", code)
    if not CODE_RE.fullmatch(code) or not name:
        return None
    return {"code": code, "name": name, "notes": notes or None}


def _xml_records(raw: bytes) -> list[dict]:
    root = ET.fromstring(raw)
    records = []
    for element in root.iter():
        row = {}
        for child in list(element):
            key = child.tag.rsplit("}", 1)[-1]
            row[key] = "".join(child.itertext()).strip()
        item = _record(row)
        if item:
            records.append(item)
    return records


def parse_okpd2_file(path: str | Path) -> list[dict]:
    path = Path(path)
    suffix = path.suffix.lower()
    raw = path.read_bytes()
    if suffix == ".json":
        payload = json.loads(raw.decode("utf-8-sig"))
        rows = payload.get("items", payload) if isinstance(payload, dict) else payload
        if not isinstance(rows, list):
            raise ValueError("JSON должен содержать массив записей или поле items")
        records = [_record(row) for row in rows if isinstance(row, dict)]
    elif suffix == ".xml":
        records = _xml_records(raw)
    elif suffix in {".xlsx", ".xlsm"}:
        from openpyxl import load_workbook
        import io

        workbook = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
        sheet = workbook.active
        iterator = sheet.iter_rows(values_only=True)
        headers = [str(value or "").strip() for value in next(iterator, ())]
        records = [_record(dict(zip(headers, row))) for row in iterator]
        workbook.close()
    elif suffix == ".xls":
        import xlrd

        workbook = xlrd.open_workbook(file_contents=raw)
        sheet = workbook.sheet_by_index(0)
        headers = [str(value).strip() for value in sheet.row_values(0)]
        records = [_record(dict(zip(headers, sheet.row_values(index)))) for index in range(1, sheet.nrows)]
    elif suffix in {".csv", ".txt"}:
        decoded = None
        for encoding in ("utf-8-sig", "cp1251"):
            try:
                decoded = raw.decode(encoding)
                break
            except UnicodeDecodeError:
                continue
        if decoded is None:
            raise ValueError("Не удалось определить кодировку CSV (ожидается UTF-8 или CP1251)")
        try:
            dialect = csv.Sniffer().sniff(decoded[:8192], delimiters=";,\t|")
        except csv.Error:
            dialect = csv.excel
            dialect.delimiter = ";"
        reader = csv.DictReader(decoded.splitlines(), dialect=dialect)
        records = [_record(row) for row in reader]
    else:
        raise ValueError("Поддерживаются CSV, XLS, XLSX, JSON и XML. RAR предварительно распакуйте.")

    unique = {item["code"]: item for item in records if item}
    if len(unique) < 1000:
        raise ValueError(
            f"Получено только {len(unique)} уникальных кодов. Импорт остановлен: "
            "проверьте, что передан полный классификатор ОКПД2, а не отдельный фрагмент."
        )
    items = list(unique.values())
    codes = set(unique)
    parent_by_code = {}
    for item in items:
        parts = item["code"].split(".")
        parents = [".".join(parts[:index]) for index in range(len(parts) - 1, 0, -1)]
        parent_by_code[item["code"]] = next((candidate for candidate in parents if candidate in codes), None)
    parent_codes = {value for value in parent_by_code.values() if value}
    for item in items:
        item["parent_code"] = parent_by_code[item["code"]]
        item["level"] = len(item["code"].split("."))
        item["is_group"] = item["code"] in parent_codes
    return sorted(items, key=lambda item: item["code"])
