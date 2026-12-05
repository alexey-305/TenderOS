"""
Клиент к SOAP-сервису ЕИС (int.zakupki.gov.ru) поверх GOST-TLS.

Стандартный httpx/requests не умеет в ГОСТ-шифры, поэтому основной транспорт —
системный curl. При использовании stunnel SOAP и архивы интеграционного шлюза
идут обычным HTTP до локального туннеля; stunnel устанавливает GOST-TLS-сессию
с ЕИС. Токен SOAP передаётся внутри конверта, токен архива — HTTP-заголовком.
"""

from __future__ import annotations

import asyncio
import subprocess
from dataclasses import dataclass
from urllib.parse import urlsplit, urlunsplit

from app.config import get_settings

SOAP_ACTION_GET_DOCS_IP = "http://zakupki.gov.ru/fz44/queue/ws/get-docs-ip"
EIS_INTEGRATION_HOST = "int.zakupki.gov.ru"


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
                "EIS_CURL_BINARY не задан: нужен ГОСТ-совместимый curl либо локальный "
                "stunnel-туннель, терминирующий GOST-TLS"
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
            "\\n%{http_code}",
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

        output = proc.stdout.rsplit("\\n", 1)
        if len(output) != 2:
            raise EisClientError(f"Не удалось разобрать ответ curl: {proc.stdout[:500]}")

        body, status_code = output
        return EisResponse(status_code=int(status_code), body=body)

    async def download(self, url: str, *, timeout: int = 120) -> EisBinaryResponse:
        """
        Скачивает архивы интеграционного API через настроенный stunnel, если
        EIS_BASE_URL указывает на локальный HTTP-туннель. Публичные вложения
        скачиваются напрямую и никогда не получают персональный токен.
        """
        self._require_transport()
        parsed = urlsplit(url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise EisClientError("Некорректный URL документа ЕИС")

        host = parsed.hostname.lower()
        is_integration = host == EIS_INTEGRATION_HOST
        is_public_portal = host in {"zakupki.gov.ru", "www.zakupki.gov.ru"}
        request_url = url
        headers: list[str] = []

        if is_integration:
            # EIS_BASE_URL в конфигурации stunnel имеет вид
            # http://host.docker.internal:8443/eis-integration/services.
            # Используем только его authority, сохраняя исходный путь/query
            # архива и оригинальный HTTP Host для виртуального хоста ЕИС.
            tunnel = urlsplit(self.settings.eis_base_url)
            if (
                tunnel.scheme == "http"
                and tunnel.hostname
                and tunnel.hostname != EIS_INTEGRATION_HOST
            ):
                request_url = urlunsplit((
                    "http",
                    tunnel.netloc,
                    parsed.path,
                    parsed.query,
                    "",
                ))
                headers.append(f"Host: {EIS_INTEGRATION_HOST}")
            headers.append(f"individualPerson_token: {self.settings.eis_token}")
        elif is_public_portal:
            headers.append("Referer: https://zakupki.gov.ru/")

        cmd = [
            self.settings.eis_curl_binary,
            "-sS",
            *self._extra_args(),
            "--connect-timeout", "20",
            "-A", "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36",
            "-H", "Accept: */*",
            "-H", "Connection: close",
            "-w",
            "\\n%{http_code}",
        ]
        if not is_integration:
            # Только публичные вложения могут штатно перенаправляться на
            # файловое хранилище. Для интеграционного архива не следуем
            # редиректу автоматически, чтобы не переслать токен другому host.
            cmd.extend(["--location", "--max-redirs", "5"])
        for header in headers:
            cmd.extend(["-H", header])
        cmd.append(request_url)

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
        newline_idx = raw.rfind(b"\\n")
        if newline_idx == -1:
            raise EisClientError(f"Не удалось разобрать ответ curl (download): {raw[:200]!r}")
        body, status_code = raw[:newline_idx], raw[newline_idx + 1 :]
        try:
            status = int(status_code.strip())
        except ValueError as exc:
            raise EisClientError(f"Не удалось разобрать код статуса curl (download): {status_code!r}") from exc
        if is_integration and 300 <= status < 400:
            raise EisClientError(
                f"ЕИС перенаправила архив (HTTP {status}); автоматический переход отключён "
                "для защиты токена. Требуется обработать Location отдельно."
            )
        return EisBinaryResponse(status_code=status, body=body)
