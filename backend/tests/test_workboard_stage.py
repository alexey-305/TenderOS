"""
Тесты на честное вычисление "этапа" карточки рабочей доски (раздел 11 ТЗ) —
какую из трёх верхних вкладок (подача заявок/аукцион/подписание контракта)
показывать. См. app/services/workboard.py — это чистая функция от уже
существующих полей (WorkboardStatus), не новый
хранимый статус.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app.models import SavedTender, Tender, TenderLaw, WorkboardStatus
from app.services.workboard import compute_stage


def _tender(*, submission_end_date=None) -> Tender:
    return Tender(
        registry_number=f"TEST-STAGE-{uuid.uuid4().hex[:10]}",
        title="Закупка",
        subject="Закупка",
        law=TenderLaw.FZ_44,
        submission_end_date=submission_end_date,
    )


def test_won_moves_to_contract_stage():
    future = datetime.now(timezone.utc) + timedelta(days=5)
    saved = SavedTender(status=WorkboardStatus.WON, tender=_tender(submission_end_date=future))
    assert compute_stage(saved) == "contract"


@pytest.mark.parametrize("terminal_status", [WorkboardStatus.LOST, WorkboardStatus.DECLINED])
def test_lost_and_declined_stay_off_the_three_process_stage_tabs(terminal_status):
    future = datetime.now(timezone.utc) + timedelta(days=5)
    saved = SavedTender(status=terminal_status, tender=_tender(submission_end_date=future))
    assert compute_stage(saved) is None


def test_no_deadline_and_non_terminal_status_is_applications_stage():
    saved = SavedTender(status=WorkboardStatus.REVIEW, tender=_tender(submission_end_date=None))
    assert compute_stage(saved) == "applications"


def test_submitted_moves_to_auction_immediately_after_manual_status_change():
    future = datetime.now(timezone.utc) + timedelta(days=1)
    saved = SavedTender(status=WorkboardStatus.SUBMITTED, tender=_tender(submission_end_date=future))
    assert compute_stage(saved) == "auction"


def test_past_deadline_is_auction_stage():
    past = datetime.now(timezone.utc) - timedelta(hours=1)
    saved = SavedTender(status=WorkboardStatus.SUBMITTED, tender=_tender(submission_end_date=past))
    assert compute_stage(saved) == "auction"


def test_naive_deadline_is_treated_as_utc_not_crashing():
    # Ручное создание в скриптах/тестах может оставить datetime без tzinfo —
    # раньше это упало бы на сравнении naive/aware, теперь честно трактуется как UTC.
    past_naive = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=1)
    saved = SavedTender(status=WorkboardStatus.SUBMITTED, tender=_tender(submission_end_date=past_naive))
    assert compute_stage(saved) == "auction"


@pytest.mark.parametrize(
    "preparing_status",
    [WorkboardStatus.NEW, WorkboardStatus.REVIEW, WorkboardStatus.ANALYSIS, WorkboardStatus.APPROVAL, WorkboardStatus.PREPARING_BID],
)
def test_preparing_statuses_stay_in_applications_even_after_deadline(preparing_status):
    """
    Регрессия на реальный баг (правки пользователя, 2026-11-27/28): "Если
    пользователь присваивает закупке статус «Подготовка заявки», закупка
    автоматически попадает в плашку «Подача заявок»... Сейчас все такие
    закупки ошибочно попадают в «Аукцион»." Раньше ЛЮБОЙ нетерминальный
    статус уезжал в "auction" после дедлайна — теперь только SUBMITTED
    чувствителен к дедлайну, а "ещё готовлю/согласовываю заявку" остаётся
    в "applications" независимо от того, истёк срок подачи или нет.
    """
    past = datetime.now(timezone.utc) - timedelta(days=2)
    saved = SavedTender(status=preparing_status, tender=_tender(submission_end_date=past))
    assert compute_stage(saved) == "applications"


def test_submitted_without_tender_loaded_is_auction_stage():
    # Ручная отметка «Подана» переводит карточку в «Аукцион» без зависимости от дат.
    saved = SavedTender(status=WorkboardStatus.SUBMITTED, tender=None)
    assert compute_stage(saved) == "auction"
