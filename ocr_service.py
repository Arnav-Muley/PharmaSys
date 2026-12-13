"""Read one printed supplier invoice locally, without changing inventory."""
from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import datetime
from io import BytesIO, StringIO
import os
from pathlib import Path
import re
import shutil
import subprocess
from threading import BoundedSemaphore

from PIL import Image, ImageOps, UnidentifiedImageError


MAX_IMAGE_BYTES = 10 * 1024 * 1024
MAX_PIXELS = 16_000_000
MAX_ITEMS = 100
SCAN_SLOTS = BoundedSemaphore(2)


class InvoiceScanError(ValueError):
    def __init__(self, message, status_code=422):
        super().__init__(message)
        self.status_code = status_code


def _prepare_image(content):
    if len(content) > MAX_IMAGE_BYTES:
        raise InvoiceScanError("Choose a JPG or PNG of 10 MB or less.", 413)
    try:
        with Image.open(BytesIO(content), formats=("JPEG", "PNG")) as source:
            if source.width * source.height > MAX_PIXELS or max(source.size) > 10000:
                raise InvoiceScanError("Resize the image to 16 megapixels or less and at most 10,000 pixels on each side.", 413)
            if getattr(source, "is_animated", False):
                raise InvoiceScanError("Upload a still image of one invoice page.")
            image = ImageOps.exif_transpose(source)
            if image.has_transparency_data:
                rgba = image.convert("RGBA")
                image = Image.new("L", rgba.size, "white")
                image.paste(rgba.convert("L"), mask=rgba.getchannel("A"))
            else:
                image = image.convert("L")
            output = BytesIO()
            image.save(output, format="PNG")
            return output.getvalue()
    except Image.DecompressionBombError as exc:
        raise InvoiceScanError("The image is too large. Resize it before scanning.", 413) from exc
    except UnidentifiedImageError as exc:
        raise InvoiceScanError("Choose a readable JPG or PNG image.", 415) from exc
    except InvoiceScanError:
        raise
    except (OSError, SyntaxError, ValueError) as exc:
        raise InvoiceScanError("The image could not be read. Export it again as JPG or PNG.") from exc


def _tesseract_command():
    if configured := os.getenv("TESSERACT_CMD"):
        return configured
    if command := shutil.which("tesseract"):
        return command
    if os.name == "nt":
        installed = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Tesseract-OCR" / "tesseract.exe"
        if installed.is_file():
            return str(installed)
    raise InvoiceScanError("Invoice scanning requires Tesseract OCR with English language data on the server. Set TESSERACT_CMD to its executable.", 503)


