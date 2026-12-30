"""Receipt OCR: image pre-processing, Tesseract, and parsing of shop, date and total.

OCR runs on the EC2 instance that received the upload. It is the CPU-heavy step
that drives Auto Scaling (Tesseract uses about one core per request).
The user always checks the result before it is saved, so a wrong guess is fixed
on the confirm screen instead of being stored.
"""
import io
import os
import re
import subprocess
import tempfile
import time
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from PIL import Image, ImageOps

MAX_PIXELS = 40_000_000          # reject decompression bombs
TARGET_WIDTH = 1600              # phone photos are downscaled: faster OCR, same accuracy

# ------------------------------------------------------------------ image
ALLOWED_FORMATS = {"JPEG": "jpg", "PNG": "png", "WEBP": "webp"}


class InvalidImage(ValueError):
    pass


def inspect_image(data):
    """Check that the bytes are a real JPG/PNG/WEBP. Returns the file extension."""
    Image.MAX_IMAGE_PIXELS = MAX_PIXELS
    try:
        with Image.open(io.BytesIO(data)) as img:
            fmt = img.format
            img.verify()
    except Exception as exc:
        raise InvalidImage("The file is not a readable image.") from exc
    if fmt not in ALLOWED_FORMATS:
        raise InvalidImage("Only JPG, PNG and WEBP images are accepted.")
    return ALLOWED_FORMATS[fmt]


def preprocess(data):
    """Greyscale, fix phone rotation, resize to ~1600 px wide, stretch contrast."""
    img = Image.open(io.BytesIO(data))
    img = ImageOps.exif_transpose(img)
    img = img.convert("L")
    w, h = img.size
    if w > TARGET_WIDTH:
        img = img.resize((TARGET_WIDTH, round(h * TARGET_WIDTH / w)), Image.LANCZOS)
    elif w < 800:
        img = img.resize((w * 2, h * 2), Image.LANCZOS)
    return ImageOps.autocontrast(img, cutoff=1)


def run_tesseract(img, lang="eng", timeout=30):
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "receipt.png")
        img.save(path)
        result = subprocess.run(
            ["tesseract", path, "stdout", "-l", lang, "--psm", "4"],
            capture_output=True, text=True, timeout=timeout, check=True,
        )
    return result.stdout


def tesseract_version():
    out = subprocess.run(["tesseract", "--version"], capture_output=True, text=True, timeout=5, check=True)
    return (out.stdout or out.stderr).splitlines()[0].strip()


# ------------------------------------------------------------------ parsing
MONEY_RE = re.compile(r"(?<![\d.])(\d{1,3}(?:,\d{3})+|\d+)\s?[.,]\s?(\d{2})(?!\d)")
TOTAL_WORDS_RE = re.compile(r"\b(grand\s*total|net\s*total|total|jumlah|amount\s*due|amaun)\b", re.I)
STRONG_TOTAL_RE = re.compile(r"\b(grand\s*total|net\s*total|amount\s*due|total\s*(amount|payable|due)|jumlah\s*besar)\b", re.I)
NOT_TOTAL_RE = re.compile(
    r"sub\s*-?\s*total|total\s*(qty|quantity|item|items|disc|discount|saving|savings|tax|sst|gst|excl)"
    r"|rounding|change|tender|cash|baki|tunai|points?\b|saved", re.I)
SKIP_FOR_FALLBACK_RE = re.compile(r"change|tender|cash|baki|tunai|card|visa|master|points?\b|tel|phone|no\.?\s*:", re.I)

MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}
DMY_RE = re.compile(r"(?<!\d)(\d{1,2})\s?[/\-.]\s?(\d{1,2})\s?[/\-.]\s?(\d{4}|\d{2})(?!\d)")
YMD_RE = re.compile(r"(?<!\d)(\d{4})[/\-.](\d{1,2})[/\-.](\d{1,2})(?!\d)")
DMONY_RE = re.compile(r"(?<!\d)(\d{1,2})[\s\-/]*(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?[\s\-/,]*(\d{4}|\d{2})(?!\d)", re.I)

HEADER_WORDS_RE = re.compile(
    r"^(tax\s*invoice|invoice|receipt|official\s*receipt|resit|welcome|thank|cash\s*sale|simplified)", re.I)
NOISE_LINE_RE = re.compile(r"\b(tel|phone|fax|gst|sst|reg|co\.?\s*no)\b|no\s*:|www\.|http|@|\d{5,}", re.I)

