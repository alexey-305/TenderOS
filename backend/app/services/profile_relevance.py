"""Explainable, deterministic relevance score for saved procurement profiles."""

from __future__ import annotations

from collections.abc import Iterable
import re

from app.services.search_index import expand_search_term


_WORD = re.compile(r"[\w-]+", re.UNICODE)


def _matches_words(text: str, term: str) -> bool:
    if term in text:
        return True
    text_words = [word.casefold() for word in _WORD.findall(text)]
    term_words = [word.casefold() for word in _WORD.findall(term)]
    if not term_words:
        return False
    for wanted in term_words:
        if len(wanted) < 4:
            if wanted not in text_words:
                return False
            continue
        stem = wanted[: max(4, len(wanted) - 2)]
        if not any(word.startswith(stem) or stem.startswith(word[:4]) for word in text_words):
            return False
    return True


def _matches_profile_term(text: str, term: str) -> bool:
    return any(_matches_words(text, variant) for variant in expand_search_term(term))


def _as_terms(filters: dict) -> list[str]:
    raw = filters.get("include_terms") or filters.get("keywords") or []
    if isinstance(raw, str):
        raw = [raw]
    query = filters.get("q") or filters.get("phrase")
    values = ([query] if query else []) + list(raw)
    return list(dict.fromkeys(str(value).strip() for value in values if str(value).strip()))


