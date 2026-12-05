"""
Полнотекстовый поиск через OpenSearch (п.6 ТЗ).

Если кластер OpenSearch недоступен (не поднят docker-compose, сеть и т.п.),
индексация и поиск явно поднимают IndexUnavailableError — вызывающий код
(роутер /api/tenders) обязан сам решить, что делать: откатиться на
упрощённый поиск по Postgres и ЧЕСТНО пометить это в ответе полем
search_engine, а не молча показать то же самое, выдав это за полнотекстовый
поиск с морфологией и ранжированием, которого на самом деле не было.
"""

from __future__ import annotations

import logging
from typing import Any

import aiohttp
from opensearchpy import AsyncOpenSearch
from opensearchpy.exceptions import OpenSearchException

# OpenSearchException покрывает ошибки самого протокола (кластер ответил, но
# с ошибкой), но не связывает сам транспорт: если кластера вообще нет на
# месте (не поднят docker-compose, другой хост и т.п.), aiohttp падает ДО
# того, как opensearch-py успевает что-либо обернуть, и бросает
# aiohttp.ClientError (конкретно — ClientConnectorError) напрямую. Раньше
# это ловилось только там, где вызывающий код сам перехватывал широкое
# Exception; index_tender/ensure_index этого не делали и падали наружу —
# обнаружено вживую на первом реальном прогоне sync.py без поднятого
# OpenSearch.
_TRANSPORT_ERRORS = (OpenSearchException, aiohttp.ClientError)

from app.config import get_settings
from app.models import Tender

logger = logging.getLogger("search_index")

INDEX_NAME = "tenders"

INDEX_MAPPING = {
    "settings": {
        "analysis": {
            "analyzer": {
                "ru_text": {
                    "type": "custom",
                    "tokenizer": "standard",
                    "filter": ["lowercase", "ru_stop", "ru_stemmer"],
                }
            },
            "filter": {
                "ru_stop": {"type": "stop", "stopwords": "_russian_"},
                "ru_stemmer": {"type": "stemmer", "language": "russian"},
            },
        }
    },
    "mappings": {
        "properties": {
            "title": {"type": "text", "analyzer": "ru_text"},
            "subject": {"type": "text", "analyzer": "ru_text"},
            "description": {"type": "text", "analyzer": "ru_text"},
            "customer_name": {"type": "text", "analyzer": "ru_text"},
            "participant_requirements": {"type": "text", "analyzer": "ru_text"},
            "advantages": {"type": "text", "analyzer": "ru_text"},
            "delivery_address": {"type": "text", "analyzer": "ru_text"},
            # Текст, извлечённый из вложений закупки (п.7 ТЗ, OCR/извлечение) —
            # добавлено для полнотекстового поиска ПО ДОКУМЕНТАМ, не только по
            # названию/предмету закупки (отдельное, явно отмеченное пользователем
            # как критически важное требование спецификации). Заполняется не при
            # первичной индексации тендера (документы ещё не обработаны на тот
            # момент), а отдельным частичным обновлением из
            # document_processing.py, когда Celery-задача заканчивает
            # OCR/извлечение текста вложения — см. reindex_tender_documents_text().
            "documents_text": {"type": "text", "analyzer": "ru_text"},
            "registry_number": {"type": "keyword"},
            "law": {"type": "keyword"},
            "status": {"type": "keyword"},
            "procedure_type": {"type": "keyword"},
            "region": {"type": "keyword"},
            "okpd2": {"type": "keyword"},
            "nmck": {"type": "double"},
            "submission_end_date": {"type": "date"},
            "delivery_region": {"type": "keyword"},
            "sme_only": {"type": "boolean"},
            "bid_security_required": {"type": "boolean"},
            "contract_security_required": {"type": "boolean"},
            "independent_guarantee_required": {"type": "boolean"},
            "advance_percent": {"type": "double"},
            "bid_security_percent": {"type": "double"},
            "contract_security_percent": {"type": "double"},
            "payment_terms": {"type": "text", "analyzer": "ru_text"},
            "payment_after_delivery_days": {"type": "integer"},
            "bid_security_form": {"type": "text", "analyzer": "ru_text"},
            "contract_security_form": {"type": "text", "analyzer": "ru_text"},
            "national_regime": {"type": "keyword"},
        }
    },
}


class IndexUnavailableError(RuntimeError):
    pass


