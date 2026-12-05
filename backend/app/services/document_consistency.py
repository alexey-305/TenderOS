"""Evidence-based consistency checks across procurement documents."""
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
_LABELS = {
    "tractor": "трактор", "truck": "грузовой автомобиль", "car": "автомобиль",
    "excavator": "экскаватор", "bus": "автобус",
}
_CONTRACT_HEADING = re.compile(
    r"(?im)^\s*(?:раздел\s+[IVXLC\d]+\s*[.:-]?\s*)?(?:проект\s+)?договора\b[^\n]*$"
)
_TECH_HEADING = re.compile(
    r"(?im)^\s*(?:раздел\s+[IVXLC\d]+\s*[.:-]?\s*)?техническ(?:ое|ого)\s+задан\w*[^\n]*$"
)

# Only stable, named technical parameters are compared. Free-form prose is
# deliberately excluded to avoid treating incidental numbers as specifications.
_CHARACTERISTICS = {
    "operating_mass": (r"масса\s+эксплуатационная\s*,?\s*кг", "эксплуатационная масса"),
    "engine": (r"двигатель", "двигатель"),
    "engine_model": (r"модель\s+двигателя", "модель двигателя"),
    "engine_power": (r"мощность\s+двигателя\s*,?\s*л\.?\s*с\.?", "мощность двигателя"),
    "engine_rpm": (r"номинальная\s+частота\s+вращения\s+двс", "номинальная частота вращения ДВС"),
    "cylinders": (r"число\s+цилиндров", "число цилиндров"),
    "cylinder_bore_stroke": (r"диаметр\s+цилиндра\s*/?\s*ход\s+поршня", "диаметр цилиндра / ход поршня"),
    "engine_volume": (r"рабочий\s+об[ъь]ем", "рабочий объём"),
    "transmission": (r"тип\s+коробки\s+передач", "тип коробки передач"),
    "wheel_formula": (r"колесная\s+формула", "колёсная формула"),
    "tires": (r"размер\s+шин\s+передних\s*/?\s*задних", "размер шин"),
    "dimensions": (r"габаритные\s+размеры", "габаритные размеры"),
    "wheelbase": (r"база\s+трактора", "база трактора"),
    "front_track": (r"колея\s+по\s+передним\s+колесам", "колея передних колёс"),
    "rear_track": (r"колея\s+по\s+задним\s+колесам", "колея задних колёс"),
    "ground_clearance": (r"агротехнический\s+просвет", "агротехнический просвет"),
    "turning_radius": (r"наименьший\s+радиус\s+поворота", "наименьший радиус поворота"),
    "propulsion": (r"тип\s+движителя", "тип движителя"),
    "lifting_capacity": (r"грузоподъемность(?!\s+зну)", "грузоподъёмность"),
    "rear_hitch": (r"задняя\s+гидронавеска", "задняя гидронавеска"),
    "pto": (r"\bвом\b", "ВОМ"),
    "hydraulic_tank": (r"емкость\s+бака\s+гидросистемы", "ёмкость бака гидросистемы"),
    "rear_hitch_capacity": (r"грузоподъемность\s+зну", "грузоподъёмность ЗНУ"),
    "max_mass": (r"масса\s+максимально\s+допустимая", "максимально допустимая масса"),
    "year": (r"год\s+выпуска", "год выпуска"),
    "mileage": (r"пробег\s*,?\s*км", "пробег"),
    "warranty": (r"услови[ея]\s+гарантии", "условия гарантии"),
}


def _role_from_metadata(document: dict[str, Any]) -> str | None:
    value = " ".join(
        str(document.get(key) or "")
        for key in ("document_type", "file_name", "source_description")
    ).lower()
    if any(token in value for token in ("проект договора", "проект контракта", "договор")):
        return "contract"
    if any(token in value for token in ("техническ", "описание объекта", "спецификац")):
        return "specification"
    if any(token in value for token in ("извещени", "конкурсная документация", "документация о закупке")):
        return "procurement"
    return None


def _excerpt(text: str, pattern: re.Pattern[str], before: int = 150, after: int = 180) -> str | None:
    match = pattern.search(text)
    if not match:
        return None
    start, end = max(0, match.start() - before), min(len(text), match.end() + after)
    value = re.sub(r"\s+", " ", text[start:end]).strip()
    return ("…" if start else "") + value + ("…" if end < len(text) else "")


