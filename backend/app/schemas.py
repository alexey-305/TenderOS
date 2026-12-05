import re
import uuid
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from pydantic import EmailStr

from app.models import AccountRole, ChangeKind, NotificationChannel, OrganizationRole, ProcedureType, TenderLaw, TenderStatus, WorkboardStatus


class AccountOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    plan: str
    enabled_workboard_tabs: list[str]
    enabled_quick_statuses: list[str]
    status_colors: dict[str, str]
    notifications_enabled: bool
    notification_time: str
    notification_frequency_days: int


_QUICK_STATUS_CODES = (
    "analysis", "approval", "preparing_bid", "submitted", "won", "lost", "declined",
)
_HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


class AccountSettingsUpdate(BaseModel):
    # Только известные коды вкладок — неизвестный код тихо не создаст
    # несуществующую вкладку на фронте, а должен быть явной ошибкой валидации.
    enabled_workboard_tabs: list[Literal["applications", "auction", "contract"]]
    # Какие статусы показывать в быстром выпадающем списке в карточке закупки
    # (правая колонка рабочего пространства) — тоже предпочтение аккаунта.
    enabled_quick_statuses: list[Literal[_QUICK_STATUS_CODES]]
    # Цвет каждого статуса (подсвечивает строку тендера в среднем столбце) —
    # ключи должны быть реальными кодами WorkboardStatus, значения — #RRGGBB.
    status_colors: dict[str, str]
    # Email-уведомления (правки пользователя, раздел 3) — включение/время
    # отправки/периодичность, по образцу Контур.Экстерн.
    notifications_enabled: bool = True
    notification_time: str = "09:00"
    notification_frequency_days: int = 1

    @field_validator("status_colors")
    @classmethod
    def _validate_status_colors(cls, value: dict[str, str]) -> dict[str, str]:
        for code, color in value.items():
            if code not in _QUICK_STATUS_CODES:
                raise ValueError(f"Неизвестный статус: {code}")
            if not _HEX_COLOR_RE.match(color):
                raise ValueError(f"Цвет статуса {code} должен быть в формате #RRGGBB")
        return value

    @field_validator("notification_time")
    @classmethod
    def _validate_notification_time(cls, value: str) -> str:
        if not re.match(r"^([01]\d|2[0-3]):[0-5]\d$", value):
            raise ValueError("Время отправки должно быть в формате HH:MM (24ч)")
        return value

    @field_validator("notification_frequency_days")
    @classmethod
    def _validate_notification_frequency_days(cls, value: int) -> int:
        if value < 1 or value > 30:
            raise ValueError("Периодичность отправки — от 1 до 30 дней")
        return value


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    full_name: str | None = None


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str
    full_name: str | None = None
    account_name: str


class LoginRequest(BaseModel):
    email: EmailStr
    password: str
    account_id: uuid.UUID | None = None


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    account: AccountOut


class MeResponse(BaseModel):
    user: UserOut
    account: AccountOut
    role: AccountRole


class InviteMemberRequest(BaseModel):
    email: EmailStr
    role: AccountRole = AccountRole.MEMBER


class CreateMemberRequest(BaseModel):
    # В отличие от InviteMemberRequest (приглашение уже существующего
    # пользователя), здесь админ сразу создаёт нового пользователя с паролем —
    # письма-приглашения в проекте нет (раздел 10 ещё не подключён), а
    # пользователю нужно попасть в систему прямо сейчас.
    email: EmailStr
    password: str
    full_name: str | None = None
    role: Literal["admin", "member"] = "member"


class AccountMemberOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    user: UserOut
    role: AccountRole


class OrganizationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    inn: str
    kpp: str | None = None
    ogrn: str | None = None
    name: str
    full_name: str | None = None
    role: OrganizationRole
    region: str | None = None
    legal_address: str | None = None
    reliability_rating: float | None = None


class ElectronicPlatformOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    # Домашняя страница площадки (commonInfo/ETP/url) — НЕ ссылка на
    # конкретную закупку; для неё используется Tender.source_url
    # (commonInfo/href).
    url: str | None = None
    has_public_api: bool


class TenderDocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    file_name: str
    file_url: str
    document_type: str | None = None
    uploaded_at: datetime
    is_indexed: bool
    extracted_text_preview: str | None = None
    version_number: int = 1
    previous_version_id: uuid.UUID | None = None
    is_current: bool = True
    content_sha256: str | None = None
    source_file_size: int | None = None
    source_document_date: str | None = None
    source_description: str | None = None
    processing_error: str | None = None


class TenderLotOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    lot_number: str
    subject: str
    procurement_category: str | None = None
    procurement_direction: str | None = None
    nmck: float | None = None
    okpd2: str | None = None
    ktru: str | None = None
    quantity: float | None = None
    unit: str | None = None
    items: list[dict] | None = None