async def build_documents_text(session: Any, tender_id: Any) -> str | None:
    """
    Склеивает extracted_text всех обработанных (is_indexed=True) вложений
    закупки в одну строку для поля documents_text. None, если ни одно
    вложение ещё не дало текста (честно — не пустая строка, чтобы не
    маскировать "текста ещё нет" под "текст пустой").
    """
    from sqlalchemy import select

    from app.models import TenderDocument

    rows = (
        await session.execute(
            select(TenderDocument.extracted_text).where(
                TenderDocument.tender_id == tender_id,
                TenderDocument.is_indexed.is_(True),
                TenderDocument.is_current.is_(True),
                TenderDocument.extracted_text.is_not(None),
            )
        )
    ).scalars().all()
    texts = [t for t in rows if t]
    return "\n\n".join(texts) if texts else None


async def is_available() -> bool:
    """
    Дешёвая разовая проверка доступности OpenSearch (ping с коротким
    таймаутом). Добавлено после живого случая (2026-11-27): sync.py раньше
    вызывал index_tender() отдельно на КАЖДОЙ записи синка, и если OpenSearch
    не поднят, каждая такая попытка честно падала в IndexUnavailableError, но
    создание нового aiohttp-клиента + соединение на каждую из сотен записей
    ощутимо замедляло весь прогон (многочасовой бэкфилл при неработающем
    OpenSearch). Теперь sync.py проверяет доступность ОДИН раз в начале
    прогона и, если недоступен, не делает по индексации вообще ни одной
    попытки — вместо сотен одинаковых медленных обращений.
    """
    client = _client()
    try:
        return bool(await client.ping())
    except _TRANSPORT_ERRORS:
        return False
    finally:
        await client.close()


def _client() -> AsyncOpenSearch:
    settings = get_settings()
    return AsyncOpenSearch(hosts=[settings.opensearch_url], use_ssl=False, verify_certs=False)


async def ensure_index() -> None:
    client = _client()
    try:
        exists = await client.indices.exists(index=INDEX_NAME)
        if not exists:
            await client.indices.create(index=INDEX_NAME, body=INDEX_MAPPING)
        else:
            # Existing installations must receive additive mappings too;
            # merely changing INDEX_MAPPING does not alter a live index.
            await client.indices.put_mapping(index=INDEX_NAME, body=INDEX_MAPPING["mappings"])
    except _TRANSPORT_ERRORS as exc:
        raise IndexUnavailableError(f"OpenSearch недоступен: {exc}") from exc
    finally:
        await client.close()


async def index_tender(
    tender: Tender, *, customer_name: str | None = None, documents_text: str | None = None
) -> None:
    """
    customer_name передаётся явным параметром, а не читается через
    tender.customer — обращение к ленивой relationship вне активного
    eager-load вызывает SQLAlchemy MissingGreenlet под asyncpg (подтверждено
    вживую: на первом реальном прогоне sync.py с заказчиком, у которого
    реально заполнен customer_id, лежало именно здесь). Вызывающий код
    (app/sync.py) достаёт имя отдельным запросом в той же сессии, пока она
    ещё открыта.

    documents_text — необязательный параметр: при первичной индексации (сразу
    после сохранения тендера в sync.py) текста вложений ещё нет — документы
    обрабатываются отдельной Celery-задачей позже. Если не передан, поле в
    OpenSearch остаётся пустым до первого reindex_tender_documents_text().
    """
    client = _client()
    try:
        await client.index(
            index=INDEX_NAME,
            id=str(tender.id),
            body={
                "title": tender.title,
                "subject": tender.subject,
                "description": tender.description,
                "customer_name": customer_name,
                "participant_requirements": tender.participant_requirements,
                "advantages": tender.advantages,
                "delivery_address": tender.delivery_address,
                "documents_text": documents_text,
                "registry_number": tender.registry_number,
                "law": tender.law.value if tender.law else None,
                "status": tender.status.value if tender.status else None,
                "procedure_type": tender.procedure_type.value if tender.procedure_type else None,
                "region": tender.region,
                "delivery_region": tender.delivery_region,
                "sme_only": tender.sme_only,
                "bid_security_required": tender.bid_security_required,
                "contract_security_required": tender.contract_security_required,
                "independent_guarantee_required": tender.independent_guarantee_required,
                "advance_percent": float(tender.advance_percent) if tender.advance_percent is not None else None,
                "bid_security_percent": float(tender.bid_security_percent) if tender.bid_security_percent is not None else None,
                "contract_security_percent": float(tender.contract_security_percent) if tender.contract_security_percent is not None else None,
                "payment_terms": tender.payment_terms,
                "payment_after_delivery_days": tender.payment_after_delivery_days,
                "bid_security_form": tender.bid_security_form,
                "contract_security_form": tender.contract_security_form,
                "national_regime": tender.national_regime or [],
                "okpd2": tender.okpd2,
                "nmck": float(tender.nmck) if tender.nmck is not None else None,
                "submission_end_date": tender.submission_end_date.isoformat()
                if tender.submission_end_date
                else None,
            },
            refresh=True,
        )
    except _TRANSPORT_ERRORS as exc:
        raise IndexUnavailableError(f"OpenSearch недоступен: {exc}") from exc
    finally:
        await client.close()


