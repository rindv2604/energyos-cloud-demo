from __future__ import annotations

"""Vietnamese text-to-speech normalization for EnergyOS Assistant.

Separates on-screen display strings (e.g. '17,6 W', '19:30', '15.500 ₫') from
spoken Vietnamese strings ('mười bảy phẩy sáu oát', 'mười chín giờ ba mươi',
'mười lăm nghìn năm trăm đồng') while avoiding false replacements inside proper
names or non-measurement words.
"""

import re

_DIGITS = ("không", "một", "hai", "ba", "bốn", "năm", "sáu", "bảy", "tám", "chín")


def _read_two_digits(n: int, full_hundreds: bool = False) -> str:
    tens, ones = divmod(n, 10)
    if tens == 0:
        if ones == 0:
            return ""
        return f"linh {_DIGITS[ones]}" if full_hundreds else _DIGITS[ones]
    if tens == 1:
        if ones == 0:
            return "mười"
        if ones == 5:
            return "mười lăm"
        return f"mười {_DIGITS[ones]}"
    base = f"{_DIGITS[tens]} mươi"
    if ones == 0:
        return base
    if ones == 1:
        return f"{base} mốt"
    if ones == 4:
        return f"{base} tư"
    if ones == 5:
        return f"{base} lăm"
    return f"{base} {_DIGITS[ones]}"


def _read_three_digits(n: int, read_zero_hundred: bool = False) -> str:
    hundreds, rem = divmod(n, 100)
    parts: list[str] = []
    if hundreds > 0:
        parts.append(f"{_DIGITS[hundreds]} trăm")
        if rem > 0:
            parts.append(_read_two_digits(rem, full_hundreds=True))
    else:
        if read_zero_hundred and rem > 0:
            parts.append("không trăm")
            parts.append(_read_two_digits(rem, full_hundreds=True))
        elif rem > 0:
            parts.append(_read_two_digits(rem, full_hundreds=False))
    return " ".join(parts).strip()


def integer_to_vietnamese(value: int) -> str:
    if value < 0:
        return f"âm {integer_to_vietnamese(-value)}"
    if value == 0:
        return "không"
    scales = ("", "nghìn", "triệu", "tỷ")
    groups: list[int] = []
    n = value
    while n > 0:
        groups.append(n % 1000)
        n //= 1000
    parts: list[str] = []
    highest = len(groups) - 1
    for idx in range(highest, -1, -1):
        grp = groups[idx]
        if grp == 0:
            continue
        read_zero_hundred = idx < highest and grp < 100
        chunk = _read_three_digits(grp, read_zero_hundred=read_zero_hundred)
        scale = scales[idx] if idx < len(scales) else ""
        parts.append(f"{chunk} {scale}".strip())
    return " ".join(parts).strip()


def _read_fraction_digits(frac: str) -> str:
    # Read 1-2 digits naturally (e.g., ',12' -> 'mười hai', ',25' -> 'hai mươi lăm',
    # ',05' -> 'không năm', ',6' -> 'sáu'); for 3+ digits read digit-by-digit if
    # leading zero or natural three-digit number otherwise.
    if not frac:
        return ""
    if len(frac) == 1:
        return _DIGITS[int(frac)]
    if frac.startswith("0"):
        return " ".join(_DIGITS[int(ch)] for ch in frac)
    if len(frac) == 2:
        return _read_two_digits(int(frac))
    if len(frac) == 3:
        return _read_three_digits(int(frac))
    return " ".join(_DIGITS[int(ch)] for ch in frac)


def _parse_measurement_number(raw: str) -> tuple[bool, int, str]:
    """Parse a measurement number (e.g. '17,6', '0.12', '1.250,5', '18')."""
    text = raw.strip()
    negative = text.startswith("-")
    if negative or text.startswith("+"):
        text = text[1:]

    int_part = text
    frac_part = ""
    if "," in text and "." in text:
        # Assume last separator is decimal (e.g. 1.250,5 or 1,250.5)
        if text.rfind(",") > text.rfind("."):
            int_part = text[: text.rfind(",")].replace(".", "")
            frac_part = text[text.rfind(",") + 1 :]
        else:
            int_part = text[: text.rfind(".")].replace(",", "")
            frac_part = text[text.rfind(".") + 1 :]
    elif "," in text:
        left, right = text.split(",", 1)
        # If multiple commas, treat as thousands separators
        if "," in right:
            int_part = text.replace(",", "")
        else:
            int_part, frac_part = left, right
    elif "." in text:
        left, right = text.split(".", 1)
        if "." in right:
            int_part = text.replace(".", "")
        else:
            int_part, frac_part = left, right

    int_digits = re.sub(r"\D", "", int_part) or "0"
    frac_digits = re.sub(r"\D", "", frac_part)
    # Trim trailing zeros on multi-digit fractions only if all zeros (e.g. '0,0' -> 'không')
    if frac_digits and set(frac_digits) == {"0"} and len(frac_digits) <= 2:
        # Keep ',0' -> 'không' only when explicitly decimal like 0,0 -> read simply 'không'
        frac_digits = ""
    return negative, int(int_digits), frac_digits


