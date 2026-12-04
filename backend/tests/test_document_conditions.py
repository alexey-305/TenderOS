from app.services.document_conditions import extract_document_conditions


def test_extract_structured_conditions_from_document_text():
    text = (
        "Размер аванса составляет 30% от цены договора. "
        "Оплата производится в течение 7 рабочих дней после подписания документа о приемке. "
        "Наличие опыта исполнения аналогичных договоров обязательно. "
        "Наличие лицензии обязательно."
    )
    result = extract_document_conditions(text)
    assert result["advance_percent"] == 30
    assert result["payment_after_delivery_days"] == 7
    assert result["payment_days_type"] == "working"
    assert result["experience_required"] is True
    assert result["license_required"] is True


def test_unknown_conditions_are_not_converted_to_zero_or_false():
    result = extract_document_conditions(
        "Поставка товара осуществляется в соответствии с техническим заданием."
    )
    assert "advance_percent" not in result
    assert "payment_after_delivery_days" not in result
    assert "experience_required" not in result
    assert "license_required" not in result


def test_explicit_no_license_requirement_is_false():
    result = extract_document_conditions("Наличие лицензии не требуется.")
    assert result["license_required"] is False


def test_extract_explicit_no_advance_and_participant_section():
    result = extract_document_conditions(
        "Аванс не предусмотрен. Требования к участникам закупки: "
        "участник должен иметь лицензию. Дополнительные требования к участникам."
    )
    assert result["advance_percent"] == 0
    assert "participant_requirements" in result
    assert "additional_participant_requirements" not in result


def test_explicit_no_experience_requirement_is_false():
    result = extract_document_conditions("Опыт исполнения аналогичных договоров не требуется.")
    assert result["experience_required"] is False


def test_explicit_absence_of_additional_requirements_is_false():
    result = extract_document_conditions("Дополнительные требования к участникам не установлены.")
    assert result["additional_participant_requirements"] is False


def test_negative_requirements_are_not_misclassified_as_positive():
    result = extract_document_conditions(
        "Не требуется наличие лицензии. "
        "Не требуется подтверждение опыта работы. "
        "Не установлены дополнительные требования к участникам закупки. "
        "Авансирование не предусмотрено."
    )
    assert result["license_required"] is False
    assert result["experience_required"] is False
    assert result["additional_participant_requirements"] is False
    assert result["advance_percent"] == 0


def test_payment_period_without_delivery_or_acceptance_trigger_is_not_mapped_to_delivery_days():
    result = extract_document_conditions(
        "Оплата производится в течение 10 календарных дней после получения счета."
    )
    assert "payment_terms" in result
    assert "payment_after_delivery_days" not in result


def test_payment_clause_acceptance_date_and_page_evidence():
    result = extract_document_conditions(
        "[PAGE:4]\\nОплата производится в течение 7 рабочих дней "
        "с даты подписания заказчиком документа о приемке."
    )
    assert result["payment_after_delivery_days"] == 7
    assert result["payment_days_type"] == "working"
    assert result["extraction_evidence"]["payment_after_delivery_days"].startswith("[стр. 4]")


def test_invoice_deadline_is_not_misclassified_as_post_delivery_payment():
    result = extract_document_conditions(
        "Оплата производится в течение 10 календарных дней после получения счета."
    )
    assert "payment_after_delivery_days" not in result


def test_advance_ceiling_is_not_reported_as_fixed_advance():
    result = extract_document_conditions(
        "Заказчик вправе предоставить аванс в размере не более 30 процентов цены договора."
    )
    assert "advance_percent" not in result
    assert result["advance_condition"] in {"ceiling", "discretionary"}


def test_exact_advance_and_discretionary_advance_are_distinguished():
    exact = extract_document_conditions("Размер аванса составляет 30 процентов цены контракта.")
    discretionary = extract_document_conditions("Заказчик вправе предоставить аванс в размере 30 процентов.")
    assert exact["advance_percent"] == 30
    assert "advance_percent" not in discretionary


def test_scoring_experience_is_not_a_mandatory_participation_requirement():
    result = extract_document_conditions(
        "Опыт исполнения аналогичных договоров является критерием оценки заявок."
    )
    assert "experience_required" not in result


def test_requirement_section_preserves_source_text_and_evidence():
    result = extract_document_conditions(
        "[PAGE:8] Требования к участникам закупки:\\n"
        "Участник должен иметь действующую лицензию на осуществление деятельности."
    )
    assert "participant_requirements" in result
    assert result["extraction_evidence"]["participant_requirements"].startswith("[стр. 8]")