def extract_purchase_preview(content: bytes) -> dict:
    if not SCAN_SLOTS.acquire(blocking=False):
        raise InvoiceScanError("Both invoice scanners are busy. Try again in a moment.", 429)
    try:
        image = _prepare_image(content)
        command = [_tesseract_command(), "stdin", "stdout", "-l", "eng", "--psm", "6", "tsv"]
        try:
            result = subprocess.run(command, input=image, capture_output=True, timeout=35,
                                    env={**os.environ, "OMP_THREAD_LIMIT": "1"},
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except subprocess.TimeoutExpired as exc:
            raise InvoiceScanError("The scan timed out. Crop the page around the invoice and try again.") from exc
        except OSError as exc:
            raise InvoiceScanError("The server could not start Tesseract. Check its installation and TESSERACT_CMD.", 503) from exc
        if result.returncode:
            raise InvoiceScanError("Tesseract could not read the image. Check the server's English language data and retry.", 503)
        return _parse_tsv(result.stdout.decode("utf-8", errors="replace"))
    finally:
        SCAN_SLOTS.release()


@dataclass(frozen=True)
class Word:
    text: str
    left: int
    center_y: float
    height: int
    confidence: float


def _read_lines(tsv):
    words = []
    for row in csv.DictReader(StringIO(tsv), delimiter="\t", quoting=csv.QUOTE_NONE):
        value = (row.get("text") or "").strip().strip("|").strip()
        if row["level"] != "5" or not value:
            continue
        height = int(row["height"])
        words.append(Word(value, int(row["left"]), int(row["top"]) + height / 2,
                          height, float(row["conf"])))
        if len(words) > 5000:
            raise InvoiceScanError("This page has too much text. Crop it to a single invoice.")
    if not words:
        raise InvoiceScanError("No printed text was found. Try a sharper, straight-on image of the bill.")

    # The engine may split a table row into several text blocks. Align by the
    # physical centre of each word so a missing cell cannot shift later values.
    lines = []
    for word in sorted(words, key=lambda w: w.center_y):
        if not lines or word.center_y - lines[-1][0].center_y > max(4, lines[-1][0].height * 0.7):
            lines.append([])
        lines[-1].append(word)
    return [sorted(line, key=lambda w: w.left) for line in lines]


_COLUMNS = {
    "medicine_name": ("medicine name", "item name", "product name", "item description", "description",
                      "medicine", "item", "product", "drug"),
    "batch_number": ("batch number", "batch no", "lot no", "batch", "lot"),
    "expiry_date": ("expiry date", "exp date", "expiry", "exp"),
    "quantity": ("qty", "quantity", "units"),
    "unit_cost": ("purchase rate", "unit cost", "unit price", "cost price", "cost", "rate"),
}
_HEADER_NAMES = {alias: key for key, aliases in _COLUMNS.items() for alias in aliases}
_REQUIRED = ("medicine_name", "batch_number", "quantity", "unit_cost")


def _columns(line):
    labels = [re.sub("[^a-z]", "", word.text.lower()) for word in line]
    columns = []
    index = 0
    while index < len(labels):
        pair = " ".join(labels[index:index + 2]) if index + 1 < len(labels) else ""
        field = _HEADER_NAMES.get(pair)
        width = 2 if field else 1
        field = field or _HEADER_NAMES.get(labels[index])
        # Unknown headers still occupy space (e.g. MRP, tax and line totals).
        columns.append((line[index].left - max(3, line[index].height // 2), field))
        index += width
    keys = {key for _, key in columns if key}
    if "medicine_name" in keys and len(keys) >= 3:
        if len(keys) != sum(key is not None for _, key in columns):
            raise InvoiceScanError("Some column labels are repeated. Crop the image to one invoice table.")
        return columns
    return None


def _full_date(value):
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%Y/%m/%d", "%d.%m.%Y",
                "%d %b %Y", "%d %B %Y"):
        try:
            return datetime.strptime(value, fmt).date().isoformat()
        except ValueError:
            pass
    return ""


_LABELS = re.compile(
    r"\b(?:(?P<supplier>supplier(?:\s+name)?|vendor(?:\s+name)?|distributor)\s*:"
    r"|(?P<reference>(?:invoice|bill)\s*(?:no\.?|number|#))\s*[:#-]?"
    r"|(?P<date>(?:(?:invoice|bill)\s+)?date)\s*:?)\s*", re.I)


def _metadata(lines):
    keys = {"supplier": "supplier_name", "reference": "invoice_number", "date": "invoice_date"}
    metadata = dict.fromkeys(keys.values(), "")
    warnings = []
    for line in lines:
        text = " ".join(w.text for w in line)
        labels = list(_LABELS.finditer(text))
        for index, label in enumerate(labels):
            key = keys[label.lastgroup]
            end = labels[index + 1].start() if index + 1 < len(labels) else len(text)
            value = text[label.end():end].strip(" |")
            if value and not metadata[key]:
                metadata[key] = _full_date(value) if key == "invoice_date" else value
                if not metadata[key] or min(w.confidence for w in line) < 70:
                    warnings.append(f"Check the {key.replace('_', ' ')} against the image.")
    return metadata, warnings


def _item(line, columns):
    cells = {key: [] for key in _COLUMNS}
    for word in line:
        for boundary, key in reversed(columns):
            if word.left >= boundary:
                if key:
                    cells[key].append(word)
                break
    values = {key: " ".join(w.text for w in words) for key, words in cells.items()}
    uncertain = {key for key, words in cells.items() if any(w.confidence < 70 for w in words)}
    cost = re.sub(r"^(?:INR|Rs\.?|₹)\s*", "", values["unit_cost"], flags=re.I)
    if re.fullmatch(r"(?:\d{1,3}(?:,\d{3})+)(?:\.\d{1,2})?", cost):
        cost = cost.replace(",", "")
    values["unit_cost"] = cost if re.fullmatch(r"\d{1,8}(?:\.\d{1,2})?", cost) else ""
    if not re.fullmatch(r"(?:[1-9]\d{0,5}|1000000)", values["quantity"]):
        values["quantity"] = ""
    expiry = values["expiry_date"]
    if expiry:
        full_date = _full_date(expiry)
        if full_date:
            values["expiry_date"] = full_date
        elif not re.fullmatch(r"(?:0?[1-9]|1[0-2])/\d{4}|\d{4}-(?:0[1-9]|1[0-2])", expiry):
            uncertain.add("expiry_date")
    uncertain.update(key for key in _REQUIRED if not values[key])
    return {**values, "uncertain_fields": sorted(uncertain)}


def _parse_tsv(tsv):
    lines = _read_lines(tsv)
    header_index, columns = next(((i, cols) for i, line in enumerate(lines)
                                  if (cols := _columns(line))), (len(lines), None))
    metadata, warnings = _metadata(lines[:header_index])
    items = []
    if columns:
        for line in lines[header_index + 1:]:
            text = " ".join(w.text for w in line)
            if re.match(r"^(?:(?:grand|sub|net)\s*)?total\b|^(?:tax|gst|amount payable|terms|signature)\b", text, re.I):
                break
            row = _item(line, columns)
            if sum(bool(row[k]) for k in _REQUIRED) >= 2:
                if len(items) == MAX_ITEMS:
                    raise InvoiceScanError("Scan up to 100 items at a time. Split this invoice into smaller sections.")
                items.append(row)
            else:
                warnings.append("Some lines could not be matched to columns. Compare the item count with the invoice.")
    if not items:
        warnings.append("No item rows could be read. Enter the items manually or try a clearer image with labeled columns.")
    return {**metadata, "items": items, "warnings": list(dict.fromkeys(warnings))}