def _categories(text: str) -> dict[str, str]:
    return {
        category: excerpt
        for category, pattern in _PRODUCT_PATTERNS
        if (excerpt := _excerpt(text, pattern))
    }


def _segments(document: dict[str, Any]) -> list[tuple[str, str, str]]:
    text = str(document.get("extracted_text") or "")
    if not text.strip():
        return []
    name = str(document.get("file_name") or "Документ")
    role = _role_from_metadata(document)
    # A combined EIS file contains the notice/technical assignment followed
    # by the draft contract. Isolate the contract to avoid cross-contamination.
    heading = _CONTRACT_HEADING.search(text)
    if heading:
        before, contract = text[:heading.start()], text[heading.start():]
        rows = [("procurement", name, before)] if before.strip() else []
        rows.append(("contract", name, contract))
        return rows
    heading = _TECH_HEADING.search(text)
    if heading and role != "contract":
        before, specification = text[:heading.start()], text[heading.start():]
        rows = [("procurement", name, before)] if before.strip() else []
        rows.append(("specification", name, specification))
        return rows
    return [(role or "procurement", name, text)]


def _quantity(text: str) -> dict[str, Any] | None:
    pattern = re.compile(
        r"\bв\s+количестве\s+(\d+)\s*(?:\([^)]{1,40}\)\s*)?(?:шт\.?|штук[аиуы]?)",
        re.I,
    )
    match = pattern.search(text)
    if not match:
        return None
    return {
        "value": int(match.group(1)),
        "excerpt": _excerpt(text, pattern, 100, 100),
    }


def _delivery_term(text: str) -> dict[str, Any] | None:
    pattern = re.compile(
        r"(?is)(?:максимальн\w*\s+)?срок\s+поставки"
        r"[\s:—–-]*(?:в\s+течение\s*)?"
        r"([_\s]*\d+|_{2,})(?:\s*\([^)]*\))?\s*рабочих\s+дней"
    )
    match = pattern.search(text)
    if not match:
        return None
    raw = match.group(1).strip()
    digits = re.search(r"\d+", raw)
    return {
        "days": int(digits.group()) if digits else None,
        "blank": digits is None,
        "excerpt": _excerpt(text, pattern, 100, 130),
    }


def _payment_term(text: str) -> dict[str, Any] | None:
    pattern = re.compile(
        r"(?is)(?:оплат\w*|расч[её]т\s+производитс\w*)"
        r"[\s\S]{0,260}?в\s+течение\s+(\d+)\s*"
        r"(?:\([^)]{1,40}\)\s*)?рабочих\s+дней"
    )
    match = pattern.search(text)
    if not match:
        return None
    start = max(0, match.start() - 70)
    end = min(len(text), match.end() + 120)
    context = text[start:end]
    tail = text[match.start():end].lower()
    if re.search(r"по\s+факту\s+(?:каждой\s+)?поставк|с\s+момента\s+поставк|после\s+поставк|с\s+даты\s+поставк", tail):
        trigger = "after_delivery"
    elif re.search(r"при[её]мк|подписан\w*\s+(?:акта|документ\w*)", tail):
        trigger = "after_acceptance"
    elif re.search(r"сч[её]т\w*", tail):
        trigger = "after_invoice"
    else:
        trigger = None
    return {
        "days": int(match.group(1)),
        "trigger": trigger,
        "excerpt": re.sub(r"\s+", " ", context).strip(),
    }


def _advance(text: str) -> dict[str, Any] | None:
    # Search only a short window after the word "аванс": anti-dumping and
    # security clauses mentioning an advance elsewhere must not be read as it.
    match = re.search(r"(?is)\bаванс\w*\b.{0,100}?(\d+(?:[,.]\d+)?)\s*%", text)
    if not match:
        return None
    return {
        "percent": float(match.group(1).replace(",", ".")),
        "excerpt": re.sub(r"\s+", " ", text[max(0, match.start()-60):match.end()+60]).strip(),
    }


