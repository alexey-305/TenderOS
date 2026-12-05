"""Безопасная проверка реального подключения ЕИС 44-ФЗ и 223-ФЗ.

Запуск из каталога backend:
    python scripts/check_eis_connection.py
    python scripts/check_eis_connection.py --date 2026-12-04
    python scripts/check_eis_connection.py --include-protocols

Секреты не выводятся. Запросы выполняются напрямую к ЕИС, записи в БД не создаются.
"""
from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

# При запуске файла напрямую Python добавляет в sys.path каталог scripts,
# но не корень backend. Добавляем его, чтобы импорты app.* работали и при
# вызове `python scripts/check_eis_connection.py` из start-local.ps1.
BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import get_settings
from app.connectors.registry import get_connector


def parse_day(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("Ожидается дата YYYY-MM-DD") from exc


async def check_source(code: str, day: date, include_protocols: bool) -> bool:
    connector = get_connector(code)
    since = datetime(day.year, day.month, day.day, tzinfo=timezone.utc)
    law = "44-ФЗ" if code == "eis" else "223-ФЗ"
    ok = True

    print(f"\n[{law}] проверка извещений за {day.isoformat()}")
    try:
        refs = await connector.list_tenders(since=since)
        partial = getattr(connector, "last_sync_errors", [])
        print(f"  Получено извещений: {len(refs)}")
        if partial:
            ok = False
            print(f"  Частичная выдача: {len(partial)} ошибок (дата должна быть повторена)")
            for error in partial[:5]:
                print(f"  - {error[:400]}")
        else:
            print("  Все настроенные типы документов обработаны.")
    except Exception as exc:  # noqa: BLE001 — диагностический скрипт показывает сетевую причину
        ok = False
        print(f"  ОШИБКА: {type(exc).__name__}: {str(exc)[:1000]}")

    if include_protocols and hasattr(connector, "fetch_protocols"):
        print(f"[{law}] проверка протоколов за {day.isoformat()}")
        try:
            protocols = await connector.fetch_protocols(since=since)
            partial = getattr(connector, "last_protocol_errors", [])
            print(f"  Получено протоколов: {len(protocols)}")
            if partial:
                ok = False
                print(f"  Частичная выдача: {len(partial)} ошибок")
                for error in partial[:5]:
                    print(f"  - {error[:400]}")
            else:
                print("  Все настроенные типы протоколов обработаны.")
        except Exception as exc:  # noqa: BLE001
            ok = False
            print(f"  ОШИБКА: {type(exc).__name__}: {str(exc)[:1000]}")

    return ok


async def main(day: date, include_protocols: bool) -> int:
    settings = get_settings()
    print("Проверка конфигурации ЕИС")
    print(f"  EIS_TOKEN: {'задан' if settings.eis_token else 'НЕ ЗАДАН'}")
    regions = [
        value.strip() for value in settings.eis_org_regions.split(",") if value.strip()
    ] or ([settings.eis_org_region] if settings.eis_org_region else [])
    print(f"  EIS_ORG_REGIONS: {', '.join(regions) if regions else 'НЕ ЗАДАН'}")
    print(f"  EIS_BASE_URL: {settings.eis_base_url}")
    print(f"  EIS_CURL_BINARY: {settings.eis_curl_binary or 'НЕ ЗАДАН'}")
    if not settings.eis_token or not regions or not settings.eis_curl_binary:
        print("\nПроверка остановлена: заполните EIS_TOKEN, EIS_ORG_REGION или EIS_ORG_REGIONS и EIS_CURL_BINARY.")
        return 2

    results = []
    for code in ("eis", "eis223"):
        results.append(await check_source(code, day, include_protocols))

    if all(results):
        print("\nРЕЗУЛЬТАТ: оба источника ЕИС ответили без ошибок.")
        return 0
    print("\nРЕЗУЛЬТАТ: есть ошибки или неполные ответы; синхронизацию нельзя считать завершённой.")
    return 1


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    parser = argparse.ArgumentParser(description=__doc__)
    default_day = datetime.now(ZoneInfo("Europe/Moscow")).date() - timedelta(days=1)
    parser.add_argument("--date", type=parse_day, default=default_day, help="Дата публикации YYYY-MM-DD")
    parser.add_argument("--include-protocols", action="store_true", help="Проверить также протоколы 44-ФЗ и 223-ФЗ")
    args = parser.parse_args()
    sys.exit(asyncio.run(main(args.date, args.include_protocols)))
