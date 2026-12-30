"""Generate loadtest/sample_receipt.png, a synthetic Malaysian-style receipt.

Used by the automated tests (OCR should read RM 58.30, the shop and the date) and by
loadtest.py as the image it posts. Real receipt photos can be used instead.

    python loadtest/make_sample_receipt.py [output.png]
"""
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

LINES = [
    ("center", "KEDAI RUNCIT MAJU JAYA SDN BHD", True),
    ("center", "(1234567-X)", False),
    ("center", "No 12, Jalan SS15/4, 47500 Subang Jaya", False),
    ("center", "Tel: 03-5631 2288", False),
    ("center", "TAX INVOICE", True),
    ("left", "Date: 14/12/2026        Time: 18:42", False),
    ("left", "Cashier: AINA           Inv: 000482", False),
    ("rule", "", False),
    ("item", ("Milo 1kg", "27.90"), False),
    ("item", ("Gardenia Bread 600g", "4.80"), False),
    ("item", ("Eggs Grade A x30", "15.50"), False),
    ("item", ("Mineral Water 1.5L x6", "7.90"), False),
    ("rule", "", False),
    ("item", ("SUBTOTAL", "56.10"), False),
    ("item", ("SST 6%", "2.20"), False),
    ("item", ("ROUNDING", "0.00"), False),
    ("item", ("TOTAL", "58.30"), True),
    ("item", ("CASH", "100.00"), False),
    ("item", ("CHANGE", "41.70"), False),
    ("rule", "", False),
    ("center", "THANK YOU, PLEASE COME AGAIN", False),
]


def _font(size, bold=False):
    names = ["DejaVuSansMono-Bold.ttf" if bold else "DejaVuSansMono.ttf"]
    for folder in ("/usr/share/fonts/truetype/dejavu", "/usr/share/fonts/dejavu", "C:/Windows/Fonts"):
        for name in names + (["consolab.ttf"] if bold else ["consola.ttf"]):
            path = Path(folder) / name
            if path.exists():
                return ImageFont.truetype(str(path), size)
    return ImageFont.load_default(size)


def make_receipt(path):
    width, margin, size = 820, 50, 30
    regular, bold = _font(size), _font(size, bold=True)
    height = margin * 2 + len(LINES) * int(size * 1.6)
    img = Image.new("L", (width, height), 255)
    draw = ImageDraw.Draw(img)
    y = margin
    for kind, text, is_bold in LINES:
        font = bold if is_bold else regular
        if kind == "rule":
            draw.line((margin, y + size // 2, width - margin, y + size // 2), fill=0, width=2)
        elif kind == "center":
            w = draw.textlength(text, font=font)
            draw.text(((width - w) / 2, y), text, font=font, fill=0)
        elif kind == "left":
            draw.text((margin, y), text, font=font, fill=0)
        else:
            name, price = text
            draw.text((margin, y), name, font=font, fill=0)
            w = draw.textlength(price, font=font)
            draw.text((width - margin - w, y), price, font=font, fill=0)
        y += int(size * 1.6)
    img.save(path)
    return path


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else str(Path(__file__).with_name("sample_receipt.png"))
    print(make_receipt(out))
