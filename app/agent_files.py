"""File người dùng gửi cho AI Agent (khung chat trên web hoặc Telegram).

Ảnh được đổi sang JPEG (bỏ vị trí chụp và thông tin máy ảnh), file chữ được
đọc ra chữ thường, video giữ nguyên. AI chỉ biết file qua mã số, không bao giờ
thấy đường dẫn trên máy."""

import base64
import html
import io
import os
import re
import time
import uuid
import zipfile

import paths
import webapp_db as db

DIR = paths.data_path("agent_files")
IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp")
VIDEO_TYPES = {".mp4": "video/mp4", ".mov": "video/quicktime", ".m4v": "video/mp4", ".webm": "video/webm",
               ".mkv": "video/x-matroska", ".avi": "video/x-msvideo"}
TEXT_EXTS = (".txt", ".md", ".csv", ".docx")
MAX_BYTES = {"image": 30 << 20, "video": 1 << 30, "text": 10 << 20}
KIND_NAMES = {"image": "ảnh", "video": "video", "text": "file chữ"}
MAX_CHARS = 200_000
MAX_SIDE = 2560             # cạnh dài nhất của ảnh giữ lại để đăng
MAX_IMAGE_BYTES = 4_800_000     # bài nhận ảnh tối đa 5MB
KEEP_DAYS = 30


def init():
    db.run("""CREATE TABLE IF NOT EXISTS agent_files (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ts INTEGER NOT NULL,
        name TEXT NOT NULL,
        kind TEXT NOT NULL,
        file TEXT NOT NULL,
        size INTEGER NOT NULL,
        note TEXT NOT NULL DEFAULT '')""")


def _kind(name):
    ext = os.path.splitext(name)[1].lower()
    if ext in IMAGE_EXTS:
        return "image", ".jpg"
    if ext in VIDEO_TYPES:
        return "video", ext
    if ext in TEXT_EXTS:
        return "text", ".txt"
    if ext in (".heic", ".heif"):
        raise ValueError("ảnh HEIC của iPhone chưa đọc được, hãy đổi sang JPG rồi gửi lại")
    raise ValueError("chỉ nhận ảnh (JPG, PNG, WEBP, GIF, BMP), video (MP4, MOV, MKV, AVI, WEBM) "
                     "và file chữ (TXT, MD, CSV, DOCX)")


def _save_image(src, dst):
    from PIL import Image, ImageOps
    try:
        with Image.open(src, formats=("JPEG", "PNG", "WEBP", "GIF", "BMP", "MPO")) as im:
            im = ImageOps.exif_transpose(im)
            if im.mode in ("RGBA", "LA", "P"):
                im = im.convert("RGBA")
                flat = Image.new("RGB", im.size, (255, 255, 255))
                flat.paste(im, mask=im.split()[-1])
                im = flat
            im = im.convert("RGB")
            im.thumbnail((MAX_SIDE, MAX_SIDE))
            for quality in (92, 85, 75, 60):
                out = io.BytesIO()
                im.save(out, "JPEG", quality=quality)
                if out.tell() <= MAX_IMAGE_BYTES:
                    break
            size = f"{im.width}x{im.height}"
    except Exception as e:  # noqa: BLE001 - Pillow báo đủ loại lỗi với file hỏng
        raise ValueError("không đọc được ảnh này (file hỏng hoặc không phải ảnh)") from e
    with open(dst, "wb") as f:
        f.write(out.getvalue())
    return size


def _docx_text(src):
    try:
        with zipfile.ZipFile(src) as z:
            info = z.getinfo("word/document.xml")
            if info.file_size > 50 << 20:
                raise ValueError("file Word quá lớn")
            xml = z.read(info).decode("utf-8", "replace")
    except (KeyError, zipfile.BadZipFile) as e:
        raise ValueError("không đọc được file Word này") from e
    xml = re.sub(r"</w:p>|<w:br[ />][^>]*>?", "\n", xml)
    return html.unescape(re.sub(r"<[^>]+>", "", xml.replace("<w:tab/>", "\t")))


def _save_text(src, dst, name):
    import gemini_agent
    if name.lower().endswith(".docx"):
        text = _docx_text(src)
    else:
        with open(src, "rb") as f:
            raw = f.read()
        for enc in (("utf-16",) if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else ("utf-8-sig", "cp1258", "latin-1")):
            try:
                text = raw.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        else:
            raise ValueError("không đọc được chữ trong file này")
        if "\0" in text:
            raise ValueError("file này không phải file chữ")
    text = text.replace("\r\n", "\n").strip()
    if not text:
        raise ValueError("file này không có chữ nào")
    if len(text) > MAX_CHARS:
        raise ValueError(f"file dài {len(text):,} ký tự, tối đa {MAX_CHARS:,}".replace(",", "."))
    found = gemini_agent.find_secret(text)
    if found:
        raise ValueError(f"file có vẻ chứa {found} nên tool KHÔNG nhận (nội dung chat được gửi tới Google). "
                         "Bỏ phần đó rồi gửi lại")
    with open(dst, "w", encoding="utf-8") as f:
        f.write(text)
    return f"{len(text)} ký tự"


