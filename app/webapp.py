"""Web app local điều khiển pipeline story -> WordPress -> Facebook.

Chạy:  py webapp.py
Mở trình duyệt: http://127.0.0.1:5350 (tự mở khi chạy)

Chỉ dùng thư viện chuẩn của Python (http.server + sqlite3), không cần
pip thêm gì. Pipeline vẫn dùng yt_to_wp_story.py + fb_story_poster.py
(cùng thư mục) — chỉ thay Google Sheet bằng giao diện web + SQLite.

API (JSON):
  GET    /api/now                     giờ Mỹ hiện tại
  GET    /api/dashboard               tổng quan từng Page + bài hôm nay
Giờ đăng: mốc giờ bạn đặt được random ±30 phút (đổi trong Cài đặt)
lúc thêm bài, để bài không lên đúng :00 mỗi ngày.
  GET    /api/pages                   danh sách Page + nhóm Page
  PUT    /api/page-groups             lưu nhóm Page {groups: [...]}
  POST   /api/pages                   thêm Page {name, page_id, token, cookies, proxy, protocol}
                                     (page_id để trống -> tìm theo tên qua token)
  POST   /api/pages/resolve           tìm ID Page theo tên {name, token, cookies, proxy, protocol}
  PUT    /api/pages/<id>              sửa Page
  DELETE /api/pages/<id>              xóa Page (kèm hàng đợi của nó)
  POST   /api/pages/<id>/test-token   kiểm tra token/cookie của Page
  POST   /api/pages/<id>/permanent-token  đổi token vĩnh viễn {user_token, app_id, app_secret}
  GET    /api/pages/<id>/prompts      prompt hiệu dụng của Page (mặc định + ghi đè)
  PUT    /api/pages/<id>/prompts      lưu prompt riêng của Page {prompts: {...}}
  POST   /api/pages/<id>/library      lấy video từ kênh YouTube {channel_url, mode, count, avoid_repeat}
                                     (app_id/app_secret để trống -> dùng cái đã lưu trong Cài đặt)
  GET    /api/queue?date=&page_id=&status=
  POST   /api/queue                   thêm bài {page_id, video_url, slot_date, slot_time, make_photo}
  PUT    /api/queue/<id>              đổi lịch/ảnh/chế độ ảnh (chỉ bài chờ/lỗi)
  DELETE /api/queue/<id>              xóa bài (không xóa bài đang làm)
  POST   /api/queue/<id>/retry        chạy lại bài lỗi
  GET    /api/queue/<id>/composite    tải ảnh ghép đã lưu (JPEG)
  POST   /api/queue/<id>/composite    lưu ảnh ghép {image_b64} (chỉ bài chờ/lỗi)
  DELETE /api/queue/<id>/composite    xóa ảnh ghép (chỉ bài chờ/lỗi)
  GET    /api/queue/<id>/wp-image     ảnh đại diện WP của bài, tải qua proxy WP
  GET    /api/settings  PUT /api/settings
  POST   /api/test-wp                 kiểm tra đăng nhập WordPress
  GET    /api/worker  POST /api/worker/start  POST /api/worker/stop
  GET    /api/logs?since=&limit=     xem nhật ký
  DELETE /api/logs                   dọn toàn bộ nhật ký
  GET    /api/sync                    trạng thái đồng bộ đa máy (role/leader)
  POST   /api/sync/test               kiểm tra kết nối S3
  POST   /api/sync/pull               tải dữ liệu từ S3 về (chỉ khi máy này chưa có gì)
  POST   /api/sync/handover           xin chuyển worker sang máy này
  GET    /api/fbtool/form   PUT /api/fbtool/form  form công cụ FB (token/Page/cookie/app/version)
  POST   /api/fbtool/check            kiểm tra token (quyền + Page + hạn)
  POST   /api/fbtool/exchange-long    đổi token ngắn hạn -> dài hạn (60 ngày)
  POST   /api/fbtool/exchange-page    đổi token user -> token Page VĨNH VIỄN
  POST   /api/fbtool/delete-preview   xem trước bài sẽ xóa (không xóa)
  POST   /api/fbtool/delete-start     bắt đầu xóa bài (nền, cần gõ DELETE)
  GET    /api/fbtool/delete-status    tiến độ xóa bài
  POST   /api/fbtool/delete-stop      dừng job xóa bài
"""

import base64
import difflib
import ipaddress
import json
import os
import random
import re
import subprocess
import sys
import threading
import time
import webbrowser
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from urllib.parse import urlparse, parse_qs

import manual_text
try:
    import muse2api_link
except ImportError:
    muse2api_link = None
import paths
import posting
import updater
import webapp_db as db
import webapp_extra
import webapp_worker as worker_mod
from webapp_extra import ApiError
from webapp_worker import (WORKER, SLOT_GRACE_SECONDS, apply_settings,
                         get_us_tz, move_to_next_free_slot, us_now)

try:
    import s3_sync
except ImportError:
    s3_sync = None  # thiếu file s3_sync.py -> chạy 1 máy như cũ

try:
    import page_prompts
except ImportError:
    page_prompts = None  # thiếu file -> không sửa được prompt riêng

try:
    import yt_to_wp_story as ytw
except ImportError:
    ytw = None  # thiếu file -> không tải được ảnh WP qua proxy

# Key Cài đặt S3 — lưu RIÊNG từng máy trong file s3_config.json
# (không nằm trong DB vì máy follower cần nó TRƯỚC khi tải được DB).
S3_SETTING_KEYS = ("s3_enabled", "s3_endpoint", "s3_bucket",
                   "s3_access_key", "s3_secret_key", "s3_region")

try:
    import yt_to_wp_story as ytw
    import fb_story_poster as poster
except ImportError:
    ytw = poster = None

# Đổi token vĩnh viễn dùng fb_page_tool.py (file gộp mới) nếu có,
# không thì dùng get_permanent_page_token.py cũ. Cả 2 đều có
# exchange_long_lived + APP_ID/APP_SECRET; hàm lấy Page token và
# debug có tên khác nhau nên _permanent_token dùng adapter
# _gpt_page_tokens / _gpt_debug_token ở dưới.
try:
    import fb_page_tool as gpt
except ImportError:
    try:
        import get_permanent_page_token as gpt
    except ImportError:
        gpt = None


def _gpt_page_tokens(long_token):
    """Lấy Page token từ long-lived user token.
    fb_page_tool có fetch_my_pages (trả kèm tasks), file cũ có
    get_page_tokens — dùng cái nào có. Trả về (pages, error)."""
    if gpt is None:
        return None, "thiếu file đổi token"
    if hasattr(gpt, "get_page_tokens"):
        return gpt.get_page_tokens(long_token)
    if hasattr(gpt, "fetch_my_pages"):
        try:
            return gpt.fetch_my_pages(long_token), None
        except Exception as e:
            return None, str(e)
    return None, "module đổi token không có hàm lấy Page token"


def _gpt_debug_token(token):
    """Trả về (info, err). fb_page_tool đặt tên debug_token_info,
    file cũ đặt tên debug_token."""
    fn = getattr(gpt, "debug_token", None) or getattr(
        gpt, "debug_token_info", None)
    if fn is None:
        return None, "không có hàm debug_token"
    return fn(token)

WEB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")
PORT_START = 5350
_GPT_LOCK = threading.Lock()

# -- Công cụ Facebook ở tab Tổng quan (như fb_page_tool.py) --
FBTOOL_FORM_KEYS = ("fbtool_token", "fbtool_page_id", "fbtool_cookies",
                    "fbtool_app_id", "fbtool_app_secret",
                    "fbtool_graph_version")
# Job xóa bài chạy nền (1 job tại 1 thời điểm). _FBTOOL_DELETE_STOP
# để nút "Dừng xóa" yêu cầu dừng sớm.
_FBTOOL_DELETE_JOB = {"state": "none"}
_FBTOOL_DELETE_LOCK = threading.Lock()
_FBTOOL_DELETE_STOP = threading.Event()


def _fbtool_available():
    """fb_page_tool.py (bản gộp mới) có sẵn không? File cũ
    get_permanent_page_token.py chỉ đổi token, không đủ hàm cho
    công cụ này (thiếu get_me/delete_all_posts)."""
    return (gpt is not None and hasattr(gpt, "get_me")
            and hasattr(gpt, "delete_all_posts"))


def _clean_token(s):
    """Xóa khoảng trắng/ngoặc kép lỡ copy thừa khi paste token."""
    return (s or "").strip().strip('"').strip("'").strip()


def _fbtool_saved_form():
    """Form công cụ FB đã lưu (DB settings). App ID/Secret trống thì
    lấy từ fb_app_id/fb_app_secret đã lưu trong Cài đặt."""
    s = db.get_all_settings()
    form = {k: s.get(k, "") for k in FBTOOL_FORM_KEYS}
    if not form["fbtool_app_id"]:
        form["fbtool_app_id"] = s.get("fb_app_id", "")
    if not form["fbtool_app_secret"]:
        form["fbtool_app_secret"] = s.get("fb_app_secret", "")
    return form


def _fbtool_setup(form, token):
    """Đặt global của fb_page_tool theo form (cookie, app, version).
    Chỉ gọi khi đang giữ _GPT_LOCK. Trả về (ok, error). Version để
    trống thì dò tự động như bản CLI (thử v27.0 rồi các version cũ
    hơn cho tới khi /me chạy)."""
    gpt.FB_COOKIES = form.get("cookies", "")
    gpt.APP_ID = form.get("app_id", "")
    gpt.APP_SECRET = form.get("app_secret", "")
    ver = (form.get("graph_version") or "").strip()
    if ver:
        gpt.set_api_version(ver)
        return True, None
    ok, err = gpt.probe_api_version(token)
    if not ok:
        return False, f"không gọi được /me ở version nào: {err}"
    return True, None


def _fbtool_delete_job(params):
    """Job xóa bài chạy nền: lấy bài -> backup -> xóa. Giữ _GPT_LOCK
    suốt job để không thao tác fbtool nào khác đổi global
    (cookie/version) giữa chừng."""
    with _FBTOOL_DELETE_LOCK:
        _FBTOOL_DELETE_JOB.update(
            {"state": "running", "phase": "lấy danh sách bài",
             "total": 0, "done": 0, "success": 0, "failed": 0,
             "error": None, "backup_file": None, "failed_file": None})
    _GPT_LOCK.acquire()
    try:
        token = params["token"]
        page_id = params["page_id"]
        ok, err = _fbtool_setup(
            {"cookies": params.get("cookies", ""), "app_id": "",
             "app_secret": "", "graph_version": params.get("graph_version", "")},
            token)
        if not ok:
            raise RuntimeError(err)
        if page_id:
            page_token = gpt.get_page_token(token, page_id)
        else:
            pages = gpt.fetch_my_pages(token)
            if not pages:
                raise RuntimeError("token này không quản lý Page nào")
            if len(pages) > 1:
                raise RuntimeError("token quản lý nhiều Page — điền PAGE_ID để chọn 1 Page")
            page_id = str(pages[0]["id"])
            page_token = pages[0]["access_token"]
        with _FBTOOL_DELETE_LOCK:
            _FBTOOL_DELETE_JOB["page_id"] = page_id
        # Thử đọc 1 bài trước: fetch_all_posts nuốt lỗi (trả về []),
        # không thử trước thì lỗi quyền cũng bị hiểu nhầm là "0 bài".
        resp = gpt.http_get(
            f"{gpt.BASE_URL}/{page_id}/posts",
            params={"fields": "id", "limit": 1, "access_token": page_token},
            timeout=30)
        if resp.status_code != 200:
            raise RuntimeError(
                f"không liệt kê được bài của Page {page_id}: "
                f"HTTP {resp.status_code} - {gpt.fb_error_text(resp)}")
        posts = gpt.fetch_all_posts(page_id, page_token,
                                    limit=params.get("limit"))
        if not posts:
            with _FBTOOL_DELETE_LOCK:
                _FBTOOL_DELETE_JOB.update(
                    {"state": "done", "phase": "không có bài nào để xóa",
                     "total": 0})
            db.add_log("info", f"Công cụ FB: Page {page_id} không có bài "
                               f"nào để xóa.")
            return
        run_stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup_file = f"posts_backup_{page_id}_{run_stamp}.json"
        with open(os.path.join(paths.BACKUP_DIR, backup_file), "w",
                  encoding="utf-8") as f:
            json.dump(posts, f, ensure_ascii=False, indent=2)
        with _FBTOOL_DELETE_LOCK:
            _FBTOOL_DELETE_JOB.update({"total": len(posts),
                                       "phase": "đang xóa",
                                       "backup_file": backup_file})

        def _progress(done, total, success, failed):
            with _FBTOOL_DELETE_LOCK:
                _FBTOOL_DELETE_JOB.update({"done": done, "success": success,
                                           "failed": failed})

        success, failed_ids = gpt.delete_all_posts(
            posts, page_token, workers=params["workers"], delay=0.5,
            max_retries=3, on_progress=_progress,
            stop_event=_FBTOOL_DELETE_STOP)
        failed_file = None
        if failed_ids:
            failed_file = f"posts_failed_{page_id}_{run_stamp}.json"
            with open(os.path.join(paths.BACKUP_DIR, failed_file), "w",
                      encoding="utf-8") as f:
                json.dump(failed_ids, f, ensure_ascii=False, indent=2)
        stopped = _FBTOOL_DELETE_STOP.is_set()
        with _FBTOOL_DELETE_LOCK:
            _FBTOOL_DELETE_JOB.update({
                "state": "stopped" if stopped else "done",
                "phase": "đã dừng giữa chừng" if stopped else "xong",
                "failed_file": failed_file,
            })
        db.add_log("info", f"Công cụ FB: xóa bài Page {page_id} — thành công "
                           f"{success}, lỗi {len(failed_ids)} / tổng "
                           f"{len(posts)}"
                           + (" (đã dừng giữa chừng)" if stopped else ""))
    except Exception as e:
        with _FBTOOL_DELETE_LOCK:
            _FBTOOL_DELETE_JOB.update({"state": "error", "phase": "lỗi",
                                       "error": str(e)})
        db.add_log("error", f"Công cụ FB: xóa bài lỗi: {e}")
    finally:
        _GPT_LOCK.release()


# ---------------- Tiện ích ----------------

def extract_video_id(url):
    """Video id từ link YouTube (dùng ytw nếu có, không thì regex local)."""
    if ytw is not None:
        return ytw.extract_video_id(url)
    if not url:
        return None
    m = (re.search(r"[?&]v=([A-Za-z0-9_-]{6,})", url)
         or re.search(r"youtu\.be/([A-Za-z0-9_-]{6,})", url)
         or re.search(r"/(?:shorts|live|embed)/([A-Za-z0-9_-]{6,})", url))
    return m.group(1) if m else None


def compute_slot_ts(slot_date, slot_time, tz):
    """Ngày + giờ mốc (giờ Mỹ) -> unix timestamp giờ đăng THỰC TẾ.
    Giờ thực tế = mốc ± random (mặc định ±30 phút) để bài không lên
    đúng :00 mỗi ngày (tránh nhìn như bot). Random 1 lần lúc thêm bài
    (hoặc đổi lịch), sau đó giữ nguyên. 'now' -> 0 (đăng ngay)."""
    if (slot_time or "").lower() == "now" or not slot_date:
        return 0
    dt = datetime.strptime(f"{slot_date} {slot_time}",
                           "%Y-%m-%d %H:%M").replace(tzinfo=tz)
    marker = int(dt.timestamp())
    j = db.jitter_minutes()
    if j <= 0:
        return marker
    return marker + random.randint(-j * 60, j * 60)


def retry_reschedule(item, page, now_ts=None):
    """Bài lỗi bị thử lại mà mốc đăng đã qua quá 2 tiếng (worker sẽ
    lại đánh lỗi 'giờ đăng đã qua quá 2 tiếng') thì dời sang khung
    giờ trống tiếp theo trong preset của Page (chung hàm dời với
    worker). Trả về (slot_date, slot_time) mới, hoặc None nếu không
    cần dời (Đăng ngay, mốc tương lai, hoặc quá hạn trong 2 tiếng
    thì worker tự dời lúc xử lý)."""
    if (item.get("slot_time") or "").lower() == "now":
        return None
    if not item.get("slot_date"):
        return None
    slot_ts = item.get("slot_ts") or 0
    if slot_ts <= 0:
        return None
    now_ts = int(now_ts if now_ts is not None else time.time())
    if now_ts - slot_ts <= SLOT_GRACE_SECONDS:
        return None
    moved = move_to_next_free_slot(item, page, now_ts)
    if moved is None:
        return None
    return (moved[0], moved[1])


def valid_date(s):
    try:
        datetime.strptime(s, "%Y-%m-%d")
        return True
    except (ValueError, TypeError):
        return False


