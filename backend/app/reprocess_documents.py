"""Queue current tender-document versions for re-extraction/OCR.

Examples:
    python -m app.reprocess_documents --all-current
    python -m app.reprocess_documents --tender-id 00000000-0000-0000-0000-000000000000
"""
from __future__ import annotations

import argparse
import asyncio
import uuid

from app.database import fresh_session
from app.services.document_processing import mark_documents_for_reprocessing


async def _run(*, all_current: bool, tender_id: uuid.UUID | None) -> int:
    async with fresh_session() as session:
        count = await mark_documents_for_reprocessing(
            session,
            tender_id=None if all_current else tender_id,
        )
        return count


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    scope = parser.add_mutually_exclusive_group(required=True)
    scope.add_argument("--all-current", action="store_true", help="поставить в очередь все текущие редакции")
    scope.add_argument("--tender-id", type=uuid.UUID, help="поставить в очередь документы одной закупки")
    args = parser.parse_args()
    count = asyncio.run(_run(all_current=args.all_current, tender_id=args.tender_id))
    print(f"Поставлено в очередь повторной обработки: {count}")


if __name__ == "__main__":
    main()
