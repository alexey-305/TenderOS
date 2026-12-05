""""Диагностика локальной синхронизации ЕИС без вывода токенов и полного XML.

Запуск из backend:
    python scripts/diagnose_eis_sync.py
"""
from __future__ import annotations

import asyncio
import re
import sys
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit

# При запуске файла по пути Python добавляет в sys.path каталог scripts,
# но не корень backend. Добавляем его, чтобы импорт app работал без PYTHONPATH.
BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from sqlalchemy import select

from app.database import fresh_session
from app.models import Tender, TenderDocument, UnmatchedProtocol


def _digits(value: object) -> str:
    return re.sub(r"\\D", "", str(value or ""))


def _interesting_values(value, *, prefix="", depth=0):
    """Извлекает только поля, похожие на номера закупок/реестровые номера."""
    if depth > 7:
        return []
    found = []
    if isinstance(value, dict):
        for key, child in value.items():
            key_text = str(key)
            key_lower = key_text.lower()
            path = f"{prefix}.{key_text}" if prefix else key_text
            if any(part in key_lower for part in (
                "purchase", "notice", "registry", "reestr", "regnumber", "registrationnumber"
            )):
                if isinstance(child, (str, int, float)) and child not in ("", None):
                    found.append((path, str(child)[:180]))
            found.extend(_interesting_values(child, prefix=path, depth=depth + 1))
    elif isinstance(value, list):
        for index, child in enumerate(value[:30]):
            found.extend(_interesting_values(child, prefix=f"{prefix}[{index}]", depth=depth + 1))
    return found


async def main():
    async with fresh_session() as session:
        tenders = (await session.execute(
            select(Tender).order_by(Tender.publish_date.desc().nullslast())
        )).scalars().all()
        unmatched = (await session.execute(
            select(UnmatchedProtocol).order_by(UnmatchedProtocol.created_at.desc())
        )).scalars().all()
        documents = (await session.execute(
            select(TenderDocument).where(TenderDocument.is_current.is_(True))
        )).scalars().all()

        print("=== ЗАКУПКИ В БАЗЕ ===")
        print(f"Всего: {len(tenders)}")
        for tender in tenders:
            print(
                f"{tender.law.value if hasattr(tender.law, 'value') else tender.law} | "
                f"{tender.registry_number} | {tender.publish_date} | {tender.title[:130]}"
            )

        print("\\n=== НЕСОПОСТАВЛЕННЫЕ ПРОТОКОЛЫ ===")
        print(f"Всего: {len(unmatched)}")
        tender_by_exact = {str(t.registry_number).strip(): t for t in tenders}
        tender_by_digits = {_digits(t.registry_number): t for t in tenders if _digits(t.registry_number)}
        for item in unmatched:
            raw = item.raw_data or {}
            protocol = raw.get("raw_data") if isinstance(raw.get("raw_data"), dict) else raw
            purchase_number = str(item.purchase_number or "").strip()
            exact = tender_by_exact.get(purchase_number)
            normalized = tender_by_digits.get(_digits(purchase_number)) if purchase_number else None
            print(f"\\nID: {item.id}")
            print(
                f"source={item.source_code}; purchase_number={purchase_number!r}; "
                f"protocol={item.protocol_number!r}; type={item.protocol_type!r}; "
                f"document_type={item.source_type_code!r}; guid={item.source_document_guid!r}"
            )
            print(f"exact_match={exact.registry_number if exact else None}; "
                  f"digits_match={normalized.registry_number if normalized else None}")
            print(f"raw_keys={list(protocol.keys())[:60] if isinstance(protocol, dict) else type(protocol).__name__}")
            candidates = _interesting_values(protocol)
            for key, value in candidates[:30]:
                print(f"  {key} = {value!r}")
            if not candidates:
                print("  (в payload не найдено полей с названием purchase/notice/registry/reestr)")

        print("\\n=== ВЛОЖЕНИЯ ===")
        print(f"Текущих документов: {len(documents)}")
        hosts = Counter()
        for doc in documents:
            parsed = urlsplit(doc.file_url or "")
            hosts[parsed.netloc or "(нет host)"] += 1
            print(
                f"{doc.id} | {doc.file_name!r} | host={parsed.netloc or '(нет host)'} | "
                f"path={parsed.path or '(нет path)'} | attempts={getattr(doc, 'processing_attempts', 0)} | "
                f"needs_retry={doc.needs_reprocessing} | indexed={doc.is_indexed} | "
                f"error={(doc.processing_error or '')[:220]}"
            )
        print(f"\\nДомены вложений: {dict(hosts)}")


if __name__ == "__main__":
    asyncio.run(main())
