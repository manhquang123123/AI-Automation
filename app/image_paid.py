"""Làm ảnh bằng API trả tiền (aigiare): vẽ mới từ mô tả, hoặc sửa 1 ảnh có sẵn.

Chung key, ví, sổ tiền và hạn mức mỗi ngày với phần làm video. Khác video ở chỗ
gọi xong mới trả về (khoảng 1 phút), không xếp hàng. Lỗi gì cũng chỉ báo lại,
nơi gọi tự chuyển sang cách làm ảnh khác."""

import io
import time
import uuid

import requests

import aigiare
import webapp_db as db
from aigiare import Refused, Unsure, Wait

# aspect: khung dọc gần 4:5 nhất mà model có, sau đó tool cắt về đúng 4:5.
MODELS = {
    "gpt-image-2-3": {"name": "GPT Image 2", "server": "sv49", "aspect": "3:4", "extra": {}},
    "gpt-image-2-6-flare-3": {"name": "GPT Image 2.6 Flare", "server": "sv49", "aspect": "3:4", "extra": {}},
    "gpt-image-1k": {"name": "GPT Image 2.6 1K, chất lượng thấp", "server": "sv54", "aspect": "2:3",
                     "extra": {"quality": "low"}, "price_label": "Thấp"},
}
DEFAULT_MODEL = "gpt-image-2-3"
PROMPT_MAX = 4000
RESEND_SECONDS = 90
MAX_WAIT_SECONDS = 360
POLL_SECONDS = 5
MAX_BYTES = 40 * 1024 * 1024


def check_settings(data):
    """Lỗi của các mục cài đặt ảnh sắp lưu | None."""
    if "image_mode" in data and data["image_mode"] not in ("aigiare", "muse2api", "muse_api", "ai", "crop"):
        return "cách làm ảnh phải là một trong: aigiare, muse2api, muse_api, ai, crop"
    if "image_aigiare_model" in data and data["image_aigiare_model"] not in MODELS:
        return "model ảnh aigiare phải là một trong: " + ", ".join(MODELS)
    return None


def models():
    """Các model chọn được kèm giá 1 ảnh (None nếu chưa tra được). Không tốn tiền."""
    out = []
    for mid, m in MODELS.items():
        data = aigiare._model(mid)
        items = ((data or {}).get("pricing") or {}).get("items") or []
        price = next((i.get("price") for i in items if m.get("price_label") in (None, i.get("label"))), None)
        out.append({"id": mid, "name": m["name"], "price": aigiare._money(price), "down": aigiare._down(data)})
    return out


def make(prompt, image=None):
    """(bytes ảnh | None, lỗi). image: ảnh JPEG gốc nếu là sửa/mở rộng ảnh."""
    if not aigiare.key():
        return None, "chưa điền key aigiare"
    try:
        return _make(prompt, image), None
    except (Wait, Refused, Unsure, RuntimeError, OSError) as e:     # RequestException là OSError
        db.add_log("warn", f"Chưa làm được ảnh bằng aigiare, chuyển cách khác: {str(e)[:250]}")
        return None, str(e)[:250]


def _make(prompt, image):
    mid = db.get_all_settings()["image_aigiare_model"]
    if mid not in MODELS:
        mid = DEFAULT_MODEL
    m = MODELS[mid]
    if aigiare._down(aigiare._model(mid)):
        raise Wait(f"{m['name']} đang bảo trì")
    body = {"model": mid, "server_id": m["server"], "strict": True, "prompt": prompt[:PROMPT_MAX],
            "aspect_ratio": m["aspect"], **m["extra"]}
    if image:
        body["image_urls"] = [aigiare.upload_file(io.BytesIO(image), ".jpg", "image/jpeg")]
    idem, order = _place(body)
    return _fetch(_follow(idem, order))


def _place(body):
    """Gửi đúng 1 đơn; mất mạng thì gửi lại cùng mã chống trùng."""
    cost, idem = aigiare.estimate(body), uuid.uuid4().hex
    with aigiare.money_lock:
        aigiare.check_money(cost)
        aigiare.book(idem, 0, body["model"], cost)
    start, unsure = time.time(), False
    while True:
        try:
            order, real = aigiare.create(body, idem)
            break
        except Unsure as e:
            unsure, pause = True, e.seconds
        except (Wait, Refused) as e:
            if not unsure:              # chắc chắn chưa trừ tiền
                aigiare.unbook(idem)
                raise
            pause = getattr(e, "seconds", 10)
        if time.time() - start > RESEND_SECONDS:
            raise RuntimeError("mất mạng lúc gửi đơn, chưa rõ aigiare đã nhận chưa")
        time.sleep(min(15, pause))
    aigiare.settle(idem, order_id=order, state="running", **({} if real is None else {"cost": real}))
    return idem, order


def _follow(idem, order):
    start = time.time()
    while True:
        time.sleep(POLL_SECONDS)
        try:
            got = aigiare.status(order)
        except (Unsure, Wait):
            got = {"state": ""}
        if got["state"] == "succeeded":
            aigiare.settle(idem, state="done")
            if not got["url"]:
                raise RuntimeError("aigiare báo xong nhưng không có file ảnh")
            return got["url"]
        if got["state"] in ("failed", "cancelled") and got["refunded"]:
            aigiare.settle(idem, state="refunded")
            raise RuntimeError(f"aigiare làm lỗi, đã hoàn tiền: {got['error'] or 'không rõ lý do'}")
        if time.time() - start > MAX_WAIT_SECONDS:
            if got["state"] in ("failed", "cancelled"):
                raise RuntimeError(f"aigiare làm lỗi và chưa thấy hoàn tiền: {got['error'] or 'không rõ lý do'}")
            if aigiare.cancel(order):
                aigiare.settle(idem, state="refunded")
            raise RuntimeError("chờ aigiare quá lâu")


def _fetch(url):
    from PIL import Image
    error = ""
    for pause in (3, 8, 0):
        try:
            r = requests.get(url, timeout=(20, 90))         # không gửi key kèm theo
            if r.status_code == 200 and 0 < len(r.content) <= MAX_BYTES:
                Image.open(io.BytesIO(r.content)).verify()
                return r.content
            error = f"HTTP {r.status_code}"
        except (requests.RequestException, OSError, SyntaxError) as e:
            error = type(e).__name__
        time.sleep(pause)
    raise RuntimeError(f"aigiare làm xong ảnh nhưng không tải về được ({error})")
