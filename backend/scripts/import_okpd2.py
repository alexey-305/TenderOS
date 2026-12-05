"""Import the complete official OKPD2 export into PostgreSQL.

1. Download the current OKPD2 archive from https://rosstat.gov.ru/classification.
2. Extract the RAR archive; pass the CSV/XLS/XLSX/XML/JSON file inside it.
3. Run from the backend directory:
   python -m scripts.import_okpd2 path/to/okpd2.csv --version "ОК 034-2014, изменения по 148/2026"

The active dictionary is replaced only after the whole file passes validation.
"""
from __future__ import annotations

import argparse
import asyncio
from pathlib import Path

from sqlalchemy import delete

from app.database import async_session_maker
from app.models.okpd2 import Okpd2Code
from app.services.okpd2_import import parse_okpd2_file


async def run(path: Path, version: str) -> int:
    records = parse_okpd2_file(path)
    async with async_session_maker() as session:
        await session.execute(delete(Okpd2Code))
        session.add_all([
            Okpd2Code(
                code=row["code"], name=row["name"], parent_code=row["parent_code"],
                level=row["level"], is_group=row["is_group"], notes=row["notes"],
                source_version=version,
            )
            for row in records
        ])
        await session.commit()
    return len(records)


def main() -> None:
    parser = argparse.ArgumentParser(description="Загрузка полного классификатора ОКПД2")
    parser.add_argument("file", type=Path)
    parser.add_argument("--version", default="ОК 034-2014")
    args = parser.parse_args()
    count = asyncio.run(run(args.file, args.version))
    print(f"Импортировано кодов ОКПД2: {count}; редакция: {args.version}")


if __name__ == "__main__":
    main()
