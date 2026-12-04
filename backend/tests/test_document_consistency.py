from app.services.document_consistency import analyze_document_consistency


def test_detects_tractor_vs_automobile_in_real_combined_competition_document():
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
    указываются в Спецификации (Приложение №1) к Договору.
    """
    findings = analyze_document_consistency([{
        "file_name": "конкурсная документация.docx",
        "document_type": "Конкурсная документация",
        "is_current": True,
        "extracted_text": text,
    }])
    mismatch = next(row for row in findings if row["code"] == "SUBJECT_TYPE_MISMATCH")
    assert mismatch["expected_category"] == "tractor"
    assert mismatch["actual_category"] == "car"
    assert "ТРАКТОР БЕЛАРУС 82.1/35" in mismatch["sources"][0]["excerpt"]
    assert "автомобиль" in mismatch["sources"][1]["excerpt"]
    assert not any(row["code"] == "QUANTITY_MISMATCH" for row in findings)


def test_real_document_flags_blank_delivery_term_and_missing_specification():
    text = """
    Конкурсная документация
    Информационная карта конкурса
    Срок поставки (рабочие дни)
    Максимальный срок поставки 20 (двадцать) рабочих дней с момента заключения договора.
    Форма, сроки, порядок оплаты
    Расчет производится по факту каждой поставки товара на склад Грузополучателя
    в течение 7 (семи) рабочих дней.

    Раздел III. Техническое задание
    ТРАКТОР БЕЛАРУС 82.1/35 ИЛИ ЭКВИВАЛЕНТ в количестве 1 (одной) штуки
    Масса эксплуатационная, кг                   Не более 4 000
    Двигатель                                    Дизель
    Модель двигателя                             ММЗ, Д-243 или эквивалент
    Мощность двигателя, л.с.                     Не менее 59,6 (81,03)
    Год выпуска                                  Не менее 2026
    Условии гарантии                             Не менее 12 мес. или 1000 м/ч

    Раздел IV. Проект договора
    ДОГОВОР № _______
    1.1. Поставка автомобиль (модель) в количестве 1 (одной) штуки.
    1.2. Характеристики указываются в Спецификации (Приложение №1).
    2.3. Оплата по настоящему Договору производится путем перечисления денежных
    средств на расчетный счет Поставщика в течение 7 (семи) рабочих дней с момента поставки.
    3.2. Срок поставки - в течение ______ (_______) рабочих дней с момента заключения договора.
    Приложение № 1 к Договору
    Спецификация № 1 от ________________
    """
    findings = analyze_document_consistency([{
        "file_name": "конкурсная документация.docx",
        "document_type": "Конкурсная документация",
        "is_current": True,
        "extracted_text": text,
    }])
    codes = {row["code"] for row in findings}
    assert "DELIVERY_TERM_UNFILLED" in codes
    assert "CONTRACT_SPECIFICATION_NOT_FOUND" in codes
    assert "PAYMENT_TERMS_MISMATCH" not in codes
    assert "QUANTITY_MISMATCH" not in codes


def test_detects_quantity_delivery_payment_and_characteristic_mismatches():
    documents = [
        {
            "file_name": "notice.docx",
            "document_type": "Извещение",
            "is_current": True,
            "extracted_text": """
                Поставка трактора в количестве 2 (двух) штук.
                Максимальный срок поставки 20 рабочих дней с момента заключения договора.
                Форма, сроки, порядок оплаты: расчет производится в течение 7 рабочих дней после поставки.
                Раздел III. Техническое задание
                Мощность двигателя, л.с. Не менее 60
            """,
        },
        {
            "file_name": "contract.docx",
            "document_type": "Проект договора",
            "is_current": True,
            "extracted_text": """
                Проект договора
                Поставка трактора в количестве 1 (одной) штуки.
                2. Оплата производится в течение 10 рабочих дней после приемки товара.
                3. Срок поставки в течение 25 рабочих дней с момента заключения договора.
                Спецификация
                Мощность двигателя, л.с. 55
            """,
        },
    ]
    findings = analyze_document_consistency(documents)
    codes = {row["code"] for row in findings}
    assert "QUANTITY_MISMATCH" in codes
    assert "DELIVERY_TERM_EXCEEDS_MAXIMUM" in codes
    assert "PAYMENT_TERMS_MISMATCH" in codes
    assert "CHARACTERISTIC_MISMATCH" in codes


def test_does_not_flag_matching_quantity_delivery_payment_and_characteristics():
    documents = [
        {
            "file_name": "notice.docx",
            "document_type": "Извещение",
            "is_current": True,
            "extracted_text": """
                Поставка трактора в количестве 1 (одной) штуки.
                Максимальный срок поставки 20 рабочих дней с момента заключения договора.
                Форма, сроки, порядок оплаты: расчет производится в течение 7 рабочих дней после поставки.
                Раздел III. Техническое задание
                Мощность двигателя, л.с. Не менее 60
            """,
        },
        {
            "file_name": "contract.docx",
            "document_type": "Проект договора",
            "is_current": True,
            "extracted_text": """
                Проект договора
                Поставка трактора в количестве 1 (одной) штуки.
                Оплата производится в течение 7 рабочих дней после поставки товара.
                Срок поставки в течение 15 рабочих дней с момента заключения договора.
                Спецификация
                Мощность двигателя, л.с. 60
            """,
        },
    ]
    assert analyze_document_consistency(documents) == []


def test_ignores_superseded_documents_and_unknown_values():
    documents = [
        {
            "file_name": "old-contract.docx",
            "document_type": "Проект договора",
            "is_current": False,
            "extracted_text": "Поставка автомобиля в количестве 5 штук.",
        },
        {
            "file_name": "notice.docx",
            "document_type": "Извещение",
            "is_current": True,
            "extracted_text": "Поставка трактора.",
        },
        {
            "file_name": "contract.docx",
            "document_type": "Проект договора",
            "is_current": True,
            "extracted_text": None,
        },
    ]
    assert analyze_document_consistency(documents) == []


def test_detects_unfilled_performance_security_amount_from_real_procurement_wording():
    documents = [{
        "file_name": "competition.docx",
        "document_type": "Конкурсная документация",
        "is_current": True,
        "extracted_text": """
            Информационная карта конкурса
            Требование об обеспечении заявки | Не установлено.
            Требование об обеспечении исполнения договора |
            Обеспечение исполнения договора осуществляется в соответствии с разделом 10
            настоящей конкурсной документации.
            Раздел IV. Проект договора
            9. ОБЕСПЕЧЕНИЕ ИСПОЛНЕНИЯ ДОГОВОРА
            9.1. Поставщик предоставляет Покупателю обеспечение исполнения договора
            на сумму ___________ рублей.
            9.2. Исполнение договора может обеспечиваться независимой гарантией
            или внесением денежных средств.
        """,
    }]
    findings = analyze_document_consistency(documents)
    row = next(item for item in findings if item["code"] == "PERFORMANCE_SECURITY_AMOUNT_UNFILLED")
    assert row["severity"] == "high"
    assert "___________ рублей" in row["sources"][1]["excerpt"]
    assert not any(item["code"] == "BID_SECURITY_STATUS_MISMATCH" for item in findings)


def test_detects_explicit_bid_security_status_conflict_only_when_both_sides_state_it():
    documents = [
        {
            "file_name": "notice.docx",
            "document_type": "Извещение",
            "is_current": True,
            "extracted_text": "Требование об обеспечении заявки: не установлено.",
        },
        {
            "file_name": "contract.docx",
            "document_type": "Проект договора",
            "is_current": True,
            "extracted_text": "Проект договора. Обеспечение заявки установлено.",
        },
    ]
    findings = analyze_document_consistency(documents)
    assert any(item["code"] == "BID_SECURITY_STATUS_MISMATCH" for item in findings)


def test_does_not_infer_security_requirement_or_amount_from_unrelated_mentions():
    documents = [
        {
            "file_name": "notice.docx",
            "document_type": "Извещение",
            "is_current": True,
            "extracted_text": "Участник предоставляет обеспечение заявки в случаях, если оно установлено.",
        },
        {
            "file_name": "contract.docx",
            "document_type": "Проект договора",
            "is_current": True,
            "extracted_text": "Договор. Поставщик несет ответственность за исполнение обязательств.",
        },
    ]
    assert analyze_document_consistency(documents) == []


def test_detects_unfilled_contract_price_delivery_place_and_bank_details():
    documents = [{
        "file_name": "contract.docx",
        "document_type": "Проект договора",
        "is_current": True,
        "extracted_text": """
            Проект договора
            2. Цена договора составляет __________ рублей.
            3. Место поставки товара: ____________________.
            4. Оплата производится на расчетный счет Поставщика.
            Банковские реквизиты: р/с __________________, БИК _________.
            ДОГОВОР № ______ от «___» __________ 20__ г.
        """,
    }]
    findings = analyze_document_consistency(documents)
    codes = {row["code"] for row in findings}
    assert "CONTRACT_PRICE_UNFILLED" in codes
    assert "DELIVERY_PLACE_UNFILLED" in codes
    assert "SUPPLIER_BANK_DETAILS_UNFILLED" in codes
    assert "CONTRACT_DATE_NUMBER_UNFILLED" in codes


def test_does_not_flag_filled_contract_fields_or_unrelated_underscores():
    documents = [{
        "file_name": "contract.docx",
        "document_type": "Проект договора",
        "is_current": True,
        "extracted_text": """
            Проект договора
            Цена договора составляет 1 250 000 рублей.
            Место поставки товара: склад Покупателя по адресу г. Саратов, ул. Примерная, 1.
            Расчетный счет 40702810000000000001, БИК 046311001.
            Договор № 15 от 01.12.2026.
            Подпись __________________
        """,
    }]
    assert analyze_document_consistency(documents) == []


def test_does_not_treat_award_specific_supplier_details_as_missing_price_or_place():
    documents = [{
        "file_name": "contract.docx",
        "document_type": "Проект договора",
        "is_current": True,
        "extracted_text": """
            Проект договора
            Поставщик определяется по результатам закупки.
            Цена договора определяется по итогам закупки.
            Место поставки товара: склад Покупателя по адресу г. Саратов.
        """,
    }]
    codes = {row["code"] for row in analyze_document_consistency(documents)}
    assert "CONTRACT_PRICE_UNFILLED" not in codes
    assert "DELIVERY_PLACE_UNFILLED" not in codes


def test_flags_vague_participant_qualification_requirements_with_evidence():
    documents = [{
        "file_name": "notice.docx",
        "document_type": "Извещение",
        "is_current": True,
        "extracted_text": """
            Требования к участникам закупки:
            Участник должен иметь опыт аналогичных договоров.
            Участник должен иметь лицензию.
            Требуется наличие квалифицированного персонала.
            Участник должен располагать материально-технической базой.
        """,
    }]
    findings = analyze_document_consistency(documents)
    rows = [item for item in findings if item["code"] == "QUALIFICATION_REQUIREMENT_UNSPECIFIED"]
    categories = {item["qualification_category"] for item in rows}
    assert {"experience", "license", "personnel", "resources"} <= categories
    assert all(item["sources"][0]["excerpt"] for item in rows)
    assert all("не означает незаконность" in item["message"] for item in rows)


def test_does_not_flag_qualification_requirements_with_measurable_details():
    documents = [{
        "file_name": "notice.docx",
        "document_type": "Извещение",
        "is_current": True,
        "extracted_text": """
            Участник должен подтвердить опыт исполнения не менее 3 аналогичных договоров
            за последние 5 лет на общую сумму не менее 10 млн рублей.
            Участник предоставляет лицензию на осуществление конкретного вида деятельности.
            В штате должны быть не менее 2 специалистов с профильным образованием
            и стажем не менее 3 лет.
            Наличие не менее 4 единиц техники подтверждается документами о собственности или аренде.
            Членство в СРО в области строительства с уровнем ответственности не ниже второго.
        """,
    }]
    assert not any(
        item["code"] == "QUALIFICATION_REQUIREMENT_UNSPECIFIED"
        for item in analyze_document_consistency(documents)
    )


def test_does_not_infer_qualification_requirements_from_incidental_mentions():
    documents = [{
        "file_name": "notice.docx",
        "document_type": "Извещение",
        "is_current": True,
        "extracted_text": """
            Предмет закупки: поставка оборудования.
            Поставщик передает паспорт и сертификат качества на товар.
            Заказчик вправе проверить квалификацию работников при приемке.
        """,
    }]
    assert not any(
        item["code"] == "QUALIFICATION_REQUIREMENT_UNSPECIFIED"
        for item in analyze_document_consistency(documents)
    )
