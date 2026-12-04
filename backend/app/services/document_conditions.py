"""Conservative extraction of procurement conditions with auditable text evidence.

Only explicit clauses are converted into structured values. A missing match is
unknown, never an implicit zero/False. Evidence is returned per field so a
caller can retain the exact source passage and page marker.
"""
from __future__ import annotations

import re
from typing import Any


_NUMBER = r"(\d{1,3}(?:[.,]\d+)?)"


def _normalize(text: str) -> str:
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines()]
    # PDF extraction emits [PAGE:n] on a separate line. Attach it to the first
    # text line of that page so each evidence quote keeps its page number.
    for index, line in enumerate(lines[:-1]):
        if re.fullmatch(r"\[PAGE:\d+\]", line) and lines[index + 1]:
            lines[index + 1] = f"{line} {lines[index + 1]}"
            lines[index] = ""
    # Keep paragraph/page boundaries: collapsing the entire document to one
    # line caused unrelated clauses on adjacent pages to be combined.
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def _sentences(text: str) -> list[str]:
    parts: list[str] = []
    for paragraph in re.split(r"\n+", text):
        # Semicolon clauses are separate conditions in procurement templates.
        parts.extend(
            item.strip()
            for item in re.split(r"(?<=[.!?;])\s+", paragraph)
            if item.strip()
        )
    return parts


def _evidence(sentence: str) -> str:
    page = re.search(r"\[PAGE:(\d+)\]", sentence)
    clean = re.sub(r"\[PAGE:\d+\]\s*", "", sentence).strip()
    clean = clean[:700]
    return f"[стр. {page.group(1)}] {clean}" if page else clean


def _record(result: dict[str, Any], evidence: dict[str, str], key: str, value: Any, sentence: str) -> None:
    result[key] = value
    evidence[key] = _evidence(sentence)


