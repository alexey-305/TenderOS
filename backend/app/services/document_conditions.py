"""Clause-aware extraction of procurement conditions with auditable evidence.

A missing match remains unknown. Evaluation criteria are not converted into
mandatory eligibility requirements, and generic references to an advance in
anti-dumping clauses are not mistaken for an advance percentage.
"""
from __future__ import annotations

import re
from typing import Any


_NUMBER = r"(\d{1,3}(?:[.,]\d+)?)"
_DAY_WORDS = {
    "ноль": 0,
    "один": 1, "одна": 1, "одно": 1, "одного": 1, "одной": 1,
    "два": 2, "две": 2, "двух": 2,
    "три": 3, "трех": 3, "трёх": 3,
    "четыре": 4, "четырех": 4, "четырёх": 4,
    "пять": 5, "пяти": 5,
    "шесть": 6, "шести": 6,
    "семь": 7, "семи": 7,
    "восемь": 8, "восьми": 8,
    "девять": 9, "девяти": 9,
    "десять": 10, "десяти": 10,
    "одиннадцать": 11, "одиннадцати": 11,
    "двенадцать": 12, "двенадцати": 12,
    "тринадцать": 13, "тринадцати": 13,
    "четырнадцать": 14, "четырнадцати": 14,
    "пятнадцать": 15, "пятнадцати": 15,
    "шестнадцать": 16, "шестнадцати": 16,
    "семнадцать": 17, "семнадцати": 17,
    "восемнадцать": 18, "восемнадцати": 18,
    "девятнадцать": 19, "девятнадцати": 19,
    "двадцать": 20, "двадцати": 20,
    "тридцать": 30, "тридцати": 30,
    "сорок": 40, "сорока": 40,
    "пятьдесят": 50, "пятидесяти": 50,
    "шестьдесят": 60, "шестидесяти": 60,
    "семьдесят": 70, "семидесяти": 70,
    "восемьдесят": 80, "восьмидесяти": 80,
    "девяносто": 90, "девяноста": 90,
    "сто": 100, "ста": 100,
}
_DAY_TOKEN = r"(?:\d{1,3}|ноль|один|одна|одно|одного|одной|два|две|двух|три|трех|трёх|четыре|четырех|четырёх|пять|пяти|шесть|шести|семь|семи|восемь|восьми|девять|девяти|десять|десяти|одиннадцать|одиннадцати|двенадцать|двенадцати|тринадцать|тринадцати|четырнадцать|четырнадцати|пятнадцать|пятнадцати|шестнадцать|шестнадцати|семнадцать|семнадцати|восемнадцать|восемнадцати|девятнадцать|девятнадцати|двадцать|двадцати|тридцать|тридцати|сорок|сорока|пятьдесят|пятидесяти|шестьдесят|шестидесяти|семьдесят|семидесяти|восемьдесят|восьмидесяти|девяносто|девяноста|сто|ста)"


def _normalize(text: str) -> str:
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines()]
    # PDF extraction emits [PAGE:n] on a separate line. Attach it to the first
    # text line of that page so evidence quotes retain the physical page.
    for index, line in enumerate(lines[:-1]):
        if re.fullmatch(r"\[PAGE:\d+\]", line) and lines[index + 1]:
            lines[index + 1] = f"{line} {lines[index + 1]}"
            lines[index] = ""
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def _sentences(text: str) -> list[str]:
    # PDF text layers and OCR commonly wrap one sentence over several lines.
    # Join lowercase continuation lines, but keep blank lines, page starts,
    # headings and completed sentences as boundaries.
    logical_lines: list[str] = []
    current = ""
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            if current:
                logical_lines.append(current)
                current = ""
            continue
        page_start = bool(re.match(r"^\[PAGE:\d+\]", line))
        continuation = (
            bool(current)
            and not page_start
            and not re.search(r"[.!?;:]\s*$", current)
            and line[0].islower()
        )
        if continuation:
            current += " " + line
        else:
            if current:
                logical_lines.append(current)
            current = line
    if current:
        logical_lines.append(current)

    parts: list[str] = []
    for paragraph in logical_lines:
        parts.extend(
            item.strip()
            for item in re.split(r"(?<=[.!?;])\s+", paragraph)
            if item.strip()
        )
    return parts


def _evidence(sentence: str) -> str:
    page = re.search(r"\[PAGE:(\d+)\]", sentence)
    clean = re.sub(r"\[PAGE:\d+\]\s*", "", sentence).strip()[:700]
    return f"[стр. {page.group(1)}] {clean}" if page else clean