def save(name, read, size=0):
    """Lưu 1 file. read(n) trả về tối đa n byte; size (nếu biết) là số byte
    phải nhận đủ. Trả về dòng dữ liệu của file."""
    name = " ".join(os.path.basename(str(name or "").replace("\\", "/")).split())
    stem, ext = os.path.splitext(name)
    name = (stem[:80] or "file") + ext[:10]
    kind, new_ext = _kind(name)
    limit = MAX_BYTES[kind]
    too_big = ValueError(f"{KIND_NAMES[kind]} quá lớn (tối đa {limit >> 20} MB)")
    if size > limit:
        raise too_big
    os.makedirs(DIR, exist_ok=True)
    prune()
    fname = uuid.uuid4().hex + new_ext
    dst = os.path.join(DIR, fname)
    tmp, got = dst + ".tmp", 0
    try:
        with open(tmp, "wb") as f:
            while not size or got < size:
                chunk = read(min(1 << 20, size - got) if size else 1 << 20)
                if not chunk:
                    break
                got += len(chunk)
                if got > limit:
                    raise too_big
                f.write(chunk)
        if not got or got < size:
            raise ValueError("file rỗng hoặc tải lên chưa trọn, hãy gửi lại")
        if kind == "image":
            note = _save_image(tmp, dst)
        elif kind == "text":
            note = _save_text(tmp, dst, name)
        else:
            os.replace(tmp, dst)
            note = f"{got / (1 << 20):.1f} MB" if got > 1 << 20 else f"{max(1, got >> 10)} KB"
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    db.run("INSERT INTO agent_files (ts, name, kind, file, size, note) VALUES (?,?,?,?,?,?)",
           (int(time.time()), name, kind, fname, os.path.getsize(dst), note))
    return db.run("SELECT * FROM agent_files WHERE file = ?", (fname,), fetch=True)[0]


def path_of(row):
    return os.path.join(DIR, row["file"])


def find(file_id):
    rows = db.run("SELECT * FROM agent_files WHERE id = ?", (int(file_id),), fetch=True)
    return rows[0] if rows and os.path.isfile(path_of(rows[0])) else None


def get(file_id, *kinds):
    row = find(file_id)
    if row is None:
        raise ValueError(f"không thấy file #{file_id} (file gửi cho AI giữ {KEEP_DAYS} ngày)")
    if kinds and row["kind"] not in kinds:
        raise ValueError(f"file #{file_id} là {KIND_NAMES[row['kind']]}, việc này cần "
                         + " hoặc ".join(KIND_NAMES[k] for k in kinds))
    return row


def recent(limit=30):
    return [r for r in db.run("SELECT * FROM agent_files ORDER BY id DESC LIMIT ?", (limit,), fetch=True)
            if os.path.isfile(path_of(r))]


def of_message(message):
    """Các mã file gửi kèm 1 tin trong hội thoại."""
    return [int(x) for x in (message.get("files") or "").split(",") if x]


def describe(row):
    return f"#{row['id']} {KIND_NAMES[row['kind']]} \"{row['name']}\" ({row['note']})"


def blob(row):
    with open(path_of(row), "rb") as f:
        return f.read()


def text(row):
    with open(path_of(row), encoding="utf-8") as f:
        return f.read()


def small_b64(row, side=1024):
    """Ảnh thu nhỏ để AI xem, dạng base64."""
    from PIL import Image
    with Image.open(path_of(row)) as im:
        im.thumbnail((side, side))
        out = io.BytesIO()
        im.save(out, "JPEG", quality=80)
    return base64.b64encode(out.getvalue()).decode()


def _in_use(row):
    """Bài chưa đăng xong còn trỏ tới file này (video, ảnh bìa video)."""
    path = path_of(row)
    return db.video_path_in_use(path) or db.thumb_path_in_use(path)


def delete(row):
    """Xoá file, trừ khi còn bài chưa đăng cần nó. Trả về True nếu đã xoá."""
    if _in_use(row):
        return False
    try:
        os.remove(path_of(row))
    except FileNotFoundError:
        pass
    except OSError:
        return False        # đang mở xem: để lần dọn sau
    db.run("DELETE FROM agent_files WHERE id = ?", (row["id"],))
    return True


def prune(days=KEEP_DAYS):
    """Dọn file cũ hơn `days` ngày. days=0: dọn mọi file không còn dùng."""
    for row in db.run("SELECT * FROM agent_files WHERE ts <= ?", (int(time.time() - days * 86400),), fetch=True):
        delete(row)
