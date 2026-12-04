"""
Реальные тесты auth + изоляции данных между аккаунтами (раздел 17 ТЗ) —
через настоящий HTTP-клиент (httpx.ASGITransport) поверх живого FastAPI-
приложения и настоящего Postgres. Транзакция каждого теста откатывается.
"""

import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.main import app
from app.database import get_db
from app.models import Tender, TenderLaw


async def _register(client: AsyncClient, *, email: str, account_name: str) -> dict:
    resp = await client.post(
        "/api/auth/register",
        json={"email": email, "password": "correct horse battery staple", "account_name": account_name},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


@pytest.fixture
async def client(db_session: AsyncSession):
    async def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac
    app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_register_then_login(client: AsyncClient):
    reg = await _register(client, email=f"alex-{uuid.uuid4()}@example.com", account_name="Моя компания")
    assert reg["access_token"]
    assert reg["account"]["name"] == "Моя компания"


@pytest.mark.asyncio
async def test_login_rejects_wrong_password(client: AsyncClient):
    email = f"alex-{uuid.uuid4()}@example.com"
    await _register(client, email=email, account_name="Моя компания")

    resp = await client.post("/api/auth/login", json={"email": email, "password": "wrong"})
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_me_requires_token(client: AsyncClient):
    resp = await client.get("/api/auth/me")
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_saved_tenders_are_isolated_between_accounts(client: AsyncClient, db_session: AsyncSession):
    tender = Tender(
        registry_number=f"TEST-{uuid.uuid4()}",
        title="Тестовая закупка",
        subject="Тестовая закупка",
        law=TenderLaw.FZ_44,
    )
    db_session.add(tender)
    await db_session.flush()

    reg_a = await _register(client, email=f"a-{uuid.uuid4()}@example.com", account_name="Аккаунт А")
    reg_b = await _register(client, email=f"b-{uuid.uuid4()}@example.com", account_name="Аккаунт Б")

    headers_a = {"Authorization": f"Bearer {reg_a['access_token']}"}
    headers_b = {"Authorization": f"Bearer {reg_b['access_token']}"}

    add_resp = await client.post(
        "/api/saved-tenders", json={"tender_id": str(tender.id)}, headers=headers_a
    )
    assert add_resp.status_code == 201
    saved_id = add_resp.json()["id"]

    # Аккаунт Б не должен видеть карточку аккаунта А...
    list_b = await client.get("/api/saved-tenders", headers=headers_b)
    assert list_b.json() == []

    # ...и не должен иметь возможность её изменить, зная только id.
    patch_b = await client.patch(
        f"/api/saved-tenders/{saved_id}", json={"is_hidden": True}, headers=headers_b
    )
    assert patch_b.status_code == 404

    # Аккаунт А по-прежнему видит свою карточку.
    list_a = await client.get("/api/saved-tenders", headers=headers_a)
    assert len(list_a.json()) == 1


@pytest.mark.asyncio
async def test_invite_requires_owner_or_admin_role(client: AsyncClient):
    reg_a = await _register(client, email=f"owner-{uuid.uuid4()}@example.com", account_name="Компания А")
    email_b = f"member-{uuid.uuid4()}@example.com"
    await _register(client, email=email_b, account_name="Компания Б")

    headers_a = {"Authorization": f"Bearer {reg_a['access_token']}"}
    resp = await client.post("/api/auth/members/invite", json={"email": email_b}, headers=headers_a)
    assert resp.status_code == 201

    assert resp.json()["role"] == "member"
    assert resp.json()["user"]["email"] == email_b
    assert "access_token" not in resp.json()

    # Приглашённый пользователь сам выбирает аккаунт при входе; токен ему
    # не передаётся администратору, который создал приглашение.
    login = await client.post("/api/auth/login", json={
        "email": email_b,
        "password": "correct horse battery staple",
        "account_id": reg_a["account"]["id"],
    })
    assert login.status_code == 200
    me = await client.get("/api/auth/me", headers={"Authorization": f"Bearer {login.json()['access_token']}"})
    assert me.json()["role"] == "member"


@pytest.mark.asyncio
async def test_owner_can_create_member_with_password_directly(client: AsyncClient):
    reg = await _register(client, email=f"owner2-{uuid.uuid4()}@example.com", account_name="Компания")
    headers = {"Authorization": f"Bearer {reg['access_token']}"}
    new_email = f"newhire-{uuid.uuid4()}@example.com"

    resp = await client.post(
        "/api/auth/members",
        json={"email": new_email, "password": "a very good password", "full_name": "Новый сотрудник", "role": "member"},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["user"]["email"] == new_email
    assert resp.json()["role"] == "member"

    # Список участников аккаунта — владелец + новый сотрудник.
    members = await client.get("/api/auth/members", headers=headers)
    assert members.status_code == 200
    assert len(members.json()) == 2

    # Новый сотрудник может сразу залогиниться тем же паролем.
    login = await client.post("/api/auth/login", json={"email": new_email, "password": "a very good password"})
    assert login.status_code == 200


@pytest.mark.asyncio
async def test_create_member_rejects_duplicate_email(client: AsyncClient):
    reg = await _register(client, email=f"owner3-{uuid.uuid4()}@example.com", account_name="Компания")
    headers = {"Authorization": f"Bearer {reg['access_token']}"}

    new_email = f"dup-{uuid.uuid4()}@example.com"
    first = await client.post(
        "/api/auth/members", json={"email": new_email, "password": "a very good password"}, headers=headers
    )
    assert first.status_code == 201

    second = await client.post(
        "/api/auth/members", json={"email": new_email, "password": "another password"}, headers=headers
    )
    assert second.status_code == 409


@pytest.mark.asyncio
async def test_create_member_requires_owner_or_admin_role(client: AsyncClient):
    reg_a = await _register(client, email=f"owner4-{uuid.uuid4()}@example.com", account_name="Компания А")
    email_b = f"member4-{uuid.uuid4()}@example.com"
    await _register(client, email=email_b, account_name="Компания Б")
    invite = await client.post(
        "/api/auth/members/invite", json={"email": email_b}, headers={"Authorization": f"Bearer {reg_a['access_token']}"}
    )
    member_login = await client.post("/api/auth/login", json={
        "email": email_b,
        "password": "correct horse battery staple",
        "account_id": reg_a["account"]["id"],
    })
    member_headers = {"Authorization": f"Bearer {member_login.json()['access_token']}"}

    resp = await client.post(
        "/api/auth/members",
        json={"email": f"blocked-{uuid.uuid4()}@example.com", "password": "a very good password"},
        headers=member_headers,
    )
    assert resp.status_code == 403


@pytest.mark.asyncio
async def test_account_settings_requires_admin_role(client: AsyncClient):
    owner = await _register(client, email=f"settings-owner-{uuid.uuid4()}@example.com", account_name="Компания")
    member_email = f"settings-member-{uuid.uuid4()}@example.com"
    await _register(client, email=member_email, account_name="Другая компания")
    await client.post(
        "/api/auth/members/invite",
        json={"email": member_email},
        headers={"Authorization": f"Bearer {owner['access_token']}"},
    )
    login = await client.post("/api/auth/login", json={
        "email": member_email,
        "password": "correct horse battery staple",
        "account_id": owner["account"]["id"],
    })
    response = await client.patch(
        "/api/auth/account-settings",
        json=_FULL_SETTINGS_PAYLOAD,
        headers={"Authorization": f"Bearer {login.json()['access_token']}"},
    )
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_account_settings_defaults_to_all_three_tabs_and_can_be_narrowed(client: AsyncClient):
    reg = await _register(client, email=f"tabs-{uuid.uuid4()}@example.com", account_name="Компания")
    headers = {"Authorization": f"Bearer {reg['access_token']}"}

    me = await client.get("/api/auth/me", headers=headers)
    assert set(me.json()["account"]["enabled_workboard_tabs"]) == {"applications", "auction", "contract"}
    assert len(me.json()["account"]["enabled_quick_statuses"]) == 7
    assert "new" not in me.json()["account"]["enabled_quick_statuses"]
    assert "review" not in me.json()["account"]["enabled_quick_statuses"]
    assert me.json()["account"]["status_colors"]["won"] == "#22c55e"

    resp = await client.patch(
        "/api/auth/account-settings",
        json={
            "enabled_workboard_tabs": ["applications", "contract"],
            "enabled_quick_statuses": ["analysis", "won"],
            "status_colors": {"analysis": "#111111", "won": "#22c55e"},
        },
        headers=headers,
    )
    assert resp.status_code == 200
    assert resp.json()["enabled_workboard_tabs"] == ["applications", "contract"]
    assert resp.json()["enabled_quick_statuses"] == ["analysis", "won"]
    assert resp.json()["status_colors"] == {"analysis": "#111111", "won": "#22c55e"}

    me_again = await client.get("/api/auth/me", headers=headers)
    assert me_again.json()["account"]["enabled_workboard_tabs"] == ["applications", "contract"]


_FULL_SETTINGS_PAYLOAD = {
    "enabled_workboard_tabs": ["applications", "auction", "contract"],
    "enabled_quick_statuses": ["analysis", "won"],
    "status_colors": {"analysis": "#111111", "won": "#22c55e"},
}


@pytest.mark.asyncio
async def test_account_settings_persists_notification_fields(client: AsyncClient):
    """
    Email-уведомления (правки пользователя, раздел 3): включение/отключение,
    время отправки, периодичность — настройка на весь аккаунт, по аналогии с
    остальными полями этого эндпоинта.
    """
    reg = await _register(client, email=f"notify-settings-{uuid.uuid4()}@example.com", account_name="Компания")
    headers = {"Authorization": f"Bearer {reg['access_token']}"}

    me = await client.get("/api/auth/me", headers=headers)
    assert me.json()["account"]["notifications_enabled"] is True
    assert me.json()["account"]["notification_time"] == "09:00"
    assert me.json()["account"]["notification_frequency_days"] == 1

    resp = await client.patch(
        "/api/auth/account-settings",
        json={
            **_FULL_SETTINGS_PAYLOAD,
            "notifications_enabled": False,
            "notification_time": "18:30",
            "notification_frequency_days": 3,
        },
        headers=headers,
    )
    assert resp.status_code == 200
    assert resp.json()["notifications_enabled"] is False
    assert resp.json()["notification_time"] == "18:30"
    assert resp.json()["notification_frequency_days"] == 3

    me_again = await client.get("/api/auth/me", headers=headers)
    assert me_again.json()["account"]["notification_time"] == "18:30"


@pytest.mark.asyncio
async def test_account_settings_rejects_invalid_notification_time(client: AsyncClient):
    reg = await _register(client, email=f"notify-bad-time-{uuid.uuid4()}@example.com", account_name="Компания")
    headers = {"Authorization": f"Bearer {reg['access_token']}"}

    resp = await client.patch(
        "/api/auth/account-settings",
        json={**_FULL_SETTINGS_PAYLOAD, "notification_time": "25:99"},
        headers=headers,
    )
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_account_settings_rejects_empty_tab_list(client: AsyncClient):
    reg = await _register(client, email=f"tabs-empty-{uuid.uuid4()}@example.com", account_name="Компания")
    headers = {"Authorization": f"Bearer {reg['access_token']}"}

    resp = await client.patch(
        "/api/auth/account-settings",
        json={**_FULL_SETTINGS_PAYLOAD, "enabled_workboard_tabs": []},
        headers=headers,
    )
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_account_settings_rejects_unknown_tab_code(client: AsyncClient):
    reg = await _register(client, email=f"tabs-bad-{uuid.uuid4()}@example.com", account_name="Компания")
    headers = {"Authorization": f"Bearer {reg['access_token']}"}

    resp = await client.patch(
        "/api/auth/account-settings",
        json={**_FULL_SETTINGS_PAYLOAD, "enabled_workboard_tabs": ["not-a-real-tab"]},
        headers=headers,
    )
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_account_settings_rejects_empty_quick_status_list(client: AsyncClient):
    reg = await _register(client, email=f"qs-empty-{uuid.uuid4()}@example.com", account_name="Компания")
    headers = {"Authorization": f"Bearer {reg['access_token']}"}

    resp = await client.patch(
        "/api/auth/account-settings",
        json={**_FULL_SETTINGS_PAYLOAD, "enabled_quick_statuses": []},
        headers=headers,
    )
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_account_settings_rejects_unknown_status_code(client: AsyncClient):
    reg = await _register(client, email=f"qs-bad-{uuid.uuid4()}@example.com", account_name="Компания")
    headers = {"Authorization": f"Bearer {reg['access_token']}"}

    resp = await client.patch(
        "/api/auth/account-settings",
        json={**_FULL_SETTINGS_PAYLOAD, "enabled_quick_statuses": ["not-a-real-status"]},
        headers=headers,
    )
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_account_settings_rejects_bad_color_format(client: AsyncClient):
    reg = await _register(client, email=f"color-bad-{uuid.uuid4()}@example.com", account_name="Компания")
    headers = {"Authorization": f"Bearer {reg['access_token']}"}

    resp = await client.patch(
        "/api/auth/account-settings",
        json={**_FULL_SETTINGS_PAYLOAD, "status_colors": {"analysis": "redish"}},
        headers=headers,
    )
    assert resp.status_code == 422
