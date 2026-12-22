"""Gọi API làm video và ảnh trả tiền của aigiare.top (1 Credit = 1đ).

Ở đây chỉ có: chọn model, tra giá, xem ví, hạn mức tiền mỗi ngày và các lệnh
gửi/hỏi/huỷ đơn. Việc chạy từng video nằm ở video_paid.py, ảnh ở image_paid.py.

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
SECONDS = (6, 8, 10, 15, 20, 30, 60)
RESOLUTIONS = ("720p", "1080p", "2K", "4K")
ASPECTS = ("auto", "9:16", "16:9", "1:1")
CATALOG_TTL = 600
WALLET_TTL = 60
_UP = {"2K": "2k-upscale", "4K": "4k-upscale"}
_NO_1080 = ("720p", "2K", "4K")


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


# ---------------- Chọn model ----------------
# source: tool phải gửi kèm gì. video = đoạn video gốc, frames = vài khung hình,
# "" = chỉ cần chữ. table: bảng giá thứ mấy của model. Đường xếp trước được
# dùng trước; đường cùng loại xếp sau chỉ thay khi đường trước bảo trì và
# không đắt hơn.

def _omni(mode):
    def body(sec, res, asp):
        out = {"mode": mode, "resolution": _UP.get(res, res), "aspect_ratio": asp}
        return out if mode == "v2v" else {**out, "duration": str(sec)}
    return body


def _grok9(mode):
    return lambda sec, res, asp: {"mode": mode, "duration": str(sec),
                                  "resolution": _UP.get(res, res), "aspect_ratio": asp}


def _grok22(sec, res, asp):
    return {"mode": "t2v", "seconds": str(sec), "resolution": _UP.get(res, res), "aspect_ratio": asp}


def _muse(sec, res, asp):
    return {"duration": str(sec), "aspect_ratio": asp,
            "upscale4k": {"2K": "2k", "4K": "4k"}.get(res, "goc")}


_WORDS = ("youtube", "text")
ROUTES = (
    {"kinds": ("reel",), "model": "omni-flash-1-2", "server": "sv25", "name": "Omni Flash 1.2",
     "seconds": (10,), "res": RESOLUTIONS, "aspects": ("9:16", "16:9"), "source": "video",
     "field": "video_url", "body": _omni("v2v"), "table": 0, "prompt_max": 8000},
    {"kinds": ("reel",), "model": "omni-flash-1-2", "server": "sv25", "name": "Omni Flash 1.2",
     "seconds": (6, 8, 15), "res": RESOLUTIONS, "aspects": ("9:16", "16:9"), "source": "frames",
     "field": "image_urls", "body": _omni("ref"), "table": 0, "prompt_max": 8000},
    {"kinds": ("reel",), "model": "grok-imagine-video-1.5", "server": "sv9", "name": "Grok 1.5",
     "seconds": (6, 8, 10, 15), "res": _NO_1080, "aspects": ("1:1",), "source": "frames",
     "field": "image_urls", "body": _grok9("15:ref"), "table": 1, "prompt_max": 8000},
    {"kinds": _WORDS, "model": "grok-imagine-video-1.5", "server": "sv9", "name": "Grok 1.5",
     "seconds": (6, 8, 10, 15), "res": RESOLUTIONS, "aspects": ("9:16", "16:9", "1:1"), "source": "",
     "field": "", "body": _grok9("15:t2v"), "table": 0, "prompt_max": 8000},
    {"kinds": _WORDS, "model": "grok-video-15", "server": "sv22", "name": "Grok 1.5 (SV22)",
     "seconds": (6, 8, 10, 15), "res": RESOLUTIONS, "aspects": ("9:16", "16:9", "1:1"), "source": "",
     "field": "", "body": _grok22, "table": 0, "prompt_max": 8000},
    {"kinds": ("reel",), "model": "muse-video-4", "server": "sv49", "name": "Muse Video",
     "seconds": (20, 30, 60), "res": _NO_1080, "aspects": ("9:16", "16:9", "1:1"), "source": "video",
     "field": "video_urls", "body": _muse, "table": 0, "prompt_max": 3900},
    {"kinds": _WORDS, "model": "muse-video-4", "server": "sv49", "name": "Muse Video",
     "seconds": (20, 30, 60), "res": _NO_1080, "aspects": ("9:16", "16:9", "1:1"), "source": "",
     "field": "", "body": _muse, "table": 0, "prompt_max": 3900},
)
_MANY = {"image_urls", "video_urls"}        # các ô nhận danh sách link


def routes(kind, seconds, resolution, aspect):
    """Các đường làm được đúng yêu cầu. Không có thì báo rõ phải đổi gì."""
    aspect = "9:16" if aspect == "auto" else aspect
    out = [r for r in ROUTES if kind in r["kinds"] and seconds in r["seconds"]
           and resolution in r["res"] and aspect in r["aspects"]]
    if out:
        return out
    what = "Reel" if kind == "reel" else "video này"
    if resolution == "1080p" and seconds >= 20:
        raise ValueError("video từ 20 giây không có 1080p, chọn 720p, 2K hoặc 4K")
    if resolution == "1080p" and aspect == "1:1":
        raise ValueError(f"{what} khung vuông không có 1080p, chọn 720p, 2K hoặc 4K")
    raise ValueError(f"chưa có model làm được {what} {seconds} giây, {resolution}, {aspect}")


def build(route, seconds, resolution, aspect, prompt, urls=()):
    """Nội dung đơn gửi đi. Khung hình và thời lượng luôn ghi rõ, vì bỏ trống
    là web làm ngang 16:9."""
    body = {"model": route["model"], "server_id": route["server"], "strict": True,
            "prompt": prompt[:route["prompt_max"]], **route["body"](seconds, resolution, aspect)}
    if route["field"]:
        body[route["field"]] = list(urls) if route["field"] in _MANY else urls[0]
    return body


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


# ---------------- Giá và tình trạng model ----------------

def _model(model):
    """Thông tin công khai của model (không cần key), nhớ 10 phút."""
    with _cat_lock:
        at, data = _catalog.get(model, (0, None))
        if time.time() - at < (CATALOG_TTL if data else 30):
            return data
        try:
            data = _api("GET", f"/v1/models/{model}", timeout=15, auth=False)
        except (Wait, Refused, Unsure):
            pass                # giữ bản cũ nếu có
        _catalog[model] = (time.time(), data)
        return data


def _price(route, data, seconds, resolution):
    """Giá 1 video theo bảng giá công khai, None nếu bảng không có mức này."""
    pricing = (data or {}).get("pricing") or {}
    tables = pricing.get("tables") or []
    if tables:
        table = tables[min(route["table"], len(tables) - 1)]
        cols = [int(re.sub(r"\D", "", str(c)) or 0) for c in table.get("columns") or []]
        # bảng không ghi đúng số giây này thì lấy mức liền trên
        at = next((i for i, c in enumerate(cols) if c >= seconds), None)
        for row in table.get("rows") or []:
            if str(row.get("label", "")).split(" ")[0].lower() == resolution.lower() and at is not None:
                return _money(row["prices"][at])
        return None
    if resolution != "720p":    # model này không ghi giá nâng nét
        return None
    return next((_money(i.get("price")) for i in pricing.get("items") or []
                 if i.get("label") == f"{seconds}s"), None)


def _down(data):
    return bool(data) and (data.get("enabled") is False or bool(data.get("maintenance"))
                           or data.get("server_status") == "maintenance")


def quote(kind, seconds, resolution, aspect):
    """Model sẽ dùng: {route, name, price, eta, down}. price/eta None nếu chưa tra được."""
    found = []
    for route in routes(kind, seconds, resolution, aspect):
        data = _model(route["model"])
        eta = next((s.get("eta_seconds") for s in (data or {}).get("available_servers") or []
                    if s.get("model_id") == route["model"]), None)
        found.append({"route": route, "name": route["name"], "eta": eta, "down": _down(data),
                      "price": _price(route, data, seconds, resolution)})
    first = found[0]
    if first["down"]:
        for other in found[1:]:
            if not other["down"] and None not in (first["price"], other["price"]) \
                    and other["price"] <= first["price"]:
                return other
    return first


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
