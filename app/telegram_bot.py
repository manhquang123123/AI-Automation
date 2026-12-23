"""Telegram: báo trạng thái, gửi bài cần duyệt kèm nút bấm, và nhận tin nhắn
để gemini_agent.py dùng làm kênh ra lệnh. Mọi tin nhắn thường đều được coi là
câu hỏi/yêu cầu gửi cho Gemini; nút bấm thì tool tự làm, không qua Gemini."""

import json
import threading
import time

import requests

import agent_files
import webapp_db as db

API = "https://api.telegram.org/bot{token}/{method}"
HTTP_TIMEOUT = 15
BOT_MAX_BYTES = 20 << 20        # giới hạn tải file của Telegram Bot API

_notify_lock = threading.Lock()
_notify_batch = None  # {"msg_id", "started", "lines": [...], "extra": int}
# Lỗi dồn dập (vd cả Page bị checkpoint) không nên mỗi lỗi 1 tin — tin đến
# trong khoảng này (giây) kể từ tin lỗi gần nhất thì SỬA THẲNG tin đó.
NOTIFY_BATCH_WINDOW_SECONDS = 300
NOTIFY_BATCH_MAX_LINES = 12


def _cfg():
    s = db.get_all_settings()
    return s.get("tg_enabled") == "1", s.get("tg_bot_token") or "", s.get("tg_chat_id") or ""


def _call(token, method, http_timeout=HTTP_TIMEOUT, **params):
    try:
        r = requests.post(API.format(token=token, method=method), json=params,
                          timeout=http_timeout)
        return r.json()
    except (requests.RequestException, ValueError) as e:
        db.add_log("warn", f"Telegram: {method} lỗi — {str(e).replace(token, '***')}")
        return None


def ready():
    enabled, token, chat_id = _cfg()
    return bool(enabled and token and chat_id)


def send(text, buttons=None):
    """Gửi tin riêng (không gộp vào tin cũ như notify()), tự cắt tin dài.
    buttons: [[{"text", "callback_data"}]], gắn vào đoạn cuối."""
    enabled, token, chat_id = _cfg()
    if not (enabled and token and chat_id):
        return
    chunks = [text[i:i + 4000] for i in range(0, len(text), 4000)]
    for n, chunk in enumerate(chunks):
        extra = ({"reply_markup": {"inline_keyboard": buttons}}
                 if buttons and n == len(chunks) - 1 else {})
        _call(token, "sendMessage", chat_id=chat_id, text=chunk, **extra)


def send_photo(blob, caption, buttons=None):
    """Gửi ảnh kèm chữ + nút. Trả về True nếu gửi được."""
    enabled, token, chat_id = _cfg()
    if not (enabled and token and chat_id):
        return False
    data = {"chat_id": chat_id, "caption": caption[:1000]}
    if buttons:
        data["reply_markup"] = json.dumps({"inline_keyboard": buttons})
    try:
        r = requests.post(API.format(token=token, method="sendPhoto"), data=data,
                          files={"photo": ("anh.jpg", blob, "image/jpeg")}, timeout=60)
        return bool(r.json().get("ok"))
    except (requests.RequestException, ValueError) as e:
        db.add_log("warn", f"Telegram: gửi ảnh lỗi — {str(e).replace(token, '***')}")
        return False


# ---------------- Duyệt bài bằng nút bấm ----------------

def approval_buttons(item_id):
    return [[{"text": "✅ Duyệt", "callback_data": f"ok:{item_id}"},
             {"text": "👁 Xem đủ", "callback_data": f"see:{item_id}"},
             {"text": "🗑 Bỏ", "callback_data": f"no:{item_id}"}]]


def _when(item):
    if (item.get("slot_time") or "").lower() == "now" or not item.get("slot_date"):
        return "đăng ngay khi duyệt"
    y, m, d = item["slot_date"].split("-")
    import webapp_worker as worker_mod
    return f"{item['slot_time']} ngày {d}/{m}/{y} ({worker_mod.tz_label(db.get_page(item['page_id']))})"


def post_text(item):
    """Chữ sẽ lên Facebook của bài."""
    return (item.get("manual_caption") if item.get("manual") else item.get("fb_caption")) or ""