def _as_list(value) -> list:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def build_profile_relevance(tenders: Iterable, filters: dict, document_matches: dict) -> dict[str, dict]:
    """Explain textual evidence and confirm configured structured conditions.

    Hard filters have already been applied by find_template_tenders. This score
    does not rescue a tender that failed a mandatory condition.
    """
    filters = filters or {}
    terms = _as_terms(filters)
    output: dict[str, dict] = {}

    for tender in tenders:
        title = " ".join((tender.title or "", tender.subject or "")).casefold()
        description = (tender.description or "").casefold()
        docs = document_matches.get(str(tender.id), [])
        doc_terms = [str(item.get("matched_term") or "").casefold() for item in docs]
        doc_snippets = [str(item.get("snippet") or "").casefold() for item in docs]
        scores: list[int] = []
        reasons: list[str] = []
        structural_count = 0

        for term in terms:
            needle = term.casefold()
            if _matches_profile_term(title, term):
                scores.append(100)
                reasons.append(f"«{term}» — название/предмет закупки")
            elif _matches_profile_term(description, term):
                scores.append(85)
                reasons.append(f"«{term}» — описание закупки")
            elif any(_matches_profile_term(value, term) for value in doc_terms + doc_snippets if value):
                scores.append(75)
                reasons.append(f"«{term}» — приложенная документация")
            else:
                # Не приписываем совпадение, если в доступном тексте нет
                # проверяемого свидетельства. Обязательные фильтры уже
                # применены find_template_tenders и этим баллом не обходятся.
                scores.append(0)
                reasons.append(f"«{term}» — совпадение не подтверждено доступным фрагментом текста")

        def confirm(condition: bool, label: str) -> None:
            nonlocal structural_count
            structural_count += 1
            scores.append(100 if condition else 0)
            reasons.append(label if condition else f"{label} — не подтверждено")

        laws = _as_list(filters.get("laws") or ([filters["law"]] if filters.get("law") else []))
        if laws:
            confirm(tender.law in laws, f"Закон: {tender.law}")

        procedure_types = _as_list(filters.get("procedure_types") or ([filters["procedure_type"]] if filters.get("procedure_type") else []))
        if procedure_types:
            confirm(tender.procedure_type in procedure_types, f"Способ закупки: {tender.procedure_type}")

        regions = _as_list(filters.get("regions") or ([filters["region"]] if filters.get("region") else []))
        if regions:
            confirm((tender.region or "") in regions, f"Регион заказчика: {tender.region}")

        delivery_regions = _as_list(filters.get("delivery_regions"))
        if delivery_regions:
            confirm((tender.delivery_region or "") in delivery_regions, f"Регион поставки: {tender.delivery_region}")

        okpd2_codes = [str(value) for value in _as_list(filters.get("okpd2_codes"))]
        if okpd2_codes:
            available_codes = [str(tender.okpd2 or "")]
            for lot in (getattr(tender, "lots", None) or []):
                if lot.okpd2:
                    available_codes.append(str(lot.okpd2))
                for item in (lot.items or []):
                    if item.get("okpd2"):
                        available_codes.append(str(item["okpd2"]))
            matched_code = next(
                (
                    code for code in available_codes
                    if any(code.startswith(prefix) for prefix in okpd2_codes)
                ),
                None,
            )
            confirm(matched_code is not None, f"ОКПД2: {matched_code or 'совпадений нет'}")

        if filters.get("min_nmck") is not None or filters.get("max_nmck") is not None:
            nmck = float(tender.nmck) if tender.nmck is not None else None
            lower_ok = filters.get("min_nmck") is None or (nmck is not None and nmck >= float(filters["min_nmck"]))
            upper_ok = filters.get("max_nmck") is None or (nmck is not None and nmck <= float(filters["max_nmck"]))
            confirm(lower_ok and upper_ok, f"НМЦК: {nmck:,.2f}" if nmck is not None else "НМЦК не определена")

        if filters.get("advance_percent_min") is not None:
            advance = float(tender.advance_percent) if tender.advance_percent is not None else None
            confirm(advance is not None and advance >= float(filters["advance_percent_min"]), f"Аванс: {advance}%" if advance is not None else "Аванс не определён")

        if filters.get("bid_security_percent_min") is not None:
            percent = float(tender.bid_security_percent) if tender.bid_security_percent is not None else None
            confirm(percent is not None and percent >= float(filters["bid_security_percent_min"]), f"Обеспечение заявки: {percent}%" if percent is not None else "Процент обеспечения заявки не определён")

        if filters.get("contract_security_percent_min") is not None:
            percent = float(tender.contract_security_percent) if tender.contract_security_percent is not None else None
            confirm(percent is not None and percent >= float(filters["contract_security_percent_min"]), f"Обеспечение контракта: {percent}%" if percent is not None else "Процент обеспечения контракта не определён")

        if filters.get("sme_only") is not None:
            confirm(tender.sme_only is bool(filters["sme_only"]), "Ограничение по СМП совпадает")
        for key, field, label in (
            ("bid_security", "bid_security_required", "Обеспечение заявки"),
            ("contract_security", "contract_security_required", "Обеспечение контракта"),
            ("independent_guarantee", "independent_guarantee_required", "Независимая гарантия"),
        ):
            mode = filters.get(key, "any")
            actual = getattr(tender, field, None)
            if mode == "has":
                confirm(actual is True, f"{label}: предусмотрено")
            elif mode == "none":
                confirm(actual is False, f"{label}: прямо не предусмотрено")
        if filters.get("sme_participation_modes"):
            modes = set(_as_list(filters["sme_participation_modes"]))
            mode = getattr(tender, "sme_participation_mode", None)
            confirm(mode in modes, f"Условия участия СМП: {mode}" if mode else "Условия участия СМП не определены")
        if filters.get("procurement_directions"):
            directions = set(_as_list(filters["procurement_directions"]))
            direction = getattr(tender, "procurement_direction", None)
            confirm(direction in directions, f"Направление закупки: {direction}" if direction else "Направление закупки не определено")

        if filters.get("national_regime"):
            required = set(str(value) for value in _as_list(filters["national_regime"]))
            actual = set(str(value) for value in _as_list(tender.national_regime))
            confirm(getattr(tender, "national_regime_known", None) is True and bool(required & actual), "Национальный режим совпадает")
        if filters.get("national_regime_none"):
            confirm(
                getattr(tender, "national_regime_known", None) is True and not tender.national_regime,
                "Национальные меры прямо не установлены" if getattr(tender, "national_regime_known", None) is True else "Наличие национальных мер не определено",
            )

        if filters.get("payment_days_type") in {"working", "calendar"}:
            actual_type = getattr(tender, "payment_days_type", None)
            confirm(
                actual_type == filters["payment_days_type"],
                "Срок оплаты: рабочие дни" if filters["payment_days_type"] == "working" else "Срок оплаты: календарные дни",
            )

        if filters.get("payment_after_delivery_days_min") is not None or filters.get("payment_after_delivery_days_max") is not None:
            days = getattr(tender, "payment_after_delivery_days", None)
            lower_ok = filters.get("payment_after_delivery_days_min") is None or (
                days is not None and days >= int(filters["payment_after_delivery_days_min"])
            )
            upper_ok = filters.get("payment_after_delivery_days_max") is None or (
                days is not None and days <= int(filters["payment_after_delivery_days_max"])
            )
            confirm(
                lower_ok and upper_ok,
                f"Срок оплаты после поставки: {days} дн." if days is not None else "Срок оплаты после поставки не определён",
            )

        for key, field, label in (
            ("experience_required", "experience_required", "Требование об опыте"),
            ("license_required", "license_required", "Требование о лицензии/допуске"),
            ("additional_participant_requirements", "additional_participant_requirements", "Дополнительные требования к участнику"),
        ):
            if key in filters and filters[key] is not None:
                actual = getattr(tender, field, None)
                expected = bool(filters[key])
                confirm(
                    actual is expected,
                    f"{label}: {'требуется' if expected else 'не требуется'}"
                    if actual is not None else f"{label}: не определено",
                )

        for key, field, label in (
            ("payment_terms_contains", "payment_terms", "Условия оплаты"),
            ("participant_requirements_contains", "participant_requirements", "Требования к участникам"),
            ("delivery_address_contains", "delivery_address", "Место поставки"),
        ):
            needle = filters.get(key)
            if needle:
                value = str(getattr(tender, field, None) or "").casefold()
                confirm(str(needle).casefold() in value, f"{label}: найдено совпадение")

        for key, field, label in (
            ("bid_security_required", "bid_security_required", "Обеспечение заявки"),
            ("contract_security_required", "contract_security_required", "Обеспечение контракта"),
            ("independent_guarantee_required", "independent_guarantee_required", "Независимая гарантия"),
        ):
            if filters.get(key) is not None:
                confirm(getattr(tender, field) is not None, f"{label}: данные есть" if getattr(tender, field) is not None else f"{label}: не определено")

        unknown_fields = []
        for field, label in (
            ("bid_security_amount", "Сумма обеспечения заявки"),
            ("contract_security_amount", "Сумма обеспечения контракта"),
            ("advance_percent", "Размер аванса"),
            ("payment_terms", "Условия оплаты"),
            ("participant_requirements", "Требования к участникам"),
            ("delivery_address", "Место поставки"),
            ("national_regime", "Национальный режим"),
            ("experience_required", "Требование к опыту"),
            ("license_required", "Требование к лицензии/допуску"),
            ("additional_participant_requirements", "Дополнительные требования к участнику"),
            ("sme_participation_mode", "Условия участия СМП"),
            ("procurement_direction", "Направление закупки"),
        ):
            value = getattr(tender, field, None)
            if value is None or value == "" or value == []:
                unknown_fields.append(label)

        score = round(sum(scores) / len(scores)) if scores else 100
        if terms and structural_count:
            basis = "textual_and_structured_evidence"
        elif terms:
            basis = "textual_evidence"
        else:
            basis = "structured_filters"
        output[str(tender.id)] = {
            "score": score,
            "reasons": list(dict.fromkeys(reasons)) or ["Все заданные структурированные фильтры выполнены"],
            "unknown_fields": unknown_fields,
            "basis": basis,
        }
    return output
