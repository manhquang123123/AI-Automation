"""Gọi API làm video và ảnh trả tiền của aigiare.top (1 Credit = 1đ).

Ở đây chỉ có: xem ví, hạn mức tiền mỗi ngày và các lệnh gửi/hỏi/huỷ đơn.
Chọn mô hình và tra giá nằm ở aigiare_models.py, việc chạy từng video ở
video_paid.py, ảnh ở image_paid.py.

Tiền bị trừ ngay lúc tạo đơn, đơn lỗi thì web tự hoàn. Mỗi đơn có một mã chống
trùng (Idempotency-Key): gửi lại cùng mã trong 10 phút thì web trả về đúng đơn
cũ, không trừ tiền lần hai."""

import os
import re
import threading
import time
from urllib.parse import quote as url_quote

import requests

import webapp_db as db

BASE = "https://aigiare.top/api"
CATALOG_TTL = 600
WALLET_TTL = 60


class Wait(Exception):
    """Chưa làm được lúc này (hết tiền, bảo trì...), không phải lỗi của video."""

    def __init__(self, message, seconds=120):
        super().__init__(message)
        self.seconds = seconds


class Refused(Exception):
    """Web từ chối hẳn yêu cầu này, chưa trừ tiền."""


class Unsure(Exception):
    """Mất mạng hoặc web lỗi: không biết yêu cầu đã tới nơi chưa."""

    def __init__(self, message, seconds=10):
        super().__init__(message)
        self.seconds = seconds


_catalog, _cat_lock = {}, threading.Lock()


# ---------------- Gọi web ----------------

def key():
    return db.get_all_settings()["aigiare_key"].strip()


def _hide(text, secret):
    return text.replace(secret, "***") if secret else text


def _api(method, path, timeout=30, auth=True, headers=None, **kw):
    """Trả về JSON (dict). Wait / Refused / Unsure khi không được."""
    secret = key() if auth else ""
    headers = dict(headers or {})
    if auth:
        if not secret:
            raise Wait("chưa điền key aigiare ở Cài đặt")
        if not re.fullmatch(r"[!-~]{8,300}", secret):
            raise Wait("key aigiare ở Cài đặt sai dạng, hãy dán lại")
        headers["Authorization"] = "Bearer " + secret
    try:
        r = requests.request(method, BASE + path, headers=headers, timeout=timeout,
                             allow_redirects=False, **kw)
    except requests.RequestException as e:
        raise Unsure(f"không kết nối được aigiare.top ({type(e).__name__})")
    try:
        data = r.json()
    except ValueError:
        data = None
    if 200 <= r.status_code < 300:
        if isinstance(data, dict):
            return data
        raise Unsure("aigiare.top trả lời không đọc được")
    info = data if isinstance(data, dict) else {}
    msg = info.get("message") or info.get("error") or f"HTTP {r.status_code}"
    if isinstance(msg, dict):
        msg = msg.get("message") or str(msg)
    if isinstance(msg, list):
        msg = "; ".join(map(str, msg))
    msg = _hide(str(msg), secret)[:300]
    code = str(info.get("code") or "")
    if r.status_code in (401, 403):
        raise Wait("key aigiare sai hoặc đã bị xoá, hãy dán lại ở Cài đặt", 300)
    if r.status_code == 402 or (r.status_code == 400 and re.search(
            r"insufficient|balance|not enough|số dư|không đủ|hết (tiền|credit)", f"{code} {msg}", re.I)):
        forget_wallet()
        raise Wait("ví aigiare không đủ tiền, nạp thêm là tool tự chạy tiếp", 180)
    if r.status_code == 409:
        _catalog.clear()        # tình trạng model vừa đổi, lần sau tra lại
        raise Wait(f"aigiare đang bận hoặc bảo trì: {msg}", 90)
    if r.status_code == 429:
        try:
            rest = int(r.headers.get("Retry-After") or 30)
        except ValueError:
            rest = 30
        raise Wait("aigiare báo gọi quá nhanh", max(5, min(600, rest)))
    if r.status_code >= 500 or 300 <= r.status_code < 400:
        raise Unsure(f"aigiare.top đang lỗi (HTTP {r.status_code})", 15)
    raise Refused(msg)


