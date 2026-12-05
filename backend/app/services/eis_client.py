"""
Клиент к SOAP-сервису ЕИС (int.zakupki.gov.ru) поверх GOST-TLS.

Стандартный httpx/requests не умеет в ГОСТ-шифры, поэтому основной транспорт —
вызов системного curl, собранного с поддержкой ГОСТ (КриптоПро CSP на Mac даёт
/opt/cprocsp/bin/curl; на Windows — через stunnel-msspi на локальный порт,
см. EIS_BASE_URL в .env, указывающий на 127.0.0.1:<port> при использовании
stunnel — туннель сам терминирует ГОСТ-TLS, так что в эту сторону достаточно
обычного system curl, EIS_CURL_BINARY=curl).

Подтверждено на реальном сервере (2026-11-18, через рабочий GOST-TLS туннель):
токен передаётся НЕ HTTP-заголовком Authorization, а внутри самого SOAP-
конверта (<soapenv:Header><individualPerson_token>...), поэтому этот клиент
больше не добавляет Authorization сам — конверт уже содержит токен, собранный
в app/connectors/eis.py. Для скачивания самого архива (отдельный GET по
ссылке archiveUrl из ответа) токен, наоборот, идёт HTTP-заголовком
individualPerson_token — это отдельный метод download().
"""

from __future__ import annotations

import asyncio
import subprocess
from dataclasses import dataclass

from app.config import get_settings

SOAP_ACTION_GET_DOCS_IP = "http://zakupki.gov.ru/fz44/queue/ws/get-docs-ip"


@dataclass
class EisResponse:
    status_code: int
    body: str


@dataclass
class EisBinaryResponse:
    status_code: int
    body: bytes


class EisClientError(RuntimeError):
    pass


class EisClient:
    def __init__(self) -> None:
        self.settings = get_settings()

    def _extra_args(self) -> list[str]:
        return self.settings.eis_curl_extra_args.split() if self.settings.eis_curl_extra_args else []

    def _require_transport(self) -> None:
        if not self.settings.eis_token:
            raise EisClientError(
                "EIS_TOKEN не задан — получите токен на pmd.zakupki.gov.ru/pmd/lk/token"
            )
        if not self.settings.eis_curl_binary:
            raise EisClientError(
                "EIS_CURL_BINARY не задан: стандартные HTTP-клиенты не поддерживают GOST-TLS, "
                "нужен ГОСТ-совместимый curl (КриптоПро) либо локальный stunnel-туннель, "
                "терминирующий GOST-TLS (тогда достаточно обычного curl)"
            )

    async def get_docs_ip(self, request_xml: str) -> EisResponse:
        """POST SOAP-запроса к getDocsIP. Токен уже должен быть внутри request_xml."""
        self._require_transport()
        url = f"{self.settings.eis_base_url}/getDocsIP"
        cmd = [
            self.settings.eis_curl_binary,
            "-sS",
            *self._extra_args(),
            "--http1.1",
            "-w",
            "\n%{http_code}",
            "-H",
            "Content-Type: text/xml; charset=utf-8",
            "-H",
            f"SOAPAction: {SOAP_ACTION_GET_DOCS_IP}",
            "-H",
            "Connection: close",
            "--data-binary",
            "@-",
            url,
        ]

        def _run() -> subprocess.CompletedProcess[str]:
            return subprocess.run(
                cmd,
                input=request_xml,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=60,
            )

        try:
            proc = await asyncio.to_thread(_run)
        except subprocess.TimeoutExpired as exc:
            raise EisClientError(f"Тайм-аут SOAP-запроса к ЕИС ({exc.timeout} сек.)") from exc
        except (FileNotFoundError, OSError) as exc:
            raise EisClientError(f"Не удалось запустить GOST-TLS curl для ЕИС: {exc}") from exc
        if proc.returncode != 0:
            stderr = (proc.stderr or "").strip()
            stdout_tail = (proc.stdout or "")[:500]
            raise EisClientError(
                f"curl завершился с кодом {proc.returncode}: stderr={stderr!r} stdout={stdout_tail!r}"
            )

        output = proc.stdout.rsplit("\n", 1)
        if len(output) != 2:
            raise EisClientError(f"Не удалось разобрать ответ curl: {proc.stdout[:500]}")

        body, status_code = output
        return EisResponse(status_code=int(status_code), body=body)

    async def download(self, url: str, *, timeout: int = 120) -> EisBinaryResponse:
        """
        GET по ссылке archiveUrl или публичному URL вложения из XML ЕИС.

        Архивы интеграционного шлюза требуют individualPerson_token.
        Публичные вложения zakupki.gov.ru доступны по прямой ссылке и не
        должны получать персональный токен в HTTP-заголовке. Для filestore
        учитываем HTTP-редиректы: URL вида file.html может перенаправлять
        на фактическое хранилище файла.
        """
        self._require_transport()
        from urllib.parse import urlsplit

        parsed = urlsplit(url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise EisClientError("Некорректный URL документа ЕИС")
        host = parsed.hostname.lower()
        # Не используем endswith(".zakupki.gov.ru"): интеграционный шлюз
        # int.zakupki.gov.ru тоже является поддоменом и требует токен.
        is_public_portal = host in {"zakupki.gov.ru", "www.zakupki.gov.ru"}

        cmd = [
            self.settings.eis_curl_binary,
            "-sS",
            *self._extra_args(),
            "--location",
            "--max-redirs", "5",
            "--connect-timeout", "20",
            "-A", "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36",
            "-H", "Accept: */*",
            "-H", "Connection: close",
            "-w",
            "\n%{http_code}",
        ]
        if is_public_portal:
            # Вложения на основном публичном сайте не требуют интеграционного
            # токена. Не передаём секретный заголовок порталу/редиректам.
            cmd.extend(["-H", "Referer: https://zakupki.gov.ru/"])
        else:
            # Для архивов интеграционного API сохраняем подтверждённую схему.
            cmd.extend(["-H", f"individualPerson_token: {self.settings.eis_token}"])
        cmd.append(url)

        def _run() -> subprocess.CompletedProcess[bytes]:
            return subprocess.run(cmd, capture_output=True, timeout=timeout)

        try:
            proc = await asyncio.to_thread(_run)
        except subprocess.TimeoutExpired as exc:
            raise EisClientError(f"Тайм-аут скачивания файла ЕИС ({exc.timeout} сек.)") from exc
        except (FileNotFoundError, OSError) as exc:
            raise EisClientError(f"Не удалось запустить curl для скачивания файла ЕИС: {exc}") from exc
        if proc.returncode != 0:
            stderr = (proc.stderr or b"").decode(errors="replace").strip()
            raise EisClientError(f"curl (download) завершился с кодом {proc.returncode}: stderr={stderr!r}")

        raw = proc.stdout
        newline_idx = raw.rfind(b"\n")
        if newline_idx == -1:
            raise EisClientError(f"Не удалось разобрать ответ curl (download): {raw[:200]!r}")
        body, status_code = raw[:newline_idx], raw[newline_idx + 1 :]
        try:
            status = int(status_code.strip())
        except ValueError as exc:
            raise EisClientError(f"Не удалось разобрать код статуса curl (download): {status_code!r}") from exc
        return EisBinaryResponse(status_code=status, body=body)
