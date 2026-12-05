"""
Синхронизация источников закупок — пока запускается вручную, станет телом
Celery-задачи на этапе 8 (мониторинг/планировщик), логика уже сейчас та же.

Запуск: python -m app.sync            — все источники с зарегистрированным коннектором
        python -m app.sync eis        — конкретный источник
        python -m app.sync eis --since 2026-11-18 --until 2026-11-25
            — переобойти диапазон дат задним числом (например, чтобы уже
            загруженные ранее закупки обновились новыми/исправленными
            полями без ожидания, пока придёт новое извещение). ЕИС API не
            умеет период одним запросом (periodInfo/exactDate — всегда
            ОДНА дата), поэтому это именно цикл по дням, день за днём.
        python -m app.sync eis --protocols --since 2026-11-18 --until 2026-11-25
        python -m app.sync eis223 --protocols --since 2026-11-18 --until 2026-11-25
            — отдельно забрать протоколы 44-ФЗ или 223-ФЗ и дополнить ими
            существующие закупки. Для 223-ФЗ загружаются публичные типы
            протоколов из nsiDocumentTypes223, включая PAEP и отмены; полный
            payload, заявки, лоты и приложения сохраняются в tender_protocols.

Честно обновляет TenderSource: last_polled_at всегда, last_success_at и
records_fetched_total только при реальном успехе, error_count — при ошибках.
Если источник архитектурно описан, но коннектор не реализован или недоступен
(нет токена, нет публичного API), статус и причина берутся из самого
исключения, а не подменяются.

Каждая запись из list_tenders проводится через get_tender_card ->
дедупликацию (app.services.dedup) -> индексацию в OpenSearch
(app.services.search_index). Отдельная запись, по которой коннектор не
смог отдать карточку (ConnectorUnavailableError/NotImplementedError —
например, разбор архива ЕИС ещё не реализован) пропускается с
предупреждением в лог, а не превращается в наполовину заполненный Tender.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import select

from app.config import get_settings
from app.connectors.base import ConnectorError, ConnectorUnavailableError
from app.connectors.registry import CONNECTORS, get_connector
from app.database import fresh_session
from app.models import Organization, SourceStatus, TenderSource, Tender, UnmatchedProtocol
from app.services.dedup import apply_protocol, upsert_tender_from_card
from app.services.search_index import (
    IndexUnavailableError,
    build_documents_text,
    index_tender,
    is_available as opensearch_is_available,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("sync")


async def sync_source(
    code: str,
    *,
    since_date: date | None = None,
    until_date: date | None = None,
) -> None:
    """
    since_date/until_date — необязательный диапазон дат (включительно) для
    принудительного переобхода задним числом. Если не задан — для ЕИС
    строится диапазон от даты последнего успешного курсора до сегодняшнего
    дня: API принимает только одну exactDate, поэтому после простоя требуется
    догонять каждый день отдельным запросом. Для прочих коннекторов сохраняется
    их обычный timestamp-курсор. При явном диапазоне выполняется цикл по дням.
    """
    async with fresh_session() as session:
        result = await session.execute(select(TenderSource).where(TenderSource.code == code))
        source = result.scalar_one_or_none()
        if source is None:
            logger.error("Источник '%s' не найден в реестре (TenderSource) — запустите seed_sources", code)
            return

        source.last_polled_at = datetime.now(timezone.utc)

        try:
            connector = get_connector(code)
        except KeyError as exc:
            logger.error("[%s] %s", code, exc)
            await session.commit()
            return

        # Разовая проверка доступности OpenSearch — раньше index_tender()
        # вызывался и честно падал отдельно на КАЖДОЙ записи, что при
        # неработающем OpenSearch ощутимо тормозило весь прогон (на
        # бэкфилле за несколько дней счёт шёл на часы — живой случай,
        # 2026-11-27). Теперь проверяем один раз и, если недоступен, не
        # делаем ни одной попытки индексации за весь прогон.
        opensearch_ok = await opensearch_is_available()
        if not opensearch_ok:
            logger.warning(
                "[%s] OpenSearch недоступен — индексация будет пропущена для всего этого прогона "
                "(тендеры всё равно сохраняются в Postgres)",
                code,
            )

        if since_date is not None:
            end = until_date or since_date
            days = [since_date + timedelta(days=i) for i in range((end - since_date).days + 1)]
            since_values: list[datetime | None] = [
                datetime(d.year, d.month, d.day, tzinfo=timezone.utc) for d in days
            ]
        elif code in {"eis", "eis223", "eis615"}:
            # getDocsByOrgRegion принимает только одну exactDate. После
            # простоя догоняем пропущенные дни отдельными запросами, но
            # ограничиваем размер одной транзакции.
            moscow = ZoneInfo("Europe/Moscow")
            today = datetime.now(moscow).date()
            if source.last_success_at is None:
                # Первичная загрузка не должна ограничиваться только вчерашним
                # днём: забираем настраиваемую историю, затем догоняем её
                # пакетами EIS_NOTICE_BATCH_DAYS.
                initial_days = max(1, get_settings().eis_initial_lookback_days)
                start_day = today - timedelta(days=initial_days - 1)
            else:
                last_success = source.last_success_at
                if last_success.tzinfo is None:
                    last_success = last_success.replace(tzinfo=timezone.utc)
                last_success_local = last_success.astimezone(moscow)
                start_day = last_success_local.date()
                # Маркер 23:59:59 по Москве означает завершённую дату.
                # Ошибочная дата хранится в 00:00 UTC (03:00 МСК) и
                # повторяется без сдвига.
                if last_success_local.hour == 23 and last_success_local.minute == 59:
                    start_day += timedelta(days=1)
            batch_days = max(1, get_settings().eis_notice_batch_days)
            catchup_end_day = min(today, start_day + timedelta(days=batch_days - 1))
            catchup_in_progress = catchup_end_day < today
            days = [
                start_day + timedelta(days=i)
                for i in range((catchup_end_day - start_day).days + 1)
            ]
            since_values = [
                datetime(d.year, d.month, d.day, tzinfo=timezone.utc) for d in days
            ]
        else:
            since_values = [source.last_success_at]
            catchup_end_day = None
            catchup_in_progress = False

        total_refs = 0
        persisted = 0
        skipped = 0
        first_failed_day: date | None = None

        for since_value in since_values:
            try:
                refs = await connector.list_tenders(since=since_value)
            except ConnectorUnavailableError as exc:
                source.status = SourceStatus.UNAVAILABLE
                source.unavailability_reason = str(exc)
                if code in {"eis", "eis223", "eis615"} and since_value is not None:
                    # Курсор остаётся на дне сбоя; предыдущие дни уже сохранены.
                    source.last_success_at = datetime.combine(
                        since_value.date(), datetime.min.time(), tzinfo=timezone.utc
                    )
                    # Повторно сопоставляем ранее сохранённые протоколы после появления
        # карточек закупок. Исходные данные не теряются при временном разрыве
        # порядка публикации извещения и протокола.
        reconciled_protocols = 0
        if code in {"eis", "eis223"}:
            pending_protocols = (
                await session.execute(
                    select(UnmatchedProtocol).where(
                        UnmatchedProtocol.source_code == code,
                        UnmatchedProtocol.purchase_number.is_not(None),
                    )
                )
            ).scalars().all()
            for pending_protocol in pending_protocols:
                matching_tender = await session.execute(
                    select(Tender.id).where(
                        Tender.registry_number == pending_protocol.purchase_number
                    ).limit(1)
                )
                if matching_tender.scalar_one_or_none() is None:
                    continue
                await apply_protocol(
                    session, pending_protocol.raw_data, source_code=code
                )
                reconciled_protocols += 1
            if reconciled_protocols:
                logger.info(
                    "[%s] повторно сопоставлено ранее полученных протоколов: %d",
                    code, reconciled_protocols,
                )

        source.records_fetched_total += persisted
                logger.warning("[%s] источник недоступен: %s", code, exc)
                await session.commit()
                return
            except ConnectorError as exc:
                source.status = SourceStatus.DEGRADED
                source.error_count += 1
                source.unavailability_reason = str(exc)
                failed_day = since_value.date() if since_value is not None else None
                if failed_day is not None and (first_failed_day is None or failed_day < first_failed_day):
                    first_failed_day = failed_day
                logger.error("[%s] ошибка коннектора (дата %s): %s", code, since_value, exc)
                continue

            total_refs += len(refs)

            # Коннектор может вернуть успешно разобранные архивы и одновременно
            # сообщить об ошибках отдельных типов/архивов. Сохраняем полезные
            # данные, но не двигаем дневной курсор через неполную дату.
            partial_errors = getattr(connector, "last_sync_errors", [])
            if partial_errors:
                failed_day = since_value.date() if since_value is not None else None
                if failed_day is not None and (first_failed_day is None or failed_day < first_failed_day):
                    first_failed_day = failed_day
                source.error_count += 1
                source.unavailability_reason = (
                    f"Частичная загрузка за {failed_day.isoformat() if failed_day else 'неизвестную дату'}: "
                    + "; ".join(partial_errors[:10])
                )[:2000]
                logger.warning(
                    "[%s] частичная загрузка за %s: %d ошибок; дата будет повторена",
                    code, failed_day, len(partial_errors),
                )

            for ref in refs:
                try:
                    card = await connector.get_tender_card(ref.external_id)
                    defaults = connector.extract_tender_defaults(card)
                    upsert_result = await upsert_tender_from_card(
                        session, source_code=code, card=card, defaults=defaults
                    )
                except (ConnectorUnavailableError, NotImplementedError) as exc:
                    skipped += 1
                    logger.info("[%s] пропущена запись %s: %s", code, ref.external_id, exc)
                    continue
                except ConnectorError as exc:
                    skipped += 1
                    source.error_count += 1
                    logger.error("[%s] ошибка обработки %s: %s", code, ref.external_id, exc)
                    continue

                customer_name = None
                if upsert_result.tender.customer_id:
                    customer = await session.get(Organization, upsert_result.tender.customer_id)
                    customer_name = customer.name if customer else None

                if opensearch_ok:
                    try:
                        # ВАЖНО: index_tender() делает полный client.index(), который
                        # перезаписывает документ целиком. Без явной передачи
                        # documents_text каждый повторный sync (sync запускается
                        # периодически — Celery beat, см. app/celery_app.py) стирал бы
                        # уже накопленный текст вложений обратно в null — найдено при
                        # добавлении этого поля, не живой баг на проде, но реальный
                        # регресс, который иначе проявился бы на первом же повторном
                        # прогоне после обработки документов.
                        documents_text = await build_documents_text(session, upsert_result.tender.id)
                        await index_tender(
                            upsert_result.tender, customer_name=customer_name, documents_text=documents_text
                        )
                    except IndexUnavailableError as exc:
                        # Запись в Postgres успешна — индексация в OpenSearch может
                        # догнать позже (переиндексация), это не повод откатывать запись.
                        # Раз один ping в начале прогона прошёл, а эта конкретная
                        # попытка всё же упала — OpenSearch мог упасть посреди
                        # прогона; честно логируем именно эту запись, но не
                        # возвращаемся к проверке на каждой следующей.
                        logger.warning("[%s] тендер сохранён, но не проиндексирован: %s", code, exc)

                persisted += 1

        source.records_fetched_total += persisted
        if code in {"eis", "eis223", "eis615"} and since_date is None:
            if first_failed_day is not None:
                source.last_success_at = datetime.combine(
                    first_failed_day, datetime.min.time(), tzinfo=timezone.utc
                )
                source.status = SourceStatus.DEGRADED
                details = source.unavailability_reason
                source.unavailability_reason = (
                    f"Не завершена синхронизация за {first_failed_day.isoformat()}; "
                    "следующий запуск повторит этот день"
                    + (f". Причины: {details}" if details else "")
                )[:2000]
            elif catchup_in_progress:
                # Маркер конца обработанного дня: следующий цикл начнётся
                # со следующей даты. Ошибочная дата, напротив, хранится в 00:00
                # и будет повторена.
                source.last_success_at = datetime.combine(
                    catchup_end_day, datetime.min.time().replace(hour=20, minute=59, second=59),
                    tzinfo=timezone.utc,
                )
                source.status = SourceStatus.DEGRADED
                source.unavailability_reason = (
                    f"Выполняется догрузка истории; обработано по {catchup_end_day.isoformat()}"
                )
            else:
                source.status = SourceStatus.ACTIVE if persisted or not skipped else source.status
                source.last_success_at = datetime.now(timezone.utc)
                source.unavailability_reason = None
        else:
            source.status = SourceStatus.ACTIVE if persisted or not skipped else source.status
            source.last_success_at = datetime.now(timezone.utc)
            source.unavailability_reason = None
        logger.info(
            "[%s] найдено записей: %d, сохранено: %d, пропущено: %d", code, total_refs, persisted, skipped
        )

        await session.commit()


async def sync_protocols(
    code: str, *, since_date: date, until_date: date | None = None
) -> dict[str, int]:
    """
    Отдельный поток от sync_source: забирает протоколы 44-ФЗ или 223-ФЗ
    (для 223-ФЗ — все настроенные публичные documentType223, включая PAEP
    и отмены) и дозаполняет ими существующие закупки через apply_protocol.
    Возвращает счётчики фактически полученных, применённых и не связанных
    с закупкой протоколов, а также ошибок частичной/полной загрузки.
    """
    connector = get_connector(code)
    if not hasattr(connector, "fetch_protocols"):
        logger.error("[%s] коннектор не поддерживает fetch_protocols", code)
        return {"fetched": 0, "applied": 0, "skipped": 0, "errors": 1}

    end = until_date or since_date
    days = [since_date + timedelta(days=i) for i in range((end - since_date).days + 1)]

    fetched = 0
    applied = 0
    skipped = 0
    errors = 0
    type_stats_total: dict[str, dict[str, int]] = {}
    async with fresh_session() as session:
        for day in days:
            since_value = datetime(day.year, day.month, day.day, tzinfo=timezone.utc)
            try:
                protocols = await connector.fetch_protocols(since=since_value)
                fetched += len(protocols)
                for type_code, daily_stats in getattr(connector, "last_protocol_type_stats", {}).items():
                    total = type_stats_total.setdefault(
                        type_code, {"requests_ok": 0, "archives": 0, "xml_parsed": 0, "errors": 0}
                    )
                    for metric in total:
                        total[metric] += int(daily_stats.get(metric, 0))
                partial_errors = getattr(connector, "last_protocol_errors", [])
                if partial_errors:
                    errors += len(partial_errors)
                    logger.warning(
                        "[%s] частичная загрузка протоколов за %s: %d ошибок; "
                        "скользящее окно повторит дату при следующем запуске",
                        code, day, len(partial_errors),
                    )
            except ConnectorError as exc:
                errors += 1
                logger.error("[%s] ошибка получения протоколов (дата %s): %s", code, day, exc)
                continue

            for protocol in protocols:
                tender = await apply_protocol(session, protocol, source_code=code)
                if tender is None:
                    skipped += 1
                    continue
                applied += 1

        await session.commit()

    for type_code, stats in type_stats_total.items():
        logger.info(
            "[%s] тип протокола %s: запросов успешно=%d, архивов=%d, XML разобрано=%d, ошибок=%d",
            code, type_code, stats.get("requests_ok", 0), stats.get("archives", 0),
            stats.get("xml_parsed", 0), stats.get("errors", 0),
        )
    logger.info(
        "[%s] протоколы: получено %d, применено %d, сохранено несопоставленных %d, ошибок %d",
        code, fetched, applied, skipped, errors,
    )
    return {"fetched": fetched, "applied": applied, "skipped": skipped, "errors": errors, "by_type": type_stats_total}

async def sync_all() -> None:
    for code in CONNECTORS:
        await sync_source(code)


def _parse_cli_date(value: str) -> date:
    return datetime.strptime(value, "%Y-%m-%d").date()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", nargs="?", default=None, help="код источника, например eis")
    parser.add_argument("--since", type=_parse_cli_date, default=None, help="YYYY-MM-DD, начало диапазона (включительно)")
    parser.add_argument("--until", type=_parse_cli_date, default=None, help="YYYY-MM-DD, конец диапазона (включительно), по умолчанию = --since")
    parser.add_argument("--protocols", action="store_true", help="забрать протоколы подведения итогов вместо извещений")
    args = parser.parse_args()

    if args.since and not args.source:
        parser.error("--since требует явного источника (например: python -m app.sync eis --since ...)")
    if args.protocols and not args.source:
        parser.error("--protocols требует явного источника (например: python -m app.sync eis --protocols ...)")
    if args.protocols and not args.since:
        parser.error("--protocols требует --since (хотя бы один день)")

    if args.protocols:
        asyncio.run(sync_protocols(args.source, since_date=args.since, until_date=args.until))
    elif args.source:
        asyncio.run(sync_source(args.source, since_date=args.since, until_date=args.until))
    else:
        asyncio.run(sync_all())