def _pick(data, *names):
    """Đọc 1 trường, dù web để ngoài hay bọc trong data."""
    inner = data.get("data") if isinstance(data.get("data"), dict) else {}
    for box in (data, inner):
        for name in names:
            if box.get(name) is not None:
                return box[name]
    return None


def _money(value):
    try:
        return max(0, round(float(value)))
    except (TypeError, ValueError):
        return None


def estimate(body):
    cost = _money(_pick(_api("POST", "/v1/generations/estimate", json=body), "cost", "price"))
    if cost is None:
        raise Unsure("aigiare.top không báo giá")
    return cost


def create(body, idem):
    """(mã đơn, giá hoặc None). Có trả lời mà không có mã đơn thì coi là chưa rõ."""
    data = _api("POST", "/v1/generations", timeout=60, json=body, headers={"Idempotency-Key": idem})
    order = _pick(data, "id")
    if not order:
        raise Unsure("aigiare.top nhận đơn nhưng không trả mã")
    return str(order), _money(_pick(data, "cost"))


def status(order_id):
    """{state, progress, error, refunded, url}"""
    data = _api("GET", "/v1/generations/" + url_quote(order_id, safe=""))
    out = _pick(data, "output")
    files = (out.get("files") if isinstance(out, dict) else out) or []
    urls = [f.get("url") if isinstance(f, dict) else f for f in files] if isinstance(files, list) else []
    if isinstance(out, dict) and out.get("url"):
        urls.append(out["url"])
    urls = [u for u in urls if isinstance(u, str) and u.startswith("https://")]
    urls.sort(key=lambda u: not re.search(r"\.mp4($|\?)", u))
    err = _pick(data, "error")
    if isinstance(err, dict):
        err = err.get("message") or str(err)
    return {"state": str(_pick(data, "status") or ""), "progress": _money(_pick(data, "progress")) or 0,
            "error": _hide(str(err or ""), key())[:300], "refunded": bool(_pick(data, "refunded")),
            "url": urls[0] if urls else ""}


def cancel(order_id):
    """Huỷ đơn còn đang xếp hàng (được hoàn tiền). True nếu huỷ được."""
    try:
        _api("POST", f"/v1/generations/{url_quote(order_id, safe='')}/cancel", timeout=15)
        return True
    except (Wait, Refused, Unsure):
        return False


def upload(path, mime):
    with open(path, "rb") as f:
        return upload_file(f, os.path.splitext(path)[1], mime)


def upload_file(f, ext, mime):
    data = _api("POST", "/account/ai/uploads", timeout=300, files={"file": ("source" + ext, f, mime)})
    url = _pick(data, "url")
    if not url:
        raise Refused("aigiare nhận file nhưng không trả link")
    return str(url)


# ---------------- Thông tin mô hình ----------------

def model(mid):
    """Thông tin công khai của 1 mô hình (không cần key), nhớ 10 phút. Refused:
    web không có mô hình này. Wait/Unsure: chưa tra được."""
    with _cat_lock:
        at, data, error = _catalog.get(mid, (0, None, None))
        if time.time() - at >= (CATALOG_TTL if data else 30):
            try:
                data, error = _api("GET", "/v1/models/" + url_quote(mid, safe="/"), timeout=10, auth=False), None
            except Refused as e:
                data, error = None, e
            except (Wait, Unsure) as e:
                error = e           # giữ bản cũ nếu có
            _catalog[mid] = (time.time(), data, error)
    if data is None:
        raise error
    return data


def down(data):
    return bool(data) and (data.get("enabled") is False or bool(data.get("maintenance"))
                           or data.get("server_status") == "maintenance")


# ---------------- Ví ----------------

_wallet = {"at": 0.0, "credits": None, "error": "", "busy": False}


def forget_wallet():
    _wallet["at"] = 0.0