def number_to_vietnamese(raw: str) -> str:
    negative, whole, frac = _parse_measurement_number(raw)
    prefix = "âm " if negative else ""
    whole_words = integer_to_vietnamese(whole)
    if not frac:
        return f"{prefix}{whole_words}"
    return f"{prefix}{whole_words} phẩy {_read_fraction_digits(frac)}"


def _currency_to_vietnamese(raw: str) -> str:
    text = raw.strip()
    negative = text.startswith("-")
    if negative or text.startswith("+"):
        text = text[1:]
    # Currency in VND is whole-number with optional '.' or ',' thousands groups (e.g., 15.500 or 15,500)
    digits = re.sub(r"[.,\s]", "", text)
    if not digits.isdigit():
        return raw
    prefix = "âm " if negative else ""
    return f"{prefix}{integer_to_vietnamese(int(digits))} đồng"


def _time_to_vietnamese(hour_str: str, minute_str: str) -> str:
    hour = int(hour_str)
    minute = int(minute_str)
    hour_words = integer_to_vietnamese(hour)
    if minute == 0:
        return f"{hour_words} giờ"
    if minute < 10:
        return f"{hour_words} giờ không {_DIGITS[minute]}"
    return f"{hour_words} giờ {_read_two_digits(minute)}"


_UNIT_MAP = {
    "kwh": "kilôoát giờ",
    "kw": "kilôoát",
    "w": "oát",
    "v": "vôn",
    "a": "ampe",
    "hz": "héc",
}

# Remove markdown formatting, URLs, emojis, and code/command tokens
_URL_RE = re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE)
_UUID_RE = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.IGNORECASE)
_CODE_BLOCK_RE = re.compile(r"```.*?```", re.DOTALL)
_INLINE_CODE_RE = re.compile(r"`([^`]*)`")
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_EMOJI_RE = re.compile(
    "["
    "\U0001F300-\U0001FAFF"
    "\U00002600-\U000027BF"
    "\u2300-\u23FF"
    "\uFE0F"
    "]+",
    flags=re.UNICODE,
)

# Currency must match BEFORE generic units so 'đ' / '₫' / 'VND' are captured cleanly
_CURRENCY_RE = re.compile(
    r"(?<!\w)(-?\d{1,3}(?:[.,]\d{3})+|-?\d+)\s*(?:VND|VNĐ|₫|đ)(?![a-zA-ZÀ-ỹ0-9_])",
    re.IGNORECASE,
)
_UNIT_PRICE_RE = re.compile(
    r"(?<!\w)(-?\d{1,3}(?:[.,]\d{3})+|-?\d+)\s*(?:VND|VNĐ|₫|đ)\s*/\s*kWh\b",
    re.IGNORECASE,
)
# Measurement with unit (supports attached '18W', '0,12A' and spaced '17,6 W', '1,25 kWh')
_MEAS_RE = re.compile(
    r"(?<!\w)(-?\d+(?:[.,]\d+)?)\s*(kWh|kW|W|V|A|Hz)(?![a-zA-ZÀ-ỹ0-9_])",
    re.IGNORECASE,
)
# 24h time like 19:30 or 07:00
_TIME_RE = re.compile(r"(?<!\d)([01]?\d|2[0-3]):([0-5]\d)(?!\d)")
# Power factor 'PF 0,97' or 'PF = 0.98'
_PF_NUM_RE = re.compile(r"\bPF\s*(?:=|:)?\s*(-?\d+(?:[.,]\d+)?)\b", re.IGNORECASE)
# Date [ngày] dd/mm/yyyy
_DATE_RE = re.compile(r"(?:ngày\s+)?(?<!\d)(\d{1,2})/(\d{1,2})/(\d{4})(?!\d)", re.IGNORECASE)
# Month [tháng] mm/yyyy
_MONTH_RE = re.compile(r"(?:tháng\s+)?(?<!\d)(\d{1,2})/(\d{4})(?!\d)", re.IGNORECASE)


