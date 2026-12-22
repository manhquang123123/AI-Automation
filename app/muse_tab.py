"""Tab Muse: tool đứng giữa giao diện và muse2api.

Key muse2api nằm trong data/muse2api/.env và chỉ được dùng ở đây, nên giao
diện không phải nhập và cũng không thấy key. Chỉ những lệnh trong CALLS mới
đi qua được."""

import json
import os
import re
import subprocess
import tempfile
import threading
import time
from urllib.parse import quote, unquote

import requests

import muse2api_link as link
import videos
import webapp_db as db

LOGIN_QUIET = 900           # giây: không in thêm dòng nào thì coi như treo
LOG_LINES = 200

_ID = r"([\w-]+)"
_SLOW = 900                 # kiểm tra tài khoản phải đợi tới lượt trình duyệt
# (lệnh của tool, đường dẫn sau /api/muse/, lệnh muse2api, đường dẫn muse2api, giây chờ)
CALLS = [
    ("PUT", rf"accounts/{_ID}", "PATCH", r"/admin/accounts/\1", 30),
    ("POST", rf"accounts/{_ID}/(test|quota|chat_test)", "POST", r"/admin/accounts/\1/\2", _SLOW),
    ("POST", rf"accounts/{_ID}/open", "POST", r"/admin/accounts/\1/open", 30),
    ("POST", rf"accounts/{_ID}/cookies", "POST", r"/admin/accounts/\1/cookies", 30),
    ("POST", rf"accounts/{_ID}/proxy/test", "POST", r"/admin/accounts/\1/proxy/test", 120),
    ("POST", r"accounts", "POST", "/admin/accounts", 60),
    ("GET", r"jobs", "GET", "/studio/jobs", 30),
    ("POST", r"jobs", "POST", "/studio/jobs", 60),
    ("POST", rf"jobs/{_ID}/retry", "POST", r"/studio/jobs/\1/retry", 30),
    ("DELETE", rf"jobs/{_ID}", "DELETE", r"/studio/jobs/\1", 30),
    ("POST", r"videos", "POST", "/v1/videos", 120),
    ("GET", rf"videos/{_ID}", "GET", r"/v1/videos/\1", 30),
    ("GET", r"files", "GET", "/admin/media", 30),
    ("POST", r"files/delete", "POST", "/admin/media/delete", 60),
    ("GET", r"history", "GET", "/admin/tasks?limit=100", 30),
    ("POST", r"history/clear", "POST", "/admin/tasks/clear", 30),
    ("GET", r"queue", "GET", "/admin/generation-queue", 15),
    ("PUT", r"queue", "PUT", "/admin/generation-queue", 15),
]


class MuseError(Exception):
    def __init__(self, message, status=502):
        super().__init__(message)
        self.status = status


def _request(method, path, body=None, timeout=30, **kw):
    folder, port, key = link._conn()
    if not folder:
        raise MuseError("không thấy thư mục muse2api trong thư mục tool")
    try:
        return link._session.request(method, link._base(port) + path, json=body,
                                     headers={**link._headers(key), **kw.pop("headers", {})},
                                     timeout=timeout, **kw)
    except requests.Timeout:
        raise MuseError("Muse chưa trả lời xong, thử lại sau ít phút")
    except requests.RequestException:
        raise MuseError("Muse chưa chạy")


def _json(resp):
    """Dữ liệu muse2api trả về; báo lỗi thì ném MuseError với đúng câu lỗi."""
    try:
        data = resp.json()
    except ValueError:
        data = None
    if resp.status_code < 400:
        return data if data is not None else {}
    msg = data
    if isinstance(data, dict):
        msg = data.get("detail") or data.get("message") or data.get("error") or data
    if isinstance(msg, dict):
        msg = msg.get("message") or msg
    if isinstance(msg, list):       # lỗi kiểm tra dữ liệu của pydantic
        msg = "; ".join(str(m.get("msg") if isinstance(m, dict) else m) for m in msg)
    raise MuseError(str(msg or f"Muse báo lỗi {resp.status_code}")[:400],
                    resp.status_code if resp.status_code < 500 else 502)


