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
    assert result["additional_participant_requirements"] is True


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