async def reindex_tender_documents_text(tender_id: str, documents_text: str | None) -> None:
    """
    Частичное обновление ТОЛЬКО поля documents_text для уже существующей (или
    ещё не существующей) записи тендера в OpenSearch — вызывается из
    document_processing.py после того, как Celery-задача извлекла текст
    очередного вложения, а не из sync.py (на момент первичной индексации
    вложения ещё не обработаны).

    doc_as_upsert=True: если записи тендера в индексе ещё нет (документ
    обработался раньше, чем прошла первичная индексация тендера — редкая, но
    не невозможная гонка), создаём честную частичную запись с одним
    заполненным полем, а не падаем. Остальные поля дозаполнит обычная
    индексация из sync.py, которая использует полный index() и перезапишет
    документ целиком.
    """
    client = _client()
    try:
        await client.update(
            index=INDEX_NAME,
            id=tender_id,
            body={"doc": {"documents_text": documents_text}, "doc_as_upsert": True},
            refresh=True,
        )
    except _TRANSPORT_ERRORS as exc:
        raise IndexUnavailableError(f"OpenSearch недоступен: {exc}") from exc
    finally:
        await client.close()


async def search_tenders(
    *, q: str | None, law: str | None = None, region: str | None = None, page: int = 1, page_size: int = 25
) -> dict[str, Any]:
    client = _client()
    must: list[dict] = []
    filters: list[dict] = []

    if q:
        # documents_text включён в поиск сознательно с меньшим весом (без
        # буста) относительно title/subject — совпадение в самом названии
        # закупки обычно более релевантно, чем совпадение где-то в тексте
        # вложенного файла, но само вложение теперь ТОЖЕ ищется, а не
        # игнорируется (п. "критически важная функциональность" из
        # пользовательской спецификации).
        must.append(
            {
                "multi_match": {
                    "query": q,
                    "fields": [
                        "title^2", "subject", "description", "customer_name",
                        "documents_text", "participant_requirements", "advantages",
                        "delivery_address", "payment_terms", "bid_security_form", "contract_security_form",
                    ],
                    "fuzziness": "AUTO",
                }
            }
        )
    if law:
        filters.append({"term": {"law": law}})
    if region:
        filters.append({"term": {"region": region}})

    # Fetch the ranked candidate set first. SQL filters (NMCK, customer,
    # favorites, deadlines, etc.) must be applied before pagination; otherwise
    # a page can be underfilled and total becomes incorrect.
    result_limit = 10000
    body = {
        "query": {"bool": {"must": must or [{"match_all": {}}], "filter": filters}},
        "from": 0,
        "size": result_limit,
        "track_total_hits": True,
    }
    if q:
        # Подсветка совпадения внутри текста документа — иначе в выдаче
        # непонятно, ПОЧЕМУ закупка нашлась (в самом названии её может не
        # быть вообще, совпадение только в приложенном файле).
        body["highlight"] = {
            "fields": {"documents_text": {"fragment_size": 200, "number_of_fragments": 1}}
        }

    try:
        response = await client.search(index=INDEX_NAME, body=body)
    except _TRANSPORT_ERRORS as exc:
        raise IndexUnavailableError(f"OpenSearch недоступен: {exc}") from exc
    finally:
        await client.close()

    hits = response["hits"]
    document_snippets: dict[str, str] = {}
    for hit in hits["hits"]:
        fragments = hit.get("highlight", {}).get("documents_text")
        if fragments:
            document_snippets[hit["_id"]] = fragments[0]

    return {
        "total": hits["total"]["value"],
        "ids": [hit["_id"] for hit in hits["hits"]],
        "limit_reached": hits["total"]["value"] > result_limit,
        "document_snippets": document_snippets,
    }