def match_page_name(want, pages):
    """Tìm Page khớp tên nhất trong danh sách [{"id","name"}] của via.
    Không phân biệt hoa thường. Ưu tiên: khớp đúng > chứa chuỗi >
    gần đúng (tỉ lệ giống >= 0.5). Trả về page hoặc None."""
    want_n = (want or "").strip().casefold()
    if not want_n or not pages:
        return None
    for p in pages:
        if (p.get("name") or "").strip().casefold() == want_n:
            return p
    for p in pages:
        name_n = (p.get("name") or "").strip().casefold()
        if want_n in name_n or name_n in want_n:
            return p
    best, best_ratio = None, 0.0
    for p in pages:
        ratio = difflib.SequenceMatcher(
            None, want_n, (p.get("name") or "").strip().casefold()).ratio()
        if ratio > best_ratio:
            best_ratio, best = ratio, p
    return best if best_ratio >= 0.5 else None


def valid_time(s):
    if (s or "").lower() == "now":
        return True
    try:
        datetime.strptime(s, "%H:%M")
        return True
    except (ValueError, TypeError):
        return False


# Ảnh ghép: body JSON base64 tối đa 8MB, ảnh sau giải mã tối đa
# 5MB (JPEG 1200x1500 thường chỉ 100-500KB). Body quá lớn thì đọc
# bỏ theo khối (không giữ trong RAM) rồi trả 413 gọn gàng.
WP_IMAGE_MIME = {".jpg": "image/jpeg", ".png": "image/png",
                 ".webp": "image/webp"}
COMPOSITE_MAX_BODY = 8_000_000
COMPOSITE_MAX_BYTES = 5_000_000


def normalize_jpeg_upload(image_b64):
    """Ảnh đẩy vào bài WP (JPG/PNG/WEBP, base64, ≤5MB) -> bytes JPEG."""
    if not isinstance(image_b64, str) or not image_b64:
        raise ApiError("thiếu ảnh")
    try:
        blob = base64.b64decode(image_b64, validate=True)
    except ValueError:
        raise ApiError("ảnh không phải base64 hợp lệ")
    if len(blob) > COMPOSITE_MAX_BYTES:
        raise ApiError("ảnh quá lớn (tối đa 5MB)", status=413)
    try:
        import io
        from PIL import Image
        im = Image.open(io.BytesIO(blob))
        im.load()
        if im.mode in ("RGBA", "LA", "P"):
            im = im.convert("RGBA")
            bg = Image.new("RGB", im.size, (255, 255, 255))
            bg.paste(im, mask=im.split()[-1])
            im = bg
        else:
            im = im.convert("RGB")
        out = io.BytesIO()
        im.save(out, "JPEG", quality=92)
        return out.getvalue()
    except Exception:
        raise ApiError("không đọc được ảnh (cần JPG, PNG hoặc WEBP)")


def decode_composite_upload(image_b64):
    """Giải mã + kiểm tra ảnh ghép gửi lên: phải là base64 hợp lệ,
    ≤5MB sau giải mã, và bắt đầu bằng magic JPEG. Trả về bytes."""
    if not isinstance(image_b64, str) or not image_b64:
        raise ApiError("thiếu ảnh ghép (image_b64)")
    try:
        blob = base64.b64decode(image_b64, validate=True)
    except ValueError:
        raise ApiError("ảnh ghép không phải base64 hợp lệ")
    if len(blob) > COMPOSITE_MAX_BYTES:
        raise ApiError("ảnh ghép quá lớn (tối đa 5MB)", status=413)
    if not blob.startswith(b"\xff\xd8\xff"):
        raise ApiError("ảnh ghép phải là file JPEG")
    return blob


# Ảnh WP hiển thị trong bảng: tải qua đúng đường proxy của
# WordPress (site chặn IP VN, trình duyệt tải trực tiếp không
# được). Tối đa 10MB, hết 20 giây thì thôi.
WP_IMAGE_MAX_BYTES = 10_000_000
WP_IMAGE_TIMEOUT = 20


def _is_fetchable_image_url(url):
    """Chỉ cho http/https tới host công khai: chặn localhost và
    IP riêng/vòng lặp/link-local (link ảnh lấy từ DB nên chỉ cần
    chặn các dạng nguy hiểm rõ ràng, tên miền để proxy phân giải)."""
    try:
        parsed = urlparse(url)
    except ValueError:
        return False
    if parsed.scheme not in ("http", "https"):
        return False
    host = (parsed.hostname or "").lower()
    if not host or host == "localhost" or host.endswith(".localhost"):
        return False
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return True  # tên miền
    return ip.is_global


def fetch_wp_image(url):
    """Tải ảnh WP qua wp_request (proxy US + thử lại socks5h như
    mọi request WordPress khác). Trả về (content_type, bytes)."""
    if ytw is None:
        raise ApiError("thiếu yt_to_wp_story.py nên không tải được ảnh WP",
                       status=503)
    try:
        resp = ytw.wp_request("GET", url, timeout=WP_IMAGE_TIMEOUT,
                              stream=True)
    except Exception as e:
        raise ApiError(f"không tải được ảnh WP: {e}", status=502)
    try:
        if resp.status_code != 200:
            raise ApiError(f"ảnh WP trả về HTTP {resp.status_code}",
                           status=502)
        ctype = (resp.headers.get("Content-Type") or "").split(";")[0]
        ctype = ctype.strip().lower()
        if not ctype.startswith("image/"):
            raise ApiError("ảnh WP không phải định dạng ảnh", status=502)
        chunks = []
        total = 0
        for chunk in resp.iter_content(65536):
            if not chunk:
                continue
            total += len(chunk)
            if total > WP_IMAGE_MAX_BYTES:
                raise ApiError("ảnh WP quá lớn (tối đa 10MB)", status=502)
            chunks.append(chunk)
    except ApiError:
        raise
    except Exception as e:
        raise ApiError(f"không tải được ảnh WP: {e}", status=502)
    finally:
        resp.close()
    return ctype, b"".join(chunks)


# ---------------- HTTP handler ----------------

# Page token để đọc danh sách bài: nhớ trong RAM 30 phút cho đỡ gọi lại.
_LIST_TOKENS = {}


def _list_page_token(page, proxies):
    key = (page["id"], page["page_id"], page["token"])
    hit = _LIST_TOKENS.get(key)
    if hit and time.time() - hit[1] < 1800:
        return key, hit[0]
    tok, err = poster.fetch_page_token(
        page["token"], page["cookies"], proxies, page["page_id"])
    if err:
        raise ApiError("không lấy được Page token: " + re.sub(
            r"access_token=[^&\s)'\"]+", "access_token=***", str(err)), status=502)
    _LIST_TOKENS[key] = (tok[0], time.time())
    return key, tok[0]


def _delete_on_facebook(page, object_id):
    """Xóa bài trên Page bằng token/cookie/proxy của đúng Page đó. Lỗi thì
    raise, để phía gọi KHÔNG xóa dòng trong tool."""
    if not page["token"]:
        raise ApiError("Page chưa có token")
    proxies = ytw.build_proxies(page["proxy"], page["protocol"])
    key, token = _list_page_token(page, proxies)
    ok, err = poster.delete_fb_object(object_id, token, page["cookies"], proxies)
    if not ok:
        _LIST_TOKENS.pop(key, None)
        raise ApiError(f"Chưa xóa được bài trên Facebook: {str(err)[:400]}",
                       status=502)
    db.add_log("info", f"[{page['name']}] Đã xóa bài {object_id} trên Facebook.")


_STATS_RUNNING = set()
_STATS_LOCK = threading.Lock()
STATS_DAYS = 30
# Phạm vi lấy MỌI bài thật trên Page từ token (kể cả đăng tay, không chỉ
# bài của tool) — dùng để hiện Trạng thái Page đủ hơn + lên lịch né giờ
# bài đã có thật (giãn cách tối thiểu MIN_POST_GAP_SECONDS).
RECENT_FEED_DAYS = 3
MIN_POST_GAP_SECONDS = 3600


def _refresh_stats(page_db_id):
    try:
        page = db.get_page(page_db_id)
        if page is None or not page["token"]:
            return
        proxies = ytw.build_proxies(page["proxy"], page["protocol"])
        tok, err = poster.fetch_page_token(
            page["token"], page["cookies"], proxies, page["page_id"])
        if err:
            db.add_log("warn", f"Thống kê Page '{page['name']}': không lấy được Page token: {err}")
            return
        pst, err = poster.fetch_page_stats(page["page_id"], tok[0], page["cookies"], proxies)
        if pst is not None:
            db.set_stats("page", page_db_id, pst)
        else:
            db.add_log("warn", f"Thống kê Page '{page['name']}': {err}")
        since = int(time.time()) - STATS_DAYS * 86400
        for item_id, post_id in db.list_stat_targets(page_db_id, since):
            st, err = poster.fetch_post_stats(post_id, tok[0], page["cookies"], proxies)
            if st is not None:
                db.set_stats("item", item_id, st)
            time.sleep(0.3)
        since_feed = int(time.time()) - RECENT_FEED_DAYS * 86400
        posts, ferr = poster.fetch_recent_feed(page["page_id"], tok[0], page["cookies"], proxies, since_feed)
        if posts is not None:
            tool_ids = {pid for _iid, pid in db.list_stat_targets(page_db_id, since_feed, limit=500)}
            db.save_recent_posts(page_db_id, posts, tool_ids)
            for p in posts:
                st, serr = poster.fetch_post_stats(p["id"], tok[0], page["cookies"], proxies)
                if st is not None:
                    db.set_recent_post_stats(page_db_id, p["id"], st)
                time.sleep(0.3)
        else:
            db.add_log("warn", f"Bài gần đây (3 ngày) Page '{page['name']}': {ferr}")
    except Exception as e:  # luồng nền: không để chết im lặng
        db.add_log("warn", f"Cập nhật thống kê lỗi: {e}")
    finally:
        with _STATS_LOCK:
            _STATS_RUNNING.discard(page_db_id)


def _start_stats_refresh(page_db_id):
    with _STATS_LOCK:
        if page_db_id in _STATS_RUNNING:
            return False
        _STATS_RUNNING.add(page_db_id)
    threading.Thread(target=_refresh_stats, args=(page_db_id,), daemon=True).start()
    return True