def _load_wallet():
    try:
        credits, error = _money(_pick(_api("GET", "/account/credits", timeout=15), "credits")), ""
        if credits is None:
            error = "aigiare không trả số dư"
    except (Wait, Refused, Unsure) as e:
        credits, error = None, str(e)
    _wallet.update(at=time.time(), credits=credits, error=error, busy=False)


def wallet(fresh=False):
    """{ready, credits, error, spent, limit}. fresh=False thì trả ngay số đã
    nhớ và tự hỏi lại ở nền, để giao diện không phải chờ mạng."""
    ready = bool(key())
    if ready and fresh:
        _load_wallet()
    elif ready and time.time() - _wallet["at"] > WALLET_TTL and not _wallet["busy"]:
        _wallet["busy"] = True
        threading.Thread(target=_load_wallet, daemon=True, name="aigiare-vi").start()
    return {"ready": ready, "credits": _wallet["credits"] if ready else None,
            "error": _wallet["error"] if ready else "", "spent": spent_today(), "limit": daily_limit()}


# ---------------- Sổ tiền ----------------
# Mỗi đơn 1 dòng, ghi TRƯỚC khi gửi, nên xoá hay làm lại video vẫn không làm
# sai số tiền đã tiêu trong ngày.

money_lock = threading.Lock()


def init():
    db.run("""CREATE TABLE IF NOT EXISTS video_orders (
        idem TEXT PRIMARY KEY,
        job_id INTEGER NOT NULL,
        order_id TEXT NOT NULL DEFAULT '',
        model TEXT NOT NULL DEFAULT '',
        cost INTEGER NOT NULL DEFAULT 0,
        state TEXT NOT NULL DEFAULT 'sent',
        created_at INTEGER NOT NULL)""")


def daily_limit():
    """Số tiền tối đa mỗi ngày. 0 = không cho tiêu, để trống = mặc định."""
    try:
        return max(0, int(db.get_all_settings()["video_daily_limit"]))
    except ValueError:
        return int(db.DEFAULTS["video_daily_limit"])


def spent_today():
    t = time.localtime()
    start = int(time.mktime((t.tm_year, t.tm_mon, t.tm_mday, 0, 0, 0, 0, 0, -1)))
    return db.run("SELECT COALESCE(SUM(cost), 0) AS n FROM video_orders"
                  " WHERE state <> 'refunded' AND created_at >= ?", (start,), fetch=True)[0]["n"]


def vnd(n):
    return f"{int(n):,}đ".replace(",", ".")


def check_money(cost):
    """Wait nếu video giá này vượt hạn mức ngày hoặc ví không đủ."""
    limit, spent = daily_limit(), spent_today()
    if spent + cost > limit:
        raise Wait(f"chạm hạn mức {vnd(limit)} mỗi ngày (hôm nay đã dùng {vnd(spent)}, lần này {vnd(cost)})", 120)
    if time.time() - _wallet["at"] > WALLET_TTL:
        _load_wallet()
    if _wallet["error"]:
        raise Wait(_wallet["error"], 60)
    if _wallet["credits"] < cost:
        raise Wait(f"ví aigiare còn {vnd(_wallet['credits'])}, lần này cần {vnd(cost)}", 120)


def book(idem, job_id, model, cost):
    db.run("INSERT INTO video_orders (idem, job_id, model, cost, created_at) VALUES (?,?,?,?,?)",
           (idem, job_id, model, cost, int(time.time())))
    if _wallet["credits"] is not None:      # trừ tạm, lần hỏi ví sau sẽ đúng lại
        _wallet["credits"] = max(0, _wallet["credits"] - cost)


def unbook(idem):
    db.run("DELETE FROM video_orders WHERE idem = ?", (idem,))
    forget_wallet()


def settle(idem, **fields):
    """Cập nhật order_id / cost / state của 1 đơn trong sổ."""
    names = [k for k in ("order_id", "cost", "state") if k in fields]
    db.run(f"UPDATE video_orders SET {', '.join(k + ' = ?' for k in names)} WHERE idem = ?",
           (*(fields[k] for k in names), idem))
    if fields.get("state") == "refunded":
        forget_wallet()