def send_approval(item_id):
    """Gửi 1 bài đang chờ duyệt kèm nút (worker gọi khi bài vừa làm xong)."""
    if not ready():
        return
    item = db.get_item(item_id)
    page = db.get_page(item["page_id"]) if item else None
    if not page:
        return
    kind = ("🎬 Video" if item.get("video_file") else
            "🖼 Ảnh" if item.get("make_photo") else "📝 Chữ")
    text = post_text(item)
    body = (f"⏳ Bài #{item_id} chờ duyệt — {page['name']}\n{kind}"
            f"{'' if item.get('fb_only') else ' + bài WordPress'} · {_when(item)}\n\n")
    blob = db.get_ready_image(item_id) or db.get_item_push_image(item_id)
    if blob and send_photo(blob, body + text[:850] + ("…" if len(text) > 850 else ""),
                           approval_buttons(item_id)):
        return
    send(body + text[:1500] + ("…" if len(text) > 1500 else ""), approval_buttons(item_id))


def handle_button(query):
    """Người dùng bấm nút dưới tin duyệt bài."""
    import webapp_worker as worker_mod
    _enabled, token, chat_id = _cfg()
    msg = query.get("message") or {}
    action, _sep, raw = str(query.get("data") or "").partition(":")
    item_id = int(raw) if raw.isdigit() else 0
    answer, buttons = "", None
    if action in ("plan", "noplan"):
        import planner
        _call(token, "answerCallbackQuery", callback_query_id=query.get("id"), text="Đang làm")
        try:
            answer = planner.press(action, item_id)
        except ValueError as e:
            answer = str(e)
        _call(token, "editMessageReplyMarkup", chat_id=chat_id, message_id=msg.get("message_id"),
              reply_markup={"inline_keyboard": []})
        return send(answer[:1].upper() + answer[1:])
    try:
        if action == "ok":
            answer, buttons = worker_mod.approve_item(item_id, "Telegram"), []
        elif action == "no":        # hỏi lại, tránh bấm nhầm
            buttons = [[{"text": "Chắc chắn bỏ bài này", "callback_data": f"no2:{item_id}"},
                        {"text": "Quay lại", "callback_data": f"back:{item_id}"}]]
        elif action == "no2":
            answer, buttons = worker_mod.reject_item(item_id, "Telegram"), []
        elif action == "back":
            buttons = approval_buttons(item_id)
        elif action == "see":
            item = db.get_item(item_id)
            if item is None:
                raise ValueError("không thấy bài (có thể đã bị xoá)")
            article = db.get_item_manual_article(item_id) if item.get("manual") else ""
            send(f"Bài #{item_id}\n\n{post_text(item)}"
                 + (f"\n\n———\nBài WordPress: {item.get('video_title') or ''}\n\n{article}"
                    if article else
                    f"\n\n———\nBài WordPress (nháp): {item['wp_link']}"
                    if item.get("wp_link") else ""), approval_buttons(item_id))
    except ValueError as e:
        answer, buttons = str(e), []
    _call(token, "answerCallbackQuery", callback_query_id=query.get("id"), text=answer[:190])
    if buttons is not None:
        _call(token, "editMessageReplyMarkup", chat_id=chat_id, message_id=msg.get("message_id"),
              reply_markup={"inline_keyboard": buttons})
    if answer:
        send(f"Bài #{item_id}: {answer}")


def typing():
    _enabled, token, chat_id = _cfg()
    _call(token, "sendChatAction", chat_id=chat_id, action="typing")


def get_updates(token, offset, timeout=25):
    """Long-poll lấy tin nhắn mới kể từ offset. Lỗi thì trả về None."""
    data = _call(token, "getUpdates", http_timeout=timeout + 10,
                offset=offset, timeout=timeout, limit=10,
                allowed_updates=["message", "callback_query"])
    if data is None:
        return None
    if not data.get("ok"):
        why = data.get("description") or ""
        if data.get("error_code") == 409:
            why += " — bot này đang được tool khác dùng, hãy tạo bot riêng"
        db.add_log("warn", f"Telegram: không nhận được tin nhắn — {why}")
        return None
    return data.get("result") or []