def proxy_of(text):
    """ip:cổng:user:pass, user:pass@ip:cổng hoặc link đầy đủ -> {server}."""
    s = str(text or "").strip()
    if not s:
        return None
    scheme, rest = s.split("://", 1) if "://" in s else ("http", s)
    m = re.fullmatch(r"([^:@/\s]+):(\d{1,5}):([^:]*):(.*)", rest)
    if m:
        host, port, user, password = m.groups()
        rest = f"{quote(user, safe='')}:{quote(password, safe='')}@{host}:{port}"
    if not re.search(r"[^:@/\s]:\d{1,5}/?$", rest):
        raise MuseError("proxy sai dạng, cần ip:cổng hoặc ip:cổng:user:pass", 400)
    return {"server": f"{scheme.lower()}://{rest}"}


def handle(method, path, body):
    """Chạy 1 lệnh của tab Muse, trả về dữ liệu để gửi cho giao diện."""
    if path == "accounts" and method == "GET":
        return accounts()
    if path == "login":
        return login_state()
    if path == "login/start" and method == "POST":
        return start_login(body.get("content"), bool(body.get("hidden", True)),
                           bool(body.get("chat_test", True)), bool(body.get("proxy", True)))
    if path == "login/retry" and method == "POST":
        return start_retry(bool(body.get("hidden", True)))
    if path == "login/stop" and method == "POST":
        return stop_login()
    if isinstance(body.get("proxy"), str):
        body = {**body, "proxy": proxy_of(body["proxy"])}
    m = re.fullmatch(rf"accounts/{_ID}", path)
    if m and method == "DELETE":
        out = _json(_request("DELETE", "/admin/accounts/" + m.group(1)))
        _forget_source(m.group(1))
        videos.clear_mark(m.group(1))
        return out
    for want, pattern, real, target, timeout in CALLS:
        m = re.fullmatch(pattern, path)
        if m and want == method:
            return _json(_request(real, m.expand(target), None if real == "GET" else body, timeout))
    m = re.fullmatch(r"stories/([^/]+)", path)
    if m and method == "GET":
        return _json(_request("GET", "/studio/stories/" + quote(_name(m.group(1)), safe="")))
    raise MuseError("không có lệnh này", 404)


def _name(raw):
    name = unquote(raw)
    if not name or "/" in name or "\\" in name or ".." in name:
        raise MuseError("tên file không hợp lệ", 400)
    return name


def media(raw, thumb, byte_range):
    """File ảnh/video trong kho Muse (requests.Response còn mở)."""
    headers = {"Accept-Encoding": "identity"}
    if byte_range:
        headers["Range"] = byte_range
    resp = _request("GET", "/v1/media/" + quote(_name(raw), safe="") + ("/thumbnail" if thumb else ""),
                    timeout=(5, 120), headers=headers, stream=True)
    if resp.status_code not in (200, 206):
        status = resp.status_code
        resp.close()
        raise MuseError("chưa có file này", status if status < 500 else 502)
    return resp


# ---------------- Tài khoản ----------------

def _sources_path():
    folder = link.find_dir()
    mod = link._layout(folder) if folder else None
    return os.path.join(mod.data_dir(folder), "accgiare_sources.json") if mod else ""


