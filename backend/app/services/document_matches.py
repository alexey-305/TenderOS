"""Evidence snippets for search matches in tender attachments."""

from __future__ import annotations

import re
import uuid
from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import TenderDocument
from app.services.search_index import expand_search_term

_PAGE_MARKER = re.compile(r"\[PAGE:(\d+)\]", re.IGNORECASE)
_WORD = re.compile(r"[\w-]+", re.UNICODE)


def profile_search_terms(filters: dict) -> list[str]:
    raw = filters.get("include_terms") or filters.get("keywords") or []
    if isinstance(raw, str):
        raw = [raw]
    query = filters.get("q") or filters.get("phrase")
    terms = ([str(query)] if query else []) + [str(value) for value in raw]
    return list(dict.fromkeys(value.strip() for value in terms if value and value.strip()))


def _find_wordform(text: str, term: str) -> tuple[int, str] | None:
    """Conservative prefix fallback for inflected Russian word forms."""
    tokens = [token.lower() for token in _WORD.findall(term) if len(token) >= 5]
    if not tokens:
        return None
    for match in _WORD.finditer(text):
        word = match.group(0).lower()
        for token in tokens:
            prefix = token[: max(4, len(token) - 2)]
            if word.startswith(prefix):
                return match.start(), match.group(0)
    return None


def _page_at(text: str, position: int) -> int | None:
    page = None
    for marker in _PAGE_MARKER.finditer(text, 0, position):
        page = int(marker.group(1))
    return page


def _snippet(text: str, position: int, matched: str, radius: int = 150) -> str:
    start = max(0, position - radius)
    end = min(len(text), position + len(matched) + radius)
    value = text[start:end]
    value = _PAGE_MARKER.sub("", value)
    return " ".join(value.split())


def build_document_fragment(
    text: str, offset: int, match_length: int, *, radius: int = 900
) -> dict:
    """Возвращает точный фрагмент извлечённого текста с диапазоном совпадения."""
    if offset < 0 or offset > len(text):
        raise ValueError("Позиция совпадения вне текста документа")
    end_match = min(len(text), offset + max(0, match_length))
    start = max(0, offset - radius)
    end = min(len(text), end_match + radius)
    raw_prefix = text[start:offset]
    raw_fragment = text[start:end]
    match_start = len(_PAGE_MARKER.sub("", raw_prefix))
    match_end = match_start + max(0, end_match - offset)
    page = _page_at(text, offset)
    cleaned = _PAGE_MARKER.sub("", raw_fragment)
    return {
        "text": cleaned,
        "match_start": match_start,
        "match_end": min(match_end, len(cleaned)),
        "page_number": page,
        "source_offset": offset,
    }


async def build_document_matches(
    session: AsyncSession,
    tender_ids: list[uuid.UUID],
    terms: list[str],
    *,
    per_tender_limit: int = 4,
) -> dict[str, list[dict]]:
    if not tender_ids or not terms:
        return {}
    rows = (
        await session.execute(
            select(TenderDocument).where(
                TenderDocument.tender_id.in_(tender_ids),
                TenderDocument.is_indexed.is_(True),
                TenderDocument.is_current.is_(True),
                TenderDocument.extracted_text.is_not(None),
            )
        )
    ).scalars().all()

    matches: dict[str, list[dict]] = defaultdict(list)
    for document in rows:
        text = document.extracted_text or ""
        for term in terms:
            found = None
            match_type = "literal"
            matched_term = term
            for variant in expand_search_term(term):
                pattern = re.compile(r"(?<![\w-])" + re.escape(variant) + r"(?![\w-])", re.IGNORECASE)
                match = pattern.search(text)
                if match:
                    found = (match.start(), match.group(0))
                    matched_term = match.group(0)
                    match_type = "literal" if variant.lower() == term.lower() else "synonym"
                    break
            if found is None:
                wordform = _find_wordform(text, term)
                if wordform:
                    found = wordform
                    matched_term = wordform[1]
                    match_type = "wordform"
            if found is None:
                continue
            position, matched_value = found
            tender_key = str(document.tender_id)
            matches[tender_key].append({
                "document_id": document.id,
                "file_name": document.file_name,
                "file_url": document.file_url,
                "matched_term": matched_term,
                "match_type": match_type,
                "page_number": _page_at(text, position),
                "match_offset": position,
                "match_length": len(matched_value),
                "snippet": _snippet(text, position, matched_value),
            })
            if len(matches[tender_key]) >= per_tender_limit:
                break
        if all(len(matches[str(tender_id)]) >= per_tender_limit for tender_id in tender_ids):
            break
    return dict(matches)