def _characteristics(text: str) -> dict[str, dict[str, str]]:
    result: dict[str, dict[str, str]] = {}
    for key, (label_pattern, label) in _CHARACTERISTICS.items():
        pattern = re.compile(
            rf"(?im)^\s*{label_pattern}\s*(?:,?\s*(?:кг|л\.?\s*с\.?|мм|м|л|об/мин|км))?\s+"
            rf"([^\r\n]+?)\s*$"
        )
        match = pattern.search(text)
        if not match:
            continue
        value = re.sub(r"\s+", " ", match.group(1)).strip(" \t:;,.")
        if not value or re.fullmatch(r"[_—–-]+", value):
            continue
        # The comparison is lexical after harmless formatting normalization.
        normalized = value.lower().replace(",", ".")
        normalized = re.sub(r"^(?:не\s+менее|не\s+более|не\s+ранее|не\s+позднее)\s*", "", normalized)
        normalized = re.sub(r"\s+", "", normalized)
        result[key] = {"label": label, "value": value, "normalized": normalized,
                       "excerpt": _excerpt(text, re.compile(re.escape(match.group(0).strip()), re.I), 80, 100) or value}
    return result


def _specification_reference(text: str) -> str | None:
    pattern = re.compile(r"(?i)(?:спецификац\w*|приложени[ея]\s*№\s*1)")
    return _excerpt(text, pattern, 100, 180)



def _performance_security(text: str) -> dict[str, Any] | None:
    """Extract an explicit performance-security amount or an unfilled amount field."""
    matches = list(re.finditer(r"(?i)обеспечени[ея]\s+исполнени[яе]\s+(?:договора|контракта)", text))
    for match in matches:
        window = text[match.start(): min(len(text), match.start() + 700)]
        amount = re.search(
            r"(?is)(?:на\s+сумму|в\s+размере)\s*"
            r"([_—–\s]{3,}|\d[\d\s]*(?:[,.]\d+)?)\s*(?:руб(?:лей|ля)?\.?|%)",
            window,
        )
        if amount:
            raw = amount.group(1).strip()
            blank = not re.search(r"\d", raw)
            return {
                "blank": blank,
                "value": None if blank else re.sub(r"\s+", "", raw).replace(",", "."),
                "excerpt": re.sub(r"\s+", " ", window[: min(len(window), amount.end() + 80)]).strip(),
            }
    return None


def _bid_security(text: str) -> dict[str, Any] | None:
    """Recognize only explicit bid-security status statements."""
    pattern = re.compile(
        r"(?is)(?:требовани[ея]\s+об\s+обеспечени[ия]\s+заявк[иу]|обеспечени[ея]\s+заявк[иу])"
        r"[\s:—–-]{0,100}(не\s+установлен[оа]|не\s+требуется|установлен[оа])"
    )
    match = pattern.search(text)
    if not match:
        return None
    status = match.group(1).lower()
    return {
        "required": not status.startswith("не "),
        "excerpt": _excerpt(text, pattern, 100, 120),
    }


_CONTRACT_PLACEHOLDERS: tuple[tuple[str, str, str, re.Pattern[str]], ...] = (
    (
        "CONTRACT_PRICE_UNFILLED", "Цена договора",
        "В проекте договора оставлено незаполненным поле цены. До подписания необходимо определить цену и порядок её указания.",
        re.compile(r"(?is)(?:цена|стоимость|общая\s+сумма)\s+(?:договора|контракта)[^.\n]{0,100}?(?:_{3,}|[<\[][^>\]]{1,50}[>\]])"),
    ),
    (
        "DELIVERY_PLACE_UNFILLED", "Место поставки",
        "В проекте договора не заполнено место поставки. Необходимо определить адрес или конкретное место передачи товара.",
        re.compile(r"(?is)(?:место|адрес)\s+(?:поставки|доставки|передачи)\s*(?:товара)?\s*[:—–-]?\s*(?:_{3,}|[<\[][^>\]]{1,70}[>\]])"),
    ),
    (
        "SUPPLIER_BANK_DETAILS_UNFILLED", "Банковские реквизиты поставщика",
        "В проекте договора банковские реквизиты поставщика оставлены незаполненными. Это поле обычно заполняется по данным победителя, но должно быть определено до подписания.",
        re.compile(r"(?is)(?:расч[её]тн\w*\s+сч[её]т|р/с|БИК|корреспондентск\w*\s+сч[её]т|к/с)\s*[:№]?\s*(?:_{3,}|[<\[][^>\]]{1,70}[>\]])"),
    ),
    (
        "CONTRACT_DATE_NUMBER_UNFILLED", "Номер или дата договора",
        "В проекте договора оставлено поле номера или даты. Обычно оно заполняется при оформлении договора; проверьте заполнение итоговой версии.",
        re.compile(r"(?is)(?:договор(?:а)?\s*(?:№|номер)|дата\s+договора)\s*[:№]?\s*(?:_{3,}|[<\[][^>\]]{1,50}[>\]])"),
    ),
)


