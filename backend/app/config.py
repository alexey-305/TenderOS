from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    database_url: str = "postgresql+asyncpg://tender_app:tender_app_dev@localhost:5432/tender_aggregator"
    opensearch_url: str = "http://localhost:9200"
    redis_url: str = "redis://localhost:6379/0"
    cors_origins: list[str] = ["http://localhost:5173"]

    eis_base_url: str = "https://int.zakupki.gov.ru/eis-integration/services"
    eis_token: str = ""
    eis_curl_binary: str = ""
    # Доп. флаги для curl (через пробел), например "-k" — пропуск проверки
    # TLS-сертификата. Нужно для локального порта stunnel-msspi на Windows:
    # сертификат там самоподписанный/локальный, обычный curl его не примет.
    # Для прямого GOST-curl (КриптоПро) к int.zakupki.gov.ru обычно не нужно.
    eis_curl_extra_args: str = ""
    # Регион по КЛАДР (2 символа) для getDocsByOrgRegionRequest — подтверждено
    # на реальном сервере 2026-11-18, см. app/connectors/eis.py.
    eis_org_region: str = ""  # legacy: один регион
    # Несколько регионов через запятую (например: 64,77,78); приоритетнее EIS_ORG_REGION.
    eis_org_regions: str = "99"
    # Сколько последних дней повторно проверять при ежедневной загрузке протоколов.
    # Перекрытие окна предотвращает пропуск данных после временного простоя.
    eis_protocol_lookback_days: int = 7
    # Максимум календарных дней извещений ЕИС за один цикл/транзакцию.
    eis_notice_batch_days: int = 14
    # Начальная глубина загрузки при первом подключении источника ЕИС.
    eis_initial_lookback_days: int = 30
    eis_subsystem_type: str = "PRIZ"  # подсистема размещения извещений (сами тендеры)
    eis_document_type44: str = "epNotificationEF2020"  # legacy fallback for older deployments
    # Все основные виды конкурентных извещений 44-ФЗ. У ЕИС разные типы
    # XML-документов для аукциона, конкурса, котировок и предложений.
    eis_document_types44: list[str] = [
        "epNotificationEF2020",
        "epNotificationOK2020",
        "epNotificationZK2020",
        "epNotificationEP2020",
    ]
    # Публичные типы промежуточных и итоговых протоколов 44-ФЗ.
    # Коннектор сохраняет типы, которые удалось получить, а ошибки отдельных
    # типов повторяет в следующих ежедневных циклах.
    eis_document_types44_protocols: list[str] = [
        "epProtocolEF2020Final",
        "epProtocolEF2020FinalPart",
        "epProtocolEF2020SubmitOffers",
        "epProtocolEOK1",
        "epProtocolEOK2",
        "epProtocolEOK3",
        "epProtocolEOKSingleApp",
        "epProtocolEOKSinglePart",
        "epProtocolEOKOU1",
        "epProtocolEOKOU2",
        "epProtocolEOK2020FirstSections",
        "epProtocolEOK2020SecondSectionsPart",
        "epProtocolEOK2020FinalPart",
        "epProtocolEZK1",
        "epProtocolEZK2",
        "epProtocolEZK2020FinalPart",
        "epProtocolEZP1",
        "epProtocolEZP2",
        "epProtocolEZT2020FinalPart",
        "epProtocolEvasion",
        "epProtocolDeviation",
    ]

    # 223-ФЗ — тот же сервис getDocsIP/getDocsByOrgRegion, тот же токен/регион,
    # что и выше, но subsystemType=RI223 (реестр извещений 223-ФЗ) и выбор
    # documentType223 из choice. Подтверждено вживую 2026-12-01 реальным
    # запросом (см. app/connectors/eis223.py) — справочник nsiDocumentTypes223
    # даёт несколько актуальных кодов извещений (один общий "иной способ" +
    # 4 кода, ограниченных закупками у СМП); единого кода для "любой способ,
    # не только СМП" в справочнике не оказалось — честно перебираем все
    # найденные актуальные коды, а не один, чтобы не терять закупки.
    eis_subsystem_type_223: str = "RI223"

    # ПП РФ № 615 — самостоятельная подсистема ЕИС PPRF615. Коды извещений
    # подтверждены в nsiDocumentTypes; используют тот же SOAP/GOST-транспорт.
    eis_subsystem_type_615: str = "PPRF615"
    eis_document_types_615: list[str] = [
        "pprf615NotificationEF",
        "pprf615NotificationPO",
    ]
    eis_document_types_223: list[str] = [
        "purchaseNotice",
        "purchaseNoticeAESMBO",
        "purchaseNoticeKESMBO",
        "purchaseNoticeZKESMBO",
        "purchaseNoticeZPESMBO",
    ]

    # Актуальные публичные документы протоколов из реального справочника
    # nsiDocumentTypes223 (RI223, distributedPublicly=true, actual=true).
    # Перебираются отдельно от извещений: один getDocsByOrgRegion-запрос
    # принимает только один documentType223.
    eis_document_types_223_protocols: list[str] = [
        "purchaseProtocolEvasionAESMBO",
        "purchaseProtocolRZZKESMBO",
        "purchaseProtocolRejectionZKESMBO",
        "purchaseProtocolRZOA",
        "purchaseProtocolCollationAESMBO",
        "purchaseProtocolSummingupZPESMBO",
        "purchaseProtocolRZOK",
        "purchaseProtocolRZ2AE94FZ",
        "purchaseProtocolEvasionZKESMBO",
        "purchaseProtocolVK",
        "purchaseProtocolZRPZZPESMBO",
        "purchaseProtocolSummingupKESMBO",
        "purchaseProtocolRZ1AESMBO",
        "purchaseProtocolFCDZPESMBO",
        "purchaseProtocolCCZKESMBO",
        "purchaseProtocolPAAE",
        "purchaseProtocolRZ1AE94FZ",
        "purchaseProtocolRZ2AESMBO",
        "purchaseProtocolFCODZPESMBO",
        "purchaseProtocolAdditionalCollationKESMBO",
        "purchaseProtocolRZ1ZPESMBO",
        "purchaseProtocol",
        "purchaseProtocolFKVOKESMBO",
        "purchaseProtocolSummingupAESMBO",
        "purchaseProtocolRejectionKESMBO",
        "purchaseProtocolRZ1KESMBO",
        "purchaseProtocolFCDKESMBO",
        "purchaseProtocolSummingupZKESMBO",
        "purchaseProtocolCCKESMBO",
        "purchaseProtocolCCAESMBO",
        "purchaseProtocolRejectionZPESMBO",
        "purchaseProtocolPAAE94FZ",
        "purchaseProtocolRZ2ZPESMBO",
        "purchaseProtocolCCZPESMBO",
        "purchaseProtocolFCODKESMBO",
        "purchaseProtocolZRPZZKESMBO",
        "purchaseProtocolZRPZKESMBO",
        "protocolLotAllocation",
        "purchaseProtocolOSZ",
        "purchaseProtocolRZ2KESMBO",
        "purchaseProtocolRejectionAESMBO",
        "purchaseProtocolPAOA",
        "purchaseProtocolZK",
        "purchaseProtocolRZAE",
        "protocolCancellation",
        "purchaseProtocolZRPZAESMBO",
        "purchaseProtocolEvasionZPESMBO",
        "purchaseProtocolEvasionKESMBO",
        "purchaseProtocolPAEP",
    ]

    # JWT. jwt_secret ОБЯЗАТЕЛЬНО переопределяется своим значением в .env для
    # любого окружения, кроме локальной разработки на одной машине —
    # дефолт ниже не секрет, он намеренно явно отличим от настоящего ключа.
    jwt_secret: str = "insecure-dev-secret-change-me"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 60 * 24  # 24 часа

    # ИИ-анализ документации (раздел 14 ТЗ, Этап 12). Без ключа сервис честно
    # недоступен (AIServiceUnavailableError), а не отдаёт заглушку/фейковый отчёт.
    ai_provider: str = "anthropic"  # anthropic | openai
    ai_api_key: str = ""
    # Пустое значение выбирает безопасный default для выбранного провайдера.
    ai_model: str = ""
    # Общий лимит символов извлечённого текста документов, который уходит в
    # промпт за один отчёт — защита от упора в контекстное окно модели на
    # закупках с большим числом объёмных вложений.
    ai_max_context_chars: int = 60_000

    # Email-уведомления (правки пользователя, раздел 3). Без smtp_host сервис
    # честно недоступен (EmailServiceUnavailableError, см.
    # app/services/email.py) — как и ai_api_key выше, не подменяется заглушкой.
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_from_email: str = ""
    smtp_use_tls: bool = True

    # Базовый адрес фронтенда — для прямой ссылки на закупку в письме-дайджесте
    # ("ссылка для перехода непосредственно к соответствующей закупке").
    frontend_base_url: str = "http://localhost:5173"


@lru_cache
def get_settings() -> Settings:
    return Settings()
