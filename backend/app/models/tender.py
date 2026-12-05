import uuid
from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    JSON,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.enums import ChangeKind, ParticipantResult, ProcedureType, TenderLaw, TenderStatus
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin, pg_enum, utcnow


class Tender(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "tenders"

    registry_number: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    title: Mapped[str] = mapped_column(String(1024))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    subject: Mapped[str] = mapped_column(Text)

    law: Mapped[TenderLaw] = mapped_column(pg_enum(TenderLaw, "tender_law"))
    procurement_category: Mapped[str | None] = mapped_column(String(16), nullable=True)
    procurement_direction: Mapped[str | None] = mapped_column(String(32), nullable=True)
    procedure_type: Mapped[ProcedureType] = mapped_column(
        pg_enum(ProcedureType, "procedure_type"), default=ProcedureType.OTHER
    )
    status: Mapped[TenderStatus] = mapped_column(
        pg_enum(TenderStatus, "tender_status"), default=TenderStatus.PUBLISHED
    )

    nmck: Mapped[float | None] = mapped_column(Numeric(18, 2), nullable=True)
    currency: Mapped[str] = mapped_column(String(8), default="RUB")

    publish_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    submission_start_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    submission_start_date_has_time: Mapped[bool] = mapped_column(Boolean, default=True)
    submission_end_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    submission_end_date_has_time: Mapped[bool] = mapped_column(Boolean, default=True)
    procedure_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # "Дата подведения итогов определения поставщика (подрядчика, исполнителя)"
    # (44-ФЗ) — настоящее, отдельное от procedure_date (= дата самой
    # процедуры/торгов) поле реальной страницы извещения ЕИС, подтверждено
    # присланным пользователем PDF реальной страницы (24.11.2026):
    # "Информация о процедуре закупки" содержит ОБА поля отдельно друг от
    # друга.
    results_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Реальный баг (2026-11-27): biddingDate/summarizingDate в ЕИС — это
    # xs:date БЕЗ времени ("2026-12-02+04:00"), а наш старый парсинг
    # дорисовывал фиктивные 00:00, которых в источнике нет. Эти два флага
    # честно отличают "время реально известно" (из источника или по
    # документированному правилу "+2 часа от окончания подачи заявок" для
    # 44-ФЗ электронного аукциона) от "известна только дата" — фронтенд
    # показывает время только когда флаг True, иначе дату + "Время согласно
    # извещению" вместо выдуманной полуночи. default=True — на случай
    # тестовых/демо-записей, созданных напрямую (не через коннектор), чтобы
    # не менять их поведение задним числом.
    procedure_date_has_time: Mapped[bool] = mapped_column(Boolean, default=True)
    results_date_has_time: Mapped[bool] = mapped_column(Boolean, default=True)

    # Контактное лицо закупки — подтверждено реальной страницей извещения
    # (секция "Контактная информация" / "Контактное лицо": ФИО, email,
    # телефон) и для 44-ФЗ, и для 223-ФЗ — НЕ выдумано, это настоящее поле
    # извещения, а не что-то, что нужно доставать из прикреплённых файлов.
    # По той же причине, что и results_date — пока NULL, коннектор ещё не
    # обновлён под подтверждённое реальным XML имя тега.
    contact_person: Mapped[str | None] = mapped_column(String(255), nullable=True)
    contact_phone: Mapped[str | None] = mapped_column(String(64), nullable=True)
    contact_email: Mapped[str | None] = mapped_column(String(255), nullable=True)

    customer_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("organizations.id"), nullable=True
    )
    customer: Mapped["Organization"] = relationship(  # noqa: F821
        back_populates="tenders_as_customer", foreign_keys=[customer_id]
    )

    region: Mapped[str | None] = mapped_column(String(255), nullable=True)
    delivery_address: Mapped[str | None] = mapped_column(Text, nullable=True)

    platform_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("electronic_platforms.id"), nullable=True
    )
    platform: Mapped["ElectronicPlatform"] = relationship()  # noqa: F821

    # Прямая ссылка на страницу ИМЕННО этой закупки в источнике (commonInfo/
    # href у ЕИС) — НЕ домашняя страница площадки (та — platform.url).
    # Реальный баг (2026-11-27, правки пользователя п.5): почти одноимённое
    # поле уже существовало на TenderOrigin (см. ниже в этом файле), но туда
    # никогда ничего не писалось (RawTenderRef.source_url собирался только в
    # списке закупок и терялся до полной карточки) — на карточке "Площадка"
    # всегда показывала прочерк. Это поле — отдельное, на самом Tender,
    # заполняется напрямую из card.data["href"] в extract_tender_defaults().
    source_url: Mapped[str | None] = mapped_column(Text, nullable=True)

    okpd2: Mapped[str | None] = mapped_column(String(32), nullable=True)
    ktru: Mapped[str | None] = mapped_column(String(32), nullable=True)

    participant_requirements: Mapped[str | None] = mapped_column(Text, nullable=True)
    # These flags are nullable: True is source-verified presence, False is
    # source-verified absence, None means the source/document has not resolved it.
    experience_required: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    license_required: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    additional_participant_requirements: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    advantages: Mapped[str | None] = mapped_column(Text, nullable=True)
    bid_security_amount: Mapped[float | None] = mapped_column(Numeric(18, 2), nullable=True)
    contract_security_amount: Mapped[float | None] = mapped_column(Numeric(18, 2), nullable=True)
    bid_security_percent: Mapped[float | None] = mapped_column(Numeric(7, 3), nullable=True)
    contract_security_percent: Mapped[float | None] = mapped_column(Numeric(7, 3), nullable=True)
    # Nullable booleans distinguish "не предусмотрено" (False) from
    # "источник не сообщил" (None); это важно для фильтров обеспечения.
    bid_security_required: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    contract_security_required: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    independent_guarantee_required: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    bid_security_form: Mapped[str | None] = mapped_column(Text, nullable=True)
    contract_security_form: Mapped[str | None] = mapped_column(Text, nullable=True)
    advance_percent: Mapped[float | None] = mapped_column(Numeric(7, 3), nullable=True)
    sme_only: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    sme_participation_mode: Mapped[str | None] = mapped_column(String(32), nullable=True)
    national_regime: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    national_regime_known: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    national_regime_basis: Mapped[str | None] = mapped_column(Text, nullable=True)
    national_regime_known: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    national_regime_basis: Mapped[str | None] = mapped_column(Text, nullable=True)
    delivery_region: Mapped[str | None] = mapped_column(String(255), nullable=True)
    payment_terms: Mapped[str | None] = mapped_column(Text, nullable=True)
    payment_after_delivery_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Тип срока оплаты: working (рабочие) / calendar (календарные).
    # NULL означает, что тип срока не установлен или не распознан.
    payment_days_type: Mapped[str | None] = mapped_column(String(16), nullable=True)

    winner_organization_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("organizations.id"), nullable=True
    )
    # Однонаправленная связь (без back_populates) — Organization не хранит
    # обратный список "закупок, которые она выиграла", он никому не нужен.
    winner_organization: Mapped["Organization | None"] = relationship(  # noqa: F821
        foreign_keys=[winner_organization_id]
    )
    final_price: Mapped[float | None] = mapped_column(Numeric(18, 2), nullable=True)
    participants_count: Mapped[int | None] = mapped_column(Integer, nullable=True)

    is_favorite: Mapped[bool] = mapped_column(Boolean, default=False)

    lots: Mapped[list["TenderLot"]] = relationship(back_populates="tender", cascade="all, delete-orphan")
    documents: Mapped[list["TenderDocument"]] = relationship(
        back_populates="tender", cascade="all, delete-orphan"
    )
    origins: Mapped[list["TenderOrigin"]] = relationship(
        back_populates="tender", cascade="all, delete-orphan"
    )
    versions: Mapped[list["TenderVersion"]] = relationship(
        back_populates="tender", cascade="all, delete-orphan"
    )
    changes: Mapped[list["TenderChange"]] = relationship(
        back_populates="tender", cascade="all, delete-orphan"
    )
    participants: Mapped[list["TenderParticipant"]] = relationship(
        back_populates="tender", cascade="all, delete-orphan"
    )
    protocols: Mapped[list["TenderProtocol"]] = relationship(
        back_populates="tender", cascade="all, delete-orphan"
    )


