"""Evidence-based cross-document consistency checks."""
from __future__ import annotations
import re
from typing import Any

_PRODUCT_PATTERNS = (
    ("tractor", re.compile(r"\bтрактор(?:а|у|ом|е|ы|ов|ам|ами|ах)?\b|беларус\s*82[.,]1\s*/?\s*35", re.I)),
    ("truck", re.compile(r"\b(?:грузов(?:ой|ого|ому|ым|ом)\s+автомобил\w*|грузовик\w*)\b", re.I)),
    ("car", re.compile(r"\b(?:легков(?:ой|ого|ому|ым|ом)\s+автомобил\w*|автомобил(?:ь|я|ю|ем|е|и|ей|ям|ями|ях))\b", re.I)),
    ("excavator", re.compile(r"\bэкскаватор\w*\b", re.I)),
    ("bus", re.compile(r"\bавтобус\w*\b", re.I)),
)
_LABELS = {"tractor": "трактор", "truck": "грузовой автомобиль", "car": "автомобиль", "excavator": "экскаватор", "bus": "автобус"}
_CONTRACT_HEADING = re.compile(r"(?im)^\s*(?:раздел\s+[IVXLC\d]+\s*[.:-]?\s*)?(?:проект\s+)?договора\b[^\n]*$")
_TECH_HEADING = re.compile(r"(?im)^\s*(?:раздел\s+[IVXLC\d]+\s*[.:-]?\s*)?техническ(?:ое|ого)\s+задан\w*[^\n]*$")


def _role_from_metadata(document: dict[str, Any]) -> str | None:
    value = " ".join(str(document.get(key) or "") for key in ("document_type", "file_name", "source_description")).lower()
    if any(token in value for token in ("проект договора", "проект контракта", "договор")):
        return "contract"
    if any(token in value for token in ("техническ", "описание объекта", "спецификац")):
        return "specification"
    if any(token in value for token in ("извещени", "конкурсная документация", "документация о закупке")):
        return "procurement"
    return None


def _excerpt(text: str, pattern: re.Pattern[str]) -> str | None:
    match = pattern.search(text)
    if not match:
        return None
    start, end = max(0, match.start() - 150), min(len(text), match.end() + 180)
    value = re.sub(r"\s+", " ", text[start:end]).strip()
    return ("…" if start else "") + value + ("…" if end < len(text) else "")


def _categories(text: str) -> dict[str, str]:
    return {category: excerpt for category, pattern in _PRODUCT_PATTERNS if (excerpt := _excerpt(text, pattern))}


def _segments(document: dict[str, Any]) -> list[tuple[str, str, str]]:
    text = str(document.get("extracted_text") or "")
    if not text.strip():
        return []
    name = str(document.get("file_name") or "Документ")
    role = _role_from_metadata(document)
    # Combined EIS files often contain several sections; isolate the draft
    # contract so its boilerplate cannot be mistaken for the procurement item.
    heading = _CONTRACT_HEADING.search(text)
    if heading:
        before, contract = text[:heading.start()], text[heading.start():]
        rows = [("procurement", name, before)] if before.strip() else []
        rows.append(("contract", name, contract))
        return rows
    heading = _TECH_HEADING.search(text)
    if heading and role != "contract":
        before, spec = text[:heading.start()], text[heading.start():]
        rows = [("procurement", name, before)] if before.strip() else []
        rows.append(("specification", name, spec))
        return rows
    return [(role or "procurement", name, text)]


def analyze_document_consistency(documents: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return only contradictions supported by excerpts from current documents."""
    sources: dict[str, list[dict[str, str]]] = {"procurement": [], "specification": [], "contract": []}
    for document in documents:
        if document.get("is_current") is False:
            continue
        for role, name, text in _segments(document):
            for category, excerpt in _categories(text).items():
                sources.setdefault(role, []).append({"category": category, "label": _LABELS[category], "document": name, "excerpt": excerpt})
    procurement = sources["procurement"] + sources["specification"]
    findings: list[dict[str, Any]] = []
    for expected in procurement:
        for actual in sources["contract"]:
            if expected["category"] == actual["category"]:
                continue
            pair = (expected["category"], actual["category"])
            if any(row["expected_category"] == pair[0] and row["actual_category"] == pair[1] for row in findings):
                continue
            findings.append({
                "code": "SUBJECT_TYPE_MISMATCH",
                "severity": "high",
                "title": "Предмет договора не совпадает с предметом закупки",
                "message": f"В закупочной документации указан объект «{expected['label']}», а в проекте договора — «{actual['label']}». Проверьте предмет договора и спецификацию.",
                "expected_category": expected["category"],
                "actual_category": actual["category"],
                "sources": [
                    {"role": "procurement", "label": "Извещение / конкурсная документация / техническое задание", "document": expected["document"], "excerpt": expected["excerpt"]},
                    {"role": "contract", "label": "Проект договора", "document": actual["document"], "excerpt": actual["excerpt"]},
                ],
            })
    return findings