CATEGORY_HINTS = [
    ("Groceries", ["runcit", "mart", "speedmart", "lotus", "tesco", "aeon", "giant", "mydin", "jaya grocer",
                   "village grocer", "econsave", "hero", "grocer", "supermarket", "pasar", "7-eleven", "7 eleven", "family mart", "familymart"]),
    ("Food & Drinks", ["restaurant", "restoran", "cafe", "café", "kopitiam", "mcdonald", "kfc", "starbucks",
                       "nasi", "mamak", "bakery", "pizza", "subway", "tealive", "zus", "chatime", "food", "kitchen", "burger"]),
    ("Transport", ["petronas", "shell", "petron", "caltex", "bhpetrol", "grab", "parking", "touch n go", "tng", "rapid", "ktm", "toll"]),
    ("Health", ["pharmacy", "farmasi", "guardian", "watsons", "clinic", "klinik", "hospital", "caring"]),
    ("Bills & Utilities", ["tnb", "tenaga", "unifi", "maxis", "celcom", "digi", "u mobile", "air selangor", "indah water", "astro"]),
    ("Entertainment", ["gsc", "tgv", "cinema", "mbo", "karaoke", "bowling", "netflix", "spotify"]),
    ("Shopping", ["uniqlo", "h&m", "popular", "mr diy", "mr. diy", "daiso", "ikea", "padini", "shopee", "lazada", "decathlon"]),
]


def _to_decimal(whole, cents):
    try:
        value = Decimal(f"{whole.replace(',', '')}.{cents}")
    except InvalidOperation:
        return None
    if Decimal("0") < value < Decimal("100000"):
        return value
    return None


def _amounts_in(line):
    return [a for a in (_to_decimal(w, c) for w, c in MONEY_RE.findall(line)) if a is not None]


def find_total(lines):
    """Pick the receipt total.

    1. A line with a strong total word (GRAND TOTAL, NET TOTAL, AMOUNT DUE...).
    2. Otherwise the last plain TOTAL/JUMLAH line that is not a subtotal, tax, cash or change line.
    The amount may sit on the same line or on the next line (OCR often splits them).
    3. Otherwise the largest amount on the receipt, ignoring cash/change/card lines.
    """
    def amount_near(i):
        found = _amounts_in(lines[i])
        if not found and i + 1 < len(lines):
            found = _amounts_in(lines[i + 1])
        return found[-1] if found else None

    for i, line in enumerate(lines):
        if STRONG_TOTAL_RE.search(line) and not NOT_TOTAL_RE.search(line):
            value = amount_near(i)
            if value is not None:
                return value

    candidates = []
    for i, line in enumerate(lines):
        if TOTAL_WORDS_RE.search(line) and not NOT_TOTAL_RE.search(line):
            value = amount_near(i)
            if value is not None:
                candidates.append(value)
    if candidates:
        return candidates[-1]

    fallback = [a for line in lines if not SKIP_FOR_FALLBACK_RE.search(line) for a in _amounts_in(line)]
    return max(fallback) if fallback else None


def _valid_date(y, m, d, today):
    if y < 100:
        y += 2000
    try:
        value = date(y, m, d)
    except ValueError:
        return None
    if date(2000, 1, 1) <= value <= today:
        return value
    return None


def find_date(text, today=None):
    """First valid date. Malaysian receipts are day-first (dd/mm/yyyy)."""
    today = today or date.today()
    best = []
    for m in YMD_RE.finditer(text):
        v = _valid_date(int(m.group(1)), int(m.group(2)), int(m.group(3)), today)
        if v:
            best.append((m.start(), v))
    for m in DMONY_RE.finditer(text):
        v = _valid_date(int(m.group(3)), MONTHS[m.group(2).lower()[:3]], int(m.group(1)), today)
        if v:
            best.append((m.start(), v))
    for m in DMY_RE.finditer(text):
        a, b, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        v = _valid_date(y, b, a, today) or _valid_date(y, a, b, today)   # d/m/y, then m/d/y
        if v:
            best.append((m.start(), v))
    best.sort(key=lambda t: t[0])
    return best[0][1] if best else None


def find_merchant(lines):
    """First line near the top that looks like a shop name."""
    for line in lines[:8]:
        line = re.sub(r"\([^)]*\)", " ", line)            # drop "(123456-A)" company numbers
        clean = re.sub(r"[^\w&'.\- ]", " ", line).strip(" .-'")
        clean = re.sub(r"\s{2,}", " ", clean)
        letters = sum(ch.isalpha() for ch in clean)
        if letters < 3 or letters < len(clean.replace(" ", "")) * 0.5:
            continue
        if HEADER_WORDS_RE.search(clean) or NOISE_LINE_RE.search(clean):
            continue
        return clean[:100]
    return None


def suggest_category(merchant, text=""):
    haystack = f"{merchant or ''} {text[:300]}".lower()
    for category, words in CATEGORY_HINTS:
        if any(w in haystack for w in words):
            return category
    return None


def parse_receipt(text, today=None):
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    merchant = find_merchant(lines)
    return {
        "merchant": merchant,
        "amount": find_total(lines),
        "date": find_date(text, today),
        "category": suggest_category(merchant, text),
    }


def process_receipt(data, lang="eng", timeout=30):
    """Full OCR pipeline. Returns (parsed_fields, raw_text, elapsed_ms)."""
    start = time.perf_counter()
    text = run_tesseract(preprocess(data), lang=lang, timeout=timeout)
    parsed = parse_receipt(text)
    elapsed_ms = int((time.perf_counter() - start) * 1000)
    return parsed, text, elapsed_ms


def parse_date_input(value):
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return None