def _unfilled_contract_fields(text: str) -> list[dict[str, str]]:
    result: list[dict[str, str]] = []
    for code, label, message, pattern in _CONTRACT_PLACEHOLDERS:
        match = pattern.search(text)
        if not match:
            continue
        result.append({
            "code": code,
            "label": label,
            "message": message,
            "excerpt": _excerpt(text, pattern, 100, 140) or match.group(0),
        })
    return result


_QUALIFICATION_CHECKS: tuple[tuple[str, str, re.Pattern[str], re.Pattern[str]], ...] = (
    (
        "experience", "Опыт аналогичных договоров",
        re.compile(r"(?is)(?:опыт|исполнен\w*|выполнен\w*)[^.\n]{0,180}(?:аналогичн\w*|сопоставим\w*)[^.\n]{0,100}|(?:аналогичн\w*|сопоставим\w*)[^.\n]{0,100}(?:договор\w*|контракт\w*)"),
        re.compile(r"(?i)\b\d+\s*(?:договор|контракт|лет|года|год|руб|тыс|млн|процент|%)"),
    ),
    (
        "license", "Лицензия или разрешение",
        re.compile(r"(?is)(?:(?:наличи[ея]|предоставлени[ея]|обладать|облад[а-яё]*|иметь)[^.\n]{0,100}(?:лицензи[яиюи]|разрешени[яе]|допуск\w*)|(?:лицензи[яиюи]|разрешени[яе]|допуск\w*)[^.\n]{0,100}(?:участник|исполнитель|поставщик))"),
        re.compile(r"(?i)(?:на осуществлени[ея]|на право|в области|вид[а-яё]* работ|конкретн\w* деятельност|\b[0-9]{2}\.[0-9]{2}\.[0-9]{2})"),
    ),
    (
        "sro", "Членство в СРО",
        re.compile(r"(?is)(?:членств\w*\s+в\s+сро|состоять\s+в\s+сро|выписк\w*\s+из\s+сро)"),
        re.compile(r"(?i)(?:строительн\w*|проектн\w*|изыскательн\w*|уров\w*\s+ответственност|вид\w*\s+работ)"),
    ),
    (
        "personnel", "Квалификация персонала",
        re.compile(r"(?is)(?:(?:наличи[ея]|привлечени[ея]|штат\w*|иметь)[^.\n]{0,100}(?:специалист\w*|персонал\w*|работник\w*|сотрудник\w*)|квалифицированн\w*\s+персонал\w*)"),
        re.compile(r"(?i)(?:\b\d+\s*(?:специалист|человек|работник)|образовани\w*|квалификац\w*|стаж\s+не\s+менее|удостоверени\w*|аттестат\w*|сертификат\w*)"),
    ),
    (
        "resources", "Оборудование и материальные ресурсы",
        re.compile(r"(?is)(?:(?:наличи[ея]|обеспеченн\w*|располагать|иметь|материально-техническ\w*)[^.\n]{0,120}(?:оборудовани\w*|техник\w*|ресурс\w*|баз\w*)|материально-техническ\w*\s+баз\w*)"),
        re.compile(r"(?i)(?:перечен\w*|список|\b\d+\s*(?:единиц|шт\.?|комплект)|характеристик\w*|собственност\w*|аренд\w*)"),
    ),
)