def test_participant_must_have_experience_and_license():
    result = extract_document_conditions(
        "Участник закупки должен иметь опыт выполнения аналогичных работ. "
        "Участник должен иметь действующую лицензию."
    )
    assert result["experience_required"] is True
    assert result["license_required"] is True


def test_experience_not_mandatory_when_only_used_for_scoring():
    result = extract_document_conditions(
        "Опыт исполнения аналогичных договоров не является обязательным условием допуска. "
        "Опыт оценивается по критерию квалификации."
    )
    assert result["experience_required"] is False


def test_real_223_eis_document_32616584489_conditions():
    # Verbatim clauses from the uploaded 28-page competition documentation
    # of AO "Oblkommunenergo", procurement 32616584489.
    text = """
    Форма, сроки, порядок оплаты | Расчет производится по факту каждой поставки
    товара на склад Грузополучателя в течение 7 (семи) рабочих дней.

    1.3. Требования к участникам конкурса
    В закупке могут принять участие только субъекты малого и среднего предпринимательства.
    1.3.1. Участником закупки может быть любое юридическое лицо или несколько юридических лиц.
    1.3.2. К участию в конкурсе допускаются участники, соответствующие требованиям Положения
    об организации закупки и Федерального закона № 223-ФЗ.
    1.3.3. Участник закупки должен соответствовать следующим требованиям:
    1) непроведение ликвидации участника и отсутствие решения о признании банкротом;
    2) неприостановление деятельности участника;
    3) отсутствие недоимки по налогам и задолженности по обязательным платежам;
    1.3.4. Участник не должен быть включен в реестр недобросовестных поставщиков,
    предусмотренный законами № 223-ФЗ и № 44-ФЗ.
    1.3.5. Участник должен относиться к субъектам МСП.
    1.3.6. Заказчик вправе проверить соответствие участников установленным требованиям.
    1.4. Предоставление национального режима при осуществлении закупок.

    3. Квалификация участника - значимость критерия 20%.
    Подкритерий 2 – опыт аналогичных поставок за последние три года,
    максимальная оценка 30 баллов.
    Подкритерий 3 – наличие статуса официального дилера,
    максимальная оценка 40 баллов.

    9.2. Если цена договора ниже НМЦД на 25 процентов, договор заключается
    после предоставления обеспечения исполнения договора в размере 25%
    начальной цены, но не менее чем в размере аванса (если договором
    предусмотрена выплата аванса).

    Оплата по настоящему Договору производится путем перечисления денежных
    средств на расчетный счет Поставщика в течение 7 (семи) рабочих дней
    с момента поставки.
    """
    result = extract_document_conditions(text)

    assert result["payment_after_delivery_days"] == 7
    assert result["payment_days_type"] == "working"
    assert result["sme_only"] is True
    assert result["sme_participation_mode"] == "exclusive"
    assert "1.3.4." in result["participant_requirements"]
    assert "реестр недобросовестных поставщиков" in result["participant_requirements"]
    # Experience and dealer status appear only as scoring criteria, not
    # mandatory admission conditions in section 1.3.
    assert result["experience_required"] is False
    assert "experience_required" in result["extraction_evidence"]
    assert "license_required" not in result
    assert "additional_participant_requirements" not in result
    # The 25% in the anti-dumping clause is contract security, not advance.
    assert "advance_percent" not in result


def test_payment_period_accepts_digit_with_written_number_in_parentheses():
    result = extract_document_conditions(
        "Оплата производится в течение 7 (семи) рабочих дней с момента поставки."
    )
    assert result["payment_after_delivery_days"] == 7
    assert result["payment_days_type"] == "working"


def test_payment_period_accepts_spelled_out_russian_number():
    result = extract_document_conditions(
        "Оплата производится в течение семи рабочих дней с момента поставки."
    )
    assert result["payment_after_delivery_days"] == 7
    assert result["payment_days_type"] == "working"


def test_anti_dumping_security_percentage_is_not_advance_percentage():
    result = extract_document_conditions(
        "Обеспечение исполнения договора составляет 25% НМЦД, "
        "но не менее чем в размере аванса (если договором предусмотрена выплата аванса)."
    )
    assert "advance_percent" not in result


def test_payment_clause_survives_pdf_line_wrap():
    result = extract_document_conditions(
        "Расчет производится по факту каждой поставки\n"
        "товара на склад Грузополучателя в течение 7 (семи) рабочих дней."
    )
    assert result["payment_after_delivery_days"] == 7
    assert result["payment_days_type"] == "working"
