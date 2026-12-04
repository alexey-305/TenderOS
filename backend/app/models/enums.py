import enum


class TenderLaw(str, enum.Enum):
    FZ_44 = "44-ФЗ"
    FZ_223 = "223-ФЗ"
    PP_615 = "615-ПП"
    COMMERCIAL = "коммерческая"
    SMALL_PURCHASE = "малая закупка"
    PLAN = "план-график"
    SALE = "торги по продаже"


class ProcedureType(str, enum.Enum):
    ELECTRONIC_AUCTION = "электронный аукцион"
    OPEN_TENDER = "открытый конкурс"
    REQUEST_FOR_QUOTATIONS = "запрос котировок"
    REQUEST_FOR_PROPOSALS = "запрос предложений"
    SINGLE_SUPPLIER = "единственный поставщик"
    OTHER = "иное"


class TenderStatus(str, enum.Enum):
    PUBLISHED = "published"  # подача заявок
    COMMISSION_WORK = "commission_work"  # работа комиссии
    COMPLETED = "completed"  # завершена
    CANCELLED = "cancelled"  # отменена
    FAILED = "failed"  # несостоявшаяся
    UNKNOWN = "unknown"  # источник не сообщил распознаваемый статус


class SourceType(str, enum.Enum):
    EIS = "eis"  # официальный интеграционный интерфейс ЕИС
    OPEN_DATA = "open_data"  # открытые государственные данные
    ELECTRONIC_PLATFORM = "electronic_platform"  # ЭТП с публичным API/реестром
    COMMERCIAL_PLATFORM = "commercial_platform"  # коммерческая площадка
    CORPORATE_PORTAL = "corporate_portal"  # корпоративный закупочный портал
    OTHER = "other"


class SourceStatus(str, enum.Enum):
    NOT_CONNECTED = "not_connected"  # архитектурно описан, интеграции нет
    ACTIVE = "active"
    DEGRADED = "degraded"  # есть ошибки, но частично работает
    UNAVAILABLE = "unavailable"  # источник недоступен


class OrganizationRole(str, enum.Enum):
    CUSTOMER = "customer"
    SUPPLIER = "supplier"
    BOTH = "both"


class ParticipantResult(str, enum.Enum):
    PENDING = "pending"
    WON = "won"
    LOST = "lost"
    DISQUALIFIED = "disqualified"
    WITHDRAWN = "withdrawn"


class WorkboardStatus(str, enum.Enum):
    NEW = "new"
    REVIEW = "review"
    ANALYSIS = "analysis"
    APPROVAL = "approval"
    PREPARING_BID = "preparing_bid"
    SUBMITTED = "submitted"
    WON = "won"
    LOST = "lost"
    DECLINED = "declined"


class AccountRole(str, enum.Enum):
    OWNER = "owner"
    ADMIN = "admin"
    MEMBER = "member"
    VIEWER = "viewer"


class NotificationChannel(str, enum.Enum):
    INTERNAL = "internal"
    EMAIL = "email"
    TELEGRAM = "telegram"


class ChangeKind(str, enum.Enum):
    CREATED = "created"
    FIELD_UPDATED = "field_updated"
    DOCUMENT_ADDED = "document_added"
    DOCUMENT_REMOVED = "document_removed"
    STATUS_CHANGED = "status_changed"
    CLARIFICATION = "clarification"
