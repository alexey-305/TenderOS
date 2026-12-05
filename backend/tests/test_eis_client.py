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
        eis_base_url="http://host.docker.internal:8443/eis-integration/services",
    )

    response = await client.download(
        "https://zakupki.gov.ru/44fz/filestore/public/1.0/download/priz/file.html?uid=TEST"
    )

    command = captured["cmd"]
    assert "--location" in command
    assert "--max-redirs" in command
    assert "Referer: https://zakupki.gov.ru/" in command
    assert not any("individualPerson_token:" in str(arg) for arg in command)
    assert response.status_code == 200
    assert response.body == b"document-bytes"


@pytest.mark.asyncio
async def test_eis_integration_archive_uses_stunnel_and_keeps_token(monkeypatch):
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
        eis_base_url="http://host.docker.internal:8443/eis-integration/services",
    )

    response = await client.download(
        "https://int.zakupki.gov.ru/dstore/archive.zip?uid=abc"
    )

    command = captured["cmd"]
    assert "http://host.docker.internal:8443/dstore/archive.zip?uid=abc" in command
    assert "Host: int.zakupki.gov.ru" in command
    assert "individualPerson_token: integration-secret" in command
    assert "--location" not in command
    assert response.status_code == 200
    assert response.body == b"archive-bytes"


@pytest.mark.asyncio
async def test_unknown_download_host_does_not_receive_eis_token(monkeypatch):
    captured = {}

    def fake_run(cmd, **kwargs):
        captured["cmd"] = cmd
        return subprocess.CompletedProcess(cmd, 0, stdout=b"file-bytes\\n200", stderr=b"")

    monkeypatch.setattr(subprocess, "run", fake_run)
    client = EisClient()
    client.settings = SimpleNamespace(
        eis_token="do-not-send-this-token",
        eis_curl_binary="curl",
        eis_curl_extra_args="",
        eis_base_url="http://host.docker.internal:8443/eis-integration/services",
    )

    await client.download("https://files.example.org/archive.zip")

    assert not any("individualPerson_token:" in str(arg) for arg in captured["cmd"])