class TenderLot(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "tender_lots"

    tender_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tenders.id"))
    tender: Mapped[Tender] = relationship(back_populates="lots")

    lot_number: Mapped[str] = mapped_column(String(32))
    subject: Mapped[str] = mapped_column(Text)
    procurement_category: Mapped[str | None] = mapped_column(String(16), nullable=True)
    nmck: Mapped[float | None] = mapped_column(Numeric(18, 2), nullable=True)
    okpd2: Mapped[str | None] = mapped_column(String(32), nullable=True)
    ktru: Mapped[str | None] = mapped_column(String(32), nullable=True)
    quantity: Mapped[float | None] = mapped_column(Numeric(18, 3), nullable=True)
    unit: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Полный перечень товарных позиций внутри лота 223-ФЗ. TenderLot остаётся
    # уровнем лота, а вложенные lotItems хранятся отдельно в JSON без потери
    # нескольких позиций, ОКПД2/ОКВЭД2 и исходных XML-полей.
    items: Mapped[list | None] = mapped_column(JSON, nullable=True)


class TenderDocument(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "tender_documents"

    tender_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tenders.id"))
    tender: Mapped[Tender] = relationship(back_populates="documents")

    file_name: Mapped[str] = mapped_column(String(512))
    file_url: Mapped[str] = mapped_column(Text)
    document_type: Mapped[str | None] = mapped_column(String(128), nullable=True)
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    version_number: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    previous_version_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("tender_documents.id", ondelete="SET NULL"), nullable=True
    )
    is_current: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    content_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source_file_size: Mapped[int | None] = mapped_column(Integer, nullable=True)
    source_document_date: Mapped[str | None] = mapped_column(String(128), nullable=True)
    source_description: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Заполняется на этапе 7 (документы и OCR) — пока документ только хранится.
    extracted_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_indexed: Mapped[bool] = mapped_column(Boolean, default=False)
    # Отдельный флаг повторного извлечения: старый текст остаётся доступен
    # для поиска, пока новая версия алгоритма не обработает файл успешно.
    needs_reprocessing: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Версия извлечения структурированных условий из уже полученного текста.
    # False позволяет безопасно заполнить новые поля из ранее индексированных
    # документов без повторного скачивания и OCR.
    conditions_extracted: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Цитаты из документа, на основании которых были заполнены структурированные
    # условия. Храним отдельно по каждому файлу, чтобы можно было проверить
    # источник значения и выявить противоречия между ТЗ и проектом договора.
    conditions_evidence: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    processing_attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    # Причина, по которой файл не удалось обработать (например, неподдерживаемый формат).
    # Такие файлы не гоняются по кругу; повторная обработка очищает ошибку.
    processing_error: Mapped[str | None] = mapped_column(Text, nullable=True)


class TenderOrigin(UUIDPrimaryKeyMixin, Base):
    """Связь единой закупки с её представлением в конкретном источнике (дедупликация, п.5)."""

    __tablename__ = "tender_origins"
    __table_args__ = (UniqueConstraint("source_id", "external_id", name="uq_tender_origin_source_external"),)

    tender_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tenders.id"))
    tender: Mapped[Tender] = relationship(back_populates="origins")

    source_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tender_sources.id"))
    external_id: Mapped[str] = mapped_column(String(255))
    source_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_primary: Mapped[bool] = mapped_column(Boolean, default=False)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    raw_payload: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class TenderVersion(UUIDPrimaryKeyMixin, Base):
    """Снэпшот состояния закупки на момент обновления — история не перезаписывается (п.4)."""

    __tablename__ = "tender_versions"

    tender_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tenders.id"))
    tender: Mapped[Tender] = relationship(back_populates="versions")

    version_number: Mapped[int] = mapped_column(Integer)
    snapshot: Mapped[dict] = mapped_column(JSON)
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class TenderChange(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "tender_changes"

    tender_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tenders.id"))
    tender: Mapped[Tender] = relationship(back_populates="changes")

    kind: Mapped[ChangeKind] = mapped_column(pg_enum(ChangeKind, "change_kind"))
    field_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    old_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    new_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("tender_sources.id"), nullable=True)
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class TenderParticipant(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "tender_participants"

    tender_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tenders.id"))
    tender: Mapped[Tender] = relationship(back_populates="participants")

    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"))
    bid_price: Mapped[float | None] = mapped_column(Numeric(18, 2), nullable=True)
    rank: Mapped[int | None] = mapped_column(Integer, nullable=True)
    result: Mapped[ParticipantResult] = mapped_column(
        pg_enum(ParticipantResult, "participant_result"), default=ParticipantResult.PENDING
    )


class TenderProtocol(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "tender_protocols"
    __table_args__ = (
        UniqueConstraint("tender_id", "source_document_guid", name="uq_tender_protocol_source_guid"),
    )

    tender_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tenders.id"))
    tender: Mapped[Tender] = relationship(back_populates="protocols")

    protocol_type: Mapped[str] = mapped_column(String(128))
    protocol_number: Mapped[str | None] = mapped_column(String(64), nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    file_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_document_type: Mapped[str | None] = mapped_column(String(128), nullable=True)
    source_document_guid: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source_type_code: Mapped[str | None] = mapped_column(String(32), nullable=True)
    source_type_name: Mapped[str | None] = mapped_column(String(512), nullable=True)
    cancellation_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    cancellation_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    attachments: Mapped[list | None] = mapped_column(JSON, nullable=True)
    lots: Mapped[list | None] = mapped_column(JSON, nullable=True)
    raw_data: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    # Состав комиссии и построчные заявки сохраняются в JSON без потери
    # исходных полей. В 44-ФЗ встречаются обезличенные заявки — их нельзя
    # связывать с вымышленными организациями. В 223-ФЗ supplierInfo/ИНН
    # иногда раскрыты; такие реальные организации отдельно связываются
    # с TenderParticipant для аналитики конкурентов.
    # commission_members: [{last_name, first_name, middle_name, role_name, role_code}]
    # applications: [{app_number, app_date, final_price, rating, admitted,
    #                 supplier, winner_indication, raw_data}]
    commission_members: Mapped[list | None] = mapped_column(JSON, nullable=True)
    applications: Mapped[list | None] = mapped_column(JSON, nullable=True)


class UnmatchedProtocol(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Исходные протоколы ЕИС, для которых закупка пока не найдена.

    Не теряем XML при несовпадении номера: после появления карточки закупки
    запись можно повторно сопоставить и перенести в tender_protocols.
    """
    __tablename__ = "unmatched_protocols"
    __table_args__ = (
        UniqueConstraint("source_code", "identity_hash", name="uq_unmatched_protocol_source_hash"),
    )

    source_code: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    purchase_number: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    source_document_guid: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    source_type_code: Mapped[str | None] = mapped_column(String(32), nullable=True)
    protocol_number: Mapped[str | None] = mapped_column(String(64), nullable=True)
    protocol_type: Mapped[str | None] = mapped_column(String(128), nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    identity_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    raw_data: Mapped[dict] = mapped_column(JSON, nullable=False)


class Contract(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "contracts"

    tender_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("tenders.id"), nullable=True)
    registry_number: Mapped[str] = mapped_column(String(64), unique=True, index=True)

    customer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"))
    supplier_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("organizations.id"), nullable=True)

    price: Mapped[float | None] = mapped_column(Numeric(18, 2), nullable=True)
    currency: Mapped[str] = mapped_column(String(8), default="RUB")
    signed_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    execution_status: Mapped[str | None] = mapped_column(String(64), nullable=True)
    is_terminated: Mapped[bool] = mapped_column(Boolean, default=False)
