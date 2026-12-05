"""
Скачивание файла вложения закупки по прямой ссылке (attachmentInfo/url из
извещения ЕИС, см. app/connectors/eis.py:_parse_attachments).

Переиспользует EisClient.download() — тот же ГОСТ-совместимый curl-транспорт,
что и для архивов извещений. Ссылки на файлы вида
.../44fz/filestore/public/1.0/download/... формально "public" (без токена),
но лежат на том же домене zakupki.gov.ru, для которого в этом проекте
подтверждённо работает только GOST-TLS туннель — поэтому честно используем
тот же транспорт, а не предполагаем, что обычный httpx сюда достучится.
individualPerson_token лишним заголовком не мешает, даже если конкретно этот
эндпоинт его не требует.
"""

from __future__ import annotations

from app.services.eis_client import EisClient, EisClientError


class DocumentFetchError(Exception):
    pass


async def fetch_document_bytes(url: str) -> bytes:
    client = EisClient()
    try:
        response = await client.download(url)
    except EisClientError as exc:
        raise DocumentFetchError(str(exc)) from exc

    if response.status_code != 200:
        raise DocumentFetchError(f"Скачивание файла вернуло HTTP {response.status_code}: {url}")
    body = response.body or b""
    prefix = body[:1024].lstrip().lower()
    if prefix.startswith((b"<!doctype html", b"<html", b"<?xml")) and (
        b"<html" in prefix or b"<!doctype html" in prefix
    ):
        excerpt = prefix[:180].decode("utf-8", errors="replace").replace("\\n", " ")
        raise DocumentFetchError(
            f"ЕИС вернула HTML вместо файла (возможна страница ошибки/авторизации): {excerpt}"
        )
    if not body:
        raise DocumentFetchError("ЕИС вернула пустой файл")
    return body