def _record(result: dict[str, Any], evidence: dict[str, str], key: str, value: Any, sentence: str) -> None:
    result[key] = value
    evidence[key] = _evidence(sentence)


def _participant_section(source: str) -> str | None:
    """Return a numbered participant-eligibility section, not a table index row."""
    lines = source.splitlines()
    heading_re = re.compile(
        r"^\s*(?:\[PAGE:\d+\]\s*)?(?P<number>\d+(?:\.\d+)*\.?)\s*"
        r"(?:требован\w*\s+к\s+участник\w*|квалификационн\w*\s+требован\w*)",
        re.I,
    )
    for index, line in enumerate(lines):
        match = heading_re.match(line)
        if not match:
            continue
        number = match.group("number").rstrip(".")
        parts = number.split(".")
        if len(parts) >= 2:
            parent = ".".join(parts[:-1])
            next_number = int(parts[-1]) + 1
            end_re = re.compile(
                rf"^\s*{re.escape(parent)}\.{next_number}\s*\.",
                re.I,
            )
            end = next(
                (pos for pos in range(index + 1, len(lines)) if end_re.match(lines[pos])),
                len(lines),
            )
        else:
            end = len(lines)
        section = "\n".join(lines[index:end]).strip()
        return section[:8000] or None

    # Fallback for unnumbered headings in other document templates.
    fallback_re = re.compile(
        r"(?:\[PAGE:\d+\]\s*)?(?:требован\w*\s+к\s+участник\w*|квалификационн\w*\s+требован\w*)",
        re.I,
    )
    for index, line in enumerate(lines):
        fallback_match = fallback_re.search(line)
        if not fallback_match:
            continue
        end = next(
            (
                pos for pos in range(index + 1, len(lines))
                if re.match(r"^\s*(?:раздел\s+[IVX]+|\d+(?:\.\d+)*\.?\s+\S)", lines[pos], re.I)
            ),
            len(lines),
        )
        section_lines = [line[fallback_match.start():], *lines[index + 1:end]]
        section = "\n".join(section_lines).strip()
        return section[:8000] or None
    return None


def _day_count(value: str) -> int | None:
    value = value.strip().casefold().replace("ё", "е")
    if value.isdigit():
        return int(value)
    return _DAY_WORDS.get(value)


