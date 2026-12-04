"""ИИ-анализ документации закупки (раздел 14 ТЗ, Этап 12)."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.deps import get_current_account_membership
from app.models import AIChatMessage, AIReport, Account, AccountMember, User
from app.schemas import AIChatMessageCreate, AIChatMessageOut, AIReportOut
from app.services.ai_analysis import (
    AIAnalysisError,
    AIServiceUnavailableError,
    continue_ai_chat,
    generate_ai_report,
)

router = APIRouter(tags=["ai"])


@router.post("/api/tenders/{tender_id}/ai-reports", response_model=AIReportOut, status_code=201)
async def create_ai_report(
    tender_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current: tuple[User, Account, AccountMember] = Depends(get_current_account_membership),
):
    try:
        report = await generate_ai_report(db, tender_id=tender_id, account_id=current[1].id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except AIAnalysisError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except AIServiceUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    await db.commit()
    return report


@router.get("/api/tenders/{tender_id}/ai-reports", response_model=list[AIReportOut])
async def list_ai_reports(
    tender_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current: tuple[User, Account, AccountMember] = Depends(get_current_account_membership),
):
    result = await db.execute(
        select(AIReport)
        .where(AIReport.tender_id == tender_id, AIReport.account_id == current[1].id)
        .order_by(AIReport.generated_at.desc())
    )
    return result.scalars().all()


@router.get("/api/ai-reports/{report_id}/messages", response_model=list[AIChatMessageOut])
async def list_ai_chat_messages(
    report_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current: tuple[User, Account, AccountMember] = Depends(get_current_account_membership),
):
    report = await db.execute(
        select(AIReport.id).where(AIReport.id == report_id, AIReport.account_id == current[1].id)
    )
    if report.scalar_one_or_none() is None:
        raise HTTPException(status_code=404, detail="Отчёт не найден")
    result = await db.execute(
        select(AIChatMessage).where(AIChatMessage.report_id == report_id).order_by(AIChatMessage.created_at)
    )
    return result.scalars().all()


@router.post("/api/ai-reports/{report_id}/messages", response_model=AIChatMessageOut, status_code=201)
async def send_ai_chat_message(
    report_id: uuid.UUID,
    payload: AIChatMessageCreate,
    db: AsyncSession = Depends(get_db),
    current: tuple[User, Account, AccountMember] = Depends(get_current_account_membership),
):
    user, _account, _membership = current
    try:
        assistant_message = await continue_ai_chat(
            db, report_id=report_id, account_id=current[1].id, user_id=user.id, content=payload.content
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except AIServiceUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    await db.commit()
    return assistant_message
