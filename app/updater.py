"""Cập nhật code của tool từ GitHub (nút Cập nhật trong Cài đặt).

Chỉ ghi đè file code nằm trong danh sách cho phép; KHÔNG BAO GIỜ đụng
data/, .env, venv/, và không xoá file nào. Cùng quy tắc này được lặp lại
trong tools/cap_nhat.ps1 (đường cập nhật dự phòng khi tool bị hỏng) —
sửa danh sách ở đây thì sửa cả bên đó.
"""
import io
import json
import os
import threading
import urllib.error
import urllib.request
import zipfile

import paths

REPO = ""      # AI Automation chưa có kho GitHub riêng: để trống = tắt cập nhật
BRANCH = "main"

ROOT_FILES = ("chay_webappwindows.bat", "chay_webappmacos.command",
              "readme.md", ".gitignore", ".gitattributes")
CODE_DIRS = ("app", "tools", "muse2api")
BLOCKED_PARTS = ("data", "venv", "__pycache__", ".git")
BLOCKED_NAMES = (".env", ".mcp.json")
MAX_ZIP = 100 * 1024 * 1024

STATE_FILE = os.path.join(paths.DATA_DIR, "update_state.json")
_LOCK = threading.Lock()


class UpdateError(Exception):
    pass


def allowed(rel):
    """rel (dạng a/b/c trong repo) có được phép ghi vào thư mục tool không.
    So sánh không phân biệt hoa thường vì Windows coi DATA/ là data/."""
    parts = rel.split("/")
    for p in parts:
        # Windows tự bỏ dấu chấm/khoảng trắng cuối tên (".env." = ".env")
        if not p or p in (".", "..") or p[-1] in ". " or "\\" in p or ":" in p \
                or "~" in p:
            return False
    low = [p.lower() for p in parts]
    if any(p in BLOCKED_PARTS for p in low) or low[-1] in BLOCKED_NAMES:
        return False
    if len(low) == 1:
        return low[0] in ROOT_FILES
    return low[0] in CODE_DIRS


def _get(url, limit, accept=None):
    headers = {"User-Agent": "tool-updater"}
    if accept:
        headers["Accept"] = accept
    try:
        with urllib.request.urlopen(
                urllib.request.Request(url, headers=headers), timeout=60) as r:
            body = r.read(limit + 1)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise UpdateError(f"không thấy repo {REPO} trên GitHub (chưa tạo, "
                              "đổi tên hoặc đang để riêng tư)")
        if e.code in (403, 429):
            raise UpdateError("GitHub đang giới hạn số lần hỏi, thử lại sau "
                              "khoảng 1 giờ")
        raise UpdateError(f"GitHub trả lỗi HTTP {e.code}")
    except OSError as e:
        raise UpdateError(f"không nối được GitHub: {e}")
    if len(body) > limit:
        raise UpdateError("file tải về lớn bất thường, đã dừng")
    return body


def installed():
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def latest():
    raw = _get(f"https://api.github.com/repos/{REPO}/commits/{BRANCH}",
               2 * 1024 * 1024, "application/vnd.github+json")
    try:
        d = json.loads(raw.decode("utf-8"))
        commit = d["commit"]
        return {"sha": d["sha"],
                "date": commit["committer"]["date"],
                "message": (commit["message"] or "").split("\n")[0][:200]}
    except (ValueError, KeyError, TypeError):
        raise UpdateError("GitHub trả dữ liệu không đọc được")


def check():
    new, old = latest(), installed()
    return {"repo": REPO, "installed": old, "latest": new,
            "up_to_date": old.get("sha") == new["sha"]}


def _read_zip(blob):
    """{đường dẫn trong tool: nội dung}, chỉ gồm file được phép."""
    try:
        zf = zipfile.ZipFile(io.BytesIO(blob))
    except zipfile.BadZipFile:
        raise UpdateError("file tải về không phải zip hợp lệ")
    out, total = {}, 0
    with zf:
        for info in zf.infolist():
            if info.is_dir() or "/" not in info.filename:
                continue
            rel = info.filename.split("/", 1)[1]   # bỏ thư mục bọc ngoài
            if not allowed(rel):
                continue
            total += info.file_size
            if total > MAX_ZIP:
                raise UpdateError("nội dung zip lớn bất thường, đã dừng")
            out[rel] = zf.read(info)
    if "app/webapp.py" not in out or "app/web/index.html" not in out:
        raise UpdateError("bản tải về thiếu file chính, không cập nhật")
    return out


def _write(path, body):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".new"
    with open(tmp, "wb") as f:
        f.write(body)
    os.replace(tmp, path)


def apply_zip(blob, root=None):
    """Ghi các file khác nội dung vào thư mục tool. Trả về danh sách đã đổi.
    Lỗi giữa chừng thì trả lại nguyên trạng."""
    root = root or paths.BASE_DIR
    files = _read_zip(blob)
    for rel, body in files.items():
        if rel.endswith(".py"):
            try:
                compile(body, rel, "exec")
            except (SyntaxError, ValueError) as e:
                raise UpdateError(f"{rel} trong bản mới bị lỗi cú pháp, "
                                  f"không cập nhật: {e}")
    changes = []                      # (rel, path, nội dung cũ | None, mới)
    for rel, body in sorted(files.items()):
        path = os.path.join(root, *rel.split("/"))
        old = None
        if os.path.isfile(path):
            with open(path, "rb") as f:
                old = f.read()
        if old != body:
            changes.append((rel, path, old, body))
    done = []
    try:
        for change in changes:
            _write(change[1], change[3])
            done.append(change)
    except OSError as e:
        for _rel, path, old, _new in reversed(done):
            try:
                if old is None:
                    os.remove(path)
                else:
                    _write(path, old)
            except OSError:
                pass
        raise UpdateError(f"không ghi được file, đã trả lại bản cũ: {e}")
    return [c[0] for c in changes]


def update():
    if not _LOCK.acquire(blocking=False):
        raise UpdateError("đang cập nhật rồi, đợi một chút")
    try:
        new = latest()
        blob = _get(f"https://codeload.github.com/{REPO}/zip/{new['sha']}",
                    MAX_ZIP)
        changed = apply_zip(blob)
        os.makedirs(paths.DATA_DIR, exist_ok=True)
        _write(STATE_FILE,
               json.dumps(new, ensure_ascii=False).encode("utf-8"))
        return {"latest": new, "changed": changed,
                "need_restart": any(c.endswith((".py", ".txt", ".bat"))
                                    for c in changed),
                "need_muse2api_deps": "muse2api/requirements.txt" in changed}
    finally:
        _LOCK.release()


def same_origin(headers):
    """Chỉ chính trang của tool mới được gọi cập nhật: trang web lạ mở trên
    cùng máy không được bấm hộ."""
    host = (headers.get("Host") or "").strip().lower()
    name = host.rsplit(":", 1)[0].strip("[]")
    if name not in ("127.0.0.1", "localhost", "::1"):
        return False
    site = headers.get("Sec-Fetch-Site")
    if site:
        return site == "same-origin"
    return (headers.get("Origin") or "").lower() == f"http://{host}"