def extract_document_conditions(text: str) -> dict[str, Any]:
    """Extract explicit procurement conditions and retain source evidence."""
    source = _normalize(text)
    if not source:
        return {}

    sentences = _sentences(source)
    result: dict[str, Any] = {}
    evidence: dict[str, str] = {}

    # Advance: only a percentage syntactically attached to the advance itself
    # is accepted. A clause such as "обеспечение 25%, но не менее аванса"
    # must not turn the 25% security amount into an advance percentage.
    no_advance = re.compile(
        r"(?:аванс\w*|предоплат\w*|предварительн\w*\s+оплат\w*)[^.!?;]{0,120}"
        r"(?:не предусмотр\w*|не выплачива\w*|не осуществля\w*|не предоставля\w*|отсутству\w*)"
        r"|(?:без аванс\w*|аванс\w* отсутству\w*)",
        re.I,
    )
    advance_value = re.compile(
        rf"(?:аванс\w*|предоплат\w*|предварительн\w*\s+оплат\w*)"
        rf"[^.!?;]{{0,100}}?{_NUMBER}\s*(?:%|процент\w*)",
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
            value = float(match.group(1).replace(",", "."))
            if not 0 <= value <= 100:
                continue
            lowered = sentence.casefold()
            is_ceiling = bool(re.search(r"\b(?:до|не более|не выше|максимальн\w*)\b", lowered))
            discretionary = bool(re.search(r"(?:вправе|может\s+предоставить|по решению заказчика)", lowered))
            if not is_ceiling and not discretionary:
                _record(result, evidence, "advance_percent", value, sentence)
            else:
                result["advance_condition"] = "ceiling" if is_ceiling else "discretionary"
                evidence["advance_condition"] = _evidence(sentence)
            break

    # Payment deadlines are linked only to delivery/acceptance events.
    payment_clauses = [s for s in sentences if re.search(r"(?:оплат\w*|расч[её]т\w*)", s, re.I)]
    if payment_clauses:
        result["payment_terms"] = " ".join(payment_clauses)[:2500]
        evidence["payment_terms"] = _evidence(payment_clauses[0])

    day_trigger = (
        r"(?:поставк\w*|при[её]мк\w*|при[её]мк\s+товар\w*|"
        r"подписан\w*[^.!?;]{0,50}(?:документ\w*\s+о\s+при[её]мк\w*|акт\w*|упд|"
        r"универсальн\w*\s+передаточн\w*|товарн\w*\s+накладн\w*)|"
        r"упд|универсальн\w*\s+передаточн\w*|товарн\w*\s+накладн\w*|"
        r"оказан\w* услуг\w*|выполнен\w* работ\w*)"
    )
    day_period = rf"({_DAY_TOKEN})(?:\s*\([^)]{{1,30}}\))?\s+(рабоч\w*|календарн\w*)\s+дн\w*"
    payment_period_patterns = (
        re.compile(
            rf"(?:в течение|не позднее|в срок(?: не позднее)?)\s*{day_period}"
            rf"[^.!?;]{{0,160}}?(?:после|с даты|со дня|с момента)\s*{day_trigger}",
            re.I,
        ),
        re.compile(
            rf"{day_trigger}[^.!?;]{{0,140}}?(?:в течение|не позднее|в срок(?: не позднее)?)?\s*{day_period}",
            re.I,
        ),
    )
    for sentence in payment_clauses:
        for pattern in payment_period_patterns:
            match = pattern.search(sentence)
            if not match:
                continue
            days = _day_count(match.group(1))
            if days is not None and 0 < days <= 365:
                _record(result, evidence, "payment_after_delivery_days", days, sentence)
                result["payment_days_type"] = (
                    "working" if match.group(2).casefold().startswith("рабоч") else "calendar"
                )
                evidence["payment_days_type"] = _evidence(sentence)
                break
        if "payment_after_delivery_days" in result:
            break

    # Store the actual eligibility section. Do not treat a qualification
    # scoring table elsewhere in the document as a mandatory admission rule.
    participant_section = _participant_section(source)
    if participant_section:
        result["participant_requirements"] = participant_section
        # Keep a substantive excerpt, not only the section title, so a
        # reviewer can see the first eligibility clauses behind this field.
        evidence["participant_requirements"] = _evidence(participant_section)

    negative_experience = re.compile(
        r"(?:опыт\w*[^.!?;]{0,100}(?:не требу\w*|не установлен\w*|не предъявля\w*|не нужен|не обязател\w*|не является обязательн\w*|не считается обязательн\w*)|"
        r"(?:не требу\w*|не установлен\w*|не предъявля\w*|не нужен|не обязател\w*|не является обязательн\w*|не считается обязательн\w*)[^.!?;]{0,100}опыт\w*)",
        re.I,
    )
    positive_experience = re.compile(
        r"(?:наличие|подтверждени\w*|предоставлени\w*)[^.!?;]{0,100}опыт\w*[^.!?;]{0,100}"
        r"(?:обязательн\w*|требу\w*|долж\w*)|"
        r"опыт\w*[^.!?;]{0,100}(?:обязательн\w*|требу\w*)|"
        r"(?:участник\w*|для допуска)[^.!?;]{0,80}(?:долж\w* иметь|требу\w*)[^.!?;]{0,80}опыт\w*",
        re.I,
    )
    license_term = r"(?:лицензи\w*|разрешени\w*|допуск\w*\s+СРО|членств\w*\s+в\s+СРО|свидетельств\w*\s+СРО)"
    negative_license = re.compile(
        rf"{license_term}[^.!?;]{{0,100}}(?:не требу\w*|не нужна\w*|не обязательн\w*)|"
        rf"(?:не требу\w*|не нужна\w*|не обязательн\w*)[^.!?;]{{0,100}}{license_term}",
        re.I,
    )
    positive_license = re.compile(
        rf"{license_term}[^.!?;]{{0,100}}(?:обязательн\w*|требу\w*|необходим\w*)|"
        rf"(?:обязательн\w*|требу\w*|необходим\w*)[^.!?;]{{0,100}}{license_term}|"
        rf"(?:участник\w*|для допуска)[^.!?;]{{0,80}}(?:долж\w* иметь|требу\w*)[^.!?;]{{0,80}}{license_term}",
        re.I,
    )

    requirement_sentences = _sentences(participant_section or "")
    # Explicitly mandatory/negative clauses can appear outside a numbered
    # eligibility section. Accept those, but exclude scoring language so
    # "experience earns points" never becomes "experience is mandatory".
    scoring_context = re.compile(r"(?:критери\w*\s+оценк\w*|подкритери\w*|балл\w*|рейтин\w*|оценк\w* заявк)", re.I)
    explicit_admission = [
        sentence for sentence in sentences
        if re.search(r"(?:для допуска|услови\w*\s+допуска|обязательн\w*\s+требован\w*\s+к\s+участник)", sentence, re.I)
    ]
    direct_requirement = [
        sentence for sentence in sentences
        if not scoring_context.search(sentence)
        and (
            negative_experience.search(sentence)
            or positive_experience.search(sentence)
            or negative_license.search(sentence)
            or positive_license.search(sentence)
        )
    ]
    requirement_sentences.extend(explicit_admission)
    requirement_sentences.extend(direct_requirement)

    for sentence in requirement_sentences:
        if negative_experience.search(sentence):
            _record(result, evidence, "experience_required", False, sentence)
            break
    if "experience_required" not in result:
        for sentence in requirement_sentences:
            if positive_experience.search(sentence):
                _record(result, evidence, "experience_required", True, sentence)
                break

    if "experience_required" not in result:
        # If a complete eligibility section exists and experience is mentioned
        # only as an evaluation criterion elsewhere, it is not an admission
        # requirement. Without that section, absence remains unknown.
        experience_in_eligibility = bool(
            re.search(r"опыт\w*", participant_section or "", re.I)
        )
        scored_experience = [
            sentence for sentence in sentences
            if re.search(r"опыт\w*", sentence, re.I)
            and scoring_context.search(sentence)
        ]
        if participant_section and scored_experience and not experience_in_eligibility:
            _record(result, evidence, "experience_required", False, scored_experience[0])

    for sentence in requirement_sentences:
        if negative_license.search(sentence):
            _record(result, evidence, "license_required", False, sentence)
            break
    if "license_required" not in result:
        for sentence in requirement_sentences:
            if positive_license.search(sentence):
                _record(result, evidence, "license_required", True, sentence)
                break

    # SME-only participation is a distinct, filterable eligibility condition.
    sme_only_yes = re.compile(
        r"(?:только\s+субъект\w*\s+малого\s+и\s+среднего\s+предпринимательств\w*|"
        r"только\s+субъект\w*\s+МСП|исключительно\s+субъект\w*\s+МСП)",
        re.I,
    )
    sme_only_no = re.compile(
        r"(?:участие\s+субъект\w*\s+МСП\s+не\s+ограничен\w*|"
        r"закупк\w*\s+не\s+ограничен\w*\s+для\s+субъект\w*\s+МСП)",
        re.I,
    )
    for sentence in sentences:
        if sme_only_yes.search(sentence):
            _record(result, evidence, "sme_only", True, sentence)
            result["sme_participation_mode"] = "exclusive"
            evidence["sme_participation_mode"] = _evidence(sentence)
            break
        if sme_only_no.search(sentence):
            _record(result, evidence, "sme_only", False, sentence)
            result["sme_participation_mode"] = "unrestricted"
            evidence["sme_participation_mode"] = _evidence(sentence)
            break

    no_additional = re.compile(
        r"(?:дополнительн\w*\s+требован\w*[^.!?;]{0,100}"
        r"(?:не установлен\w*|не предъявля\w*|не требу\w*|не предусмотрен\w*)|"
        r"(?:не установлен\w*|не предъявля\w*|не предусмотрен\w*)[^.!?;]{0,100}"
        r"дополнительн\w*\s+требован\w*)",
        re.I,
    )
    yes_additional = re.compile(
        r"дополнительн\w*\s+требован\w*[^.!?;]{0,120}"
        r"(?:установлен\w*|предусмотрен\w*|применя\w*)",
        re.I,
    )
    additional_sentences = list(requirement_sentences)
    additional_sentences.extend(
        sentence for sentence in sentences
        if not scoring_context.search(sentence)
        and (no_additional.search(sentence) or yes_additional.search(sentence))
    )
    for sentence in additional_sentences:
        if no_additional.search(sentence):
            _record(result, evidence, "additional_participant_requirements", False, sentence)
            break
    if "additional_participant_requirements" not in result:
        for sentence in additional_sentences:
            if yes_additional.search(sentence):
                _record(result, evidence, "additional_participant_requirements", True, sentence)
                break

    if evidence:
        result["extraction_evidence"] = evidence
    return result
