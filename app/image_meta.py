# -*- coding: utf-8 -*-
"""Đổi metadata + dấu vết ảnh trước khi đăng (cho ảnh dán Ctrl+V / ảnh đẩy).

Làm theo tool tham khảo (Collage/tool2.py), nhưng chỉ dùng Pillow (không
cần thêm piexif nên máy cũ không phải cài gói mới):
  1. Bỏ toàn bộ metadata cũ của ảnh (EXIF/XMP/ICC... — Pillow chỉ ghi
     lại phần ta chủ động đưa vào).
  2. Crop nhẹ ở giữa 1–3% + chỉnh nhẹ độ tương phản/độ sáng + thêm
     nhiễu hạt rất nhẹ để ảnh không còn trùng từng pixel với bản gốc.
  3. Ghi EXIF mới: hãng/máy/phần mềm, ống kính, tiêu cự, khẩu độ, tốc độ
     màn trập, ISO, ngày chụp ngẫu nhiên trong N ngày gần đây.

sanitize_image(blob) -> bytes JPEG. Lỗi đọc ảnh thì ném ValueError.
"""

import io
import random
from datetime import datetime, timedelta

from PIL import Image, ImageEnhance

# (hãng, máy, phần mềm, ống kính, tiêu cự (mm*100, 100), khẩu độ, màn trập, ISO)
CAMERA_PROFILES = [
    {"make": "Apple", "model": "iPhone 15 Pro Max", "software": "17.4.1",
     "lens": "iPhone 15 Pro Max back main camera 6.86mm f/1.78",
     "focal_length": (686, 100), "f_number": (178, 100),
     "exposure_time": (1, 120), "iso": 64},
    {"make": "Apple", "model": "iPhone 14 Pro", "software": "16.6.1",
     "lens": "iPhone 14 Pro back camera 6.86mm f/1.78",
     "focal_length": (686, 100), "f_number": (178, 100),
     "exposure_time": (1, 150), "iso": 80},
    {"make": "samsung", "model": "Galaxy S24 Ultra", "software": "S928BXXU1AXB5",
     "lens": "Samsung S24 Ultra Main Camera 6.3mm f/1.7",
     "focal_length": (630, 100), "f_number": (170, 100),
     "exposure_time": (1, 250), "iso": 50},
    {"make": "samsung", "model": "Galaxy S23 Ultra", "software": "S918BXXU3BWJM",
     "lens": "Samsung S23 Ultra Main Camera 6.3mm f/1.7",
     "focal_length": (630, 100), "f_number": (170, 100),
     "exposure_time": (1, 200), "iso": 50},
    {"make": "Google", "model": "Pixel 8 Pro", "software": "UD1A.230803.041",
     "lens": "Pixel 8 Pro Rear Main Camera 6.9mm f/1.68",
     "focal_length": (690, 100), "f_number": (168, 100),
     "exposure_time": (1, 180), "iso": 45},
    {"make": "SONY", "model": "ILCE-7M4", "software": "ILCE-7M4 v2.00",
     "lens": "FE 24-70mm F2.8 GM II",
     "focal_length": (3500, 100), "f_number": (28, 10),
     "exposure_time": (1, 500), "iso": 200},
    {"make": "SONY", "model": "ILCE-7RM5", "software": "ILCE-7RM5 v1.20",
     "lens": "FE 35mm F1.4 GM",
     "focal_length": (3500, 100), "f_number": (14, 10),
     "exposure_time": (1, 1000), "iso": 100},
    {"make": "Canon", "model": "Canon EOS R6 Mark II",
     "software": "Firmware Ver 1.3.0", "lens": "RF24-70mm F2.8 L IS USM",
     "focal_length": (5000, 100), "f_number": (28, 10),
     "exposure_time": (1, 320), "iso": 100},
    {"make": "FUJIFILM", "model": "X-T5", "software": "X-T5 Ver 2.03",
     "lens": "XF18-55mmF2.8-4 R LM OIS",
     "focal_length": (2300, 100), "f_number": (28, 10),
     "exposure_time": (1, 250), "iso": 125},
]

# Số tag EXIF (dùng số để khỏi phụ thuộc phiên bản ExifTags của Pillow).
_TAG_MAKE, _TAG_MODEL, _TAG_SOFTWARE, _TAG_DATETIME = 0x010F, 0x0110, 0x0131, 0x0132
_IFD_EXIF = 0x8769
_TAG_EXPOSURE, _TAG_FNUMBER, _TAG_ISO = 0x829A, 0x829D, 0x8827
_TAG_DT_ORIG, _TAG_DT_DIGI = 0x9003, 0x9004
_TAG_FOCAL, _TAG_LENS = 0x920A, 0xA434