def normalize_vietnamese_tts(message: str) -> str:
    """Convert display reply text into natural spoken Vietnamese for TTS."""
    text = str(message or "").strip()
    if not text:
        return ""

    # 1. Strip code blocks, URLs, markdown links/syntax, UUIDs, emojis
    text = _CODE_BLOCK_RE.sub(" ", text)
    text = _MD_LINK_RE.sub(r"\1", text)
    text = _URL_RE.sub("", text)
    text = _UUID_RE.sub("", text)
    text = _INLINE_CODE_RE.sub(r"\1", text)
    text = _EMOJI_RE.sub(" ", text)

    # Remove command_id boilerplate clauses if present
    text = re.sub(r"\b(?:mã lệnh|command_id)\s*[:=]?\s*[A-Za-z0-9_-]+", "", text, flags=re.IGNORECASE)

    # Remove markdown emphasis & bullet markers
    text = re.sub(r"(?m)^\s*#{1,6}\s+", "", text)
    text = re.sub(r"(?m)^\s*[-*•]\s+", "", text)
    text = text.replace("**", "").replace("__", "").replace("~~", "")
    text = re.sub(r"\s*·\s*", ", ", text)
    text = re.sub(r"\s*\n+\s*", ". ", text)

    # 2. Convert unit prices (e.g. '2.500 VND/kWh' -> 'hai nghìn năm trăm đồng mỗi kilôoát giờ')
    text = _UNIT_PRICE_RE.sub(
        lambda m: f"{_currency_to_vietnamese(m.group(1))} mỗi kilôoát giờ",
        text,
    )

    # 3. Convert currency amounts
    text = _CURRENCY_RE.sub(lambda m: _currency_to_vietnamese(m.group(1)), text)

    # 4. Convert PF with numeric value before standalone PF
    text = _PF_NUM_RE.sub(
        lambda m: f"hệ số công suất {number_to_vietnamese(m.group(1))}",
        text,
    )

    # 5. Convert measurements with units (strictly numeric + unit)
    def _replace_meas(match: re.Match[str]) -> str:
        num_str, unit = match.group(1), match.group(2)
        unit_spoken = _UNIT_MAP.get(unit.lower(), unit)
        return f"{number_to_vietnamese(num_str)} {unit_spoken}"

    text = _MEAS_RE.sub(_replace_meas, text)

    # 6. Convert 24h times ('19:30' -> 'mười chín giờ ba mươi')
    text = _TIME_RE.sub(lambda m: _time_to_vietnamese(m.group(1), m.group(2)), text)

    # 7. Convert dates & months naturally
    text = _DATE_RE.sub(
        lambda m: f"ngày {int(m.group(1))} tháng {int(m.group(2))} năm {m.group(3)}",
        text,
    )
    text = _MONTH_RE.sub(lambda m: f"tháng {int(m.group(1))} năm {m.group(2)}", text)

    # 8. Contextual relay ON/OFF & technical abbreviations
    text = re.sub(r"\brelay\s+(?:đang\s+)?ON\b", "rơ le đang bật", text, flags=re.IGNORECASE)
    text = re.sub(r"\brelay\s+(?:đang\s+)?OFF\b", "rơ le đang tắt", text, flags=re.IGNORECASE)
    text = re.sub(r"\blệnh\s+ON\b", "lệnh bật", text, flags=re.IGNORECASE)
    text = re.sub(r"\blệnh\s+OFF\b", "lệnh tắt", text, flags=re.IGNORECASE)
    text = re.sub(r"\btrạng thái\s+ON\b", "trạng thái bật", text, flags=re.IGNORECASE)
    text = re.sub(r"\btrạng thái\s+OFF\b", "trạng thái tắt", text, flags=re.IGNORECASE)
    text = re.sub(r"\brelay\b", "rơ le", text, flags=re.IGNORECASE)
    text = re.sub(r"\bPF\b", "hệ số công suất", text)
    text = re.sub(r"\bUTC\s*\+\s*7\b", "giờ Việt Nam", text, flags=re.IGNORECASE)
    text = re.sub(r"\bESP32\b", "E S P 32", text, flags=re.IGNORECASE)
    text = re.sub(r"\bPZEM\b", "P Z E M", text, flags=re.IGNORECASE)
    text = re.sub(r"\bMQTT\b", "M Q T T", text, flags=re.IGNORECASE)
    text = re.sub(r"\bAI\b", "A I", text)
    text = re.sub(r"\bauto_trip\b", "tự ngắt quá tải", text, flags=re.IGNORECASE)
    text = re.sub(r"\bcommand_ack\b", "xác nhận từ ổ cắm", text, flags=re.IGNORECASE)

    # Clean punctuation & spacing for natural pacing
    text = re.sub(r"\(\s*\)", "", text)
    text = re.sub(r"\s+([,.;:?!])", r"\1", text)
    text = re.sub(r"([.?!])\s*[.?!]+", r"\1", text)
    text = re.sub(r"\s{2,}", " ", text)
    return text.strip(" ,;")
