"""Полная проверка синхронизации ЕИС: извещения, протоколы, вложения и дедупликация.

Запуск из backend:
    python scripts/verify_eis_full_sync.py --since 2026-11-29 --until 2026-12-05

Скрипт выполняет реальные запросы к ЕИС и сохраняет результаты в PostgreSQL.
Токен и содержимое исходных документов в консоль не выводятся.
"""
from __future__ import annotations

import argparse
import asyncio
from collections import Counter
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
from pathlib import Path
import sys

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import select

from app.database import fresh_session
from app.models import Tender, TenderDocument, TenderOrigin, TenderProtocol, TenderSource, UnmatchedProtocol
from app.services.document_processing import process_pending_documents
from app.sync import sync_protocols, sync_source


SOURCE_CODES = ("eis", "eis223")


def parse_day(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("Ожидается дата YYYY-MM-DD") from exc


async def snapshot() -> dict:
    async with fresh_session() as session:
        sources = (
            await session.execute(select(TenderSource).where(TenderSource.code.in_(SOURCE_CODES)))
        ).scalars().all()
        source_ids = [source.id for source in sources]
        origins = (
            await session.execute(select(TenderOrigin).where(TenderOrigin.source_id.in_(source_ids)))
        ).scalars().all() if source_ids else []
        tender_ids = list({origin.tender_id for origin in origins})
        documents = (
            await session.execute(select(TenderDocument).where(TenderDocument.tender_id.in_(tender_ids)))
        ).scalars().all() if tender_ids else []
        protocols = (
            await session.execute(select(TenderProtocol).where(TenderProtocol.tender_id.in_(tender_ids)))
        ).scalars().all() if tender_ids else []
        unmatched_protocols = (
            await session.execute(
                select(UnmatchedProtocol).where(UnmatchedProtocol.source_code.in_(SOURCE_CODES))
            )
        ).scalars().all()

        origin_keys = Counter((origin.source_id, origin.external_id) for origin in origins)
        document_keys = Counter(
            (document.tender_id, document.file_url)
            for document in documents if document.file_url
        )
        protocol_guid_keys = Counter(
            (protocol.tender_id, protocol.source_document_guid)
            for protocol in protocols if protocol.source_document_guid
        )
        protocol_fallback_keys = Counter(
            (
                protocol.tender_id,
                protocol.protocol_type,
                protocol.protocol_number,
                protocol.source_type_code,
                protocol.published_at if not protocol.protocol_number else None,
            )
            for protocol in protocols if not protocol.source_document_guid
        )

        return {
            "sources": {source.code: source for source in sources},
            "tenders": len(tender_ids),
            "origins": len(origins),
            "origin_xml": sum(bool((origin.raw_payload or {}).get("__source_xml__")) for origin in origins),
            "documents": len(documents),
            "documents_indexed": sum(bool(document.is_indexed) for document in documents),
            "documents_pending": sum(
                not document.is_indexed and not document.processing_error for document in documents
            ),
            "documents_failed": sum(bool(document.processing_error) for document in documents),
            "protocols": len(protocols),
            "protocol_xml": sum(bool((protocol.raw_data or {}).get("__source_xml__")) for protocol in protocols),
            "unmatched_protocols": len(unmatched_protocols),
            "unmatched_protocol_xml": sum(
                bool(((item.raw_data or {}).get("raw_data") or {}).get("__source_xml__"))
                for item in unmatched_protocols
            ),
            "duplicate_origins": sum(count - 1 for count in origin_keys.values() if count > 1),
            "duplicate_documents": sum(count - 1 for count in document_keys.values() if count > 1),
            "duplicate_protocol_guids": sum(count - 1 for count in protocol_guid_keys.values() if count > 1),
            "duplicate_protocol_fallback": sum(count - 1 for count in protocol_fallback_keys.values() if count > 1),
        }


async def process_documents(max_batches: int) -> int:
    total = 0
    for _ in range(max_batches):
        async with fresh_session() as session:
            processed = await process_pending_documents(session)
            await session.commit()
        total += processed
        if processed == 0:
            break
    return total


def print_snapshot(label: str, data: dict) -> None:
    print(f"\n{label}")
    print(f"  Закупок с источником ЕИС: {data['tenders']}")
    print(f"  Записей источников: {data['origins']} (с исходным XML: {data['origin_xml']})")
    print(
        f"  Документов: {data['documents']} "
        f"(текст извлечён: {data['documents_indexed']}, "
        f"ожидают: {data['documents_pending']}, ошибки: {data['documents_failed']})"
    )
    print(f"  Протоколов в БД: {data['protocols']} (с исходным XML: {data['protocol_xml']})")
    print(
        f"  Несопоставленных протоколов: {data['unmatched_protocols']} "
        f"(с исходным XML: {data['unmatched_protocol_xml']})"
    )
    print(
        "  Дубли: "
        f"извещения={data['duplicate_origins']}, "
        f"документы={data['duplicate_documents']}, "
        f"протоколы GUID={data['duplicate_protocol_guids']}, "
        f"протоколы без GUID={data['duplicate_protocol_fallback']}"
    )


async def main(since: date, until: date, max_document_batches: int) -> int:
    if until < since:
        raise SystemExit("--until не может быть раньше --since")

    print("Полная синхронизация ЕИС")
    print(f"Период публикации: {since.isoformat()} — {until.isoformat()}")
    print("Источники: ЕИС 44-ФЗ и ЕИС 223-ФЗ")
    before = await snapshot()
    print_snapshot("Состояние до запуска", before)

    for code in SOURCE_CODES:
        print(f"\n[{code}] загрузка извещений и связанных сведений...")
        await sync_source(code, since_date=since, until_date=until)

    protocol_results = {}
    for code in SOURCE_CODES:
        print(f"\n[{code}] загрузка протоколов...")
        stats = await sync_protocols(code, since_date=since, until_date=until)
        protocol_results[code] = stats
        print(
            f"  Получено: {stats['fetched']}; применено к закупкам: {stats['applied']}; "
            f"сохранено несопоставленных: {stats['skipped']}; ошибок: {stats['errors']}"
        )
        for type_code, type_stats in stats.get("by_type", {}).items():
            print(
                f"    Тип {type_code}: успешных запросов={type_stats.get('requests_ok', 0)}, "
                f"архивов={type_stats.get('archives', 0)}, XML={type_stats.get('xml_parsed', 0)}, "
                f"ошибок={type_stats.get('errors', 0)}"
            )

    print("\nОбработка вложений извещений и протоколов...")
    processed_documents = await process_documents(max_document_batches)
    print(f"  Успешно обработано документов за этот запуск: {processed_documents}")

    after = await snapshot()
    print_snapshot("Состояние после запуска", after)

    print("\nИзменения за запуск")
    for key, label in (
        ("origins", "новых/обновлённых записей источника"),
        ("origin_xml", "записей с сохранённым XML извещения"),
        ("documents", "документов"),
        ("documents_indexed", "документов с извлечённым текстом"),
        ("protocols", "сохранённых протоколов"),
        ("protocol_xml", "протоколов с сохранённым исходным XML"),
        ("unmatched_protocols", "сохранённых несопоставленных протоколов"),
        ("unmatched_protocol_xml", "несопоставленных протоколов с исходным XML"),
    ):
        print(f"  {label}: {after[key] - before[key]:+d}")

    protocol_errors = any(stats["errors"] > 0 for stats in protocol_results.values())
    unmatched_count = sum(stats["skipped"] for stats in protocol_results.values())
    if unmatched_count:
        print(
            f"\nНесопоставленных протоколов: {unmatched_count}. "
            "Они сохранены отдельно вместе с исходными данными и XML; "
            "сопоставление повторится после появления карточки закупки."
        )
    if protocol_errors:
        print(
            "\nВНИМАНИЕ: загрузка протоколов неполная из-за ошибок источника/разбора. "
            "Проверьте ошибки ЕИС в логах."
        )

    duplicate_total = (
        after["duplicate_origins"]
        + after["duplicate_documents"]
        + after["duplicate_protocol_guids"]
        + after["duplicate_protocol_fallback"]
    )
    if duplicate_total:
        print(f"\nВНИМАНИЕ: обнаружены дубли, суммарно: {duplicate_total}")
        return 2

    if after["origin_xml"] < after["origins"]:
        print("\nВНИМАНИЕ: у части ранее сохранённых извещений нет исходного XML.")
        print("Это ожидаемо для записей, загруженных до установки данного обновления.")
    if after["protocol_xml"] < after["protocols"]:
        print("\nВНИМАНИЕ: у части ранее сохранённых протоколов нет исходного XML.")
        print("Это ожидаемо для записей, загруженных до установки данного обновления.")

    if after["documents_pending"] or after["documents_failed"]:
        print("\nПроверка загрузки вложений неполная: проверьте ошибки document_processing в логах.")
        return 1
    if protocol_errors:
        return 1

    print("\nПроверка завершена. Данные сохранены в PostgreSQL; повторный запуск можно использовать для проверки идемпотентности.")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    today = datetime.now(ZoneInfo("Europe/Moscow")).date()
    parser.add_argument("--since", type=parse_day, default=today - timedelta(days=6))
    parser.add_argument("--until", type=parse_day, default=today)
    parser.add_argument("--max-document-batches", type=int, default=10)
    args = parser.parse_args()
    raise SystemExit(asyncio.run(main(args.since, args.until, max(1, args.max_document_batches))))
