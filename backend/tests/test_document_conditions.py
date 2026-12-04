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
