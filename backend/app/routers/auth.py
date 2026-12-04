"""
Регистрация, вход, текущий пользователь, приглашение участников в аккаунт
(раздел 17 ТЗ). Один пользователь может входить в несколько аккаунтов
(AccountMember) — при регистрации создаётся новый аккаунт, при логине
токен выдаётся на первый (или единственный) аккаунт пользователя.

Переключение между несколькими аккаунтами одного пользователя (выбор,
на какой именно аккаунт выдать токен) — не реализовано: пока каждый
пользователь, созданный через /register, состоит ровно в одном аккаунте.
Это сознательно отложенное расширение, а не скрытое ограничение.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.deps import get_current_account_membership
from sqlalchemy.orm import selectinload

from app.models import Account, AccountMember, AccountRole, User
from app.schemas import (
    AccountMemberOut,
    AccountOut,
    AccountSettingsUpdate,
    CreateMemberRequest,
    InviteMemberRequest,
    LoginRequest,
    MeResponse,
    RegisterRequest,
    TokenResponse,
)
from app.security import create_access_token, hash_password, verify_password

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/register", response_model=TokenResponse, status_code=201)
async def register(payload: RegisterRequest, db: AsyncSession = Depends(get_db)):
    existing = await db.execute(select(User).where(User.email == payload.email))
    if existing.scalar_one_or_none() is not None:
        raise HTTPException(status_code=409, detail="Пользователь с таким email уже существует")

    user = User(email=payload.email, hashed_password=hash_password(payload.password), full_name=payload.full_name)
    account = Account(name=payload.account_name)
    db.add_all([user, account])
    await db.flush()

    membership = AccountMember(account_id=account.id, user_id=user.id, role=AccountRole.OWNER)
    db.add(membership)
    await db.commit()

    token = create_access_token(user_id=user.id, account_id=account.id)
    return TokenResponse(access_token=token, account=account)


@router.post("/login", response_model=TokenResponse)
async def login(payload: LoginRequest, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(User).where(User.email == payload.email))
    user = result.scalar_one_or_none()
    if user is None or not verify_password(payload.password, user.hashed_password):
        raise HTTPException(status_code=401, detail="Неверный email или пароль")
    if not user.is_active:
        raise HTTPException(status_code=403, detail="Пользователь деактивирован")

    membership_stmt = select(AccountMember).where(AccountMember.user_id == user.id)
    if payload.account_id is not None:
        membership_stmt = membership_stmt.where(AccountMember.account_id == payload.account_id)
    membership_result = await db.execute(membership_stmt.order_by(AccountMember.created_at))
    membership = membership_result.scalars().first()
    if membership is None:
        raise HTTPException(status_code=403, detail="Пользователь не состоит ни в одном аккаунте")

    account = await db.get(Account, membership.account_id)
    token = create_access_token(user_id=user.id, account_id=account.id)
    return TokenResponse(access_token=token, account=account)


@router.get("/me", response_model=MeResponse)
async def me(current=Depends(get_current_account_membership)):
    user, account, membership = current
    return MeResponse(user=user, account=account, role=membership.role)


@router.patch("/account-settings", response_model=AccountOut)
async def update_account_settings(
    payload: AccountSettingsUpdate,
    db: AsyncSession = Depends(get_db),
    current=Depends(get_current_account_membership),
):
    """
    Какие из трёх верхних вкладок рабочей доски (подача заявок/аукцион/
    подписание контракта) показывать — настройка на весь аккаунт, не на
    отдельного пользователя: команда работает с одной и той же доской.
    """
    _, account, membership = current
    if membership.role not in (AccountRole.OWNER, AccountRole.ADMIN):
        raise HTTPException(status_code=403, detail="Изменять настройки аккаунта могут только владелец или администратор")
    if not payload.enabled_workboard_tabs:
        raise HTTPException(status_code=422, detail="Нужно оставить включённой хотя бы одну вкладку")
    if not payload.enabled_quick_statuses:
        raise HTTPException(status_code=422, detail="Нужно оставить включённым хотя бы один статус")

    account.enabled_workboard_tabs = payload.enabled_workboard_tabs
    account.enabled_quick_statuses = payload.enabled_quick_statuses
    account.status_colors = payload.status_colors
    account.notifications_enabled = payload.notifications_enabled
    account.notification_time = payload.notification_time
    account.notification_frequency_days = payload.notification_frequency_days
    await db.commit()
    await db.refresh(account)
    return account


@router.post("/members/invite", response_model=AccountMemberOut, status_code=201)
async def invite_member(
    payload: InviteMemberRequest,
    db: AsyncSession = Depends(get_db),
    current=Depends(get_current_account_membership),
):
    """
    Приглашение существующего пользователя в текущий аккаунт. Создание
    пользователя "с нуля" по приглашению (письмо со ссылкой регистрации)
    не реализовано — это требует почтового канала уведомлений (раздел 10),
    который ещё не подключён.
    """
    _, account, membership = current
    if membership.role not in (AccountRole.OWNER, AccountRole.ADMIN):
        raise HTTPException(status_code=403, detail="Приглашать участников могут только владелец или администратор")
    if payload.role == AccountRole.OWNER or (payload.role == AccountRole.ADMIN and membership.role != AccountRole.OWNER):
        raise HTTPException(status_code=403, detail="Назначать роль владельца или администратора может только владелец аккаунта")

    user_result = await db.execute(select(User).where(User.email == payload.email))
    invited_user = user_result.scalar_one_or_none()
    if invited_user is None:
        raise HTTPException(
            status_code=404,
            detail="Пользователь с таким email ещё не зарегистрирован — сначала /api/auth/register",
        )

    existing = await db.execute(
        select(AccountMember).where(
            AccountMember.account_id == account.id, AccountMember.user_id == invited_user.id
        )
    )
    if existing.scalar_one_or_none() is not None:
        raise HTTPException(status_code=409, detail="Пользователь уже состоит в этом аккаунте")

    invited_membership = AccountMember(account_id=account.id, user_id=invited_user.id, role=payload.role)
    db.add(invited_membership)
    await db.commit()

    result = await db.execute(
        select(AccountMember)
        .where(AccountMember.id == invited_membership.id)
        .options(selectinload(AccountMember.user))
    )
    return result.scalar_one()


@router.get("/members", response_model=list[AccountMemberOut])
async def list_members(
    db: AsyncSession = Depends(get_db),
    current=Depends(get_current_account_membership),
):
    """Раздел "Пользователи" в настройках — список сотрудников аккаунта."""
    _, account, _membership = current
    stmt = (
        select(AccountMember)
        .where(AccountMember.account_id == account.id)
        .options(selectinload(AccountMember.user))
        .order_by(AccountMember.created_at)
    )
    result = await db.execute(stmt)
    return result.scalars().all()


@router.post("/members", response_model=AccountMemberOut, status_code=201)
async def create_member(
    payload: CreateMemberRequest,
    db: AsyncSession = Depends(get_db),
    current=Depends(get_current_account_membership),
):
    """
    Регистрация нового пользователя сразу с паролем, минуя приглашение
    (раздел "Пользователи" в настройках) — в отличие от /members/invite,
    создаёт пользователя "с нуля", потому что в проекте ещё нет почтовых
    уведомлений (раздел 10) для присылки ссылки регистрации.
    """
    _, account, membership = current
    if membership.role not in (AccountRole.OWNER, AccountRole.ADMIN):
        raise HTTPException(status_code=403, detail="Добавлять пользователей могут только владелец или администратор")

    if membership.role == AccountRole.ADMIN and payload.role != "member":
        raise HTTPException(status_code=403, detail="Администратор может создавать только участников с ролью «Сотрудник»")

    existing = await db.execute(select(User).where(User.email == payload.email))
    if existing.scalar_one_or_none() is not None:
        raise HTTPException(status_code=409, detail="Пользователь с таким email уже существует")

    user = User(email=payload.email, hashed_password=hash_password(payload.password), full_name=payload.full_name)
    db.add(user)
    await db.flush()

    new_member = AccountMember(account_id=account.id, user_id=user.id, role=AccountRole(payload.role))
    db.add(new_member)
    await db.commit()

    stmt = (
        select(AccountMember)
        .where(AccountMember.id == new_member.id)
        .options(selectinload(AccountMember.user))
    )
    result = await db.execute(stmt)
    return result.scalar_one()