def media_of(msg):
    """File gửi kèm 1 tin: (file_id, tên, số byte), hoặc None."""
    if msg.get("photo"):
        best = max(msg["photo"], key=lambda p: p.get("width", 0) * p.get("height", 0))
        return best["file_id"], "anh.jpg", best.get("file_size") or 0
    for kind, name in (("document", "file"), ("video", "video.mp4"), ("animation", "video.mp4")):
        f = msg.get(kind)
        if f:
            return f["file_id"], f.get("file_name") or name, f.get("file_size") or 0
    return None


def download(file_id, name, size):
    """Tải 1 file người dùng gửi cho bot về agent_files. Lỗi thì ValueError."""
    if size > BOT_MAX_BYTES:
        raise ValueError(f"\"{name}\" nặng {size >> 20} MB, Telegram chỉ cho bot nhận tới 20 MB. "
                         "File lớn hơn thì gửi ở tab AI Agent trên máy.")
    _enabled, token, _chat = _cfg()
    data = _call(token, "getFile", file_id=file_id) or {}
    path = (data.get("result") or {}).get("file_path")
    if not path:
        raise ValueError(f"Telegram không cho tải \"{name}\": {data.get('description') or 'lỗi mạng'}")
    try:
        with requests.get(f"https://api.telegram.org/file/bot{token}/{path}", stream=True, timeout=60) as r:
            if r.status_code != 200:
                raise ValueError(f"Telegram báo lỗi {r.status_code} khi tải \"{name}\"")
            chunks = r.iter_content(1 << 18)
            return agent_files.save(name, lambda n: next(chunks, b""))
    except requests.RequestException as e:
        raise ValueError(f"tải \"{name}\" từ Telegram bị lỗi mạng, hãy gửi lại") from e


def notify(text):
    """Gọi từ nơi khác trong tool để báo trạng thái. Im lặng bỏ qua nếu
    chưa bật/cấu hình Telegram; lỗi gửi không được chặn luồng gọi nó."""
    enabled, token, chat_id = _cfg()
    if not (enabled and token and chat_id):
        return
    global _notify_batch
    now = time.time()
    with _notify_lock:
        batch = _notify_batch
        if batch is not None and (now - batch["started"]) < NOTIFY_BATCH_WINDOW_SECONDS:
            lines = batch["lines"] + [text]
            extra = batch["extra"] + max(0, len(lines) - NOTIFY_BATCH_MAX_LINES)
            lines = lines[-NOTIFY_BATCH_MAX_LINES:]
            body = "\n\n".join(lines)
            if extra:
                body += f"\n\n…và {extra} tin khác."
            data = _call(token, "editMessageText", chat_id=chat_id,
                        message_id=batch["msg_id"], text=body[:4000])
            if data is not None and data.get("ok"):
                batch["lines"], batch["extra"] = lines, extra
                return
        data = _call(token, "sendMessage", chat_id=chat_id, text=text[:4000])
        msg_id = (data or {}).get("result", {}).get("message_id") if data and data.get("ok") else None
        _notify_batch = ({"msg_id": msg_id, "started": now, "lines": [text], "extra": 0}
                        if msg_id else None)


def test_send(token, chat_id):
    """Gửi thử để xác nhận Token/Chat ID đúng. Trả về lỗi | None."""
    data = _call(token, "sendMessage", chat_id=chat_id,
                text="✅ AI Automation đã kết nối Telegram.")
    if data is None:
        return "không gọi được Telegram (kiểm tra mạng / Token)"
    if not data.get("ok"):
        return str(data.get("description") or "Token hoặc Chat ID sai")
    return None


def find_chat_id(token):
    """Lấy Chat ID từ tin nhắn gần nhất đã gửi cho bot. Trả về (chat_id|None, lỗi|None)."""
    data = _call(token, "getUpdates", limit=1, offset=-1)
    if data is None:
        return None, "không gọi được Telegram — kiểm tra Token"
    if not data.get("ok"):
        return None, str(data.get("description") or "Token sai")
    results = data.get("result") or []
    if not results:
        return None, "chưa thấy tin nhắn nào — mở Telegram, nhắn bất kỳ gì cho bot rồi bấm lại"
    chat = ((results[-1].get("message") or {}).get("chat")) or {}
    if chat.get("id") is None:
        return None, "không đọc được chat id"
    if chat.get("type") != "private":
        return None, "tin gần nhất nằm trong nhóm — hãy nhắn riêng cho bot rồi bấm lại (tool chỉ nhận lệnh từ chat riêng)"
    return str(chat["id"]), None