def _qualification_requirements(text: str) -> list[dict[str, str]]:
    """Find vague participant qualification requirements without false positives.

    Each candidate is checked in its own sentence. Requirement markers are
    intentionally explicit: a passing mention of staff, a certificate or the
    substring "сро" inside "срок" is not a qualification requirement.
    """
    checks: tuple[tuple[str, str, re.Pattern[str], re.Pattern[str]], ...] = (
        (
            "experience", "Опыт аналогичных договоров",
            re.compile(r"(?:опыт|исполн\w*|выполн\w*)[^.!?;]{0,180}(?:аналогичн\w*|сопоставим\w*)|(?:аналогичн\w*|сопоставим\w*)[^.!?;]{0,100}(?:договор\w*|контракт\w*)", re.I),
            re.compile(r"\b\d+\s*(?:договор\w*|контракт\w*|лет|года|год|руб\w*|тыс\w*|млн\w*|%)|за\s+последн\w*\s+\d+\s+лет", re.I),
        ),
        (
            "license", "Лицензия или разрешение",
            re.compile(r"лицензи\w*|разрешени\w*|допуск\w*", re.I),
            re.compile(r"на\s+осуществлени\w*|на\s+право|конкретн\w*\s+вид\w*\s+деятельност\w*|вид\w*\s+работ|\b\d{2}\.\d{2}\.\d{2}\b", re.I),
        ),
        (
            "sro", "Членство в СРО",
            re.compile(r"членств\w*\s+в\s+сро|состо\w*\s+в\s+сро|выписк\w*\s+из\s+сро", re.I),
            re.compile(r"строительн\w*|проектн\w*|изыскательн\w*|уров\w*\s+ответственност\w*|вид\w*\s+работ", re.I),
        ),
        (
            "personnel", "Квалификация персонала",
            re.compile(r"(?:наличи\w*|штат\w*|обеспеч\w*|привлеч\w*|иметь|требуется)[^.!?;]{0,120}(?:специалист\w*|персонал\w*|работник\w*|сотрудник\w*)|квалифицированн\w*\s+персонал\w*", re.I),
            re.compile(r"\bне\s+менее\s+\d+|\b\d+\s*(?:специалист\w*|человек|работник\w*)|образовани\w*|квалификац\w*|стаж\w*|удостоверени\w*|аттестат\w*|сертификат\w*", re.I),
        ),
        (
            "resources", "Оборудование и материальные ресурсы",
            re.compile(r"(?:наличи\w*|располагать|располаг\w*|иметь|обеспеч\w*)[^.!?;]{0,140}(?:оборудовани\w*|техник\w*|ресурс\w*|баз\w*)|материально-техническ\w*\s+баз\w*", re.I),
            re.compile(r"\bне\s+менее\s+\d+|\b\d+\s*(?:единиц\w*|шт\.?|комплект\w*)|перечен\w*|список|характеристик\w*|собственност\w*|аренд\w*", re.I),
        ),
    )
    normalized = re.sub(r"[\r\n]+", " ", text)
    sentences = [
        re.sub(r"\s+", " ", part).strip()
        for part in re.split(r"(?<=[.!?;])\s+", normalized)
        if part.strip()
    ]
    found: list[dict[str, str]] = []
    for category, label, requirement_pattern, detail_pattern in checks:
        for sentence in sentences:
            if requirement_pattern.search(sentence) and not detail_pattern.search(sentence):
                found.append({
                    "category": category,
                    "label": label,
                    "excerpt": sentence[:1200],
                })
                break
    return found

def _finding(
    code: str,
    severity: str,
    title: str,
    message: str,
    sources: list[dict[str, str]],
    **extra: Any,
) -> dict[str, Any]:
    return {
        "code": code,
        "severity": severity,
        "title": title,
        "message": message,
        "sources": sources,
        **extra,
    }


def _source(role: str, label: str, document: str, excerpt: str | None) -> dict[str, str]:
    return {
        "role": role,
        "label": label,
        "document": document,
        "excerpt": excerpt or "Подтверждающий фрагмент не найден",
    }