async def search_tender_ids_all(
    *, q: str, law: str | None = None, region: str | None = None,
    batch_size: int = 1000, max_results: int = 100_000,
) -> tuple[list[str], int, bool]:
    """Полная выгрузка ID через scroll, не ограниченная max_result_window=10000."""
    client = _client()
    must = [{
        "multi_match": {
            "query": q,
            "fields": [
                "title^2", "subject", "description", "customer_name",
                "documents_text", "participant_requirements", "advantages",
                "delivery_address", "payment_terms", "bid_security_form", "contract_security_form",
            ],
            "fuzziness": "AUTO",
        }
    }] if q else [{"match_all": {}}]
    filters = []
    if law:
        filters.append({"term": {"law": law}})
    if region:
        filters.append({"term": {"region": region}})
    body = {
        "query": {"bool": {"must": must, "filter": filters}},
        "size": min(max(1, batch_size), 5000),
        "track_total_hits": True,
    }
    scroll_id = None
    ids: list[str] = []
    total = 0
    try:
        response = await client.search(index=INDEX_NAME, body=body, scroll="2m")
        scroll_id = response.get("_scroll_id")
        hits = response.get("hits", {})
        total_info = hits.get("total", 0)
        total = total_info.get("value", 0) if isinstance(total_info, dict) else int(total_info)
        while True:
            batch = hits.get("hits", [])
            if not batch:
                break
            remaining = max_results - len(ids)
            ids.extend(hit["_id"] for hit in batch[:remaining])
            if len(ids) >= max_results:
                break
            if not scroll_id:
                break
            response = await client.scroll(scroll_id=scroll_id, scroll="2m")
            scroll_id = response.get("_scroll_id", scroll_id)
            hits = response.get("hits", {})
        return ids, total, total > len(ids)
    except _TRANSPORT_ERRORS as exc:
        raise IndexUnavailableError(f"OpenSearch недоступен при полной выгрузке: {exc}") from exc
    finally:
        if scroll_id:
            try:
                await client.clear_scroll(scroll_id=scroll_id)
            except _TRANSPORT_ERRORS:
                pass
        await client.close()


_SEARCH_SYNONYMS: dict[str, tuple[str, ...]] = {
    "насосное оборудование": ("насосы", "насосная станция"),
    "насосы": ("насосное оборудование", "насосная станция"),
    "капитальный ремонт": ("капремонт",),
    "капремонт": ("капитальный ремонт",),
    "оргтехника": ("офисная техника",),
    "офисная техника": ("оргтехника",),
    "ноутбук": ("портативный компьютер",),
    "автомобиль": ("авто",),
}


def expand_search_term(term: str) -> list[str]:
    """Небольшой контролируемый словарь русских синонимов без широкого fuzzy-расширения."""
    normalized = " ".join(term.lower().split())
    return list(dict.fromkeys([term, *_SEARCH_SYNONYMS.get(normalized, ())]))


async def search_template_ids(filters: dict[str, Any], *, limit: int = 10000) -> list[str]:
    """Return matching tender IDs using the shared full-text index, including OCR text."""
    raw_terms = filters.get("include_terms") or filters.get("keywords") or []
    if isinstance(raw_terms, str):
        raw_terms = [raw_terms]
    legacy_q = filters.get("q") or filters.get("phrase")
    terms = [str(x).strip() for x in raw_terms if str(x).strip()]
    if legacy_q and str(legacy_q).strip():
        terms.insert(0, str(legacy_q).strip())
    terms = list(dict.fromkeys(terms))
    if not terms:
        return []

    mode = filters.get("match_mode", "any")
    fields = [
        "title^3", "subject^2", "description", "customer_name", "documents_text",
        "participant_requirements", "advantages", "delivery_address",
        "payment_terms", "bid_security_form", "contract_security_form",
    ]
    must = []
    should = []
    for term in terms:
        if mode == "phrase":
            clause = {"multi_match": {"query": term, "type": "phrase", "fields": fields}}
        else:
            variants = expand_search_term(term)
            variant_clauses = [
                {"multi_match": {"query": variant, "fields": fields, "operator": "and", "fuzziness": "AUTO"}}
                for variant in variants
            ]
            clause = {
                "bool": {
                    "should": variant_clauses,
                    "minimum_should_match": 1,
                }
            }
        (must if mode in ("all", "phrase") else should).append(clause)

    must_not = []
    excluded = filters.get("exclude_terms") or filters.get("excluded_terms") or []
    if isinstance(excluded, str):
        excluded = [excluded]
    for term in excluded:
        value = str(term).strip()
        if value:
            must_not.append({"multi_match": {"query": value, "type": "phrase", "fields": fields}})

    boolean = {"must": must or ([{"bool": {"should": should, "minimum_should_match": 1}}] if should else [{"match_all": {}}])}
    if must_not:
        boolean["must_not"] = must_not


    client = _client()
    try:
        response = await client.search(index=INDEX_NAME, body={"query": {"bool": boolean}, "size": limit, "_source": False})
        return [hit["_id"] for hit in response["hits"]["hits"]]
    except _TRANSPORT_ERRORS as exc:
        raise IndexUnavailableError(f"OpenSearch недоступен: {exc}") from exc
    finally:
        await client.close()
