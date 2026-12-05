from types import SimpleNamespace

from app.services.profile_relevance import build_profile_relevance


def test_profile_relevance_explains_title_and_document_matches():
    tender = SimpleNamespace(
        id="tender-1",
        title="Поставка насосного оборудования",
        subject="Поставка насосов",
        description="",
    )
    result = build_profile_relevance(
        [tender],
        {"include_terms": ["насосы", "частотный преобразователь"]},
        {"tender-1": [{"matched_term": "частотный преобразователь"}]},
    )
    assert result["tender-1"]["score"] == 88
    assert "насосы" in result["tender-1"]["reasons"][0]
    assert "документация" in result["tender-1"]["reasons"][1]
    assert isinstance(result["tender-1"]["unknown_fields"], list)


def test_profile_relevance_for_structured_only_profile_is_full_match():
    tender = SimpleNamespace(id="tender-2", title="Тест", subject="Тест", description=None, law="44-ФЗ")
    result = build_profile_relevance([tender], {"laws": ["44-ФЗ"]}, {})
    assert result["tender-2"]["score"] == 100
    assert result["tender-2"]["basis"] == "structured_filters"



def test_profile_relevance_includes_structured_filter_evidence():
    tender = SimpleNamespace(
        id="tender-3",
        title="Поставка насосов",
        subject="Поставка насосов",
        description="",
        law="44-ФЗ",
        procedure_type="электронный аукцион",
        region="Саратовская область",
        delivery_region="Самарская область",
        okpd2="28.13.14.110",
        nmck=150000,
        advance_percent=30,
        bid_security_percent=1,
        contract_security_percent=5,
        sme_only=True,
        national_regime=["запрет"],
        national_regime_known=True,
        bid_security_required=True,
        contract_security_required=True,
        independent_guarantee_required=True,
        bid_security_amount=1500,
        contract_security_amount=7500,
        payment_terms="Оплата в течение 7 рабочих дней",
        participant_requirements="Опыт исполнения аналогичных договоров",
        delivery_address="Самарская область",
    )
    filters = {
        "laws": ["44-ФЗ"],
        "procedure_types": ["электронный аукцион"],
        "regions": ["Саратовская область"],
        "delivery_regions": ["Самарская область"],
        "okpd2_codes": ["28.13"],
        "min_nmck": 100000,
        "max_nmck": 200000,
        "advance_percent_min": 20,
        "bid_security_percent_min": 1,
        "contract_security_percent_min": 5,
        "sme_only": True,
        "national_regime": ["запрет"],
        "payment_terms_contains": "7 рабочих дней",
    }
    result = build_profile_relevance([tender], filters, {})["tender-3"]
    assert result["score"] == 100
    assert any("ОКПД2" in reason for reason in result["reasons"])
    assert any("Национальный режим" in reason for reason in result["reasons"])



def test_profile_relevance_does_not_claim_unverified_text_match():
    tender = SimpleNamespace(
        id="tender-unverified",
        title="Поставка офисной мебели",
        subject="Поставка столов и кресел",
        description="",
    )
    result = build_profile_relevance(
        [tender],
        {"include_terms": ["насосное оборудование"]},
        {},
    )["tender-unverified"]
    assert result["score"] == 0
    assert "не подтверждено" in result["reasons"][0]


def test_profile_relevance_explains_explicit_absence_of_security():
    tender = SimpleNamespace(
        id="tender-security-none",
        title="Поставка",
        subject="Поставка",
        description="",
        bid_security_required=False,
    )
    result = build_profile_relevance(
        [tender],
        {"bid_security": "none"},
        {},
    )["tender-security-none"]
    assert result["score"] == 100
    assert any("Обеспечение заявки: прямо не предусмотрено" in reason for reason in result["reasons"])


def test_profile_relevance_does_not_award_points_for_failed_structured_evidence():
    tender = SimpleNamespace(
        id="tender-wrong-law",
        title="Поставка насосов",
        subject="Поставка насосов",
        description="",
        law="223-ФЗ",
    )
    result = build_profile_relevance([tender], {"laws": ["44-ФЗ"]}, {})["tender-wrong-law"]

    assert result["score"] == 0
    assert any("Закон" in reason and "не подтверждено" in reason for reason in result["reasons"])