class TenderBase(BaseModel):
    registry_number: str
    title: str
    subject: str
    procurement_category: str | None = None
    law: TenderLaw
    procedure_type: ProcedureType = ProcedureType.OTHER
    nmck: float | None = None
    currency: str = "RUB"
    region: str | None = None
    submission_end_date: datetime | None = None
    submission_end_date_has_time: bool = True
    publish_date: date | None = None
    okpd2: str | None = None
    ktru: str | None = None


class TenderCreate(TenderBase):
    customer_id: uuid.UUID | None = None
    platform_id: uuid.UUID | None = None


class TenderUpdate(BaseModel):
    status: TenderStatus | None = None
    is_favorite: bool | None = None


class TenderOut(TenderBase):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    status: TenderStatus
    is_favorite: bool
    customer: OrganizationOut | None = None
    platform: ElectronicPlatformOut | None = None
    participants_count: int | None = None
    created_at: datetime
    updated_at: datetime

    # Поля для детальной панели закупки (раздел 11/14 ТЗ, карточка по
    # образцу Тендерплана) — реальные колонки Tender, которых не было в
    # старом TenderOut. Отдаются и в списке, и в деталях: отдельная
    # TenderDetailOut только дублировала бы эти же поля без выгоды.
    description: str | None = None
    submission_start_date: datetime | None = None
    submission_start_date_has_time: bool = True
    procedure_date: datetime | None = None
    # Дата подведения итогов — подтверждённое реальной страницей извещения
    # ЕИС поле, отдельное от procedure_date.
    results_date: datetime | None = None
    # Честный флаг "время реально известно" (из источника или по
    # задокументированному правилу "+2ч от окончания подачи заявок" для
    # электронного аукциона 44-ФЗ) против "известна только дата" — см.
    # app/models/tender.py. Фронтенд обязан проверять эти флаги, прежде чем
    # показывать время рядом с procedure_date/results_date: когда флаг
    # False, показываем только дату (никогда не дорисованную полночь).
    procedure_date_has_time: bool = True
    results_date_has_time: bool = True
    contact_person: str | None = None
    contact_phone: str | None = None
    contact_email: str | None = None
    delivery_address: str | None = None
    delivery_region: str | None = None
    participant_requirements: str | None = None
    experience_required: bool | None = None
    license_required: bool | None = None
    additional_participant_requirements: bool | None = None
    advantages: str | None = None
    bid_security_amount: float | None = None
    contract_security_amount: float | None = None
    bid_security_percent: float | None = None
    contract_security_percent: float | None = None
    bid_security_required: bool | None = None
    contract_security_required: bool | None = None
    independent_guarantee_required: bool | None = None
    bid_security_form: str | None = None
    contract_security_form: str | None = None
    advance_percent: float | None = None
    sme_only: bool | None = None
    sme_participation_mode: str | None = None
    national_regime: list[str] | None = None
    national_regime_known: bool | None = None
    national_regime_basis: str | None = None
    national_regime_known: bool | None = None
    national_regime_basis: str | None = None
    payment_terms: str | None = None
    payment_after_delivery_days: int | None = None
    payment_days_type: str | None = None
    # Прямая ссылка на страницу ЭТОЙ закупки в ЕИС (commonInfo/href) —
    # раньше извлекалась коннектором, но никогда не сохранялась в БД (мёртвый
    # код в RawTenderRef). Площадка — platform.url (см. ElectronicPlatformOut)
    # ведёт на домашнюю страницу площадки, а не на конкретную закупку.
    source_url: str | None = None
    final_price: float | None = None
    winner_organization: OrganizationOut | None = None
    lots: list[TenderLotOut] = []


class TenderDocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    file_name: str
    file_url: str
    document_type: str | None = None
    is_indexed: bool
    needs_reprocessing: bool = False
    # Текст отдаём целиком только через отдельный эндпоинт/поиск — здесь
    # усечённый превью, чтобы не раздувать список документов тендера.
    extracted_text_preview: str | None = None
    uploaded_at: datetime


class TenderProtocolOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    protocol_type: str
    protocol_number: str | None = None
    published_at: datetime | None = None
    source_document_type: str | None = None
    source_document_guid: str | None = None
    source_type_code: str | None = None
    source_type_name: str | None = None
    cancellation_reason: str | None = None
    cancellation_date: datetime | None = None
    file_url: str | None = None
    attachments: list[dict] = []
    lots: list[dict] = []
    raw_data: dict | None = None
    commission_members: list[dict] = []
    applications: list[dict] = []


class TenderChangeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    kind: ChangeKind
    field_name: str
    old_value: str | None = None
    new_value: str | None = None
    detected_at: datetime


class DocumentMatchOut(BaseModel):
    document_id: uuid.UUID
    file_name: str
    file_url: str
    matched_term: str
    match_type: Literal["literal", "synonym", "wordform"]
    page_number: int | None = None
    snippet: str


class TenderListResponse(BaseModel):
    items: list[TenderOut]
    total: int
    page: int
    page_size: int
    search_engine: str = "postgres"  # "opensearch" | "postgres" — честно, какой движок реально искал
    # True when OpenSearch has more matches than its 10,000-result retrieval window.
    search_limit_reached: bool = False
    # Ключ — str(tender_id), значение — фрагмент текста вложения с найденным
    # совпадением (с <em>-разметкой от OpenSearch). Непусто только когда
    # search_engine == "opensearch" и совпадение подсвечено в тексте
    # документа, а не в названии/предмете закупки — ILIKE-откат по Postgres
    # честно не умеет в подсветку, поэтому для него словарь всегда пуст.
    document_snippets: dict[str, str] = {}
    # Ключ — id закупки; внутри — точный документ, найденное выражение,
    # номер страницы PDF (если он извлечён) и контекст совпадения.
    document_matches: dict[str, list[DocumentMatchOut]] = {}
    # Оценка соответствия поисковому профилю по подтверждённым совпадениям.
    relevance: dict[str, dict] = {}


class SavedTenderCreate(BaseModel):
    tender_id: uuid.UUID


class SavedTenderUpdate(BaseModel):
    status: WorkboardStatus | None = None
    labels: list[str] | None = None
    is_hidden: bool | None = None


class SavedTenderOut(BaseModel):
    id: uuid.UUID
    status: WorkboardStatus
    labels: list[str]
    is_hidden: bool
    tender: TenderOut
    created_at: datetime
    # Вычисляется app.services.workboard.compute_stage — не читается напрямую
    # из ORM-объекта (from_attributes здесь намеренно не используется), см.
    # роутер app/routers/saved_tenders.py.
    stage: Literal["applications", "auction", "contract"] | None


class NotificationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    channel: NotificationChannel
    title: str
    body: str | None = None
    related_tender_id: uuid.UUID | None = None
    is_read: bool
    created_at: datetime


class SearchTemplateBase(BaseModel):
    name: str
    filters: dict = {}


class SearchTemplateCreate(SearchTemplateBase):
    pass


class SearchTemplateUpdate(BaseModel):
    name: str | None = None
    filters: dict | None = None
    is_monitoring_active: bool | None = None


class SearchTemplateOut(SearchTemplateBase):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    is_monitoring_active: bool
    last_run_at: datetime | None = None
    last_found_count: int
    created_at: datetime


class TenderSourceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    code: str
    name: str
    source_type: str
    status: str
    fetch_method: str | None = None
    unavailability_reason: str | None = None
    last_polled_at: datetime | None = None
    last_success_at: datetime | None = None
    records_fetched_total: int
    error_count: int


class NmckLine(BaseModel):
    description: str
    price: float
    quantity: float = 1.0


class NmckRequest(BaseModel):
    method: str = "market_analysis"  # методика расчёта по 44-ФЗ, ст. 22
    lines: list[NmckLine]


class NmckResponse(BaseModel):
    method: str
    total: float
    items_considered: int


class AIReportCitationItem(BaseModel):
    text: str
    source_document_id: uuid.UUID
    quote: str


class AIReportDateItem(BaseModel):
    text: str
    value: str
    source_document_id: uuid.UUID
    quote: str


class AIReportStructuredResult(BaseModel):
    summary: str
    requirements: list[AIReportCitationItem]
    risks: list[AIReportCitationItem]
    key_dates: list[AIReportDateItem]
    security: list[AIReportCitationItem]
    financial_conditions: list[AIReportCitationItem]


class AIReportOut(BaseModel):
    model_config = ConfigDict(from_attributes=True, protected_namespaces=())

    id: uuid.UUID
    tender_id: uuid.UUID
    account_id: uuid.UUID | None = None
    model_provider: str
    model_version: str
    structured_result: dict
    generated_at: datetime


class AIChatMessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    report_id: uuid.UUID
    role: str
    content: str
    created_at: datetime


class AIChatMessageCreate(BaseModel):
    content: str



class TenderExportRequest(BaseModel):
    ids: list[uuid.UUID] = Field(min_length=1, max_length=10000)
    columns: list[str] = Field(default_factory=list, max_length=60)


class TenderSearchExportRequest(BaseModel):
    filters: dict[str, Any] = Field(default_factory=dict)
    columns: list[str] = Field(default_factory=list, max_length=60)
