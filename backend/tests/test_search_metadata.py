from __future__ import annotations

import uuid

import pytest

from app.models import Tender, TenderLaw, TenderLot
from app.routers.search_metadata import get_search_dictionaries


@pytest.mark.asyncio
async def test_search_dictionaries_return_regions_and_okpd2_from_loaded_tenders(db_session):
    tender = Tender(
        registry_number=f"TEST-DICT-{uuid.uuid4().hex[:8]}",
        title="Поставка насосов",
        subject="Поставка насосов",
        law=TenderLaw.FZ_44,
        region="Саратовская область",
        delivery_region="Самарская область",
    )
    db_session.add(tender)
    await db_session.flush()
    db_session.add(
        TenderLot(
            tender_id=tender.id,
            lot_number="1",
            subject="Насос центробежный",
            okpd2="28.13.14.110",
        )
    )
    await db_session.commit()

    result = await get_search_dictionaries(uuid.uuid4(), db_session)
    assert "Саратовская область" in result["regions"]
    assert "Самарская область" in result["regions"]
    assert any(item["code"] == "28.13.14.110" for item in result["okpd2"])


@pytest.mark.asyncio
async def test_okpd2_directory_supports_search_and_hierarchy(db_session):
    from app.models import Okpd2Code
    from app.routers.search_metadata import search_okpd2_codes

    db_session.add_all([
        Okpd2Code(code="01", name="Продукция сельского хозяйства", parent_code=None,
                  level=1, is_group=True, source_version="test"),
        Okpd2Code(code="01.11", name="Зерновые культуры", parent_code="01",
                  level=2, is_group=True, source_version="test"),
        Okpd2Code(code="01.11.1", name="Пшеница", parent_code="01.11",
                  level=3, is_group=False, source_version="test"),
    ])
    await db_session.commit()

    found = await search_okpd2_codes(uuid.uuid4(), db_session, q="пшеница", parent_code=None, limit=10)
    assert found["loaded"] is True
    assert found["items"][0]["code"] == "01.11.1"
    assert found["source_version"] == "test"

    children = await search_okpd2_codes(uuid.uuid4(), db_session, q=None, parent_code="01", limit=10)
    assert [item["code"] for item in children["items"]] == ["01.11"]
    assert children["items"][0]["has_children"] is True