class Handler(webapp_extra.ExtraRoutes, BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass  # khỏi spam console

    # -- helpers --
    def _send_json(self, obj, status=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, path, content_type):
        try:
            with open(path, "rb") as f:
                body = f.read()
        except OSError:
            return self._send_json({"ok": False, "error": "không thấy file"},
                                   status=404)
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_bytes(self, body, content_type, cache="no-store"):
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except ValueError:
            raise ApiError("body không phải JSON hợp lệ")
        if not isinstance(data, dict):
            raise ApiError("body JSON phải là object")
        return data

    def _require_leader(self):
        """Chặn ghi khi máy này đang THEO DÕI (worker chạy ở máy khác)
        — sửa ở máy follower sẽ bị lần kéo DB sau ghi đè, mất dữ liệu.
        Chỉ chặn khi chắc chắn có leader khác đang sống."""
        if WORKER.sync is None:
            return
        allowed, leader = WORKER.sync.write_allowed()
        if not allowed:
            raise ApiError(f"máy này đang theo dõi — worker chạy ở "
                           f"{leader}, sửa trên máy đó", status=409)

    def _mark_dirty(self):
        """Đánh dấu DB đã đổi để luồng sync đẩy lên S3 sớm."""
        if WORKER.sync is not None:
            WORKER.sync.mark_dirty()

    def _route(self, method):
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        query = {k: v[0] for k, v in parse_qs(parsed.query).items()}

        if path == "/" and method == "GET":
            return self._send_file(os.path.join(WEB_DIR, "index.html"),
                                   "text/html; charset=utf-8")
        if path in ("/extra.js", "/plan.js", "/muse.js", "/extra.css") and method == "GET":
            return self._send_file(os.path.join(WEB_DIR, path[1:]),
                                   "text/css; charset=utf-8" if path.endswith(".css")
                                   else "text/javascript; charset=utf-8")
        if path == "/logo-ht.png":
            return self._send_file(os.path.join(WEB_DIR, "logo-ht.png"),
                                   "image/png")
        if path in ("/favicon.png", "/favicon.ico"):
            # Icon tab/taskbar là ô vuông: dùng bản vuông (logo giữ
            # đúng tỉ lệ, nền trong suốt), không dùng logo chữ nhật
            # kẻo bị bóp méo.
            return self._send_file(os.path.join(WEB_DIR, "favicon.png"),
                                   "image/png")

        if path == "/api/pages/resolve" and method == "POST":
            return self._page_resolve()
        if path == "/api/page-groups" and method == "PUT":
            return self._page_groups_save()
        if path == "/api/pages/reorder" and method == "POST":
            return self._pages_reorder()
        m = re.match(r"^/api/pages/(\d+)/(test-token|permanent-token)$", path)
        if m and method == "POST":
            return self._page_action(int(m.group(1)), m.group(2))
        m = re.match(r"^/api/pages/(\d+)/prompts$", path)
        if m:
            return self._page_prompts(int(m.group(1)), method)
        m = re.match(r"^/api/pages/(\d+)/stats$", path)
        if m:
            return self._page_stats(int(m.group(1)), method)
        m = re.match(r"^/api/pages/(\d+)/stats/analyze$", path)
        if m and method == "POST":
            return self._page_stats_analyze(int(m.group(1)))
        m = re.match(r"^/api/pages/(\d+)/fb-posts$", path)
        if m and method == "GET":
            return self._page_fb_posts(int(m.group(1)), query)
        m = re.match(r"^/api/pages/(\d+)/fb-delete$", path)
        if m and method == "POST":
            return self._page_fb_delete(int(m.group(1)))
        m = re.match(r"^/api/pages/(\d+)/co-pages$", path)
        if m and method == "GET":
            return self._send_json(
                {"ok": True, "items": db.get_co_post(int(m.group(1)))})
        m = re.match(r"^/api/pages/(\d+)/next-slot$", path)
        if m and method == "GET":
            return self._page_next_slot(int(m.group(1)), query)
        m = re.match(r"^/api/pages/(\d+)/wp-image$", path)
        if m:
            return self._page_wp_image(int(m.group(1)), method)
        m = re.match(r"^/api/pages/(\d+)/library$", path)
        if m and method == "POST":
            return self._page_library(int(m.group(1)))
        m = re.match(r"^/api/pages/(\d+)$", path)
        if m:
            return self._page_item(int(m.group(1)), method)
        if path == "/api/pages":
            return self._pages(method)
        m = re.match(r"^/api/queue/(\d+)/retry$", path)
        if m and method == "POST":
            return self._queue_retry(int(m.group(1)))
        m = re.match(r"^/api/queue/(\d+)/composite$", path)
        if m:
            return self._queue_composite(int(m.group(1)), method)
        if path == "/api/queue/manual" and method == "POST":
            return self._queue_manual()
        if path == "/api/pick-file" and method == "POST":
            return self._pick_file(query)
        if path == "/api/paste-image" and method == "POST":
            return self._paste_image()
        m = re.match(r"^/api/queue/(\d+)/(preview|content|review)$", path)
        if m:
            return self._queue_preview(int(m.group(1)), m.group(2), method)
        m = re.match(r"^/api/queue/(\d+)/push-image$", path)
        if m:
            return self._queue_push_image(int(m.group(1)), method)
        m = re.match(r"^/api/queue/(\d+)/wp-image$", path)
        if m:
            return self._queue_wp_image(int(m.group(1)), method)
        m = re.match(r"^/api/queue/(\d+)$", path)
        if m:
            return self._queue_item(int(m.group(1)), method, query)
        if path == "/api/queue":
            return self._queue(method, query)
        if path == "/api/settings":
            return self._settings(method)
        if path == "/api/update" and method in ("GET", "POST"):
            return self._update(method)
        if path == "/api/muse2api" and method == "GET":
            return self._muse2api_status()
        if path == "/api/muse2api/start" and method == "POST":
            return self._muse2api_start()
        if path == "/api/test-wp" and method == "POST":
            return self._test_wp()
        if path == "/api/worker" and method == "GET":
            return self._send_json({"ok": True, "worker": WORKER.status(),
                                    "us_now": us_now()})
        if path == "/api/worker/start" and method == "POST":
            ok, err = WORKER.start()
            if not ok:
                raise ApiError(err)
            return self._send_json({"ok": True, "worker": WORKER.status()})
        if path == "/api/worker/stop" and method == "POST":
            ok, err = WORKER.stop()
            if not ok:
                raise ApiError(err)
            return self._send_json({"ok": True, "worker": WORKER.status()})
        if path == "/api/now" and method == "GET":
            return self._send_json({"ok": True, "us_now": us_now()})
        if path == "/api/dashboard" and method == "GET":
            return self._dashboard()
        if path == "/api/logs" and method == "GET":
            since = int(query.get("since", 0) or 0)
            limit = min(int(query.get("limit", 200) or 200), 500)
            return self._send_json({"ok": True,
                                    "logs": db.list_logs(since, limit)})
        if path == "/api/logs" and method == "DELETE":
            self._require_leader()
            deleted = db.clear_logs()
            self._mark_dirty()
            return self._send_json({"ok": True, "deleted": deleted})
        if path == "/api/sync" and method == "GET":
            return self._send_json({"ok": True, "sync": self._sync_status()})
        if path == "/api/sync/test" and method == "POST":
            return self._sync_test()
        if path == "/api/sync/pull" and method == "POST":
            return self._sync_pull()
        if path == "/api/sync/handover" and method == "POST":
            return self._sync_handover()
        if path == "/api/fbtool/form":
            return self._fbtool_form(method)
        if path == "/api/fbtool/check" and method == "POST":
            return self._fbtool_check()
        if path == "/api/fbtool/exchange-long" and method == "POST":
            return self._fbtool_exchange_long()
        if path == "/api/fbtool/exchange-page" and method == "POST":
            return self._fbtool_exchange_page()
        if path == "/api/fbtool/delete-preview" and method == "POST":
            return self._fbtool_delete_preview()
        if path == "/api/fbtool/delete-start" and method == "POST":
            return self._fbtool_delete_start()
        if path == "/api/fbtool/delete-status" and method == "GET":
            return self._fbtool_delete_status()
        if path == "/api/fbtool/delete-stop" and method == "POST":
            return self._fbtool_delete_stop()
        if path in ("/api/ai/status", "/api/ai/complete"):
            return self._ai_bridge(method, path)
        if self.route_extra(method, path, query):
            return None
        return self._send_json({"ok": False, "error": "không có API này"},
                               status=404)

    def _guard(self, method):
        """Chỉ chính trang của tool được gọi API: web lạ mở cùng máy không
        đọc được cài đặt (Host) và không bấm hộ được (cùng nguồn). Riêng
        /api/ai/ có kiểm tra riêng ở _ai_bridge."""
        host = (self.headers.get("Host") or "").strip().lower()
        if host.rsplit(":", 1)[0].strip("[]") not in ("127.0.0.1", "localhost", "::1"):
            self.close_connection = True
            raise ApiError("Host không hợp lệ", status=403)
        if (method != "GET" and not self.path.startswith("/api/ai/")
                and not updater.same_origin(self.headers)):
            self.close_connection = True
            raise ApiError("chỉ dùng được từ chính trang của tool", status=403)

    # -- Cầu nối AI cho tool cào (BQM Page Reader) --
    # Tool cào mượn AI đã cấu hình ở đây để khỏi nhập key 2 nơi. Chỉ nhận
    # Host localhost (chống DNS rebinding) + header X-BQM (trang web lạ
    # không gửi được vì preflight CORS bị từ chối), không bao giờ trả key.
    def _ai_bridge(self, method, path):
        host = (self.headers.get("Host") or "").split(":")[0].lower()
        if host not in ("127.0.0.1", "localhost", "[::1]"):
            raise ApiError("Host không hợp lệ", status=403)
        if self.headers.get("X-BQM") != "1":
            raise ApiError("thiếu header X-BQM", status=403)
        if ytw is None:
            raise ApiError("thiếu yt_to_wp_story.py", status=500)
        apply_settings()
        provider = ytw.AI_PROVIDER
        if path == "/api/ai/status" and method == "GET":
            return self._send_json({"ok": True, "provider": provider})
        if path == "/api/ai/complete" and method == "POST":
            prompt = str(self._read_json().get("prompt") or "")
            if not prompt.strip():
                raise ApiError("prompt trống")
            if len(prompt) > 200000:
                raise ApiError("prompt quá dài (tối đa 200000 ký tự)")
            text, err, _usage = ytw.call_ai(provider, prompt, json_mode=False)
            if err:
                raise ApiError(f"AI lỗi: {err}"[:400], status=502)
            return self._send_json({"ok": True, "text": text,
                                    "provider": provider})
        return self._send_json({"ok": False, "error": "không có API này"},
                               status=404)

    def _dispatch(self, method):
        try:
            self._guard(method)
            self._route(method)
        except ApiError as e:
            self._send_json({"ok": False, "error": e.message}, status=e.status)
        except Exception as e:  # noqa: BLE001 - trả lỗi gọn cho UI
            self._send_json({"ok": False, "error": f"lỗi server: {e}"},
                            status=500)

    def do_GET(self):
        self._dispatch("GET")

    def do_POST(self):
        self._dispatch("POST")

    def do_PUT(self):
        self._dispatch("PUT")

    def do_DELETE(self):
        self._dispatch("DELETE")

    # -- Cập nhật tool từ GitHub --
    def _update(self, method):
        if not updater.REPO:
            raise ApiError("bản này chưa có kho cập nhật trên GitHub")
        try:
            if method == "GET":
                return self._send_json({"ok": True, **updater.check()})
            if not updater.same_origin(self.headers):
                raise ApiError("chỉ bấm cập nhật được từ chính trang của tool",
                               status=403)
            self._read_json()       # đọc hết body để giữ được kết nối
            if WORKER.current_item():
                raise ApiError("worker đang làm dở 1 bài, đợi xong hoặc bấm "
                               "Dừng rồi cập nhật", status=409)
            result = updater.update()
        except updater.UpdateError as e:
            raise ApiError(str(e), status=502)
        db.add_log("info", f"Cập nhật tool lên {result['latest']['sha'][:7]}: "
                           f"{len(result['changed'])} file đổi.")
        return self._send_json({"ok": True, **result})

    # -- Pages --
    def _pages(self, method):
        if method == "GET":
            return self._send_json({"ok": True, "pages": db.list_pages(),
                                    "groups": db.list_page_groups()})
        if method == "POST":
            self._require_leader()
            data = self._read_json()
            name = (data.get("name") or "").strip()
            page_id = str(data.get("page_id") or "").strip()
            if not name:
                raise ApiError("cần điền tên Page")
            if not page_id:
                # Không nhập ID: tìm Page theo tên qua token của via.
                match = self._resolve_name_to_page(data)
                page_id = str(match["id"])
                name = match["name"]
            if db.get_page_by_fb_id(page_id):
                raise ApiError(f"Page {page_id} đã có trong danh sách")
            new_id = db.add_page(name, page_id, data.get("token", ""),
                                 data.get("cookies", ""),
                                 data.get("proxy", ""),
                                 data.get("protocol", "http"),
                                 data.get("slot_preset", ""),
                                 data.get("wp_domain_id", ""),
                                 data.get("note", ""))
            db.add_log("info", f"Đã thêm Page {name} (id {page_id}).")
            self._mark_dirty()
            return self._send_json({"ok": True, "id": new_id})
        raise ApiError("method không hỗ trợ", status=405)

    def _page_groups_save(self):
        """PUT /api/page-groups {groups: [{id, name, co_on, color, page_ids}]}."""
        self._require_leader()
        raw = self._read_json().get("groups")
        if not isinstance(raw, list) or len(raw) > 100:
            raise ApiError("danh sách nhóm không hợp lệ")
        groups = []
        for g in raw:
            if not isinstance(g, dict):
                raise ApiError("nhóm không hợp lệ")
            name = " ".join(str(g.get("name") or "").split())[:60]
            if not name:
                raise ApiError("tên nhóm không được để trống")
            ids = g.get("page_ids") or []
            gid = g.get("id") or 0
            if (not isinstance(ids, list) or not isinstance(gid, int)
                    or not all(isinstance(i, int) for i in ids)):
                raise ApiError("nhóm không hợp lệ")
            color = str(g.get("color") or "")
            if not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
                color = "#1877f2"
            groups.append({"id": gid, "name": name, "color": color,
                           "co_on": bool(g.get("co_on")), "page_ids": ids})
        db.save_page_groups(groups)
        self._mark_dirty()
        return self._send_json({"ok": True, "groups": db.list_page_groups()})

    def _pages_reorder(self):
        """POST /api/pages/reorder {ids: [page_db_id, ...]} — lưu thứ tự
        Page do người dùng kéo thả trên sidebar."""
        self._require_leader()
        ids = self._read_json().get("ids")
        if not isinstance(ids, list) or not all(
                isinstance(i, int) and not isinstance(i, bool) for i in ids):
            raise ApiError("ids phải là danh sách id Page (số nguyên)")
        n = db.reorder_pages(ids)
        self._mark_dirty()
        return self._send_json({"ok": True, "count": n})

    def _resolve_name_to_page(self, data):
        """Tìm Page của via theo tên (không phân biệt hoa thường).
        Dùng /me/accounts với token user. Trả về {"id","name"} hoặc
        raise ApiError (kèm danh sách Page via có, để sửa tên)."""
        name = (data.get("name") or "").strip()
        token = (data.get("token") or "").strip()
        if not name:
            raise ApiError("nhập tên Page để tìm")
        if not token:
            raise ApiError("muốn tìm Page theo tên thì cần token của via"
                           " (token user, không phải token Page)")
        proxies = ytw.build_proxies(data.get("proxy", ""),
                                    data.get("protocol", "http"))
        ok, res = poster.api_get("/me/accounts", token,
                                 data.get("cookies", ""), proxies,
                                 {"fields": "id,name", "limit": 100})
        if not ok:
            raise ApiError("không lấy được danh sách Page của via: " + str(res)
                           + " (cần token user của via — token Page không"
                           " lấy được danh sách này)")
        pages = res.get("data", []) if isinstance(res, dict) else []
        match = match_page_name(name, pages)
        if not match:
            names = ", ".join(p.get("name", "") for p in pages)
            raise ApiError(
                f"không tìm thấy Page nào tên gần '{name}'. Via này có: "
                + (names or "(không quản lý Page nào)"))
        return match

    def _page_resolve(self):
        data = self._read_json()
        match = self._resolve_name_to_page(data)
        return self._send_json({"ok": True, "page_id": str(match["id"]),
                                "name": match["name"]})

    def _page_item(self, page_db_id, method):
        page = db.get_page(page_db_id)
        if page is None:
            raise ApiError("không thấy Page", status=404)
        if method == "PUT":
            self._require_leader()
            data = self._read_json()
            if "page_id" in data and str(data["page_id"]).strip() != page["page_id"]:
                if db.get_page_by_fb_id(str(data["page_id"]).strip()):
                    raise ApiError("ID Page này đã thuộc Page khác")
            # Khoảng phút gắn link riêng của Page: số nguyên >= 0,
            # tối thiểu <= tối đa (so với giá trị còn lại đang lưu
            # nếu request chỉ gửi 1 trong 2).
            delay_fields = {}
            for key in ("link_delay_min", "link_delay_max"):
                if key in data:
                    try:
                        delay_fields[key] = int(data[key])
                    except (TypeError, ValueError):
                        raise ApiError("số phút gắn link phải là số nguyên")
                    if delay_fields[key] < 0:
                        raise ApiError("số phút gắn link không được âm")
            lo = delay_fields.get("link_delay_min",
                                  page.get("link_delay_min", 180))
            hi = delay_fields.get("link_delay_max",
                                  page.get("link_delay_max", 420))
            if lo is None:
                lo = 180
            if hi is None:
                hi = 420
            if lo > hi:
                raise ApiError("phút tối thiểu không được lớn hơn "
                               "phút tối đa")
            # Chế độ prompt + caption tin tức: chỉ nhận đúng enum.
            if "prompt_mode" in data and data["prompt_mode"] not in (
                    "story", "story2", "news"):
                raise ApiError("chế độ prompt không hợp lệ")
            if "news_caption_mode" in data and data["news_caption_mode"] not in (
                    "ai_title", "rewrite_title"):
                raise ApiError("chế độ caption tin tức không hợp lệ")
            # Tick chèn thêm cuối bài FB của Page + nội dung chèn.
            if "append_extra" in data:
                if data["append_extra"] not in (0, 1, True, False):
                    raise ApiError("tick chèn thêm không hợp lệ")
                data["append_extra"] = 1 if data["append_extra"] else 0
            if "extra_text" in data:
                if not isinstance(data["extra_text"], str):
                    raise ApiError("nội dung chèn thêm phải là chuỗi")
                if len(data["extra_text"]) > 500:
                    raise ApiError("nội dung chèn thêm tối đa 500 ký tự")
            if "part2_append" in data:
                if data["part2_append"] not in (0, 1, True, False):
                    raise ApiError("tick chèn PART 2 không hợp lệ")
                data["part2_append"] = 1 if data["part2_append"] else 0
            if "part2_extra_text" in data:
                if not isinstance(data["part2_extra_text"], str):
                    raise ApiError("nội dung chèn PART 2 phải là chuỗi")
                if len(data["part2_extra_text"]) > 500:
                    raise ApiError("nội dung chèn PART 2 tối đa 500 ký tự")
            if "make_wp" in data:
                if data["make_wp"] not in (0, 1, True, False):
                    raise ApiError("tick làm bài WP không hợp lệ")
                data["make_wp"] = 1 if data["make_wp"] else 0
            if "auto_approve" in data:
                data["auto_approve"] = 1 if data["auto_approve"] else 0
            for key in ("content_focus", "learned"):
                if key in data:
                    data[key] = webapp_extra.check_notes(data[key])
            if "language" in data:
                data["language"] = str(data["language"] or "").strip()
                if len(data["language"]) > 40:
                    raise ApiError("ngôn ngữ tối đa 40 ký tự")
            if data.get("plan_mode", "") not in ("", *webapp_extra.PLAN_MODES):
                raise ApiError("chế độ kế hoạch không hợp lệ")
            if "tz" in data:
                data["tz"] = str(data["tz"] or "").strip()
                try:
                    if data["tz"] and data["tz"] != page["tz"]:
                        ZoneInfo(data["tz"])
                except (ZoneInfoNotFoundError, ValueError):
                    raise ApiError(f"không đọc được múi giờ '{data['tz'][:40]}'")
            if data.get("language") == "":
                data["language"] = "English"
            if "wp_fallback_on" in data:
                if data["wp_fallback_on"] not in (0, 1, True, False):
                    raise ApiError("tick ảnh WP thay thế không hợp lệ")
                data["wp_fallback_on"] = 1 if data["wp_fallback_on"] else 0
            updates = {k: v for k, v in data.items()
                       if k in ("name", "page_id", "token", "cookies",
                                "proxy", "protocol", "slot_preset",
                                "wp_domain_id", "note",
                                "prompt_mode", "news_caption_mode",
                                "append_extra", "extra_text",
                                "part2_append", "part2_extra_text",
                                "wp_fallback_on", "make_wp", "auto_approve",
                                "content_focus", "language", "learned", "plan_mode", "tz")}
            updates.update(delay_fields)
            db.update_page(page_db_id, **updates)
            if data.get("tz", page["tz"]) != page["tz"]:    # giờ đăng thật giữ nguyên
                db.retime_slots(worker_mod.page_tz(page), worker_mod.page_tz(db.get_page(page_db_id)), page_db_id)
            self._mark_dirty()
            return self._send_json({"ok": True})
        if method == "DELETE":
            self._require_leader()
            if WORKER.running:
                raise ApiError("dừng worker trước khi xóa Page")
            db.delete_page(page_db_id)
            webapp_extra.planner.forget(page_db_id)
            db.add_log("info", f"Đã xóa Page {page['name']} (kèm hàng đợi).")
            self._mark_dirty()
            # Đẩy DB lên S3 NGAY (đồng bộ): worker đang dừng nên luồng
            # sync không chạy — nếu chỉ đánh dấu dirty thì lần xóa
            # này không bao giờ lên S3, máy khác bật worker lên sẽ
            # tải DB cũ về và Page sống lại. Đẩy lỗi thì ghi log để
            # xóa lại sau khi S3 thông (Page đã mất ở máy này, lần
            # đồng bộ sau sẽ kéo nó về nếu chưa đẩy được).
            pushed, push_err = True, None
            if WORKER.sync is not None and WORKER.sync.enabled():
                pushed, push_err = WORKER.sync.upload_all()
                if not pushed:
                    db.add_log("error",
                               f"Đã xóa Page {page['name']} ở máy này nhưng "
                               f"KHÔNG đẩy được DB lên S3 ({push_err}) — "
                               f"Page có thể sống lại khi máy khác đồng bộ, "
                               f"xóa lại sau khi S3 thông.")
            return self._send_json({"ok": True, "pushed": pushed,
                                    "push_error": push_err})
        raise ApiError("method không hỗ trợ", status=405)

    def _page_prompts(self, page_db_id, method):
        """Prompt riêng của Page. GET: trả về bộ prompt hiệu dụng
        (mặc định + ghi đè) + cờ key nào đã sửa + mặc định (để nút
        khôi phục dùng) + danh sách ô {..} bắt buộc. PUT: lưu bộ
        prompt đầy đủ từ UI — chỉ key khác mặc định mới được lưu."""
        page = db.get_page(page_db_id)
        if page is None:
            raise ApiError("không thấy Page", status=404)
        if page_prompts is None:
            raise ApiError("thiếu file page_prompts.py")
        if method == "GET":
            overrides = db.get_page_prompts(page_db_id)
            eff = page_prompts.effective_prompts(overrides)
            # Prompt làm ảnh riêng của Page (key "outpaint", ngoài bộ
            # 9 key): hiệu dụng = ghi đè riêng -> mặc định trong code.
            eff["outpaint"] = page_prompts.effective_outpaint_prompt(
                overrides)
            defaults = page_prompts.get_defaults()
            defaults["outpaint"] = page_prompts.global_outpaint_default()
            labels = dict(page_prompts.LABELS)
            overridden = {k: k in overrides
                          for k in page_prompts.KEYS}
            overridden["outpaint"] = \
                page_prompts.OUTPAINT_KEY in overrides
            return self._send_json({
                "ok": True,
                "prompts": eff,
                "overridden": overridden,
                "defaults": defaults,
                "labels": labels,
                "placeholders": page_prompts.REQUIRED_PLACEHOLDERS,
            })
        if method == "PUT":
            self._require_leader()
            data = self._read_json()
            cleaned, err = page_prompts.validate_effective(
                data.get("prompts") or {})
            if err:
                raise ApiError(err)
            overrides = page_prompts.diff_overrides(cleaned)
            # Prompt làm ảnh: chỉ lưu khi khác prompt mặc định trong code.
            overrides.update(page_prompts.diff_outpaint(
                data.get("prompts") or {}))
            db.set_page_prompts(page_db_id, overrides)
            db.add_log("info", f"Đã lưu prompt riêng cho Page "
                               f"{page['name']}.")
            self._mark_dirty()
            return self._send_json({"ok": True})
        raise ApiError("method không hỗ trợ", status=405)

    def _page_library(self, page_db_id):
        """Thư viện: lấy video từ 1 kênh YouTube để chọn làm bài.
        Body: {channel_url, mode ("last"|"popular"|"random"), count,
        avoid_repeat, skip_used (bỏ mọi video đã từng đem đi làm video mới,
        ở bất kỳ Page nào)}. Chỉ đọc (liệt kê kênh + lọc trùng) nên không
        cần quyền leader — việc thêm bài đi qua /api/queue (đã chặn
        ở follower)."""
        page = db.get_page(page_db_id)
        if page is None:
            raise ApiError("không thấy Page", status=404)
        if ytw is None:
            raise ApiError("thiếu file yt_to_wp_story.py")
        data = self._read_json()
        channel_url = (data.get("channel_url") or "").strip()
        if not channel_url:
            raise ApiError("chưa nhập link kênh YouTube")
        mode = (data.get("mode") or "last").strip().lower()
        if mode not in ("last", "popular", "random"):
            raise ApiError("chế độ Thư viện không hợp lệ")
        try:
            count = int(data.get("count") or 0)
        except (TypeError, ValueError):
            raise ApiError("số video không hợp lệ")
        count = max(1, min(50, count))
        entries, err = ytw.expand_channel_entries(channel_url)
        if err is not None:
            raise ApiError(err)
        exclude = (db.exclude_video_ids(page_db_id)
                   if data.get("avoid_repeat", True) else set())
        used = db.used_sources("youtube") if data.get("skip_used") else set()
        exclude |= used
        picked, n_excluded = ytw.pick_library_videos(
            entries, mode, count, exclude)
        videos = [{"video_id": e["id"], "title": e.get("title") or "",
                   "view_count": e.get("view_count"),
                   "url": f"https://www.youtube.com/watch?v={e['id']}"}
                  for e in picked]
        return self._send_json({"ok": True, "videos": videos,
                                "total": len(entries),
                                "skipped_used": sum(e["id"] in used for e in entries),
                                # "nổi nhất" mà không có số nào để xếp
                                "no_views": mode == "popular" and bool(picked) and all(
                                    e.get("view_count") is None for e in picked),
                                "excluded": n_excluded,
                                "picked": len(videos)})

    def _page_action(self, page_db_id, action):
        page = db.get_page(page_db_id)
        if page is None:
            raise ApiError("không thấy Page", status=404)
        if poster is None or ytw is None:
            raise ApiError("thiếu file pipeline (yt_to_wp_story.py / "
                           "fb_story_poster.py) — copy đủ file rồi thử lại")
        apply_settings()
        if action == "test-token":
            return self._test_token(page)
        # Đổi token vĩnh viễn GHI token mới vào Page -> chặn ở follower.
        self._require_leader()
        return self._permanent_token(page)

    def _test_token(self, page):
        if not page["token"]:
            raise ApiError("Page này chưa có token")
        proxies = ytw.build_proxies(page["proxy"], page["protocol"])
        ok, me = poster.api_get("/me", page["token"], page["cookies"],
                                proxies, {"fields": "id,name,category"})
        if not ok:
            # Field category chỉ có trên Page — token user gọi kèm
            # category sẽ lỗi (#100 "nonexisting field (category)").
            # Gọi lại chỉ với id,name (cùng cách sửa đã làm trong
            # liet_ke_pages.py) thay vì báo lỗi oan.
            err_text = str(me or "").lower()
            if "category" in err_text and "nonexisting field" in err_text:
                ok, me = poster.api_get("/me", page["token"],
                                        page["cookies"], proxies,
                                        {"fields": "id,name"})
            if not ok:
                db.set_token_status(page["id"], "error")
                return self._send_json({"ok": False, "error": me})
        is_page_token = bool(me.get("category"))
        result = {"ok": True, "me_id": me.get("id"), "me_name": me.get("name"),
                  "token_type": "Page" if is_page_token else "User",
                  "page_token_ok": False, "page_name": None,
                  "scopes": None, "pages": None, "page_tasks": None}
        # --- Chẩn đoán thêm (best-effort: lỗi thì bỏ qua, không làm
        # hỏng kết quả test chính): quyền đã cấp + tasks trên Page.
        try:
            ok_p, perms = poster.api_get("/me/permissions", page["token"],
                                         page["cookies"], proxies)
            if ok_p and isinstance(perms, dict):
                result["scopes"] = sorted(
                    p.get("permission") for p in perms.get("data", [])
                    if p.get("status") == "granted")
        except Exception:
            pass
        if not is_page_token:
            try:
                ok_a, acc = poster.api_get(
                    "/me/accounts", page["token"], page["cookies"],
                    proxies, {"fields": "id,name,tasks", "limit": 100})
                if ok_a and isinstance(acc, dict):
                    pages = [{"id": str(p.get("id")), "name": p.get("name"),
                              "tasks": p.get("tasks") or []}
                             for p in acc.get("data", [])]
                    result["pages"] = pages
                    for p in pages:
                        if str(p["id"]) == str(page["page_id"]):
                            result["page_tasks"] = p["tasks"]
                            break
            except Exception:
                pass
        pt, err = poster.fetch_page_token(page["token"], page["cookies"],
                                          proxies, page["page_id"])
        if err:
            db.set_token_status(page["id"], "error")
            result["ok"] = False
            result["error"] = err
            return self._send_json(result)
        db.set_token_status(page["id"], "ok")
        result["page_token_ok"] = True
        result["page_name"] = pt[1]
        return self._send_json(result)

    def _permanent_token(self, page):
        if gpt is None:
            raise ApiError("thiếu file fb_page_tool.py (hoặc "
                           "get_permanent_page_token.py) — copy 1 trong 2 "
                           "file này vào cùng thư mục rồi thử lại")
        data = self._read_json()
        user_token = (data.get("user_token") or "").strip()
        # App ID/Secret: lấy từ form trước, nếu trống thì dùng cái đã
        # lưu trong Cài đặt (nhập 1 lần, khỏi nhập lại mỗi lần đổi).
        saved = db.get_all_settings()
        app_id = ((data.get("app_id") or "").strip()
                  or saved.get("fbtool_app_id", "") or saved.get("fb_app_id", ""))
        app_secret = ((data.get("app_secret") or "").strip()
                      or saved.get("fbtool_app_secret", "") or saved.get("fb_app_secret", ""))
        if not user_token or not app_id or not app_secret:
            raise ApiError("cần đủ token ngắn hạn + App ID + App Secret "
                           "(điền ở Công cụ Facebook, tab Tổng quan)")
        with _GPT_LOCK:
            gpt.APP_ID, gpt.APP_SECRET = app_id, app_secret
            long_token, err = gpt.exchange_long_lived(user_token)
            if err:
                return self._send_json(
                    {"ok": False,
                     "error": f"đổi token dài hạn lỗi: {err}"})
            pages, err = _gpt_page_tokens(long_token)
            if err:
                return self._send_json(
                    {"ok": False, "error": f"/me/accounts lỗi: {err}"})
            candidates = []
            for p in pages:
                info, derr = _gpt_debug_token(p["access_token"])
                expires = (info or {}).get("expires_at", 0) if not derr else None
                candidates.append({
                    "page_id": p["id"], "name": p["name"],
                    "token": p["access_token"],
                    "never_expires": expires == 0,
                    "is_this_page": str(p["id"]) == str(page["page_id"]),
                })
        db.add_log("info", f"[{page['name']}] Đổi token vĩnh viễn: "
                           f"{len(candidates)} Page.")
        return self._send_json({"ok": True, "candidates": candidates})

    # -- Queue --
    def _queue(self, method, query):
        if method == "GET":
            page_db_id = query.get("page_id")
            # from + to: chỉ bài quanh khoảng ngày đang xem.
            days = (query.get("from") or "", query.get("to") or "")
            if any(days) and not all(valid_date(d) for d in days):
                raise ApiError("khoảng ngày không hợp lệ")
            items = db.list_queue(
                slot_date=query.get("date") or None,
                page_db_id=int(page_db_id) if page_db_id else None,
                status=query.get("status") or None,
                days=(min(days), max(days)) if any(days) else None)
            out = {"ok": True, "items": items}
            if page_db_id and query.get("fb_ids") == "1":
                out["fb_ids"] = db.list_fb_ids(int(page_db_id))
            return self._send_json(out)
        if method == "POST":
            self._require_leader()
            data = self._read_json()
            try:
                page_db_id = int(data.get("page_id"))
            except (TypeError, ValueError):
                raise ApiError("cần chọn Page")
            page = db.get_page(page_db_id)
            if page is None:
                raise ApiError("không thấy Page")
            video_url = (data.get("video_url") or "").strip()
            video_id = extract_video_id(video_url)
            if not video_id:
                raise ApiError("link YouTube không hợp lệ")
            if db.find_active_item(page_db_id, video_id):
                raise ApiError("video này đã có trong hàng đợi của Page này")
            slot_time = (data.get("slot_time") or "now").strip()
            slot_date = (data.get("slot_date") or "").strip()
            if not valid_time(slot_time):
                raise ApiError("giờ đăng không hợp lệ (HH:MM hoặc 'now')")
            if slot_time.lower() != "now":
                if not valid_date(slot_date):
                    raise ApiError("ngày đăng không hợp lệ (YYYY-MM-DD)")
            else:
                slot_date = ""
            slot_ts = compute_slot_ts(slot_date, slot_time, worker_mod.page_tz(page))
            # Lấy tiêu đề video ngay lúc thêm (oEmbed, nhanh) để bảng
            # hiện tên video thay vì chỉ video id. Lỗi thì để trống,
            # worker sẽ lấy lại lúc xử lý.
            title = ""
            if ytw is not None:
                try:
                    title = ytw.fetch_video_title(video_id) or ""
                except Exception:
                    title = ""
            # bài Youtube: ảnh riêng thay thumb YTB dùng được cả khi không có video
            vf, vt = self._video_fields(data, thumb_alone=True)
            make_photo = bool(data.get("make_photo")) and not vf
            new_id = db.add_item(page_db_id, video_url, video_id, slot_date,
                                 slot_time, slot_ts, make_photo, title)
            if data.get("notes"):
                db.update_item(new_id, notes=data["notes"])
            vdel = 1 if (vf and data.get("video_delete")) else 0
            if vf or vt:
                db.update_item(new_id, video_file=vf, video_thumb=vt,
                               video_delete=vdel)
            co = self._spawn_co_items(
                new_id, page_db_id, data, slot_date, slot_time,
                dict(video_url=video_url, video_id=video_id, title=title,
                     make_photo=make_photo, video_file=vf, video_thumb=vt,
                     video_delete=vdel))
            self._mark_dirty()
            return self._send_json({"ok": True, "id": new_id,
                                    "slot_ts": slot_ts, "co": co})
        raise ApiError("method không hỗ trợ", status=405)

    VIDEO_EXTS = (".mp4", ".mov", ".m4v", ".mkv", ".avi", ".webm")
    THUMB_EXTS = (".jpg", ".jpeg", ".png", ".webp")

    def _pick_file(self, query):
        """POST /api/pick-file?kind=video|image — mở hộp thoại chọn file
        của hệ điều hành trên máy chạy tool, trả về ĐƯỜNG DẪN file gốc
        (không copy file vào thư mục tool)."""
        self._read_json()   # đọc hết body, nếu không dính vào request kế tiếp (HTTP/1.1 keep-alive) -> 501
        kind = query.get("kind") or "video"
        if kind not in ("video", "image"):
            raise ApiError("kind không hợp lệ")
        script = os.path.join(paths.APP_DIR, "pick_file.py")
        try:
            r = subprocess.run([sys.executable, script, kind],
                               capture_output=True, text=True,
                               encoding="utf-8", timeout=600)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise ApiError(f"không mở được hộp thoại chọn file: {e} — "
                           f"hãy dán đường dẫn file vào ô")
        if r.returncode != 0:
            raise ApiError("không mở được hộp thoại chọn file (thiếu tkinter?) "
                           "— hãy dán đường dẫn file vào ô")
        return self._send_json({"ok": True, "path": r.stdout.strip()})

    def _paste_image(self):
        """POST /api/paste-image {image_b64} — ảnh dán Ctrl+V (làm thumb
        video). Lưu thành file JPEG trong data/pasted/ rồi trả ĐƯỜNG DẪN,
        để dùng y như ảnh chọn bằng "Duyệt thumb…". Đổi metadata (nếu bật
        trong Cài đặt) làm lúc gửi ảnh đi, không làm ở đây."""
        length = int(self.headers.get("Content-Length") or 0)
        if length > COMPOSITE_MAX_BODY:
            raise ApiError("ảnh quá lớn (tối đa 5MB)", status=413)
        data = self._read_json()
        blob = normalize_jpeg_upload(data.get("image_b64"))
        os.makedirs(paths.PASTED_DIR, exist_ok=True)
        paths.prune_pasted(in_use=db.thumb_path_in_use)   # ảnh dán chỉ giữ 7 ngày
        fp = os.path.join(paths.PASTED_DIR, f"paste_{int(time.time() * 1000)}.jpg")
        with open(fp, "wb") as f:
            f.write(blob)
        return self._send_json({"ok": True, "path": fp, "bytes": len(blob)})

    @classmethod
    def _video_fields(cls, data, thumb_alone=False):
        """Kiểm tra đường dẫn video / thumb client gửi (file gốc trên máy).
        Trả về (video_path, thumb_path) — chuỗi rỗng nếu không dùng."""
        vf = str(data.get("video_file") or "").strip().strip('"')
        vt = str(data.get("video_thumb") or "").strip().strip('"')
        if vf:
            vf = os.path.abspath(vf)
            if os.path.splitext(vf)[1].lower() not in cls.VIDEO_EXTS:
                raise ApiError("video phải là " + ", ".join(cls.VIDEO_EXTS))
            if not os.path.isfile(vf):
                raise ApiError("không thấy file video: " + vf)
        elif not thumb_alone:
            vt = ""
        if vt:
            vt = os.path.abspath(vt)
            if os.path.splitext(vt)[1].lower() not in cls.THUMB_EXTS:
                raise ApiError("thumb phải là ảnh JPG/PNG/WEBP")
            if not os.path.isfile(vt):
                raise ApiError("không thấy file thumb: " + vt)
            if os.path.getsize(vt) > 10 * 1024 * 1024:
                raise ApiError("ảnh thumb quá lớn (tối đa 10MB)")
        return vf, vt

    def _queue_manual(self):
        """POST /api/queue/manual — "Thêm bài tuỳ chỉnh": không AI. Tự
        dán caption FB + bài WP (xử lý ngắt dòng theo dấu câu), tick
        PART 2, tick đẩy ảnh vào bài WP."""
        self._require_leader()
        length = int(self.headers.get("Content-Length") or 0)
        if length > 12_000_000:
            raise ApiError("dữ liệu gửi lên quá lớn", status=413)
        data = self._read_json()
        try:
            page_db_id = int(data.get("page_id"))
        except (TypeError, ValueError):
            raise ApiError("cần chọn Page")
        page = db.get_page(page_db_id)
        if page is None:
            raise ApiError("không thấy Page")
        caption = (data.get("caption") or "").strip()
        raw_article = (data.get("article") or "").strip()
        # Không tick "Làm bài WP": bài chỉ đăng Facebook (fb_only)
        make_wp = bool(data.get("make_wp", True))
        if make_wp and not caption:
            raise ApiError("chưa dán caption Facebook")
        if make_wp and not raw_article:
            raise ApiError("chưa dán nội dung bài WP")
        if len(caption) > 60000:
            raise ApiError("caption quá dài")
        if make_wp:
            title_override = (data.get("title") or "").strip()
            if title_override:
                title, body_raw = title_override, raw_article
            else:
                title, body_raw = manual_text.split_title_body(raw_article)
            if not title:
                raise ApiError("không lấy được tiêu đề từ dòng đầu")
            article = manual_text.process_article(
                body_raw, data.get("min_words"),
                manual_text.parse_exceptions(data.get("exceptions")))
            if not article:
                raise ApiError("bài WP không còn nội dung sau khi bỏ dòng tiêu đề")
        else:
            title, article = caption.split("\n")[0].strip()[:80], ""
        # PART 2
        part2 = ""
        if data.get("part2_on"):
            p2 = worker_mod.clean_multiline(data.get("part2_text"))   # giữ xuống dòng
            if not p2:
                raise ApiError("đã tick PART 2 nhưng chưa dán nội dung PART 2")
            part2 = worker_mod.build_part2_text(
                p2, page.get("part2_append"), page.get("part2_extra_text"))
        # Ảnh
        vf, vt = self._video_fields(data)
        make_photo = bool(data.get("make_photo")) and not vf
        image_mode = data.get("image_mode") or "wp"
        if image_mode not in ("wp", "composite"):
            raise ApiError("chế độ ảnh không hợp lệ")
        push_on = make_wp and bool(data.get("push_wp_image"))
        push_blob = None
        # không làm WP thì ảnh chỉ dùng cho FB, khi tick "Đẩy ảnh lên FB"
        if data.get("push_image_b64") and (
                make_wp or (make_photo and image_mode == "wp")):
            push_blob = normalize_jpeg_upload(data["push_image_b64"])
        if push_on and push_blob is None:
            raise ApiError("đã tick đẩy ảnh vào bài WP nhưng chưa chọn ảnh")
        if make_photo and image_mode == "wp" and push_blob is None:
            raise ApiError(("'Dùng ảnh đẩy WP' cần tick đẩy ảnh và chọn ảnh "
                            if make_wp else
                            "đã tick 'Đẩy ảnh lên FB' nhưng chưa có ảnh "
                            "(duyệt hoặc dán ảnh) ")
                           + "(hoặc chuyển sang 'Làm ảnh ghép')")
        if not make_wp and vf:
            vt = ""     # thumb chỉ dùng cho bài có WP (ô đã ẩn)
        if not title:   # bài chỉ FB không có caption
            if not (vf or make_photo):
                if not caption:
                    raise ApiError("bài trống: cần caption, ảnh hoặc video")
            title = "Video đăng FB" if vf else "Ảnh đăng FB"
        slot_time = (data.get("slot_time") or "now").strip()
        slot_date = (data.get("slot_date") or "").strip()
        if not valid_time(slot_time):
            raise ApiError("giờ đăng không hợp lệ (HH:MM hoặc 'now')")
        if slot_time.lower() != "now":
            if not valid_date(slot_date):
                raise ApiError("ngày đăng không hợp lệ (YYYY-MM-DD)")
        else:
            slot_date = ""
        slot_ts = compute_slot_ts(slot_date, slot_time, worker_mod.page_tz(page))
        ai_on = bool(data.get("ai_rewrite"))
        ai_prompt = (data.get("ai_prompt") or "").strip()
        ai_prompt_wp = (data.get("ai_prompt_wp") or "").strip() if make_wp else ""
        if ai_on and not ai_prompt and not ai_prompt_wp:
            raise ApiError("đã tick AI xào lại nhưng cả 2 ô prompt đều trống"
                           if make_wp else
                           "đã tick AI xào lại nhưng ô prompt caption đang trống")
        if ai_on and not caption:
            raise ApiError("AI xào lại cần có caption")
        if len(ai_prompt) > 4000 or len(ai_prompt_wp) > 4000:
            raise ApiError("prompt AI xào lại tối đa 4000 ký tự")
        vid = f"manual-{int(time.time() * 1000)}"
        origin = "agent" if data.get("origin") == "agent" else ""
        # Bài AI Agent soạn sẵn: giữ chờ duyệt ngay từ lúc thêm.
        hold = bool(origin) and worker_mod.needs_approval(
            {"manual": 1, "origin": origin}, page)
        new_id = db.add_item(page_db_id, "", vid, slot_date, slot_time,
                             slot_ts, make_photo, title, origin=origin,
                             approval="wait" if hold else "")
        db.update_item(new_id, manual=1, fb_only=0 if make_wp else 1,
                       manual_caption=caption,
                       manual_article=article, part2_text=part2,
                       image_mode=image_mode,
                       push_wp_image=1 if push_on else 0,
                       ai_rewrite=1 if ai_on else 0,
                       ai_prompt=ai_prompt if ai_on else "",
                       ai_prompt_wp=ai_prompt_wp if ai_on else "")
        if push_blob is not None:
            db.set_item_push_image(new_id, push_blob)
        vdel = 1 if (vf and data.get("video_delete")) else 0
        if vf:
            db.update_item(new_id, video_file=vf, video_thumb=vt,
                           video_delete=vdel)
        if hold:
            worker_mod.hold_for_approval(
                new_id, worker_mod.item_label(db.get_item(new_id)))
        co = self._spawn_co_items(
            new_id, page_db_id, data, slot_date, slot_time,
            dict(manual=True, title=title, article=article,
                 caption=caption, part2_raw=(worker_mod.clean_multiline(
                     data.get("part2_text")) if data.get("part2_on") else ""),
                 make_photo=make_photo, image_mode=image_mode,
                 push_on=push_on, push_blob=push_blob, fb_only=not make_wp,
                 video_file=vf, video_thumb=vt, video_delete=vdel))
        self._mark_dirty()
        return self._send_json({"ok": True, "id": new_id, "title": title,
                                "paragraphs": article.count("\n\n") + 1,
                                "slot_ts": slot_ts, "co": co})

    def _free_slots(self, page, n=1, frm=""):
        """n khung trống kế tiếp; frm=YYYY-MM-DD: không lấy khung trước ngày này."""
        return posting.free_slots(page, n, frm if frm and valid_date(frm) else "")

    def _spawn_co_items(self, primary_id, primary_page_id, data, slot_date,
                        slot_time, spec):
        """Đăng chung: tạo thêm bài cho các Page được tick, dùng chung 1 bài
        WP của bài chính (bài phụ chờ bài chính có bài WP rồi mới chạy).
        Mỗi Page tự lấy khung giờ trống kế tiếp của Page đó (hoặc 'now'
        nếu bài chính đăng ngay). Trả về [{page_id, name, id|error}]."""
        raw = data.get("co_page_ids") or []
        if not isinstance(raw, list):
            return []
        out, seen, made = [], {primary_page_id}, []
        for v in raw[:30]:
            try:
                pid = int(v)
            except (TypeError, ValueError):
                continue
            if pid in seen:
                continue
            seen.add(pid)
            pg = db.get_page(pid)
            if pg is None:
                out.append({"page_id": pid, "error": "không thấy Page"})
                continue
            try:
                if spec.get("manual"):
                    vid = f"manual-{int(time.time() * 1000)}-{pid}"
                elif db.find_active_item(pid, spec["video_id"]):
                    out.append({"page_id": pid, "name": pg["name"],
                                "error": "video đã có trong hàng đợi Page này"})
                    continue
                else:
                    vid = spec["video_id"]
                if (slot_time or "").lower() == "now":
                    s_date, s_time = "", "now"
                else:
                    sl = self._free_slots(pg, 1, slot_date)
                    if not sl:
                        out.append({"page_id": pid, "name": pg["name"],
                                    "error": "Page không còn khung giờ trống"})
                        continue
                    s_date, s_time = sl[0]["date"], sl[0]["time"]
                s_ts = compute_slot_ts(s_date, s_time, worker_mod.page_tz(pg))
                nid = db.add_item(pid, spec.get("video_url", ""), vid, s_date,
                                  s_time, s_ts, spec.get("make_photo"),
                                  spec.get("title") or "")
                db.update_item(nid, group_primary=primary_id)
                if spec.get("video_file") or spec.get("video_thumb"):
                    db.update_item(nid, video_file=spec.get("video_file") or "",
                                   video_thumb=spec.get("video_thumb") or "",
                                   video_delete=spec.get("video_delete") or 0)
                if spec.get("manual"):
                    p2 = ""
                    if spec.get("part2_raw"):
                        p2 = worker_mod.build_part2_text(
                            spec["part2_raw"], pg.get("part2_append"),
                            pg.get("part2_extra_text"))
                    db.update_item(
                        nid, manual=1, manual_caption=spec["caption"],
                        fb_only=1 if spec.get("fb_only") else 0,
                        manual_article=spec["article"], part2_text=p2,
                        image_mode=spec["image_mode"],
                        push_wp_image=1 if spec.get("push_on") else 0)
                    if spec.get("push_blob") is not None:
                        db.set_item_push_image(nid, spec["push_blob"])
                made.append(pid)
                out.append({"page_id": pid, "name": pg["name"], "id": nid})
            except Exception as e:
                out.append({"page_id": pid, "name": pg.get("name"),
                            "error": str(e)})
        if made:
            db.bump_co_post([primary_page_id] + made)
        return out

    def _item_links(self, page):
        prompts = worker_mod.effective_page_prompts(page["id"])
        if (page.get("prompt_mode") or "story") == "news":
            return prompts.get("news_link") or poster.NEWS_LINK_COMMENTS
        return prompts.get("link") or poster.LINK_COMMENTS

    def _queue_preview(self, item_id, what, method):
        """Xem trước / sửa / duyệt nội dung 1 bài (mọi loại bài)."""
        item = db.get_item(item_id)
        if item is None:
            raise ApiError("không thấy bài", status=404)
        page = db.get_page(item["page_id"])
        if page is None:
            raise ApiError("không thấy Page", status=404)
        now = int(time.time())
        manual = bool(item.get("manual"))
        posted_wp = bool(item.get("wp_post_id"))
        posted_fb = bool(item.get("fb_post_id"))
        if what == "review":
            if method != "POST":
                raise ApiError("method không hỗ trợ", status=405)
            self._require_leader()
            data = self._read_json()
            if not item.get("rewrite_done") or item["status"] != "pending":
                return self._send_json({"ok": True, "noop": True})
            if data.get("action") == "approve":
                db.update_item(item_id, review_ok=1)
                worker_mod.WAKE.set()
            else:  # touch: đang mở xem trước thì không tự duyệt
                db.update_item(item_id, review_until=max(
                    item.get("review_until") or 0, now + 180))
            self._mark_dirty()
            return self._send_json({"ok": True})
        wp_cfg, _e = worker_mod.resolve_page_wp_config(
            worker_mod.group_wp_page(item, page))
        if what == "preview":
            if method != "GET":
                raise ApiError("method không hỗ trợ", status=405)
            warn = []
            title = item.get("video_title") or ""
            caption = item.get("manual_caption") if manual else (item.get("fb_caption") or "")
            article = ""
            if manual and not posted_wp:
                article = db.get_item_manual_article(item_id)
            elif posted_wp:
                article, err = poster.fetch_wp_article_text(item["wp_post_id"], wp_cfg)
                if err:
                    warn.append(f"Không lấy được bài WP: {err}")
                    article = article or ""
                if not manual:
                    t2, _h, _e2 = poster.fetch_wp_post_raw(item["wp_post_id"], wp_cfg)
                    if t2:
                        title = t2
            if not manual and posted_fb and not caption:
                try:
                    proxies = ytw.build_proxies(page["proxy"], page["protocol"])
                    tok, terr = poster.fetch_page_token(
                        page["token"], page["cookies"], proxies, page["page_id"])
                    if not terr:
                        caption = poster.get_fb_post_message(
                            item["fb_post_id"], tok[0], page["cookies"], proxies,
                            video=bool(item.get("video_file"))) or ""
                except Exception:
                    pass
            empty = (not manual) and not posted_wp
            fb_only = bool(item.get("fb_only"))
            return self._send_json({
                "ok": True, "empty": empty, "manual": manual, "fb_only": fb_only,
                "item": dict(item, page_name=page["name"]),
                "title": title, "caption": caption or "", "article": article or "",
                "part2": item.get("part2_text") or "",
                "part2_done": bool(item.get("part2_done")),
                "link_templates": self._item_links(page),
                "status": item["status"], "warnings": warn,
                "approval": item.get("approval") or "", "ready": item.get("ready") or 0,
                "has_image": bool(db.get_ready_image(item_id) or item.get("has_push_image")
                                  or db.get_item_push_image(item_id)),
                "has_video": bool(item.get("video_file")),
                "wp_link": item.get("wp_link") or "",
                "review_until": item.get("review_until") or 0,
                "in_review": bool(item.get("rewrite_done") and not item.get("review_ok")
                                  and item["status"] == "pending"
                                  and (item.get("review_until") or 0) > now),
                "can_edit_caption": (manual or posted_fb or bool(item.get("ready"))) and not empty,
                "can_edit_article": not fb_only and ((manual and not posted_wp)
                                                     or posted_wp),
                "can_edit_part2": bool(item.get("part2_text")) and not item.get("part2_done"),
            })
        # what == "content": lưu chỉnh sửa
        if method != "PUT":
            raise ApiError("method không hỗ trợ", status=405)
        self._require_leader()
        if item["status"] == "processing":
            raise ApiError("bài đang được xử lý, đợi xong rồi sửa")
        data = self._read_json()
        notes = []
        fields = {}
        title = data.get("title")
        article = data.get("article")
        caption = data.get("caption")
        part2 = data.get("part2")
        if item.get("fb_only"):
            title = article = None   # không có bài WP để sửa
        if title is not None:
            title = " ".join(str(title).split())
            if not title:
                raise ApiError("tiêu đề không được để trống")
        if article is not None:
            article = "\n\n".join(p.strip() for p in re.split(r"\n\s*\n", str(article)) if p.strip())
            if not article:
                raise ApiError("nội dung bài WP không được để trống")
        if caption is not None:
            caption = str(caption).strip()
            if not caption and not (item.get("fb_only") and (
                    item.get("make_photo") or item.get("video_file"))):
                raise ApiError("caption không được để trống")
            if len(caption) > 60000:
                raise ApiError("caption quá dài")
        # Bài WP đã đăng -> cập nhật luôn bài WP tương ứng.
        if posted_wp and (title is not None or article is not None):
            cur_title, cur_html, err = poster.fetch_wp_post_raw(item["wp_post_id"], wp_cfg)
            if err:
                raise ApiError(f"không đọc được bài WP để cập nhật: {err}")
            new_title = title if title is not None else (cur_title or item.get("video_title") or "")
            if article is None:
                article_text, e2 = poster.fetch_wp_article_text(item["wp_post_id"], wp_cfg)
                if e2:
                    raise ApiError(f"không đọc được bài WP: {e2}")
            else:
                article_text = article
            m_img = re.search(r'<img[^>]+src="([^"]+)"', cur_html or "")
            inline = m_img.group(1) if m_img else None
            html_new = ytw.story_to_html(new_title, article_text, inline)
            ok, err = ytw.wp_update_post(item["wp_post_id"], new_title, html_new, wp_cfg)
            if not ok:
                raise ApiError(f"cập nhật bài WP lỗi: {err}")
            notes.append("đã cập nhật bài WP")
        if title is not None:
            fields["video_title"] = title
        if manual and article is not None:
            fields["manual_article"] = article
        if caption is not None:
            if posted_fb:
                proxies = ytw.build_proxies(page["proxy"], page["protocol"])
                tok, terr = poster.fetch_page_token(
                    page["token"], page["cookies"], proxies, page["page_id"])
                if terr:
                    raise ApiError(f"không lấy được Page token để sửa caption FB: {terr}")
                ok, err = poster.update_fb_post_message(
                    item["fb_post_id"], tok[0], caption, page["cookies"], proxies,
                    video=bool(item.get("video_file")))
                if not ok:
                    notes.append(f"CHƯA sửa được caption FB: {err}")
                else:
                    fields["fb_caption"] = caption
                    notes.append("đã sửa caption FB")
                    if manual:
                        fields["manual_caption"] = caption
            elif manual:
                fields["manual_caption"] = caption
            elif item.get("ready"):
                fields["fb_caption"] = caption
        if part2 is not None and item.get("part2_text") and not item.get("part2_done"):
            p2 = worker_mod.clean_multiline(part2)   # giữ xuống dòng
            if p2:
                fields["part2_text"] = p2
        if fields:
            db.update_item(item_id, **fields)
        self._mark_dirty()
        return self._send_json({"ok": True, "notes": notes})

    def _queue_push_image(self, item_id, method):
        item = db.get_item(item_id)
        if item is None or not item.get("manual"):
            raise ApiError("không thấy bài tuỳ chỉnh", status=404)
        if method == "GET":
            blob = db.get_item_push_image(item_id)
            if blob is None:
                raise ApiError("bài này chưa có ảnh đẩy", status=404)
            return self._send_bytes(blob, "image/jpeg")
        raise ApiError("method không hỗ trợ", status=405)

    def _queue_item(self, item_id, method, query=None):
        item = db.get_item(item_id)
        if item is None:
            raise ApiError("không thấy bài", status=404)
        if method == "PUT":
            self._require_leader()
            data = self._read_json()
            fields = {}
            # Ghi chú sửa được ở mọi trạng thái (chỉ là ghi chú).
            if "notes" in data:
                fields["notes"] = data["notes"]
            # Đổi lịch/ảnh/tiêu đề chỉ cho bài đang chờ hoặc bị lỗi
            # (bài đã hẹn giờ thì xóa rồi thêm lại).
            rest = {k: v for k, v in data.items() if k != "notes"}
            if rest and item["status"] not in ("pending", "error"):
                raise ApiError("chỉ đổi lịch được bài đang chờ hoặc bị lỗi "
                               "(bài đã hẹn giờ thì xóa rồi thêm lại)")
            slot_date = data.get("slot_date", item["slot_date"])
            slot_time = data.get("slot_time", item["slot_time"])
            if "slot_date" in data or "slot_time" in data:
                if not valid_time(slot_time):
                    raise ApiError("giờ đăng không hợp lệ")
                if str(slot_time).lower() != "now" and not valid_date(slot_date):
                    raise ApiError("ngày đăng không hợp lệ")
                if str(slot_time).lower() == "now":
                    slot_date = ""
                fields["slot_date"] = slot_date
                fields["slot_time"] = slot_time
                fields["slot_ts"] = compute_slot_ts(slot_date, slot_time,
                                                    worker_mod.page_tz(db.get_page(item["page_id"])))
            if "make_photo" in data:
                fields["make_photo"] = 1 if data["make_photo"] else 0
            if "image_mode" in data:
                if data["image_mode"] not in ("ai", "composite", "wp"):
                    raise ApiError("chế độ ảnh không hợp lệ")
                if bool(item.get("manual")) != (data["image_mode"] == "wp")                         and data["image_mode"] != "composite":
                    raise ApiError("chế độ ảnh này không dùng được cho loại bài này")
                fields["image_mode"] = data["image_mode"]
            if "append_extra" in data:
                if data["append_extra"] not in (0, 1, True, False):
                    raise ApiError("tick chèn thêm không hợp lệ")
                fields["append_extra"] = 1 if data["append_extra"] else 0
            if "extra_text" in data:
                if not isinstance(data["extra_text"], str):
                    raise ApiError("nội dung chèn thêm phải là chuỗi")
                if len(data["extra_text"]) > 500:
                    raise ApiError("nội dung chèn thêm tối đa 500 ký tự")
                fields["extra_text"] = data["extra_text"]
            if "video_title" in data:
                fields["video_title"] = data["video_title"]
            db.update_item(item_id, **fields)
            self._mark_dirty()
            return self._send_json({"ok": True})
        if method == "DELETE":
            self._require_leader()
            if item["status"] == "processing":
                raise ApiError("bài đang làm dở, đợi nó xong hoặc dừng worker")
            # ?fb=1: xóa bài trên Page trước, xóa được mới bỏ dòng trong tool
            if (query or {}).get("fb") == "1" and item.get("fb_post_id"):
                page = db.get_page(item["page_id"])
                if page is None:
                    raise ApiError("không thấy Page", status=404)
                _delete_on_facebook(page, item["fb_post_id"])
            if item.get("approval") == "wait" and item["status"] == "pending":
                worker_mod.reject_item(item_id)     # dọn cả bài WP nháp
            else:
                db.delete_item(item_id)
            self._mark_dirty()
            return self._send_json({"ok": True})
        raise ApiError("method không hỗ trợ", status=405)

    def _queue_retry(self, item_id):
        item = db.get_item(item_id)
        if item is None:
            raise ApiError("không thấy bài", status=404)
        if item["status"] != "error":
            raise ApiError("chỉ chạy lại được bài bị lỗi")
        self._require_leader()
        # Giữ nguyên wp_post_id (nếu đã có) để chạy lại dùng lại bài WP,
        # không viết story lại từ đầu.
        db.update_item(item_id, status=db.STATUS_PENDING, error="")
        # Mốc đăng đã qua quá 2 tiếng thì thử lại cũng lỗi tiếp — dời
        # sang khung giờ trống tiếp theo rồi mới chạy lại.
        page = db.get_page(item["page_id"])
        moved = retry_reschedule(item, page)
        if moved:
            db.add_log("info",
                       f"{worker_mod.item_label(item)} Mốc đăng cũ {item['slot_time']} "
                       f"{item['slot_date']} đã qua quá 2 tiếng — dời sang "
                       f"mốc {moved[1]} {moved[0]} rồi chạy lại.")
            rescheduled_to = f"{moved[1]} {moved[0]}"
        else:
            db.add_log("info", f"{worker_mod.item_label(item)} Chạy lại bài.")
            rescheduled_to = None
        self._mark_dirty()
        return self._send_json({"ok": True,
                                "rescheduled_to": rescheduled_to})

    def _page_stats(self, page_db_id, method):
        """GET: thống kê đã lưu (Page + từng bài). POST: bắt đầu cập nhật
        từ Facebook ở luồng nền (không chờ)."""
        page = db.get_page(page_db_id)
        if page is None:
            raise ApiError("không thấy Page", status=404)
        if method == "POST":
            started = _start_stats_refresh(page_db_id)
            return self._send_json({"ok": True, "started": started})
        if method != "GET":
            raise ApiError("method không hỗ trợ", status=405)
        pstats, items = db.get_stats_for_page(page_db_id)
        since_feed = int(time.time()) - RECENT_FEED_DAYS * 86400
        return self._send_json({
            "ok": True, "page": pstats,
            "items": {str(k): v for k, v in items.items()},
            "posts": {str(k): v for k, v in db.get_stat_posts(page_db_id).items()},
            # Mọi bài thật lấy từ token trong RECENT_FEED_DAYS ngày gần nhất,
            # kể cả bài đăng tay (không chỉ bài đăng từ tool).
            "recent_posts": db.list_recent_posts(page_db_id, since_feed),
            "refreshing": page_db_id in _STATS_RUNNING})

    def _page_stats_analyze(self, page_db_id):
        """POST: đưa số liệu Page + top bài gần đây cho Gemini phân tích,
        trả về nhận xét bằng chữ (tiếng Việt). Không lưu lại."""
        page = db.get_page(page_db_id)
        if page is None:
            raise ApiError("không thấy Page", status=404)
        if ytw is None:
            raise ApiError("thiếu file yt_to_wp_story.py")
        apply_settings()
        if not ytw.GEMINI_API_KEY:
            raise ApiError("chưa có Gemini API key — vào Cài đặt điền trước")
        pstats, _items = db.get_stats_for_page(page_db_id)
        since_feed = int(time.time()) - RECENT_FEED_DAYS * 86400
        posts = db.list_recent_posts(page_db_id, since_feed)
        if not pstats and not posts:
            raise ApiError("chưa có số liệu — bấm ↻ lấy số liệu từ Facebook trước")
        posts_sorted = sorted(posts, key=lambda p: p["stats"].get("views") or 0,
                              reverse=True)[:15]
        lines = [f"Số liệu Page '{page['name']}' (28 ngày gần nhất):",
                 json.dumps(pstats or {}, ensure_ascii=False),
                 "", f"Top bài gần đây (trong {RECENT_FEED_DAYS} ngày, "
                     "is_tool=đăng từ tool, false=chủ Page đăng tay):"]
        for p in posts_sorted:
            lines.append(json.dumps({
                "title": (p["title"] or "")[:200], "is_tool": p["is_tool"],
                "posted": time.strftime("%Y-%m-%d %H:%M",
                                        time.localtime(p["created_ts"])),
                "stats": p["stats"]}, ensure_ascii=False))
        prompt = (
            "Bạn là chuyên gia phân tích Facebook Page. Dựa trên số liệu "
            "JSON dưới đây, viết nhận xét ngắn gọn bằng tiếng Việt (khoảng "
            "150-250 từ, không dùng markdown tiêu đề, có thể dùng gạch đầu "
            "dòng): xu hướng tăng/giảm, bài nào đang hiệu quả (và vì sao có "
            "thể là do nội dung/giờ đăng), nên điều chỉnh gì cho các bài "
            "tiếp theo.\n\n" + "\n".join(lines))
        text, err, _tok = ytw.call_gemini(
            ytw.GEMINI_API_KEY, ytw.GEMINI_MODEL, prompt, json_mode=False)
        if err:
            raise ApiError(f"Gemini lỗi: {err}")
        return self._send_json({"ok": True, "text": (text or "").strip()})

    def _page_fb_posts(self, page_db_id, query):
        """GET ?since=&until=&cursor=<json>&scheduled=1 — 1 lượt bài đọc
        thẳng từ Page trên Facebook. Chỉ đọc, không lưu vào DB."""
        page = db.get_page(page_db_id)
        if page is None:
            raise ApiError("không thấy Page", status=404)
        if not page["token"] or not page["page_id"]:
            raise ApiError("Page chưa có ID Page / token")
        try:
            since = int(query.get("since") or 0)
            until = int(query.get("until") or 0)
            cursor = json.loads(query.get("cursor") or "{}")
            if not isinstance(cursor, dict):
                raise ValueError
            cursor = {str(k): str(v) for k, v in cursor.items()}
        except ValueError:
            raise ApiError("tham số không hợp lệ")
        proxies = ytw.build_proxies(page["proxy"], page["protocol"])
        key, token = _list_page_token(page, proxies)
        data, err = poster.list_page_posts(
            page["page_id"], token, page["cookies"], proxies, since or None,
            until or None, cursor, scheduled=query.get("scheduled") == "1")
        if err:
            _LIST_TOKENS.pop(key, None)
            raise ApiError("Facebook: " + str(err)[:400], status=502)
        return self._send_json({"ok": True, **data})

    def _page_fb_delete(self, page_db_id):
        """POST {post_id} — xóa hẳn 1 "bài trên Page" (bài ngoài tool)."""
        data = self._read_json()
        self._require_leader()
        page = db.get_page(page_db_id)
        if page is None:
            raise ApiError("không thấy Page", status=404)
        post_id = str(data.get("post_id") or "")
        m = re.fullmatch(r"(?:(\d+)_)?(\d+)", post_id)
        # chỉ nhận mã bài của đúng Page này, không nhận mã Page
        if (not m or (m.group(1) and m.group(1) != str(page["page_id"]))
                or post_id == str(page["page_id"])):
            raise ApiError("mã bài không hợp lệ")
        _delete_on_facebook(page, post_id)
        return self._send_json({"ok": True})

    def _page_next_slot(self, page_db_id, query=None):
        """Khung giờ trống tiếp theo (preset của Page, giờ Mỹ) để giao
        diện tự điền vào ô ngày/giờ khi người dùng bắt đầu nhập bài."""
        page = db.get_page(page_db_id)
        if page is None:
            raise ApiError("không thấy Page", status=404)
        query = query or {}
        try:
            n = max(1, min(500, int(query.get("n") or 1)))
        except ValueError:
            n = 1
        slots = self._free_slots(page, n, query.get("from") or "")
        first = slots[0] if slots else {"date": "", "time": ""}
        return self._send_json({"ok": True, "date": first["date"],
                                "time": first["time"], "slots": slots})

    def _page_wp_image(self, page_db_id, method):
        """GET xem / POST {image_b64} lưu / DELETE xóa ảnh WP thay thế
        của Page (file trong data/wp_images/)."""
        page = db.get_page(page_db_id)
        if page is None:
            raise ApiError("không thấy Page", status=404)
        fname = page.get("wp_fallback_file") or ""
        path = os.path.join(paths.WP_IMAGE_DIR, os.path.basename(fname)) if fname else ""
        if method == "GET":
            if not path or not os.path.isfile(path):
                raise ApiError("Page chưa có ảnh WP thay thế", status=404)
            with open(path, "rb") as f:
                blob = f.read()
            return self._send_bytes(blob, WP_IMAGE_MIME[os.path.splitext(path)[1]])
        self._require_leader()
        if method == "POST":
            length = int(self.headers.get("Content-Length") or 0)
            if length > COMPOSITE_MAX_BODY:
                remaining = length
                while remaining > 0:
                    chunk = self.rfile.read(min(65536, remaining))
                    if not chunk:
                        break
                    remaining -= len(chunk)
                raise ApiError("ảnh quá lớn (tối đa 5MB)", status=413)
            data = self._read_json()
            b64 = data.get("image_b64")
            if not isinstance(b64, str) or not b64:
                raise ApiError("thiếu ảnh (image_b64)")
            try:
                blob = base64.b64decode(b64, validate=True)
            except ValueError:
                raise ApiError("ảnh không phải base64 hợp lệ")
            if len(blob) > COMPOSITE_MAX_BYTES:
                raise ApiError("ảnh quá lớn (tối đa 5MB)", status=413)
            if blob.startswith(b"\xff\xd8\xff"):
                ext = ".jpg"
            elif blob.startswith(b"\x89PNG\r\n\x1a\n"):
                ext = ".png"
            elif blob[:4] == b"RIFF" and blob[8:12] == b"WEBP":
                ext = ".webp"
            else:
                raise ApiError("ảnh phải là JPG, PNG hoặc WEBP")
            os.makedirs(paths.WP_IMAGE_DIR, exist_ok=True)
            new_name = f"page_{page_db_id}{ext}"
            with open(os.path.join(paths.WP_IMAGE_DIR, new_name), "wb") as f:
                f.write(blob)
            if fname and fname != new_name:
                try:
                    os.remove(path)
                except OSError:
                    pass
            db.update_page(page_db_id, wp_fallback_file=new_name)
            self._mark_dirty()
            return self._send_json({"ok": True, "file": new_name,
                                    "size": len(blob)})
        if method == "DELETE":
            if path and os.path.isfile(path):
                try:
                    os.remove(path)
                except OSError as e:
                    raise ApiError(f"không xóa được file ảnh: {e}")
            db.update_page(page_db_id, wp_fallback_file="", wp_fallback_on=0)
            self._mark_dirty()
            return self._send_json({"ok": True})
        raise ApiError("method không hỗ trợ", status=405)

    def _queue_composite(self, item_id, method):
        item = db.get_item(item_id)
        if item is None:
            raise ApiError("không thấy bài", status=404)
        if method == "GET":
            blob = db.get_item_composite(item_id)
            if blob is None:
                raise ApiError("bài này chưa có ảnh ghép", status=404)
            return self._send_bytes(blob, "image/jpeg")
        if method == "POST":
            self._require_leader()
            if item["status"] not in ("pending", "error"):
                raise ApiError("chỉ lưu ảnh ghép cho bài đang chờ hoặc bị lỗi")
            length = int(self.headers.get("Content-Length") or 0)
            if length > COMPOSITE_MAX_BODY:
                # Đọc bỏ hết body theo khối (không giữ trong RAM)
                # để client nhận được lỗi 413 gọn gàng.
                remaining = length
                while remaining > 0:
                    chunk = self.rfile.read(min(65536, remaining))
                    if not chunk:
                        break
                    remaining -= len(chunk)
                raise ApiError("ảnh ghép quá lớn (tối đa 8MB)", status=413)
            data = self._read_json()
            blob = decode_composite_upload(data.get("image_b64"))
            db.set_item_composite(item_id, blob)
            self._mark_dirty()
            return self._send_json({"ok": True, "size": len(blob)})
        if method == "DELETE":
            self._require_leader()
            if item["status"] not in ("pending", "error"):
                raise ApiError("chỉ xóa ảnh ghép của bài đang chờ hoặc bị lỗi")
            db.set_item_composite(item_id, None)
            self._mark_dirty()
            return self._send_json({"ok": True})
        raise ApiError("method không hỗ trợ", status=405)

    def _queue_wp_image(self, item_id, method):
        if method != "GET":
            raise ApiError("method không hỗ trợ", status=405)
        item = db.get_item(item_id)
        if item is None:
            raise ApiError("không thấy bài", status=404)
        url = (item.get("wp_image_link") or "").strip()
        if not url:
            raise ApiError("bài này chưa có ảnh WP", status=404)
        if not _is_fetchable_image_url(url):
            raise ApiError("link ảnh WP không hợp lệ", status=400)
        ctype, data = fetch_wp_image(url)
        # Ảnh WP không đổi nội dung ở cùng 1 link -> cho trình
        # duyệt cache 1 ngày, khỏi tải lại qua proxy mỗi lần vẽ bảng.
        return self._send_bytes(data, ctype,
                                cache="public, max-age=86400")

    # -- Dashboard --
    def _dashboard(self):
        """Tổng quan: thống kê từng Page + bài đăng hôm nay (giờ Mỹ)."""
        now_us = us_now()
        today = now_us["date"]
        pages_out = []
        totals = {"pending": 0, "processing": 0, "scheduled": 0,
                  "done": 0, "error": 0}
        today_items = db.list_queue(slot_date=today)
        by_day = {today: db.queue_counts(today)}
        for p in db.list_pages():
            day = webapp_extra.planner.day_of(p, "today") if p["tz"] else today
            if day not in by_day:
                by_day[day] = db.queue_counts(day)
            by_page = by_day[day]
            counts = dict.fromkeys(totals, 0)
            today_total = today_done = 0
            next_slot = None
            for r in by_page.get(p["id"], []):
                counts[r["status"]] = counts.get(r["status"], 0) + r["n"]
                totals[r["status"]] = totals.get(r["status"], 0) + r["n"]
                today_total += r["today"]
                if r["status"] == "done":
                    today_done += r["today"]
                if r["status"] in ("pending", "scheduled") and r["next_ts"]:
                    next_slot = min(next_slot or r["next_ts"], r["next_ts"])
            pages_out.append({
                "id": p["id"], "name": p["name"], "page_id": p["page_id"],
                "token_status": p.get("token_status") or "unknown",
                "token_checked_at": p.get("token_checked_at"),
                "counts": counts, "today_total": today_total,
                "today_done": today_done, "next_slot": next_slot})
        today_items.sort(key=lambda it: (it["slot_ts"] or 0, it["id"]))
        return self._send_json({"ok": True, "pages": pages_out,
                                "totals": totals, "today": today_items,
                                "us_now": now_us})

    # -- Đồng bộ đa máy --
    def _sync_status(self):
        """Trạng thái sync cho giao diện. Worker chưa chạy thì đọc
        trực tiếp heartbeat trên S3 để biết máy nào đang là leader."""
        if WORKER.sync is None:
            return {"enabled": False, "configured": False, "role": "off",
                    "machine_id": None, "machine_name": None,
                    "leader": None, "last_upload": None,
                    "last_download": None,
                    "last_error": "thiếu file s3_sync.py"}
        st = WORKER.sync.status()
        if not WORKER.running and st["enabled"]:
            hb, lm, err = WORKER.sync.read_heartbeat()
            if err is None and hb is not None:
                st["leader"] = hb
                if hb.get("machine_id") != WORKER.sync.machine_id:
                    st["role"] = ("follower" if
                                  WORKER.sync.heartbeat_fresh(hb, lm)
                                  else "off")
        return st

    def _sync_handover(self):
        """Máy này (follower) xin chuyển worker về mình: leader sẽ làm
        xong bài đang dở rồi nhả quyền, máy này tiếp quản ngay."""
        if WORKER.sync is None:
            raise ApiError("thiếu file s3_sync.py")
        if not WORKER.sync.enabled():
            raise ApiError("chưa bật đồng bộ S3 (nhập thông tin S3 trong "
                           "Cài đặt rồi bật lên)")
        if not WORKER.running:
            raise ApiError("bật worker trước (máy này phải chạy ở chế độ "
                           "theo dõi thì mới nhận chuyển được)")
        if WORKER.sync.is_leader():
            raise ApiError("máy này đã là leader rồi")
        if WORKER.sync.role == s3_sync.ROLE_UNKNOWN:
            raise ApiError("đang không nối được S3 — đợi nối lại rồi thử")
        ok, err = WORKER.sync.request_handover()
        if not ok:
            raise ApiError(err)
        db.add_log("info", "Đồng bộ: đã gửi yêu cầu chuyển worker sang "
                           "máy này — đợi leader làm xong bài hiện tại.")
        return self._send_json({"ok": True})

    def _sync_test(self):
        if s3_sync is None:
            raise ApiError("thiếu file s3_sync.py")
        data = self._read_json()
        cfg = s3_sync.load_config()
        for k in S3_SETTING_KEYS:
            if k in data:
                cfg[k.replace("s3_", "")] = data[k]
        # Form chưa lưu: cho phép test bằng thông tin vừa nhập.
        cfg["enabled"] = True
        ok, err = s3_sync.test_connection(cfg)
        if not ok:
            return self._send_json({"ok": False, "error": err})
        return self._send_json({"ok": True})

    def _sync_pull(self):
        """Tải dữ liệu từ S3 về máy này — CHỈ khi máy này chưa có gì
        (chưa có Page nào, chưa có bài nào trong hàng đợi). Dùng lúc
        mới nhập kết nối S3 trên máy 2: vừa test OK là dữ liệu từ máy 1
        tự về, khỏi cần chạy worker trước. Máy đã có dữ liệu thì không
        động vào (tránh ghi đè) — việc đó để cho cơ chế leader/follower
        khi chạy worker lo."""
        if s3_sync is None:
            raise ApiError("thiếu file s3_sync.py")
        if WORKER.sync is None:
            raise ApiError("worker chưa khởi tạo sync")
        WORKER.sync.reload_config()
        if not WORKER.sync.enabled():
            return self._send_json(
                {"ok": False, "error": "S3 chưa bật hoặc chưa đủ thông tin "
                 "(Endpoint/Bucket/2 key) — điền và lưu trong Cài đặt trước"})
        if db.list_pages() or db.list_queue():
            return self._send_json({"ok": True, "pulled": False,
                                    "reason": "local_has_data"})
        ok, err = WORKER.sync.download_all()
        if not ok:
            if "chưa có file webapp.db" in (err or ""):
                return self._send_json({"ok": True, "pulled": False,
                                        "reason": "no_remote_db"})
            return self._send_json({"ok": False, "error": err})
        pages = db.list_pages()
        items = db.list_queue()
        db.add_log("info", f"Đồng bộ S3: máy này chưa có dữ liệu nên đã tải "
                           f"về {len(pages)} Page, {len(items)} bài trong "
                           f"hàng đợi.")
        return self._send_json({"ok": True, "pulled": True,
                                "pages": len(pages), "items": len(items)})

    # -- Công cụ Facebook (tab Tổng quan) --
    def _fbtool_form(self, method):
        if method == "GET":
            return self._send_json({"ok": True,
                                    "form": _fbtool_saved_form()})
        if method == "PUT":
            self._require_leader()
            data = self._read_json()
            values = {k: str(data.get(k) or "") for k in FBTOOL_FORM_KEYS
                      if k in data}
            db.set_settings(values)
            self._mark_dirty()
            return self._send_json({"ok": True})
        raise ApiError("method không hỗ trợ", status=405)

    def _fbtool_app(self, data):
        """App ID/Secret: lấy từ form trước, trống thì dùng cái đã lưu
        trong Cài đặt (nhập 1 lần, khỏi nhập lại mỗi lần đổi)."""
        saved = db.get_all_settings()
        app_id = ((data.get("app_id") or "").strip()
                  or saved.get("fbtool_app_id", "") or saved.get("fb_app_id", ""))
        app_secret = ((data.get("app_secret") or "").strip()
                      or saved.get("fbtool_app_secret", "") or saved.get("fb_app_secret", ""))
        return app_id, app_secret

    def _fbtool_check(self):
        if not _fbtool_available():
            raise ApiError("cần file fb_page_tool.py (bản gộp mới) — copy "
                           "file này vào cùng thư mục rồi thử lại")
        data = self._read_json()
        token = _clean_token(data.get("token"))
        if not token:
            raise ApiError("chưa dán FB_TOKEN")
        app_id, app_secret = self._fbtool_app(data)
        if not _GPT_LOCK.acquire(timeout=5):
            return self._send_json(
                {"ok": False, "error": "đang xóa bài, đợi xóa xong rồi thử lại"})
        try:
            ok, err = _fbtool_setup(
                {"cookies": data.get("cookies") or "", "app_id": app_id,
                 "app_secret": app_secret,
                 "graph_version": data.get("graph_version") or ""}, token)
            if not ok:
                return self._send_json({"ok": False, "error": err})
            out = {"ok": True}
            me, merr = gpt.get_me(token)
            if merr:
                out["me"] = None
                out["me_error"] = merr
                return self._send_json(out)
            out["me"] = {"id": me.get("id"), "name": me.get("name"),
                         "category": me.get("category")}
            out["is_page_token"] = bool(me.get("category"))
            if not out["is_page_token"]:
                granted, perr = gpt.get_permissions(token)
                if perr:
                    out["permissions"] = None
                    out["permissions_error"] = perr
                else:
                    marks = {}
                    for perm in list(gpt.KEY_PERMISSIONS) + ["business_management"]:
                        marks[perm] = perm in granted
                    out["permissions"] = {
                        "marks": marks,
                        "others": len(granted - set(gpt.KEY_PERMISSIONS)
                                      - {"business_management"}),
                    }
                try:
                    pages = gpt.fetch_my_pages(token)
                    out["pages"] = [{
                        "id": p.get("id"), "name": p.get("name"),
                        "category": p.get("category"),
                        "tasks": p.get("tasks") or [],
                        "verdict": gpt.page_verdict(p.get("tasks")),
                        "usable": "CREATE_CONTENT" in (p.get("tasks") or []),
                    } for p in pages]
                except Exception as e:
                    out["pages"] = None
                    out["pages_error"] = str(e)
            if app_id and app_secret:
                info, derr = _gpt_debug_token(token)
                if derr:
                    out["debug"] = None
                    out["debug_error"] = derr
                else:
                    app = info.get("application") or {}
                    out["debug"] = {
                        "is_valid": bool(info.get("is_valid")),
                        "app": app.get("name") if isinstance(app, dict) else app,
                        "app_id": app.get("id") if isinstance(app, dict) else None,
                        "expires": gpt.fmt_expiry(info.get("expires_at")),
                        "never_expires": not info.get("expires_at"),
                        "scopes": sorted(info.get("scopes") or []),
                    }
            return self._send_json(out)
        finally:
            _GPT_LOCK.release()

    def _fbtool_exchange_long(self):
        if not _fbtool_available():
            raise ApiError("cần file fb_page_tool.py (bản gộp mới) — copy "
                           "file này vào cùng thư mục rồi thử lại")
        data = self._read_json()
        token = _clean_token(data.get("token"))
        app_id, app_secret = self._fbtool_app(data)
        if not token or not app_id or not app_secret:
            raise ApiError("cần đủ FB_TOKEN + App ID + App Secret "
                           "(App ID/Secret có thể lưu sẵn trong Cài đặt)")
        if not _GPT_LOCK.acquire(timeout=5):
            return self._send_json(
                {"ok": False, "error": "đang xóa bài, đợi xóa xong rồi thử lại"})
        try:
            ok, err = _fbtool_setup(
                {"cookies": data.get("cookies") or "", "app_id": app_id,
                 "app_secret": app_secret,
                 "graph_version": data.get("graph_version") or ""}, token)
            if not ok:
                return self._send_json({"ok": False, "error": err})
            long_token, err = gpt.exchange_long_lived(token)
            if err:
                return self._send_json(
                    {"ok": False, "error": f"đổi token dài hạn lỗi: {err}"})
            info, derr = _gpt_debug_token(long_token)
            expires = (info or {}).get("expires_at", 0) if not derr else 0
            return self._send_json({
                "ok": True, "long_token": long_token,
                "expires": gpt.fmt_expiry(expires) if expires
                           else "không rõ hạn (không kiểm tra được)",
                "days": max(0, (expires - int(time.time())) // 86400)
                        if expires else None,
            })
        finally:
            _GPT_LOCK.release()

    def _fbtool_exchange_page(self):
        if not _fbtool_available():
            raise ApiError("cần file fb_page_tool.py (bản gộp mới) — copy "
                           "file này vào cùng thư mục rồi thử lại")
        data = self._read_json()
        token = _clean_token(data.get("token"))
        app_id, app_secret = self._fbtool_app(data)
        if not token or not app_id or not app_secret:
            raise ApiError("cần đủ FB_TOKEN + App ID + App Secret "
                           "(App ID/Secret có thể lưu sẵn trong Cài đặt)")
        if not _GPT_LOCK.acquire(timeout=5):
            return self._send_json(
                {"ok": False, "error": "đang xóa bài, đợi xóa xong rồi thử lại"})
        try:
            ok, err = _fbtool_setup(
                {"cookies": data.get("cookies") or "", "app_id": app_id,
                 "app_secret": app_secret,
                 "graph_version": data.get("graph_version") or ""}, token)
            if not ok:
                return self._send_json({"ok": False, "error": err})
            long_token, err = gpt.exchange_long_lived(token)
            if err:
                return self._send_json(
                    {"ok": False, "error": f"đổi token dài hạn lỗi: {err}"})
            try:
                pages = gpt.fetch_my_pages(long_token)
            except Exception as e:
                return self._send_json(
                    {"ok": False, "error": f"/me/accounts lỗi: {e}"})
            existing = {str(p["page_id"]): p["id"] for p in db.list_pages()}
            candidates = []
            for p in pages:
                info, derr = _gpt_debug_token(p["access_token"])
                expires = (info or {}).get("expires_at", 0) if not derr else None
                candidates.append({
                    "page_id": p["id"], "name": p["name"],
                    "category": p.get("category", ""),
                    "tasks": p.get("tasks") or [],
                    "token": p["access_token"],
                    "never_expires": expires == 0,
                    "is_valid": bool((info or {}).get("is_valid"))
                                if not derr else None,
                    "in_app": str(p["id"]) in existing,
                    "app_page_id": existing.get(str(p["id"])),
                })
            db.add_log("info", "Công cụ FB: đổi token vĩnh viễn — "
                               f"{len(candidates)} Page.")
            return self._send_json({"ok": True, "candidates": candidates})
        finally:
            _GPT_LOCK.release()

    def _fbtool_delete_preview(self):
        if not _fbtool_available():
            raise ApiError("cần file fb_page_tool.py (bản gộp mới) — copy "
                           "file này vào cùng thư mục rồi thử lại")
        data = self._read_json()
        token = _clean_token(data.get("token"))
        page_id = str(data.get("page_id") or "").strip()
        if not token:
            raise ApiError("chưa dán FB_TOKEN")
        try:
            limit = int(data.get("limit")) if data.get("limit") not in (None, "") else None
        except (TypeError, ValueError):
            raise ApiError("giới hạn phải là số")
        if limit is not None and limit <= 0:
            limit = None
        if not _GPT_LOCK.acquire(timeout=5):
            return self._send_json(
                {"ok": False, "error": "đang xóa bài, đợi xóa xong rồi thử lại"})
        try:
            ok, err = _fbtool_setup(
                {"cookies": data.get("cookies") or "", "app_id": "",
                 "app_secret": "",
                 "graph_version": data.get("graph_version") or ""}, token)
            if not ok:
                return self._send_json({"ok": False, "error": err})
            page_name = None
            if page_id:
                try:
                    page_token = gpt.get_page_token(token, page_id)
                except Exception as e:
                    return self._send_json(
                        {"ok": False,
                         "error": f"không lấy được Page Token: {e}"})
                try:
                    resp = gpt.http_get(
                        f"{gpt.BASE_URL}/{page_id}",
                        params={"fields": "id,name",
                                "access_token": page_token}, timeout=30)
                    if resp.status_code == 200:
                        page_name = resp.json().get("name")
                except Exception:
                    pass
            else:
                try:
                    pages = gpt.fetch_my_pages(token)
                except Exception as e:
                    return self._send_json(
                        {"ok": False, "error": f"/me/accounts lỗi: {e}"})
                if not pages:
                    return self._send_json(
                        {"ok": False, "error": "token này không quản lý Page "
                         "nào — điền PAGE_ID hoặc kiểm tra lại token/quyền"})
                if len(pages) > 1:
                    return self._send_json({
                        "ok": True, "need_choose": True,
                        "pages": [{"id": p.get("id"), "name": p.get("name"),
                                   "category": p.get("category", "")}
                                  for p in pages]})
                page_id = str(pages[0]["id"])
                page_name = pages[0].get("name")
                page_token = pages[0]["access_token"]
            resp = gpt.http_get(
                f"{gpt.BASE_URL}/{page_id}/posts",
                params={"fields": "id", "limit": 1,
                        "access_token": page_token}, timeout=30)
            if resp.status_code != 200:
                return self._send_json(
                    {"ok": False, "error": f"không liệt kê được bài của Page "
                     f"{page_id}: HTTP {resp.status_code} - "
                     f"{gpt.fb_error_text(resp)}"})
            posts = gpt.fetch_all_posts(page_id, page_token, limit=limit)
            sample = [{"id": p["id"],
                       "created_time": p.get("created_time"),
                       "message": (p.get("message") or "")[:120]}
                      for p in posts[:10]]
            return self._send_json({"ok": True, "page_id": page_id,
                                    "page_name": page_name,
                                    "total": len(posts), "sample": sample})
        finally:
            _GPT_LOCK.release()

    def _fbtool_delete_start(self):
        if not _fbtool_available():
            raise ApiError("cần file fb_page_tool.py (bản gộp mới) — copy "
                           "file này vào cùng thư mục rồi thử lại")
        self._require_leader()
        data = self._read_json()
        if (data.get("confirm") or "").strip() != "DELETE":
            raise ApiError("gõ DELETE vào ô xác nhận để xóa — hành động này "
                           "KHÔNG khôi phục được")
        token = _clean_token(data.get("token"))
        if not token:
            raise ApiError("chưa dán FB_TOKEN")
        try:
            workers = int(data.get("workers") or 5)
        except (TypeError, ValueError):
            raise ApiError("số luồng phải là số")
        workers = max(1, min(20, workers))
        try:
            limit = int(data.get("limit")) if data.get("limit") not in (None, "") else None
        except (TypeError, ValueError):
            raise ApiError("giới hạn phải là số")
        if limit is not None and limit <= 0:
            limit = None
        page_id = str(data.get("page_id") or "").strip()
        with _FBTOOL_DELETE_LOCK:
            if _FBTOOL_DELETE_JOB.get("state") == "running":
                raise ApiError("đang xóa dở 1 Page khác — đợi xong hoặc bấm "
                               "Dừng xóa")
            _FBTOOL_DELETE_STOP.clear()
            _FBTOOL_DELETE_JOB.update(
                {"state": "running", "phase": "chuẩn bị", "total": 0,
                 "done": 0, "success": 0, "failed": 0, "error": None,
                 "backup_file": None, "failed_file": None,
                 "page_id": page_id})
        params = {"token": token, "page_id": page_id,
                  "cookies": data.get("cookies") or "",
                  "graph_version": data.get("graph_version") or "",
                  "limit": limit, "workers": workers}
        threading.Thread(target=_fbtool_delete_job, args=(params,),
                         daemon=True).start()
        db.add_log("info", "Công cụ FB: bắt đầu xóa bài "
                   f"(Page {page_id or 'tự chọn'}, {workers} luồng).")
        with _FBTOOL_DELETE_LOCK:
            job = dict(_FBTOOL_DELETE_JOB)
        return self._send_json({"ok": True, "job": job})

    def _fbtool_delete_status(self):
        with _FBTOOL_DELETE_LOCK:
            return self._send_json({"ok": True,
                                    "job": dict(_FBTOOL_DELETE_JOB)})

    def _fbtool_delete_stop(self):
        with _FBTOOL_DELETE_LOCK:
            if _FBTOOL_DELETE_JOB.get("state") != "running":
                raise ApiError("không có job xóa nào đang chạy")
        _FBTOOL_DELETE_STOP.set()
        return self._send_json({"ok": True})

    # -- muse2api (acc Muse viết chữ + làm ảnh) --
    def _muse2api_status(self):
        if muse2api_link is None:
            raise ApiError("thiếu file muse2api_link.py")
        return self._send_json({"ok": True, "muse2api": muse2api_link.status()})

    def _muse2api_start(self):
        """Lưu đường dẫn thư mục (nếu gửi kèm, riêng máy này) rồi bật
        muse2api nếu chưa chạy. Không chờ: giao diện tự hỏi lại."""
        data = self._read_json()
        if muse2api_link is None:
            raise ApiError("thiếu file muse2api_link.py")
        if "dir" in data:
            muse2api_link.save_dir(str(data.get("dir") or ""))
        err = muse2api_link.ensure_running(wait=0)
        return self._send_json({"ok": True, "start_error": err or "",
                                "muse2api": muse2api_link.status()})

    # -- Settings / misc --
    def _settings(self, method):
        if method == "GET":
            settings = db.get_all_settings()
            stored = db.get_stored_settings()
            if s3_sync is not None:
                cfg = s3_sync.load_config()
                settings["s3_enabled"] = "1" if cfg.get("enabled") else "0"
                for k in ("endpoint", "bucket", "access_key",
                          "secret_key", "region"):
                    settings["s3_" + k] = cfg.get(k) or ""
                    stored["s3_" + k] = cfg.get(k) or ""
            return self._send_json({"ok": True, "settings": settings,
                                    "stored": stored,
                                    "base_prompt": db.DEFAULTS["video_base_prompt"]})
        if method == "PUT":
            data = self._read_json()
            # Cấu hình S3 lưu riêng từng máy (file local), không vào DB.
            s3_data = {k: data.pop(k) for k in list(data)
                       if k in S3_SETTING_KEYS}
            if s3_data and s3_sync is not None:
                cfg = s3_sync.load_config()
                for k, v in s3_data.items():
                    cfg[k.replace("s3_", "")] = v
                cfg["enabled"] = s3_data.get("s3_enabled") == "1"
                s3_sync.save_config(cfg)
                if WORKER.sync is not None:
                    WORKER.sync.reload_config()
            self._require_leader()
            old_tz = get_us_tz()
            new_tz_name = str(data.get("us_tz") or "").strip()
            if new_tz_name:
                try:
                    ZoneInfo(new_tz_name)
                except (ZoneInfoNotFoundError, ValueError):
                    # chưa cài tzdata thì múi nào cũng không đọc được:
                    # chỉ chặn khi người dùng đổi sang múi khác
                    if new_tz_name != db.get_all_settings().get("us_tz"):
                        raise ApiError("không đọc được múi giờ "
                                       f"'{new_tz_name}' (cần gói tzdata)")
            if "wp_domains" in data:
                domains, dom_err = db.parse_wp_domains(data["wp_domains"])
                if dom_err:
                    raise ApiError("danh sách domain WordPress: " + dom_err)
                # Lưu dạng đã chuẩn hóa (id đầy đủ, khoảng trắng đã dọn).
                data["wp_domains"] = json.dumps(domains, ensure_ascii=False)
            # Ô để trống = chưa đặt: xóa khóa đã lưu để dùng mặc
            # định, thay vì ghi "" đè lên mặc định ("" trong DB
            # sẽ thắng DEFAULTS khi đọc gộp, làm hỏng cấu hình).
            # Chỉ áp dụng cho khóa có mặc định khác rỗng; khóa
            # mặc định rỗng (mật khẩu, khóa API...) vẫn ghi "".
            to_delete = [k for k in list(data)
                         if data[k] == "" and k in db.DEFAULTS
                         and db.DEFAULTS[k] != ""]
            for k in to_delete:
                del data[k]
            if to_delete:
                db.delete_settings(to_delete)
            for key in ("collage_width", "collage_height"):
                if key in data:
                    try:
                        val = int(data[key])
                    except (TypeError, ValueError):
                        raise ApiError("phân giải ảnh ghép phải là số nguyên")
                    if not 100 <= val <= 4000:
                        raise ApiError("phân giải ảnh ghép phải từ 100 đến 4000")
                    data[key] = str(val)
            if "add_grace_seconds" in data:
                try:
                    val = int(data["add_grace_seconds"])
                except (TypeError, ValueError):
                    raise ApiError("số giây chờ sau khi thêm bài phải là số nguyên")
                if not 0 <= val <= 3600:
                    raise ApiError("số giây chờ sau khi thêm bài phải từ 0 đến 3600")
                data["add_grace_seconds"] = str(val)
            if "composite_wait_seconds" in data:
                try:
                    val = int(data["composite_wait_seconds"])
                except (TypeError, ValueError):
                    raise ApiError("số giây chờ ảnh ghép phải là số nguyên")
                if not 0 <= val <= 3600:
                    raise ApiError("số giây chờ ảnh ghép phải từ 0 đến 3600")
                data["composite_wait_seconds"] = str(val)
            if "collage_layout" in data:
                if data["collage_layout"] not in (
                        "top-bottom", "left-right", "corner", "circle",
                        "single"):
                    raise ApiError("kiểu ghép ảnh không hợp lệ")
            if "collage_corner" in data:
                if data["collage_corner"] not in ("tl", "tr", "bl", "br"):
                    raise ApiError("góc hình vuông không hợp lệ")
            if "collage_font" in data:
                if data["collage_font"] not in (
                        "impact", "arial-black", "arial", "verdana",
                        "tahoma", "trebuchet", "georgia", "times",
                        "courier"):
                    raise ApiError("font chữ ảnh ghép không hợp lệ")
            if "collage_color" in data:
                if not re.fullmatch(r"#[0-9a-fA-F]{6}",
                                    str(data["collage_color"])):
                    raise ApiError("màu chữ ảnh ghép phải dạng #rrggbb")
            if "collage_divider_color" in data:
                if not re.fullmatch(r"#[0-9a-fA-F]{6}",
                                    str(data["collage_divider_color"])):
                    raise ApiError("màu vạch/viền ảnh ghép phải dạng #rrggbb")
            if "collage_stroke" in data:
                try:
                    val = int(data["collage_stroke"])
                except (TypeError, ValueError):
                    raise ApiError("độ dày viền chữ phải là số nguyên")
                if not 0 <= val <= 30:
                    raise ApiError("độ dày viền chữ phải từ 0 đến 30")
                data["collage_stroke"] = str(val)
            if "collage_divider_size" in data:
                try:
                    val = int(data["collage_divider_size"])
                except (TypeError, ValueError):
                    raise ApiError("cỡ vạch/viền phải là số nguyên")
                if not 0 <= val <= 50:
                    raise ApiError("cỡ vạch/viền phải từ 0 đến 50")
                data["collage_divider_size"] = str(val)
            if "collage_text" in data:
                if not isinstance(data["collage_text"], str):
                    raise ApiError("chữ trên ảnh phải là chuỗi")
                if len(data["collage_text"]) > 500:
                    raise ApiError("chữ trên ảnh tối đa 500 ký tự")
            for _k in ("manual_rewrite_prompt", "manual_rewrite_prompt_wp"):
                if _k in data:
                    if not isinstance(data[_k], str):
                        raise ApiError("prompt AI xào lại phải là chuỗi")
                    if len(data[_k]) > 4000:
                        raise ApiError("prompt AI xào lại tối đa 4000 ký tự")
            if "extra_text_default" in data:
                if not isinstance(data["extra_text_default"], str):
                    raise ApiError("nội dung chèn thêm mặc định phải là chuỗi")
                if len(data["extra_text_default"]) > 500:
                    raise ApiError("nội dung chèn thêm mặc định tối đa "
                                   "500 ký tự")
            if "story_max_words" in data:
                try:
                    val = int(data["story_max_words"])
                except (TypeError, ValueError):
                    raise ApiError("số từ tối đa của story phải là số nguyên")
                if not 1000 <= val <= 50000:
                    raise ApiError("số từ tối đa của story phải từ 1000 "
                                   "đến 50000")
                data["story_max_words"] = str(val)
            if "story_parts" in data:
                try:
                    val = int(data["story_parts"])
                except (TypeError, ValueError):
                    raise ApiError("số phần của story phải là số nguyên")
                if not 1 <= val <= 20:
                    raise ApiError("số phần của story phải từ 1 đến 20")
                data["story_parts"] = str(val)
            if "collage_text_size" in data:
                try:
                    val = int(data["collage_text_size"])
                except (TypeError, ValueError):
                    raise ApiError("cỡ chữ ảnh ghép phải là số nguyên")
                if not 0 <= val <= 500:
                    raise ApiError("cỡ chữ ảnh ghép phải từ 0 đến 500")
                data["collage_text_size"] = str(val)
            if "collage_letter_spacing" in data:
                try:
                    val = int(data["collage_letter_spacing"])
                except (TypeError, ValueError):
                    raise ApiError("giãn chữ phải là số nguyên")
                if not 0 <= val <= 100:
                    raise ApiError("giãn chữ phải từ 0 đến 100")
                data["collage_letter_spacing"] = str(val)
            if "collage_line_spacing" in data:
                try:
                    val = float(data["collage_line_spacing"])
                except (TypeError, ValueError):
                    raise ApiError("giãn dòng phải là số")
                if not 1.0 <= val <= 2.5:
                    raise ApiError("giãn dòng phải từ 1 đến 2.5")
                data["collage_line_spacing"] = str(val)
            if "collage_edit_mode" in data:
                if data["collage_edit_mode"] not in ("crop", "marquee"):
                    raise ApiError("chế độ ảnh ghép không hợp lệ")
            if "collage_marquee_shape" in data:
                if data["collage_marquee_shape"] not in ("rect", "ellipse"):
                    raise ApiError("hình chọn không hợp lệ")
            if "collage_blur_radius" in data:
                try:
                    val = int(data["collage_blur_radius"])
                except (TypeError, ValueError):
                    raise ApiError("bán kính mờ phải là số nguyên")
                if not 0 <= val <= 200:
                    raise ApiError("bán kính mờ phải từ 0 đến 200")
                data["collage_blur_radius"] = str(val)
            if "collage_fill_color" in data:
                if not re.fullmatch(r"#[0-9a-fA-F]{6}",
                                    str(data["collage_fill_color"])):
                    raise ApiError("màu tô/viền phải dạng #rrggbb")
            if "collage_stroke_width" in data:
                try:
                    val = int(data["collage_stroke_width"])
                except (TypeError, ValueError):
                    raise ApiError("độ dày viền vùng chọn phải là số nguyên")
                if not 1 <= val <= 100:
                    raise ApiError("độ dày viền vùng chọn phải từ 1 đến 100")
                data["collage_stroke_width"] = str(val)
            if "collage_stroke_location" in data:
                if data["collage_stroke_location"] not in (
                        "inside", "center", "outside"):
                    raise ApiError("vị trí viền vùng chọn không hợp lệ")
            bad = (webapp_extra.videos.check_settings(data) or webapp_extra.image_paid.check_settings(data)
                   or webapp_extra.planner.check_settings(data))
            if bad:
                raise ApiError(bad)
            db.set_settings(data)
            apply_settings()
            if any(k.startswith(("aigiare_", "video_")) for k in [*data, *to_delete]):
                webapp_extra.video_settings_changed()
            if "muse2api" in (data.get("ai_provider"), data.get("image_mode")):
                start_muse2api()
            if "us_tz" in data or "us_tz" in to_delete:
                new_tz = get_us_tz()
                if str(new_tz) != str(old_tz):
                    n = db.retime_slots(old_tz, new_tz)
                    db.add_log("info", f"Đổi múi giờ {old_tz} → {new_tz}: "
                                       f"ghi lại ngày/giờ của {n} bài "
                                       "(thời điểm đăng giữ nguyên).")
            db.add_log("info", "Đã lưu Cài đặt.")
            self._mark_dirty()
            return self._send_json({"ok": True})
        raise ApiError("method không hỗ trợ", status=405)

    def _test_wp(self):
        if ytw is None:
            raise ApiError("thiếu file yt_to_wp_story.py")
        apply_settings()
        # Body trống = kiểm tra cấu hình chung (như trước). Body có
        # site/user/... = kiểm tra đúng domain đó (nút Kiểm tra của
        # từng domain trong Cài đặt), không đụng tới cấu hình chung.
        data = self._read_json()
        wp_cfg = None
        if any(k in data for k in ("site", "user", "app_password",
                                   "proxy", "protocol")):
            wp_cfg = {"site": data.get("site", ""),
                      "user": data.get("user", ""),
                      "app_password": data.get("app_password", ""),
                      "proxy": data.get("proxy", ""),
                      "protocol": data.get("protocol", "http")}
        ok, info = ytw.wp_check_auth(wp_cfg)
        if not ok:
            return self._send_json({"ok": False, "error": info})
        return self._send_json({"ok": True, "user": info})


def start_muse2api():
    """Bật muse2api ở nền (chạy ẩn cùng tool). Không có thư mục muse2api
    thì bỏ qua."""
    if muse2api_link is None or not muse2api_link.find_dir():
        return

    def run():
        err = muse2api_link.ensure_running()
        if err:
            db.add_log("error", f"muse2api: {err}")

    threading.Thread(target=run, daemon=True).start()


_instance_lock = None          # giữ file mở = giữ khoá tới khi tool tắt


def _lock_instance():
    """Mỗi thư mục data chỉ cho 1 tool chạy: 2 tool cùng lúc là 2 worker
    cùng đăng bài, dễ đăng trùng. Trả về False nếu đã có tool đang giữ."""
    global _instance_lock
    os.makedirs(paths.DATA_DIR, exist_ok=True)
    f = open(paths.data_path("webapp.lock"), "a+b")
    try:
        f.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return False
    _instance_lock = f
    return True


def _open_running():
    """Tool đã chạy sẵn: chỉ mở lại trang của nó."""
    try:
        with open(paths.data_path("webapp.url"), encoding="ascii") as f:
            url = f.read().strip()
    except (OSError, UnicodeError):
        url = ""
    if not url.startswith("http://127.0.0.1:"):
        url = f"http://127.0.0.1:{PORT_START}"
    print(f"Tool đang chạy sẵn, chỉ mở lại trang: {url}")
    print("Muốn khởi động lại thì tắt cửa sổ đen đang chạy trước.")
    try:
        webbrowser.open(url)
    except Exception:
        pass


class Server(ThreadingHTTPServer):
    # Windows cho hai chương trình cùng mở một cổng khi bật cờ này, bản tool
    # mở sau sẽ hiện dữ liệu của bản mở trước.
    allow_reuse_address = os.name != "nt"


def main():
    if not _lock_instance():
        _open_running()
        return
    db.init_db()
    try:
        db.relocate_pasted_thumbs()
    except Exception as e:  # noqa: BLE001 - không chặn việc mở tool
        print("Không sửa được đường dẫn ảnh dán:", e)
    webapp_extra.init()
    worker_mod.recover_stuck_items()
    apply_settings()
    port = PORT_START
    server = None
    while port < PORT_START + 10:
        try:
            server = Server(("127.0.0.1", port), Handler)
            break
        except OSError:
            port += 1
    if server is None:
        print("Không mở được cổng 5350-5359 (đã có app khác dùng?).")
        raise SystemExit(1)
    url = f"http://127.0.0.1:{port}"
    try:
        with open(paths.data_path("webapp.url"), "w", encoding="ascii") as f:
            f.write(url)
    except OSError:
        pass
    print("=" * 60)
    print("AI Automation đã chạy.")
    print(f"Mở trình duyệt: {url}")
    print("Giữ cửa sổ này mở để worker chạy. Bấm Ctrl+C để tắt.")
    print("=" * 60)
    if muse2api_link is not None:
        try:
            for note in muse2api_link.migrate_data():
                print(note)
                db.add_log("info", note)
        except Exception as e:  # noqa: BLE001 - không chặn việc mở tool
            print("Không chuyển được dữ liệu muse2api:", e)
    start_muse2api()
    webapp_extra.start(url, lambda: WORKER.sync is None or WORKER.sync.write_allowed()[0], _refresh_stats)
    if db.get_all_settings().get("worker_autostart") == "1":
        ok, err = WORKER.start()
        print("Tự chạy worker:",
              "OK" if ok else f"không chạy được ({err})")
    try:
        webbrowser.open(url)
    except Exception:
        pass
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nĐã dừng.")
        raise SystemExit(0)


if __name__ == "__main__":
    main()