def extract_document_conditions(text: str) -> dict[str, Any]:
    """Extract conditions only where the document contains a clear clause."""
    source = _normalize(text)
    if not source:
        return {}

    sentences = _sentences(source)
    result: dict[str, Any] = {}
    evidence: dict[str, str] = {}

    # Advance: do not confuse a ceiling ("до 30%") or discretionary right
    # ("заказчик вправе") with a fixed advance percentage.
    no_advance = re.compile(
        r"(?:аванс\w*|предоплат\w*|авансирован\w*)[^.!?;]{0,100}"
        r"(?:не предусмотрен\w*|не выплачива\w*|не осуществля\w*|отсутству\w*)"
        r"|(?:без аванс\w*|аванс\w* отсутству\w*)",
        re.I,
    )
    advance_value = re.compile(
        rf"(?:размер\s+)?(?:аванс\w*|предоплат\w*)[^.!?;]{{0,100}}?{_NUMBER}\s*(?:%|процент\w*)"
        rf"|{_NUMBER}\s*(?:%|процент\w*)[^.!?;]{{0,80}}?(?:аванс\w*|предоплат\w*)",
        re.I,
    )
    for sentence in sentences:
        if no_advance.search(sentence):
            _record(result, evidence, "advance_percent", 0.0, sentence)
            break
    if "advance_percent" not in result:
        for sentence in sentences:
            match = advance_value.search(sentence)
            if not match:
                continue
            value = float((match.group(1) or match.group(2)).replace(",", "."))
            if not 0 <= value <= 100:
                continue
            lowered = sentence.casefold()
            is_ceiling = bool(re.search(r"\b(?:до|не более|не выше|максимальн\w*)\b", lowered))
            discretionary = bool(re.search(r"(?:вправе|может\s+предоставить|по решению заказчика)", lowered))
            # The existing scalar field means a fixed amount. Leave it unknown
            # when the clause describes only a ceiling or a discretionary right.
            if not is_ceiling and not discretionary:
                _record(result, evidence, "advance_percent", value, sentence)
            else:
                result["advance_condition"] = "ceiling" if is_ceiling else "discretionary"
                evidence["advance_condition"] = _evidence(sentence)
            break

    # Payment timing: only a period explicitly tied to delivery/acceptance is
    # mapped to payment_after_delivery_days. Invoice-only triggers stay in the
    # raw payment_terms text and do not masquerade as post-delivery periods.
    payment_clauses = [s for s in sentences if re.search(r"(?:оплат\w*|расч[её]т\w*)", s, re.I)]
    if payment_clauses:
        payment_text = " ".join(payment_clauses)[:2500]
        result["payment_terms"] = payment_text
        evidence["payment_terms"] = _evidence(payment_clauses[0])

    day_trigger = (
        r"(?:поставк\w*|при[её]мк\w*|при[её]мк\s+товар\w*|"
        r"подписан\w*[^.!?;]{0,50}(?:документ\w*\s+о\s+при[её]мк\w*|акт\w*|упд|"
        r"универсальн\w*\s+передаточн\w*|товарн\w*\s+накладн\w*)|"
        r"упд|универсальн\w*\s+передаточн\w*|товарн\w*\s+накладн\w*|"
        r"оказан\w* услуг\w*|выполнен\w* работ\w*)"
    )
    day_period = r"(\d{1,3})\s+(рабоч\w*|календарн\w*)\s+дн\w*"
    payment_period_patterns = (
        re.compile(
            rf"(?:в течение|не позднее|в срок(?: не позднее)?)\s*{day_period}"
            rf"[^.!?;]{{0,140}}?(?:после|с даты|со дня|с момента)\s*{day_trigger}",
            re.I,
        ),
        re.compile(
            rf"{day_trigger}[^.!?;]{{0,100}}?(?:в течение|не позднее|в срок(?: не позднее)?)?\s*{day_period}",
            re.I,
        ),
    )
    for sentence in payment_clauses:
        for pattern in payment_period_patterns:
            match = pattern.search(sentence)
            if not match:
                continue
            days = int(match.group(1))
            if 0 < days <= 365:
                _record(result, evidence, "payment_after_delivery_days", days, sentence)
                result["payment_days_type"] = "working" if match.group(2).casefold().startswith("рабоч") else "calendar"
                evidence["payment_days_type"] = _evidence(sentence)
                break
        if "payment_after_delivery_days" in result:
            break

    # Mandatory experience: an experience mention in scoring criteria or a
    # description of the supplier's past performance is not a participation
    # requirement. Negative wording is checked first.
    negative_experience = re.compile(
        r"(?:опыт\w*[^.!?;]{0,100}(?:не требу\w*|не установлен\w*|не предъявля\w*|не нужен|не обязател\w*|не является обязательн\w*|не считается обязательн\w*)|"
        r"(?:не требу\w*|не установлен\w*|не предъявля\w*|не нужен|не обязател\w*|не является обязательн\w*|не считается обязательн\w*)[^.!?;]{0,100}опыт\w*)",
        re.I,
    )
    positive_experience = re.compile(
        r"(?:наличие|подтверждени\w*|предоставлени\w*)[^.!?;]{0,100}опыт\w*[^.!?;]{0,100}"
        r"(?:обязательн\w*|требу\w*|долж\w*|в составе заявк\w*)|"
        r"опыт\w*[^.!?;]{0,100}(?:обязательн\w*|требу\w*|долж\w*)|"
        r"участник\w*[^.!?;]{0,80}долж\w*[^.!?;]{0,80}опыт\w*",
        re.I,
    )
    for sentence in sentences:
        if negative_experience.search(sentence):
            _record(result, evidence, "experience_required", False, sentence)
            break
    if "experience_required" not in result:
        for sentence in sentences:
            if positive_experience.search(sentence) and not re.search(r"(?:критери\w* оценк\w*|балл\w*|оценк\w*)", sentence, re.I):
                _record(result, evidence, "experience_required", True, sentence)
                break

    # Licences, permits and SRO membership are separate wording variants of
    # regulated eligibility conditions. Keep the evidence quote for review.
    license_term = r"(?:лицензи\w*|разрешени\w*|допуск\w* СРО|членств\w* в СРО|свидетельств\w* СРО)"
    negative_license = re.compile(
        rf"{license_term}[^.!?;]{{0,100}}(?:не требу\w*|не нужна\w*|не обязательн\w*|не требуется)|"
        rf"(?:не требу\w*|не нужна\w*|не обязательн\w*)[^.!?;]{{0,100}}{license_term}",
        re.I,
    )
    positive_license = re.compile(
        rf"{license_term}[^.!?;]{{0,100}}(?:обязательн\w*|требу\w*|необходим\w*)|"
        rf"(?:обязательн\w*|требу\w*|необходим\w*)[^.!?;]{{0,100}}{license_term}|"
        rf"(?:участник\w*[^.!?;]{{0,80}}долж\w*[^.!?;]{{0,80}}{license_term}|"
        rf"наличи\w*[^.!?;]{{0,80}}{license_term})",
        re.I,
    )
    for sentence in sentences:
        if negative_license.search(sentence):
            _record(result, evidence, "license_required", False, sentence)
            break
    if "license_required" not in result:
        for sentence in sentences:
            if positive_license.search(sentence):
                _record(result, evidence, "license_required", True, sentence)
                break

    # Retain the section verbatim for full-text search, but only infer the
    # boolean when the clause explicitly says additional requirements apply.
    heading = re.search(r"требован\w* к участник\w* закупк\w*", source, re.I)
    if heading:
        result["participant_requirements"] = source[heading.start():heading.start() + 4000]
        heading_line_end = source.find("\n", heading.start())
        heading_line = source[heading.start():heading_line_end if heading_line_end >= 0 else len(source)].strip()
        page_markers = list(re.finditer(r"\[PAGE:(\d+)\]", source[:heading.start()]))
        page_prefix = f"[стр. {page_markers[-1].group(1)}] " if page_markers else ""
        evidence["participant_requirements"] = page_prefix + heading_line
    no_additional = re.compile(
        r"(?:дополнительн\w* требован\w*[^.!?;]{0,100}"
        r"(?:не установлен\w*|не предъявля\w*|не требу\w*|не предусмотрен\w*)|"
        r"(?:не установлен\w*|не предъявля\w*|не предусмотрен\w*)[^.!?;]{0,100}"
        r"дополнительн\w* требован\w*)",
        re.I,
    )
    yes_additional = re.compile(
        r"(?:дополнительн\w* требован\w*[^.!?;]{0,120}(?:установлен\w*|предусмотрен\w*|применя\w*)|"
        r"част\w* 2 стать\w* 31)",
        re.I,
    )
    for sentence in sentences:
        if no_additional.search(sentence):
            _record(result, evidence, "additional_participant_requirements", False, sentence)
            break
    if "additional_participant_requirements" not in result:
        for sentence in sentences:
            if yes_additional.search(sentence):
                _record(result, evidence, "additional_participant_requirements", True, sentence)
                break

    if evidence:
        result["extraction_evidence"] = evidence
    return result