def analyze_document_consistency(documents: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return only contradictions or material omissions supported by source excerpts."""
    sources: dict[str, list[dict[str, Any]]] = {
        "procurement": [], "specification": [], "contract": [],
    }
    for document in documents:
        if document.get("is_current") is False:
            continue
        for role, name, text in _segments(document):
            sources.setdefault(role, []).append({
                "document": name,
                "text": text,
                "categories": _categories(text),
                "quantity": _quantity(text),
                "delivery": _delivery_term(text),
                "payment": _payment_term(text),
                "advance": _advance(text),
                "performance_security": _performance_security(text),
                "bid_security": _bid_security(text),
                "unfilled_contract_fields": _unfilled_contract_fields(text),
                "qualification_requirements": _qualification_requirements(text),
                "characteristics": _characteristics(text),
            })

    procurement_sources = sources["procurement"] + sources["specification"]
    contract_sources = sources["contract"]
    findings: list[dict[str, Any]] = []

    # 1. Product category.
    for expected in procurement_sources:
        for actual in contract_sources:
            for expected_category, expected_excerpt in expected["categories"].items():
                for actual_category, actual_excerpt in actual["categories"].items():
                    if expected_category == actual_category:
                        continue
                    if any(
                        row["code"] == "SUBJECT_TYPE_MISMATCH"
                        and row["expected_category"] == expected_category
                        and row["actual_category"] == actual_category
                        for row in findings
                    ):
                        continue
                    findings.append(_finding(
                        "SUBJECT_TYPE_MISMATCH", "high",
                        "Предмет договора не совпадает с предметом закупки",
                        f"В закупочной документации указан объект «{_LABELS[expected_category]}», "
                        f"а в проекте договора — «{_LABELS[actual_category]}». Проверьте предмет договора и спецификацию.",
                        [
                            _source("procurement", "Извещение / конкурсная документация / техническое задание",
                                    expected["document"], expected_excerpt),
                            _source("contract", "Проект договора", actual["document"], actual_excerpt),
                        ],
                        expected_category=expected_category,
                        actual_category=actual_category,
                    ))

    # 2. Quantity.
    for expected in procurement_sources:
        if not expected["quantity"]:
            continue
        for actual in contract_sources:
            if not actual["quantity"]:
                continue
            left, right = expected["quantity"], actual["quantity"]
            if left["value"] == right["value"]:
                continue
            findings.append(_finding(
                "QUANTITY_MISMATCH", "high", "Не совпадает количество товара",
                f"В закупочной документации указано {left['value']} шт., в проекте договора — {right['value']} шт.",
                [
                    _source("procurement", "Количество в закупочной документации", expected["document"], left["excerpt"]),
                    _source("contract", "Количество в проекте договора", actual["document"], right["excerpt"]),
                ],
                expected_quantity=left["value"], actual_quantity=right["value"],
            ))
            break

    # 3. Delivery deadline: blank contract fields are material omissions;
    # a numeric contract deadline above the stated maximum is a contradiction.
    for expected in procurement_sources:
        expected_term = expected["delivery"]
        if not expected_term or expected_term["days"] is None:
            continue
        for actual in contract_sources:
            actual_term = actual["delivery"]
            if not actual_term:
                continue
            if actual_term["blank"]:
                findings.append(_finding(
                    "DELIVERY_TERM_UNFILLED", "high", "В проекте договора не заполнен срок поставки",
                    f"В информационной карте установлен максимальный срок {expected_term['days']} рабочих дней с даты заключения договора, "
                    "но в проекте договора оставлено незаполненное поле срока поставки.",
                    [
                        _source("procurement", "Срок поставки по информационной карте", expected["document"], expected_term["excerpt"]),
                        _source("contract", "Незаполненный срок поставки в проекте договора", actual["document"], actual_term["excerpt"]),
                    ],
                    maximum_delivery_days=expected_term["days"],
                ))
            elif actual_term["days"] > expected_term["days"]:
                findings.append(_finding(
                    "DELIVERY_TERM_EXCEEDS_MAXIMUM", "high", "Срок поставки превышает установленный максимум",
                    f"В закупочной документации установлен максимум {expected_term['days']} рабочих дней, "
                    f"а в проекте договора — {actual_term['days']} рабочих дней.",
                    [
                        _source("procurement", "Максимальный срок поставки", expected["document"], expected_term["excerpt"]),
                        _source("contract", "Срок поставки в проекте договора", actual["document"], actual_term["excerpt"]),
                    ],
                    maximum_delivery_days=expected_term["days"], contract_delivery_days=actual_term["days"],
                ))
            break

    # 4. Payment deadline and payment trigger. Only compare explicit conditions
    # present in both sources; absence alone is not interpreted as zero advance.
    for expected in procurement_sources:
        left = expected["payment"]
        if not left:
            continue
        for actual in contract_sources:
            right = actual["payment"]
            if not right:
                continue
            if left["days"] == right["days"] and (
                left["trigger"] is None or right["trigger"] is None or left["trigger"] == right["trigger"]
            ):
                continue
            left_trigger = {
                "after_delivery": "после поставки",
                "after_acceptance": "после приёмки",
                "after_invoice": "после выставления счёта",
            }.get(left["trigger"], "момент не определён")
            right_trigger = {
                "after_delivery": "после поставки",
                "after_acceptance": "после приёмки",
                "after_invoice": "после выставления счёта",
            }.get(right["trigger"], "момент не определён")
            findings.append(_finding(
                "PAYMENT_TERMS_MISMATCH", "high", "Не совпадают условия оплаты",
                f"В закупочной документации: {left['days']} рабочих дней ({left_trigger}); "
                f"в проекте договора: {right['days']} рабочих дней ({right_trigger}).",
                [
                    _source("procurement", "Порядок оплаты по закупочной документации", expected["document"], left["excerpt"]),
                    _source("contract", "Порядок оплаты по проекту договора", actual["document"], right["excerpt"]),
                ],
                procurement_payment_days=left["days"], contract_payment_days=right["days"],
                procurement_payment_trigger=left["trigger"], contract_payment_trigger=right["trigger"],
            ))
            break

    # Advance is compared only where both documents explicitly state a percent.
    for expected in procurement_sources:
        left = expected["advance"]
        if not left:
            continue
        for actual in contract_sources:
            right = actual["advance"]
            if right and left["percent"] != right["percent"]:
                findings.append(_finding(
                    "ADVANCE_MISMATCH", "high", "Не совпадает размер аванса",
                    f"В закупочной документации указан аванс {left['percent']:g}%, в проекте договора — {right['percent']:g}%.",
                    [
                        _source("procurement", "Аванс по закупочной документации", expected["document"], left["excerpt"]),
                        _source("contract", "Аванс по проекту договора", actual["document"], right["excerpt"]),
                    ],
                    procurement_advance_percent=left["percent"], contract_advance_percent=right["percent"],
                ))
                break


    # 5. Performance security: an explicit blank amount is not interpreted as
    # zero. It is reported only when the procurement document requires security.
    for expected in procurement_sources:
        for actual in contract_sources:
            security = actual["performance_security"]
            if not security or not security["blank"]:
                continue
            requirement_pattern = re.compile(
                r"(?is)обеспечени[ея]\s+исполнени[яе]\s+(?:договора|контракта)"
                r".{0,220}(?:осуществляетс|предоставлен|установлен|требовани[ея])"
            )
            if not requirement_pattern.search(expected["text"]):
                continue
            findings.append(_finding(
                "PERFORMANCE_SECURITY_AMOUNT_UNFILLED", "high",
                "Не заполнена сумма обеспечения исполнения договора",
                "Закупочная документация предусматривает обеспечение исполнения договора, "
                "но в проекте договора сумма обеспечения оставлена незаполненной. "
                "Размер нельзя определить из обработанного текста.",
                [
                    _source("procurement", "Требование об обеспечении исполнения договора",
                            expected["document"], _excerpt(expected["text"], requirement_pattern, 80, 140)),
                    _source("contract", "Сумма обеспечения в проекте договора",
                            actual["document"], security["excerpt"]),
                ],
            ))
            break

    # 6. Bid security status: compare only when both sides state it explicitly.
    for expected in procurement_sources:
        left = expected["bid_security"]
        if not left:
            continue
        for actual in contract_sources:
            right = actual["bid_security"]
            if right and left["required"] != right["required"]:
                findings.append(_finding(
                    "BID_SECURITY_STATUS_MISMATCH", "high",
                    "Различаются условия обеспечения заявки",
                    "Статус обеспечения заявки в закупочной документации и проекте договора различается. "
                    "Проверьте, не перенесено ли условие обеспечения заявки в договор ошибочно.",
                    [
                        _source("procurement", "Обеспечение заявки по закупочной документации",
                                expected["document"], left["excerpt"]),
                        _source("contract", "Упоминание обеспечения заявки в проекте договора",
                                actual["document"], right["excerpt"]),
                    ],
                    procurement_bid_security_required=left["required"],
                    contract_bid_security_required=right["required"],
                ))
                break


    # 7. Contract template fields. Flag only explicit placeholders next to a
    # semantic label; ordinary blanks elsewhere and winner-specific fields are
    # not treated as missing contract terms.
    for actual in contract_sources:
        for field in actual["unfilled_contract_fields"]:
            findings.append(_finding(
                field["code"], "medium",
                f"Не заполнено поле договора: {field['label'].lower()}",
                field["message"],
                [
                    _source("contract", field["label"], actual["document"], field["excerpt"]),
                ],
            ))

    # 8. Named technical parameters: compare overlapping values and report a
    # missing contract specification when the contract delegates all details
    # to an appendix but the processed contract contains no parameter values.
    for expected in procurement_sources:
        left_chars = expected["characteristics"]
        if not left_chars:
            continue
        for actual in contract_sources:
            right_chars = actual["characteristics"]
            common = set(left_chars) & set(right_chars)
            for key in sorted(common):
                left, right = left_chars[key], right_chars[key]
                if left["normalized"] == right["normalized"]:
                    continue
                findings.append(_finding(
                    "CHARACTERISTIC_MISMATCH", "medium",
                    f"Различается характеристика: {left['label']}",
                    f"В техническом задании указано «{left['value']}», в проекте договора/спецификации — «{right['value']}». "
                    "Проверьте, что условие договора не изменяет требования закупки.",
                    [
                        _source("specification", "Техническое задание", expected["document"], left["excerpt"]),
                        _source("contract", "Проект договора / спецификация", actual["document"], right["excerpt"]),
                    ],
                    characteristic=key, procurement_value=left["value"], contract_value=right["value"],
                ))
            if not right_chars and _specification_reference(actual["text"]):
                # Do not silently conclude that a separate, unprocessed file is
                # empty; phrase the diagnostic as "not found in processed text".
                names = ", ".join(item["label"] for item in list(left_chars.values())[:6])
                findings.append(_finding(
                    "CONTRACT_SPECIFICATION_NOT_FOUND", "medium",
                    "В обработанном проекте договора не найдены технические характеристики",
                    f"Техническое задание содержит характеристики товара ({names} и др.), "
                    "но в тексте проекта договора/его приложения значения этих характеристик не обнаружены. "
                    "Проверьте, заполнена ли спецификация и включена ли она в комплект документов.",
                    [
                        _source("specification", "Техническое задание", expected["document"],
                                next(iter(left_chars.values()))["excerpt"]),
                        _source("contract", "Ссылка на спецификацию в проекте договора", actual["document"],
                                _specification_reference(actual["text"])),
                    ],
                    missing_characteristics=list(left_chars.keys()),
                    missing_characteristics_count=len(left_chars),
                ))
            break

    # 9. Participant qualification requirements. Flag only requirements whose
    # measurable scope is not apparent in the extracted procurement text.
    # This is a review signal, not a conclusion that the requirement is unlawful.
    qualification_seen: set[tuple[str, str]] = set()
    for expected in procurement_sources:
        for requirement in expected["qualification_requirements"]:
            identity = (requirement["category"], expected["document"])
            if identity in qualification_seen:
                continue
            qualification_seen.add(identity)
            findings.append(_finding(
                "QUALIFICATION_REQUIREMENT_UNSPECIFIED", "medium",
                f"Требование к участнику требует уточнения: {requirement['label'].lower()}",
                f"В закупочной документации обнаружено требование по категории «{requirement['label']}», "
                "но в найденном фрагменте не выявлены измеримые критерии или конкретизация объёма требования. "
                "Проверьте полный текст документации и применимость требования к предмету закупки; "
                "само по себе это обнаружение не означает незаконность требования.",
                [
                    _source("procurement", "Требование к участникам закупки",
                            expected["document"], requirement["excerpt"]),
                ],
                qualification_category=requirement["category"],
            ))

    # Preserve stable order and remove exact duplicates produced by multiple
    # extracted sections from the same combined file.
    unique: list[dict[str, Any]] = []
    seen: set[tuple[Any, ...]] = set()
    for finding in findings:
        identity = (
            finding["code"], finding.get("expected_category"), finding.get("actual_category"),
            finding.get("qualification_category"), finding.get("characteristic"),
            finding.get("expected_quantity"), finding.get("actual_quantity"),
        )
        if identity in seen:
            continue
        seen.add(identity)
        unique.append(finding)
    return unique
