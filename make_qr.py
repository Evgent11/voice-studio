"""Generate a clean QR code PNG pointing to the GitHub repository URL.

Usage:
    python make_qr.py https://github.com/<username>/<repo>
"""

import sys
from pathlib import Path

import qrcode


def generate_qr(url: str, out_path: Path) -> None:
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_H,
        box_size=12,
        border=3,
    )
    qr.add_data(url)
    qr.make(fit=True)
    img = qr.make_image(fill_color="#000000", back_color="#FFFFFF")
    img.save(str(out_path))
    print(f"QR saved: {out_path} -> {url}")


if __name__ == "__main__":
    target_url = sys.argv[1] if len(sys.argv) > 1 else "https://github.com/ermishev/voice-studio"
    generate_qr(target_url, Path(__file__).resolve().parent / "qr_github.png")