def _rational(pair):
    from PIL.TiffImagePlugin import IFDRational
    return IFDRational(pair[0], pair[1])


def random_date(days_back=30, rng=random):
    return datetime.now() - timedelta(
        days=rng.randint(1, days_back), hours=rng.randint(0, 23),
        minutes=rng.randint(0, 59), seconds=rng.randint(0, 59))


def build_exif(profile, when):
    """Image.Exif đầy đủ thông số máy ảnh `profile`, ngày chụp `when`."""
    stamp = when.strftime("%Y:%m:%d %H:%M:%S")
    exif = Image.Exif()
    exif[_TAG_MAKE] = profile["make"]
    exif[_TAG_MODEL] = profile["model"]
    exif[_TAG_SOFTWARE] = profile["software"]
    exif[_TAG_DATETIME] = stamp
    sub = exif.get_ifd(_IFD_EXIF)
    sub[_TAG_DT_ORIG] = stamp
    sub[_TAG_DT_DIGI] = stamp
    sub[_TAG_LENS] = profile["lens"]
    sub[_TAG_FOCAL] = _rational(profile["focal_length"])
    sub[_TAG_FNUMBER] = _rational(profile["f_number"])
    sub[_TAG_EXPOSURE] = _rational(profile["exposure_time"])
    sub[_TAG_ISO] = profile["iso"]
    return exif


def _to_rgb(im):
    if im.mode in ("RGBA", "LA", "P"):
        im = im.convert("RGBA")
        bg = Image.new("RGB", im.size, (255, 255, 255))
        bg.paste(im, mask=im.split()[-1])
        return bg
    return im.convert("RGB")


NOISE_SIGMA = (2.0, 4.0)   # độ lệch chuẩn nhiễu (thang 0-255): mắt thường khó thấy

# Công tắc toàn cục (Cài đặt -> "Đổi metadata ảnh trước khi đăng"). Worker
# gán lại mỗi vòng (webapp_worker.apply_settings). Mọi chỗ gửi ảnh ra ngoài
# (upload ảnh WP, ảnh bài FB, thumb video FB) gọi maybe_sanitize(): bật thì
# ảnh được đổi metadata, tắt thì giữ nguyên.
ENABLED = False


def maybe_sanitize(blob, filename=None, mime=None):
    """(bytes, tên file, mime) -> (bytes, tên file, mime) sau khi áp cơ chế
    đổi metadata nếu ENABLED. Ảnh đổi xong luôn là JPEG nên đuôi tên file +
    mime đổi theo. Không bật hoặc ảnh lỗi thì trả nguyên (không làm hỏng
    bài chỉ vì bước này)."""
    if not ENABLED or not blob:
        return blob, filename, mime
    try:
        out = sanitize_image(blob)
    except Exception as e:
        print(f"  Cảnh báo: không đổi được metadata ảnh ({e}) — dùng ảnh gốc.")
        return blob, filename, mime
    if filename:
        base = filename.rsplit(".", 1)[0] if "." in filename else filename
        filename = base + ".jpg"
    return out, filename, "image/jpeg"


def add_noise(im, sigma):
    """Cộng nhiễu hạt Gauss nhẹ (độc lập từng kênh màu) bằng Pillow."""
    from PIL import ImageChops
    if sigma <= 0:
        return im
    chans = [ImageChops.add(c, Image.effect_noise(im.size, sigma),
                            scale=1, offset=-128) for c in im.split()]
    return Image.merge("RGB", chans)


def sanitize_image(blob, days_back=30, rng=random, quality=92):
    """Ảnh gốc (bytes JPG/PNG/WEBP) -> JPEG mới, metadata mới, crop/tone nhẹ."""
    try:
        im = Image.open(io.BytesIO(blob))
        im.load()
    except Exception as e:
        raise ValueError(f"không đọc được ảnh: {e}")
    im = _to_rgb(im)
    w, h = im.size
    factor = rng.uniform(0.97, 0.99)
    nw, nh = max(1, int(w * factor)), max(1, int(h * factor))
    left, top = (w - nw) // 2, (h - nh) // 2
    im = im.crop((left, top, left + nw, top + nh))
    im = ImageEnhance.Contrast(im).enhance(rng.uniform(1.01, 1.04))
    im = ImageEnhance.Brightness(im).enhance(rng.uniform(0.99, 1.01))
    im = add_noise(im, rng.uniform(NOISE_SIGMA[0], NOISE_SIGMA[1]))
    exif = build_exif(rng.choice(CAMERA_PROFILES), random_date(days_back, rng))
    out = io.BytesIO()
    # Không truyền icc_profile/xmp -> không mang metadata cũ theo.
    im.save(out, "JPEG", quality=quality, optimize=True, exif=exif)
    return out.getvalue()