def _sources():
    """{id: {email, inbox_url, proxy}}: tài khoản đã nhập từ file, tự đăng nhập lại được."""
    try:
        with open(_sources_path(), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _forget_source(account_id):
    """Xoá tài khoản thì xoá luôn link hòm thư đã lưu của nó."""
    with _lock:
        data = _sources()
        if _login["running"] or data.pop(account_id, None) is None:
            return
        path = _sources_path()
        with open(path + ".tmp", "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(path + ".tmp", path)


def accounts():
    data = _json(_request("GET", "/admin/accounts"))
    marks = {r["account_id"]: r for r in db.run("SELECT * FROM account_marks", fetch=True)}
    saved, now = _sources(), time.time()
    for a in data.get("accounts", []):
        mark = marks.get(a["id"])
        a["rest_until"] = mark["until_ts"] if mark and mark["until_ts"] > now else 0
        a["rest_note"] = mark["note"] if a["rest_until"] else ""
        a["can_relogin"] = a["id"] in saved
    return data


# ---------------- Tự đăng nhập ----------------
# Mỗi lần chạy 1 tiến trình tools/accgiare_auto_login.py: tự mở Chrome, lấy mã
# trong hòm thư, đăng nhập rồi lưu cookie vào muse2api.

_lock = threading.Lock()
_login = {"running": False, "message": "", "error": "", "log": "", "total": 0, "done": 0}
_login_proc = None
_login_stop = False


def login_state():
    with _lock:
        return dict(_login)


def _set(**kw):
    with _lock:
        _login.update(kw)


def parse_list(content):
    """Dòng email|link_hòm_thư -> (danh sách dòng dùng được, số dòng sai)."""
    rows, bad = {}, 0
    for line in str(content or "").splitlines():
        line = line.strip().lstrip("\ufeff")
        if not line:
            continue
        email, _, url = line.partition("|")
        email, url = email.strip(), url.strip()
        if "@" in email and re.match(r"https?://\S+$", url):
            rows.setdefault(email.lower(), f"{email}|{url}")
        else:
            bad += 1
    return list(rows.values()), bad


def start_login(content, hidden=True, chat_test=True, proxy=True):
    rows, bad = parse_list(content)
    if not rows:
        raise MuseError("không có dòng nào đúng dạng email|link_hòm_thư", 400)
    args = ([] if chat_test else ["--no-chat-test"]) + ([] if proxy else ["--no-proxy"])
    _start(args, hidden, len(rows), f"Đang đăng nhập {len(rows)} tài khoản", rows)
    return {"rows": len(rows), "bad": bad}


def start_retry(hidden=True):
    todo = [a for a in accounts()["accounts"] if a["ok"] is False and a["can_relogin"]]
    if not todo:
        raise MuseError("không có tài khoản lỗi nào được nhập từ file để tự đăng nhập lại", 400)
    _start(["--relogin-failed"], hidden, len(todo), f"Đang đăng nhập lại {len(todo)} tài khoản lỗi")
    return {"rows": len(todo), "bad": 0}


def _start(args, hidden, total, message, rows=None):
    global _login_stop
    folder = link.find_dir()
    script = os.path.join(folder, "tools", "accgiare_auto_login.py") if folder else ""
    if not os.path.isfile(script):
        raise MuseError("không thấy muse2api/tools/accgiare_auto_login.py trong thư mục tool")
    python = link.venv_python(folder)
    if not os.path.isfile(python):
        raise MuseError(link.NO_VENV)
    with _lock:
        if _login["running"]:
            raise MuseError("đang đăng nhập dở, đợi xong hoặc bấm Dừng", 409)
        _login.update(running=True, message=message, error="", log="", total=total, done=0)
        _login_stop = False
    cmd = [python, script, *args] + (["--hidden"] if hidden else [])
    threading.Thread(target=_run, args=(cmd, folder, rows), daemon=True, name="muse-login").start()


def _run(cmd, folder, rows):
    """rows có link hòm thư nên file tạm bị xoá ngay khi xong."""
    global _login_proc
    tmp, error, lines, last = "", "", [], [time.time()]
    try:
        err = link.ensure_running()
        if err:
            raise RuntimeError(err)
        if rows is not None:
            fd, tmp = tempfile.mkstemp(prefix="muse_", suffix=".txt")
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write("\n".join(rows) + "\n")
            cmd = cmd + [tmp]
        with _lock:
            if _login_stop:
                return
            proc = _login_proc = subprocess.Popen(
                cmd, cwd=folder, env=link.child_env(), stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if os.name == "nt":
            link._tie_to_tool(proc)

        def read():
            for line in proc.stdout:
                last[0] = time.time()
                lines.append(line.rstrip())
                del lines[:-LOG_LINES]
                done = _login["done"] + bool(re.search(
                    r"\] (✓|✗|⛔|đã có trong muse2api)", line))
                _set(log="\n".join(lines), done=done)

        reader = threading.Thread(target=read, daemon=True)
        reader.start()
        while proc.poll() is None:
            time.sleep(0.5)
            if time.time() - last[0] > LOGIN_QUIET:
                error = f"{LOGIN_QUIET // 60} phút không có gì mới nên đã dừng, xem nhật ký bên dưới"
                _kill(proc)
        reader.join(5)
        if proc.returncode and not error and not _login_stop:
            error = next((x for x in reversed(lines) if x.strip()), "") or f"dừng bất thường (mã {proc.returncode})"
    except Exception as e:  # noqa: BLE001 - báo lỗi lên giao diện
        error = str(e)[:400]
    finally:
        if tmp:
            try:
                os.remove(tmp)
            except OSError:
                pass
        _login_proc = None
        _set(running=False, error=error,
             message="Đã dừng" if _login_stop else "" if error else "Đã chạy xong")


def _kill(proc):
    """Tắt cả Chrome mà tiến trình đăng nhập đã mở."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if proc.poll() is None:
        proc.kill()


def stop_login():
    global _login_stop
    with _lock:
        if not _login["running"]:
            return {}
        _login_stop, proc = True, _login_proc
        _login["message"] = "Đang dừng"
    if proc is not None:
        _kill(proc)
    return {}
