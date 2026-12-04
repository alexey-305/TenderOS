from app.connectors.eis import _classify_procurement_category


def test_classifies_explicit_goods_wording():
    assert _classify_procurement_category("Поставка насосного оборудования") == "goods"


def test_classifies_explicit_work_wording():
    assert _classify_procurement_category("Выполнение работ по капитальному ремонту кровли") == "work"


def test_classifies_explicit_service_wording():
    assert _classify_procurement_category("Оказание услуг по техническому обслуживанию") == "service"


def test_keeps_mixed_or_ambiguous_wording_unknown():
    assert _classify_procurement_category("Поставка оборудования и монтаж") is None
    assert _classify_procurement_category("Комплексное сопровождение деятельности") is None
    assert _classify_procurement_category(None) is None



def test_classifies_procurement_direction_conservatively():
    from app.connectors.eis import _classify_procurement_direction

    assert _classify_procurement_direction("Поставка насосного оборудования") == "equipment"
    assert _classify_procurement_direction("Поставка строительных материалов") == "materials"
    assert _classify_procurement_direction("Выполнение работ по монтажу системы вентиляции") == "construction"
    assert _classify_procurement_direction("Оказание услуг по техническому обслуживанию") == "services"
    assert _classify_procurement_direction("Комплексное сопровождение деятельности") is None
