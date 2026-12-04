"""Консервативное извлечение структурированных условий из документации закупки.

Парсер намеренно заполняет только значения, подтверждённые явной формулировкой
в тексте документа. Отсутствие совпадения означает неизвестное значение (None),
а не нулевой аванс или отсутствие требования.
"""
from __future__ import annotations

import re
from typing import Any


_NUMBER = r"(\d{1,3}(?:[.,]\d+)?)"


def _clean(value: str) -> str:
    return re.sub(r"\s+", " ", value or "").strip()


def _first_match(patterns: tuple[str, ...], text: str) -> re.Match | None:
    for pattern in patterns:
        match = re.search(pattern, text, flags=re.IGNORECASE | re.DOTALL)
        if match:
            return match
    return None


def extract_document_conditions(text: str) -> dict[str, Any]:
    """Возвращает только надёжно распознанные значения условий закупки."""
    source = _clean(text)
    if not source:
        return {}

    result: dict[str, Any] = {}

    if re.search(
        r"(?:аванс\w*|предоплат\w*)[^.;]{0,80}(?:не предусмотрен\w*|не выплачива\w*|не установлен\w*)"
        r"|(?:без аванс\w*|аванс\w* отсутству\w*)",
        source,
        re.IGNORECASE,
    ):
        result["advance_percent"] = 0.0
    else:
        advance = _first_match((
            rf"(?:аванс(?:овый)?|предоплат\w*)[^.;]{{0,100}}?{_NUMBER}\s*(?:%|процент\w*)",
            rf"{_NUMBER}\s*(?:%|процент\w*)[^.;]{{0,60}}?(?:аванс|предоплат)",
        ), source)
        if advance:
            value = float(advance.group(1).replace(",", "."))
            if 0 <= value <= 100:
                result["advance_percent"] = value

    payment_sentence = _first_match((
        r"[^.]{0,100}(?:оплат\w*|расч[её]т\w*)[^.]{0,220}",
    ), source)
    if payment_sentence:
        result["payment_terms"] = payment_sentence.group(0).strip(" ;:")

    payment_days = _first_match((
        r"(?:в течение|не позднее)\s+(\d{1,3})\s+(рабоч\w*|календарн\w*)\s+дн\w*[^.]{0,100}(?:после|с момента|со дня)\s+(?:поставк\w*|при[её]мк\w*|подписан\w*|оказан\w*)",
        r"(?:оплат\w*|расч[её]т\w*)[^.]{0,100}(?:после|с даты|со дня|с момента)\s*"
        r"(?:поставк\w*|при[её]мк\w*|подписан\w*|оказан\w*)[^.]{0,100}?"
        r"(?:в течение|не позднее)?\s*(\d{1,3})\s+(рабоч\w*|календарн\w*)\s+дн\w*",
    ), source)
    if payment_days:
        days = int(payment_days.group(1))
        if 0 < days <= 365:
            result["payment_after_delivery_days"] = days
            result["payment_days_type"] = "working" if payment_days.group(2).startswith("рабоч") else "calendar"

    experience = _first_match((
        r"(?:наличие|подтверждени\w*)\s+(?:опыт\w*|успешн\w* опыт\w*)[^.]{0,100}(?:обязательн\w*|требу\w*)",
        r"опыт\w* исполнени\w*[^.]{0,100}(?:обязательн\w*|требу\w*)",
    ), source)
    no_experience = _first_match((
        r"(?:опыт\w*(?: исполнени\w*| работ\w*)?|наличие опыт\w*)[^.]{0,100}"
        r"(?:не требу\w*|не установлен\w*|не предъявля\w*)",
        r"(?:не требу\w*|не установлен\w*|не предъявля\w*)[^.]{0,100}"
        r"(?:опыт\w*|подтверждени\w* опыт\w*)",
    ), source)
    if no_experience:
        result["experience_required"] = False
    elif experience:
        result["experience_required"] = True

    license = _first_match((
        r"(?:наличие )?лицензи\w*[^.]{0,100}(?:обязательн\w*|требу\w*)",
        r"(?:обязательн\w*|требу\w*)[^.]{0,100}лицензи\w*",
    ), source)
    no_license = _first_match((
        r"лицензи\w*[^.]{0,100}(?:не требу\w*|не нужна\w*|не обязательн\w*)",
        r"(?:не требу\w*|не нужна\w*|не обязательн\w*)[^.]{0,100}лицензи\w*",
    ), source)
    if no_license:
        result["license_required"] = False
    elif license:
        result["license_required"] = True

    participant_heading = re.search(
        r"требован\w* к участник\w* закупк\w*",
        source,
        flags=re.IGNORECASE,
    )
    if participant_heading:
        # Храним фрагмент для полнотекстового поиска и фильтра
        # participant_requirements_contains. Это не подмена юридической
        # экспертизы: текст остаётся цитатой из документа.
        result["participant_requirements"] = source[participant_heading.start():participant_heading.start() + 1800]

    no_additional_requirements = re.search(
        r"(?:дополнительн\w* требован\w*[^.]{0,100}"
        r"(?:не установлен\w*|не предъявля\w*|не требу\w*|не предусмотрен\w*)"
        r"|(?:не установлен\w*|не предъявля\w*|не предусмотрен\w*)"
        r"[^.]{0,100}дополнительн\w* требован\w*)",
        source,
        flags=re.IGNORECASE,
    )
    has_additional_requirements = re.search(
        r"(?:дополнительн\w* требован\w* к участник\w*|част\w* 2 стать\w* 31)",
        source,
        flags=re.IGNORECASE,
    )
    if no_additional_requirements:
        result["additional_participant_requirements"] = False
    elif has_additional_requirements:
        result["additional_participant_requirements"] = True

    # Сохраняем короткие подтверждающие фрагменты для аудита распознавания.
    evidence = []
    for key, label in (
        ("advance_percent", "Аванс"),
        ("payment_after_delivery_days", "Срок оплаты"),
        ("experience_required", "Опыт"),
        ("license_required", "Лицензия"),
    ):
        if key in result:
            value = result[key]
            if key == "advance_percent":
                evidence.append(f"{label}: {value:g}%")
            elif key == "payment_after_delivery_days":
                evidence.append(f"{label}: {value} дней")
            else:
                evidence.append(f"{label}: {'требуется' if value else 'не требуется'}")
    if evidence:
        result["extraction_evidence"] = evidence
    return result
