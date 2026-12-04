from app.services.document_consistency import analyze_document_consistency


def test_detects_tractor_vs_automobile_in_real_combined_competition_document():
    # Verbatim source fragments from the uploaded 28-page competition document.
    text = """
    Конкурсная документация
    ОТКРЫТЫЙ КОНКУРС НА ПОСТАВКУ ТРАКТОРА БЕЛАРУС 82.1/35 ИЛИ ЭКВИВАЛЕНТ
    ТРАКТОР БЕЛАРУС 82.1/35 ИЛИ ЭКВИВАЛЕНТ в количестве 1 (одной) штуки

    Раздел IV. Проект договора
    ДОГОВОР № _______
    1. ПРЕДМЕТ ДОГОВОРА
    1.1. Продавец обязуется передать в собственность Покупателя автомобиль
    (модель) в количестве 1 (одной) штуки (далее по тексту – «автомобиль»),
    прошедший осуществленную Продавцом предпродажную подготовку.
    1.2. Модель, комплектация, год выпуска и прочие характеристики автомобиля
    указываются в Спецификации.
    """
    findings = analyze_document_consistency([{
        "file_name": "конкурсная документация.docx",
        "document_type": "Конкурсная документация",
        "is_current": True,
        "extracted_text": text,
    }])
    assert len(findings) == 1
    finding = findings[0]
    assert finding["code"] == "SUBJECT_TYPE_MISMATCH"
    assert finding["severity"] == "high"
    assert finding["expected_category"] == "tractor"
    assert finding["actual_category"] == "car"
    assert "ТРАКТОР БЕЛАРУС 82.1/35" in finding["sources"][0]["excerpt"]
    assert "автомобиль" in finding["sources"][1]["excerpt"]


def test_does_not_flag_same_product_in_notice_and_draft_contract():
    documents = [
        {"file_name": "notice.docx", "document_type": "Извещение", "is_current": True, "extracted_text": "Поставка трактора Беларус 82.1/35."},
        {"file_name": "contract.docx", "document_type": "Проект договора", "is_current": True, "extracted_text": "Поставка трактора Беларус 82.1/35."},
    ]
    assert analyze_document_consistency(documents) == []


def test_ignores_superseded_document_versions():
    documents = [
        {"file_name": "old-contract.docx", "document_type": "Проект договора", "is_current": False, "extracted_text": "Поставка автомобиля."},
        {"file_name": "notice.docx", "document_type": "Извещение", "is_current": True, "extracted_text": "Поставка трактора."},
    ]
    assert analyze_document_consistency(documents) == []


def test_no_finding_when_contract_text_is_not_indexed():
    documents = [
        {"file_name": "notice.docx", "document_type": "Извещение", "is_current": True, "extracted_text": "Поставка трактора."},
        {"file_name": "contract.docx", "document_type": "Проект договора", "is_current": True, "extracted_text": None},
    ]
    assert analyze_document_consistency(documents) == []
