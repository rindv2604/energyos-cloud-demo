"""Create a QR image for the public HTTPS dashboard URL.

The QR code only contains the URL. The backend and Cloudflare Tunnel must
remain running, and the URL must be reachable from the phone's network.
"""

from __future__ import annotations

import argparse
from pathlib import Path
from urllib.parse import urlparse


def main() -> int:
    parser = argparse.ArgumentParser(description="Tạo QR cho Dashboard HTTPS")
    parser.add_argument(
        "url",
        nargs="?",
        help="URL HTTPS của Quick Tunnel; bỏ trống để đọc public_url.txt",
    )
    parser.add_argument(
        "--url-file",
        default="frontend/qr/public_url.txt",
        help="File chứa URL khi không truyền url, mặc định public_url.txt",
    )
    parser.add_argument(
        "-o",
        "--output",
        default="frontend/qr/qr_https.png",
        help="Tên file đầu ra, mặc định frontend/qr/qr_https.png",
    )
    args = parser.parse_args()

    url = args.url
    if not url:
        url_file = Path(args.url_file)
        if not url_file.is_absolute():
            url_file = Path(__file__).resolve().parents[3] / url_file
        try:
            url = next(line.strip() for line in url_file.read_text(encoding="utf-8-sig").splitlines() if line.strip())
        except (FileNotFoundError, StopIteration):
            parser.error(f"Không tìm thấy URL. Truyền URL hoặc tạo {url_file} trước.")

    parsed = urlparse(url)
    if parsed.scheme.lower() != "https" or not parsed.netloc:
        parser.error("URL QR phải là địa chỉ HTTPS đầy đủ, ví dụ https://abc.trycloudflare.com")

    try:
        import qrcode
    except ImportError as exc:
        raise SystemExit(
            "Thiếu package qrcode. Hãy chạy: "
            ".\\.venv\\Scripts\\python.exe -m pip install \"qrcode[pil]\""
        ) from exc

    project_root = Path(__file__).resolve().parents[3]
    output = Path(args.output)
    if not output.is_absolute():
        output = project_root / output
    output.parent.mkdir(parents=True, exist_ok=True)

    image = qrcode.make(url)
    image.save(output)
    print(f"Đã tạo QR: {output}")
    print(f"URL: {url}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
