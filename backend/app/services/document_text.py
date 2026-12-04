"""
Извлечение текста из документов закупки (п.7 ТЗ: документы + OCR).

Стратегия по типу файла:
- .pdf — сперва пытаемся вытащить текстовый слой (pdfplumber): быстро и
  точно для "электронных" PDF (сформированных из Word/1С и т.п.). Если
  текстовый слой пуст или почти пуст (меньше MIN_TEXT_LEN_FOR_TEXT_LAYER
  символов на странице в среднем) — значит, это скан, и страницы рендерятся
  в изображения (pdf2image/poppler) и распознаются Tesseract OCR (lang=rus).
- .doc — antiword, старый бинарный формат Word (устанавливается в backend image).
- .docx — python-docx, параграфы + таблицы.
- .xls/.xlsx — openpyxl, обходим все листы и ячейки (в закупках xls часто
  используется для расчёта НМЦК — таблица с формулами и числами).
- .jpg/.jpeg/.png/.tif/.tiff/.bmp — сразу Tesseract OCR.
- прочее (.rtf, .zip с подписью и т.п.) — не поддерживается, честно
  возвращаем None, а не пустую строку (пустая строка выглядела бы как
  "файл прочитан, текста нет", а на самом деле формат просто не разобран).

Namespace-нейтрально по отношению к источнику: эта функция ничего не знает
про ЕИС, просто принимает байты + имя файла — пригодится для любого
будущего источника документов.
"""

from __future__ import annotations

import io
import logging
import shutil
import subprocess
import tempfile
from pathlib import Path

import docx
import openpyxl
import pdfplumber
import pytesseract
import xlrd
from pdf2image import convert_from_bytes
from PIL import Image

logger = logging.getLogger("document_text")

MIN_TEXT_LEN_FOR_TEXT_LAYER = 20  # символов на страницу в среднем — ниже считаем, что это скан
TESSERACT_LANG = "rus+eng"

IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp"}


class DocumentTextError(Exception):
    """Файл распознанного формата, но извлечь текст не удалось (битый файл и т.п.)."""


def extract_text(content: bytes, file_name: str) -> str | None:
    suffix = Path(file_name).suffix.lower()

    if suffix == ".pdf":
        return _extract_pdf(content)
    if suffix == ".doc":
        return _extract_doc(content)
    if suffix == ".docx":
        return _extract_docx(content)
    if suffix == ".xlsx":
        return _extract_xlsx(content)
    if suffix == ".xls":
        return _extract_xls_legacy(content)
    if suffix in IMAGE_SUFFIXES:
        return _ocr_image(Image.open(io.BytesIO(content)))

    logger.info("document_text: формат %s не поддерживается (файл %s)", suffix, file_name)
    return None


def _pdf_pages_to_text(pages_text: list[str]) -> str | None:
    # Preserve the physical page boundary so search evidence can point to
    # the exact PDF page instead of returning an unlocated text fragment.
    parts = [
        f"[PAGE:{number}]\n{text.strip()}"
        for number, text in enumerate(pages_text, start=1)
        if text and text.strip()
    ]
    return "\n\n".join(parts) or None


def _extract_pdf(content: bytes) -> str | None:
    try:
        with pdfplumber.open(io.BytesIO(content)) as pdf:
            pages_text = [page.extract_text() or "" for page in pdf.pages]
    except Exception as exc:  # pdfplumber/pdfminer кидает разные внутренние исключения на битых PDF
        raise DocumentTextError(f"не удалось открыть PDF: {exc}") from exc

    if not pages_text:
        return None

    avg_len = sum(len(t) for t in pages_text) / len(pages_text)
    if avg_len >= MIN_TEXT_LEN_FOR_TEXT_LAYER:
        return _pdf_pages_to_text(pages_text)

    # текстового слоя почти нет — похоже на скан, прогоняем через OCR
    logger.info("document_text: PDF похож на скан (ср. %.0f симв/стр.) — OCR", avg_len)
    try:
        images = convert_from_bytes(content)
    except Exception as exc:
        raise DocumentTextError(f"не удалось рендерить PDF в изображения для OCR: {exc}") from exc
    ocr_pages = [_ocr_image(img) or "" for img in images]
    return _pdf_pages_to_text(ocr_pages)


def _extract_doc(content: bytes) -> str | None:
    """Extract legacy binary Word documents through antiword.

    The file is written to a short-lived temporary path because antiword's
    input handling is more portable with a filename than stdin. The temp file
    is removed even when the binary reports a parsing error.
    """
    binary = shutil.which("antiword")
    if binary is None:
        raise DocumentTextError(
            "для обработки .doc требуется antiword; установите пакет antiword "
            "или используйте backend Docker image с системными зависимостями"
        )

    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".doc", delete=False) as handle:
            handle.write(content)
            temp_path = handle.name
        result = subprocess.run(
            [binary, "-m", "UTF-8.txt", temp_path],
            capture_output=True,
            check=False,
            timeout=90,
        )
        if result.returncode != 0:
            error = result.stderr.decode("utf-8", errors="replace").strip()
            raise DocumentTextError(f"antiword не смог прочитать DOC: {error or result.returncode}")
        text = result.stdout.decode("utf-8", errors="replace").strip()
        return text or None
    except subprocess.TimeoutExpired as exc:
        raise DocumentTextError("превышено время извлечения текста из DOC (90 секунд)") from exc
    except OSError as exc:
        raise DocumentTextError(f"не удалось запустить antiword: {exc}") from exc
    finally:
        if temp_path:
            Path(temp_path).unlink(missing_ok=True)


def _extract_docx(content: bytes) -> str | None:
    try:
        document = docx.Document(io.BytesIO(content))
    except Exception as exc:
        raise DocumentTextError(f"не удалось открыть DOCX: {exc}") from exc

    parts = [p.text for p in document.paragraphs if p.text.strip()]
    for table in document.tables:
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
            if cells:
                parts.append(" | ".join(cells))
    return "\n".join(parts).strip() or None


def _extract_xlsx(content: bytes) -> str | None:
    try:
        workbook = openpyxl.load_workbook(io.BytesIO(content), data_only=True, read_only=True)
    except Exception as exc:
        raise DocumentTextError(f"не удалось открыть XLSX/XLS: {exc}") from exc

    parts: list[str] = []
    for sheet in workbook.worksheets:
        for row in sheet.iter_rows(values_only=True):
            cells = [str(v).strip() for v in row if v is not None and str(v).strip()]
            if cells:
                parts.append(" | ".join(cells))
    return "\n".join(parts).strip() or None


def _extract_xls_legacy(content: bytes) -> str | None:
    """
    .xls — старый бинарный формат Excel (не zip-based, как .xlsx), openpyxl
    его не читает. В реальных извещениях ЕИС именно в этом формате чаще
    всего приходит расчёт НМЦК (n861325_НМЦК.xls — проверено на реальном
    вложении), поэтому отдельный путь через xlrd обязателен, а не опционален.
    """
    try:
        workbook = xlrd.open_workbook(file_contents=content)
    except Exception as exc:
        raise DocumentTextError(f"не удалось открыть XLS: {exc}") from exc

    parts: list[str] = []
    for sheet in workbook.sheets():
        for row_idx in range(sheet.nrows):
            cells = [str(v).strip() for v in sheet.row_values(row_idx) if str(v).strip()]
            if cells:
                parts.append(" | ".join(cells))
    return "\n".join(parts).strip() or None


def _ocr_image(image: Image.Image) -> str | None:
    text = pytesseract.image_to_string(image, lang=TESSERACT_LANG)
    return text.strip() or None
