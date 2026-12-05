from __future__ import annotations

import subprocess
from types import SimpleNamespace

import pytest

from app.services.eis_client import EisClient


@pytest.mark.asyncio
async def test_public_eis_attachment_follows_redirects_without_sending_token(monkeypatch):
    captured = {}

    def fake_run(cmd, **kwargs):
        captured["cmd"] = cmd
        return subprocess.CompletedProcess(cmd, 0, stdout=b"document-bytes\\n200", stderr=b"")

    monkeypatch.setattr(subprocess, "run", fake_run)
    client = EisClient()
    client.settings = SimpleNamespace(
        eis_token="do-not-send-this-token",
        eis_curl_binary="curl",
        eis_curl_extra_args="",
    )

    response = await client.download(
        "https://zakupki.gov.ru/44fz/filestore/public/1.0/download/priz/file.html?uid=TEST"
    )

    command = captured["cmd"]
    assert "--location" in command
    assert "--max-redirs" in command
    assert "-H" in command
    assert "Referer: https://zakupki.gov.ru/" in command
    assert not any(str(arg).startswith("individualPerson_token:") for arg in command)
    assert response.status_code == 200
    assert response.body == b"document-bytes"


@pytest.mark.asyncio
async def test_eis_integration_archive_keeps_token_header(monkeypatch):
    captured = {}

    def fake_run(cmd, **kwargs):
        captured["cmd"] = cmd
        return subprocess.CompletedProcess(cmd, 0, stdout=b"archive-bytes\\n200", stderr=b"")

    monkeypatch.setattr(subprocess, "run", fake_run)
    client = EisClient()
    client.settings = SimpleNamespace(
        eis_token="integration-secret",
        eis_curl_binary="curl",
        eis_curl_extra_args="",
    )

    response = await client.download("https://int.zakupki.gov.ru/dstore/archive.zip")

    assert "individualPerson_token: integration-secret" in captured["cmd"]
    assert response.status_code == 200
    assert response.body == b"archive-bytes"
