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
