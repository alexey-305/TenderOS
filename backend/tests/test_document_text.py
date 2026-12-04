"""
Реальные тесты извлечения текста/OCR (п.7 ТЗ) — без моков: каждый тест
строит настоящий файл нужного формата (PDF с текстовым слоем, "скан" —
PDF из растровой картинки, DOCX, XLSX, XLS, PNG с текстом) и прогоняет его
через app.services.document_text.extract_text, которая реально вызывает
pdfplumber/pdf2image/Tesseract/python-docx/openpyxl/xlrd — не заглушки.
"""

from __future__ import annotations

import io
from pathlib import Path

import docx
import openpyxl
import pytest
import xlwt
from PIL import Image, ImageDraw, ImageFont
from reportlab.pdfgen import canvas

from app.services.document_text import DocumentTextError, extract_text

SAMPLE_TEXT_RU = "Техническое задание на поставку оборудования"

# Шрифт с поддержкой кириллицы носим прямо в репозитории (tests/fixtures) —
# жёстко прописанный системный путь к шрифту (/usr/share/fonts/...) работал
# только в Linux-песочнице и ломался на Windows ("cannot open resource"),
# обнаружено вживую при прогоне тестов на машине пользователя.
_FONT_PATH = Path(__file__).parent / "fixtures" / "DejaVuSans-Bold.ttf"


def _dejavu_font(size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(_FONT_PATH), size)


def _render_text_image(text: str, size: tuple[int, int] = (900, 200)) -> Image.Image:
    image = Image.new("RGB", size, "white")
    draw = ImageDraw.Draw(image)
    draw.text((20, 60), text, fill="black", font=_dejavu_font(36))
    return image


def test_extract_text_pdf_with_text_layer():
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    # reportlab без явно встроенного кириллического шрифта транслитерирует
    # кириллицу в кракозябры в самом PDF — поэтому для текстового слоя
    # используем латиницу (всё равно проверяем ветку "текстовый слой есть",
    # а не качество кириллицы в OCR-ветке ниже).
    c.drawString(72, 700, "Purchase notice NMCK 1234567.89 RUB region Saratov")
    c.drawString(72, 680, "Delivery deadline 2026-12-31")
    c.save()
    content = buf.getvalue()

    text = extract_text(content, "notice.pdf")

    assert text is not None
    assert "NMCK" in text
    assert "Saratov" in text
    assert "[PAGE:1]" in text


def test_extract_text_scanned_pdf_falls_back_to_ocr():
    image = _render_text_image(SAMPLE_TEXT_RU)
    buf = io.BytesIO()
    image.save(buf, format="PDF")
    content = buf.getvalue()

    text = extract_text(content, "scan.pdf")

    assert text is not None
    # OCR кириллицы не идеален посимвольно, но ключевое слово должно распознаться
    assert "задание" in text.lower() or "техническое" in text.lower()
    assert "[PAGE:1]" in text


def test_extract_text_png_ocr():
    image = _render_text_image("NMCK 500000 RUB")
    buf = io.BytesIO()
    image.save(buf, format="PNG")

    text = extract_text(buf.getvalue(), "nmck_scan.png")

    assert text is not None
    assert "NMCK" in text or "500000" in text


def test_extract_text_docx():
    document = docx.Document()
    document.add_paragraph("Проект контракта на оказание услуг")
    table = document.add_table(rows=1, cols=2)
    table.rows[0].cells[0].text = "Наименование"
    table.rows[0].cells[1].text = "Поставка оборудования"
    buf = io.BytesIO()
    document.save(buf)

    text = extract_text(buf.getvalue(), "contract_draft.docx")

    assert text is not None
    assert "Проект контракта" in text
    assert "Поставка оборудования" in text


def test_extract_text_xlsx():
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.append(["Позиция", "Цена"])
    sheet.append(["Системный блок", 55000])
    buf = io.BytesIO()
    workbook.save(buf)

    text = extract_text(buf.getvalue(), "nmck.xlsx")

    assert text is not None
    assert "Системный блок" in text
    assert "55000" in text


def test_extract_text_legacy_xls():
    workbook = xlwt.Workbook()
    sheet = workbook.add_sheet("НМЦК")
    sheet.write(0, 0, "Позиция")
    sheet.write(0, 1, "Цена")
    sheet.write(1, 0, "Монитор")
    sheet.write(1, 1, 24990)
    buf = io.BytesIO()
    workbook.save(buf)

    text = extract_text(buf.getvalue(), "n861325_НМЦК.xls")

    assert text is not None
    assert "Монитор" in text
    assert "24990" in text


def test_extract_text_unsupported_format_returns_none():
    assert extract_text(b"%RTF whatever", "note.rtf") is None


def test_extract_text_corrupt_pdf_raises_document_text_error():
    with pytest.raises(DocumentTextError):
        extract_text(b"this is not a real pdf", "broken.pdf")



def test_extract_text_pdf_preserves_page_numbers():
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.drawString(72, 700, "First page with enough words to exceed the minimum threshold.")
    c.showPage()
    c.drawString(72, 700, "Second page contains another sufficiently long line.")
    c.save()

    text = extract_text(buf.getvalue(), "two-pages.pdf")

    assert text is not None
    assert "[PAGE:1]" in text
    assert "[PAGE:2]" in text



def test_extract_text_legacy_doc_uses_antiword(monkeypatch):
    import subprocess
    import app.services.document_text as document_text

    calls = {}

    def fake_run(command, **kwargs):
        calls["command"] = command
        calls["input"] = kwargs
        return subprocess.CompletedProcess(command, 0, stdout="Техническое задание".encode("utf-8"), stderr=b"")

    monkeypatch.setattr(document_text.shutil, "which", lambda name: "/usr/bin/antiword")
    monkeypatch.setattr(document_text.subprocess, "run", fake_run)
    text = document_text.extract_text(b"legacy-doc-bytes", "specification.doc")
    assert text == "Техническое задание"
    assert calls["command"][:3] == ["/usr/bin/antiword", "-m", "UTF-8.txt"]
    assert calls["input"]["timeout"] == 90


def test_extract_text_legacy_doc_reports_missing_antiword(monkeypatch):
    import app.services.document_text as document_text

    monkeypatch.setattr(document_text.shutil, "which", lambda _name: None)
    with pytest.raises(DocumentTextError, match="antiword"):
        document_text.extract_text(b"legacy-doc-bytes", "specification.doc")
