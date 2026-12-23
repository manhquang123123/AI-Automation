"""Worker cho web app local: xử lý hàng đợi + comment tự động.

Tái dùng toàn bộ pipeline đã chạy tốt trong yt_to_wp_story.py và
fb_story_poster.py (transcript -> AI viết story -> WP -> hẹn giờ FB ->
comment câu tương tác khi bài lên -> comment link full story sau 3-7h).
Khác biệt duy nhất: đọc cấu hình/hàng đợi từ SQLite (webapp_db.py)
thay vì Google Sheet, và ghi tiến độ vào DB thay vì file state/Sheet.

3 luồng chạy song song:
  - luồng xử lý: làm từng bài pending (mỗi bài ~10 phút, làm tuần tự);
  - luồng comment: mỗi 60 giây kiểm tra bài nào tới lượt comment;
  - luồng đồng bộ: khi bật sync S3 (s3_sync.py) thì bầu leader bằng
    heartbeat — chỉ máy leader mới xử lý bài/comment, máy khác theo
    dõi và tiếp quản khi leader mất tín hiệu quá 10 phút.
"""

import contextlib
import io
import json
import os
import random
import re
import sys
import threading
import time
from datetime import datetime, timedelta

import ai_writer
import paths
import rewrite as rewrite_mod
import webapp_db as db

try:
    import yt_to_wp_story as ytw
    import fb_story_poster as poster
    _IMPORT_ERROR = None
except ImportError as e:
    ytw = poster = None
    _IMPORT_ERROR = str(e)

try:
    import s3_sync
except ImportError:
    s3_sync = None  # thiếu file s3_sync.py -> chạy 1 máy như cũ

try:
    import image_meta
except ImportError:
    image_meta = None  # thiếu file -> không đổi metadata ảnh

import page_language

try:
    import page_prompts
except ImportError:
    page_prompts = None  # thiếu file -> mọi Page dùng mặc định trong code

# Giờ đăng quá hạn trong khoảng này thì dời sang khung giờ trống gần
# nhất (do hàng đợi tắc) thay vì đăng ngay — đăng ngay thì nhiều bài
# dồn cùng 1 thời điểm. Quá hạn lâu hơn thì đánh lỗi để bạn xem lại
# thay vì đăng bừa (bấm Thử lại sẽ dời khung giờ rồi chạy lại).
SLOT_GRACE_SECONDS = 2 * 3600
# Facebook bắt bài hẹn giờ phải cách hiện tại tối thiểu 10 phút.
FB_MIN_SCHEDULE_SECONDS = 10 * 60
# Giãn cách tối thiểu giữa 2 bài thật trên Page (của tool hoặc đăng tay) —
# lên lịch bài mới né xa các mốc này, không chỉ né đúng khung đã chiếm.
MIN_POST_GAP_SECONDS = 3600
# Chỉ biết bài đăng tay trong khoảng này (khớp RECENT_FEED_DAYS ở webapp.py,
# do token chỉ lưu bài đã lấy được gần đây).
RECENT_POST_DAYS = 3
# Lỗi token khi kiểm tra comment chỉ ghi log 1 lần / 30 phút (khỏi spam).
TOKEN_ERR_LOG_INTERVAL = 30 * 60
# Số giây worker chờ sau khi bài được thêm rồi mới xử lý (Cài đặt
# add_grace_seconds, mặc định 10) — để kịp tick chế độ ảnh trước
# khi bài bị lấy đi. Đọc lúc chạy nên đổi Cài đặt là dùng ngay.
ADD_GRACE_SECONDS = 10
# Số giây tối đa chờ ảnh ghép cho bài đã tick ghép (Cài đặt
# composite_wait_seconds, mặc định 600): quá thời gian này thì
# bài bị đánh lỗi và worker chuyển sang bài sau. 0 = chờ vô hạn.
COMPOSITE_WAIT_SECONDS = 600


def apply_settings():
    """Đẩy cấu hình từ DB vào module pipeline (đọc lúc chạy nên đổi
    Cài đặt trên web là lần chạy sau dùng ngay, khỏi khởi động lại)."""
    global ADD_GRACE_SECONDS, COMPOSITE_WAIT_SECONDS
    s = db.get_all_settings()
    if image_meta is not None:
        image_meta.ENABLED = s.get("image_meta_on") == "1"
    try:
        ADD_GRACE_SECONDS = max(
            0, min(3600, int(s.get("add_grace_seconds") or 10)))
    except (TypeError, ValueError):
        ADD_GRACE_SECONDS = 10
    try:
        COMPOSITE_WAIT_SECONDS = max(
            0, min(3600, int(s.get("composite_wait_seconds") or 600)))
    except (TypeError, ValueError):
        COMPOSITE_WAIT_SECONDS = 600
    if ytw is None:
        return
    ytw.WP_SITE = s["wp_site"]
    ytw.WP_USER = s["wp_user"]
    ytw.WP_APP_PASSWORD = s["wp_app_password"]
    ytw.WP_STATUS = s["wp_status"]
    ytw.WP_PROXY = s["wp_proxy"]
    ytw.WP_PROXY_PROTOCOL = s["wp_proxy_protocol"]
    ytw.AI_PROVIDER = s["ai_provider"]
    ytw.SUB2API_API_KEY = s["sub2api_key"]
    ytw.SUB2API_BASE_URL = s["sub2api_base_url"]
    ytw.SUB2API_MODEL = s["sub2api_model"]
    ytw.GEMINI_API_KEY = s["gemini_key"]
    ytw.GEMINI_MODEL = s["gemini_model"].strip() or "gemini-3.5-flash-lite"
    ytw.OPENAI_API_KEY = s["openai_key"]
    ytw.OPENAI_MODEL = s["openai_model"].strip() or "gpt-5-mini"
    ytw.DEEPSEEK_API_KEY = s["deepseek_key"]
    ytw.DEEPSEEK_MODEL = s["deepseek_model"].strip() or "deepseek-chat"
    ytw.ANTHROPIC_API_KEY = s["anthropic_key"]
    ytw.ANTHROPIC_MODEL = s["anthropic_model"].strip() or "claude-sonnet-5-6"
    ytw.CUSTOM_API_KEY = s["custom_key"]
    ytw.CUSTOM_BASE_URL = s["custom_base_url"]
    ytw.CUSTOM_MODEL = s["custom_model"]
    ytw.MUSE_API_KEY = s["muse_api_key"]
    ytw.MUSE_SPARK_MODEL = s.get("muse_spark_model") or ""
    ytw.IMAGE_MODE = s["image_mode"]
    try:
        ytw.MAX_STORY_WORDS = max(
            1000, min(50000, int(s.get("story_max_words") or 20000)))
    except (TypeError, ValueError):
        ytw.MAX_STORY_WORDS = 20000
    try:
        ytw.STORY_PARTS = max(
            1, min(20, int(s.get("story_parts") or 6)))
    except (TypeError, ValueError):
        ytw.STORY_PARTS = 6
    if poster is not None:
        poster.FB_POST_PHOTO = s["fb_post_photo"] == "1"


def resolve_page_wp_config(page):
    """Cấu hình WordPress cho 1 Page: domain Page đã chọn, hoặc None (=
    cấu hình chung) khi Page chưa chọn domain. Trả về (wp_cfg | None,
    error). Lỗi khi Page đã chọn domain nhưng domain đó không còn
    trong danh sách (đã bị xóa) — bài đó phải dừng lại để bạn chọn
    lại, không được đăng nhầm sang domain khác."""
    domain_id = (page.get("wp_domain_id") or "").strip()
    if not domain_id:
        return None, None
    for d in db.get_wp_domains():
        if d["id"] == domain_id:
            return d, None
    return None, (f"domain WordPress đã chọn cho Page {page.get('name')} "
                  f"không còn trong danh sách domain (id: {domain_id}). "
                  f"Mở tab Page này, chọn lại Domain WordPress rồi thử lại.")


# ---------------- Duyệt bài ----------------

# telegram_bot gắn hàm vào đây: gọi với id bài vừa chuyển sang Chờ duyệt.
on_wait = None


def needs_approval(item, page):
    """Bài có phải dừng chờ duyệt trước khi đăng không? Bài tự tay soạn
    (không AI) coi như đã duyệt; bài đăng chung đi theo bài chính."""
    if item.get("approval") == "ok" or page.get("auto_approve"):
        return False
    if db.get_all_settings().get("approval_on") != "1":
        return False
    if item.get("manual") and not (item.get("ai_rewrite") or item.get("brief")
                                   or item.get("origin")):
        return False
    return group_primary_item(item) is None


def hold_for_approval(item_id, prefix, **fields):
    db.update_item(item_id, approval="wait", status=db.STATUS_PENDING,
                   error="", review_ok=1, **fields)
    db.add_log("info", f"{prefix} Đã làm xong, đang CHỜ DUYỆT.")
    if on_wait is not None:
        try:
            on_wait(item_id)
        except Exception as e:      # báo Telegram lỗi không được làm hỏng bài
            db.add_log("warn", f"{prefix} Chưa gửi được yêu cầu duyệt: {e}")


# Bật lên khi có bài vừa được duyệt, để vòng xử lý đang nghỉ làm ngay.
# Không bật lúc THÊM bài: bài được lưu qua nhiều bước, chưa đủ thì chưa làm.
WAKE = threading.Event()


def approve_item(item_id, by=""):
    """Duyệt bài. Trả về câu báo; không duyệt được thì ValueError."""
    item = db.get_item(item_id)
    if item is None:
        raise ValueError("không thấy bài (có thể đã bị xoá)")
    if item["approval"] != "wait" or item["status"] != db.STATUS_PENDING:
        raise ValueError("bài này không ở trạng thái chờ duyệt")
    note = ""
    now_ts = int(time.time())
    if (item.get("slot_date") and (item.get("slot_time") or "").lower() != "now"
            and (item.get("slot_ts") or 0) <= now_ts + FB_MIN_SCHEDULE_SECONDS):
        moved = move_to_next_free_slot(item, db.get_page(item["page_id"]), now_ts)
        if moved:
            note = f" Giờ cũ đã qua nên dời sang {moved[1]} ngày {moved[0]}."
    db.update_item(item_id, approval="ok", error="")
    WAKE.set()
    db.add_log("info", f"{item_label(item)} ĐÃ DUYỆT{' (' + by + ')' if by else ''}.{note}")
    return "Đã duyệt." + note


def reject_item(item_id, by=""):
    """Bỏ bài đang chờ duyệt: xoá khỏi lịch, bài WordPress nháp vào thùng rác."""
    item = db.get_item(item_id)
    if item is None:
        raise ValueError("không thấy bài (có thể đã bị xoá)")
    if item["approval"] != "wait" or item["status"] != db.STATUS_PENDING:
        raise ValueError("bài này không ở trạng thái chờ duyệt")
    note = ""
    if item.get("ready") == 1 and item.get("wp_post_id"):
        cfg, err = resolve_page_wp_config(db.get_page(item["page_id"]) or {})
        ok = False
        if not err:
            ok, err = ytw.wp_trash_post(item["wp_post_id"], cfg)
        note = (" Bài WordPress nháp đã vào thùng rác." if ok else
                f" Bài WordPress nháp chưa xoá được ({err}).")
    db.delete_item(item_id)
    db.add_log("info", f"{item_label(item)} KHÔNG DUYỆT, đã bỏ"
                       f"{' (' + by + ')' if by else ''}.{note}")
    return "Đã bỏ bài." + note


def group_primary_item(item):
    """Bài chính của nhóm đăng chung (None nếu bài thường / bài chính)."""
    gp = item.get("group_primary") or 0
    return db.get_item(gp) if gp else None


def group_wp_page(item, page):
    """Page dùng để truy cập WordPress của bài: bài phụ (đăng chung) dùng
    bài WP của bài chính nên phải dùng cấu hình WP của Page bài chính."""
    prim = group_primary_item(item)
    if prim and prim.get("wp_post_id") and prim["page_id"] != page["id"]:
        pp = db.get_page(prim["page_id"])
        if pp is not None:
            return pp
    return page


def inherit_from_primary(item):
    """Bài phụ lấy bài WP (+ nội dung đã AI xào, ảnh ghép) từ bài chính.
    Trả về item mới nhất."""
    prim = group_primary_item(item)
    if not prim or not (prim.get("wp_post_id") or prim.get("fb_only")):
        return item
    fields = {}
    if prim.get("fb_only"):
        # Không làm WP: chỉ cần lấy nội dung đã AI xào (1 lần) + ảnh ghép
        if (((prim.get("ai_rewrite") and prim.get("rewrite_done"))
                 or prim.get("brief"))
                and prim.get("status") in (db.STATUS_SCHEDULED, db.STATUS_DONE)
                and not item.get("rewrite_done")):
            fields.update(manual_caption=prim.get("manual_caption") or "",
                          part2_text=prim.get("part2_text") or "",
                          rewrite_done=1, review_ok=1)
    elif not item.get("wp_post_id"):
        fields.update(wp_post_id=prim["wp_post_id"], wp_link=prim["wp_link"],
                      wp_image_link=prim.get("wp_image_link") or "")
        if prim.get("video_title"):
            fields["video_title"] = prim["video_title"]
        if item.get("manual") and ((prim.get("ai_rewrite") and prim.get("rewrite_done"))
                                   or prim.get("brief")):
            fields.update(manual_caption=prim.get("manual_caption") or "",
                          part2_text=prim.get("part2_text") or "",
                          manual_article=db.get_item_manual_article(prim["id"]))
    if fields:
        db.update_item(item["id"], **fields)
    if prim.get("brief") and prim.get("make_photo") and db.get_item_push_image(item["id"]) is None:
        blob = db.get_item_push_image(prim["id"])
        if blob is not None:
            db.set_item_push_image(item["id"], blob)
            db.update_item(item["id"], make_photo=1, image_mode="wp",
                           push_wp_image=prim.get("push_wp_image") or 0)
    if (item.get("make_photo") and item.get("image_mode") == "composite"
            and db.get_item_composite(item["id"]) is None):
        blob = db.get_item_composite(prim["id"])
        if blob is not None:
            db.set_item_composite(item["id"], blob)
    return db.get_item(item["id"]) or item


def _wp_post_gone(item, page):
    """Bài WordPress còn không? Trả về True (đã xóa), False (còn),
    None (không kiểm tra được — lỗi mạng/site, để lần sau thử lại).
    Chỉ HTTP 404 mới kết luận đã xóa; lỗi khác thì không bỏ qua
    để khỏi mất comment oan."""
    wp_post_id = item.get("wp_post_id")
    if not wp_post_id:
        return False
    wp_cfg, err = resolve_page_wp_config(group_wp_page(item, page))
    if err:
        return None
    site = (wp_cfg or {}).get("site") or ytw.WP_SITE
    try:
        resp = ytw.wp_request(
            "GET", f"{ytw.wp_base(site)}/wp-json/wp/v2/posts/{wp_post_id}",
            wp_cfg=wp_cfg, timeout=30)
    except Exception:
        return None
    if resp is None:
        return None
    if resp.status_code == 404:
        return True
    if resp.status_code == 200:
        return False
    return None


def _ask_writer(prompt, json_mode=False):
    apply_settings()
    return ytw.call_ai(ytw.AI_PROVIDER, prompt, json_mode=json_mode)


def effective_page_prompts(page_db_id, translate=False):
    """Bộ prompt hiệu dụng cho 1 Page: mặc định trong code + ghi đè
    riêng của Page (nếu có). Trả về dict đủ 9 key (5 Story + 4 Tin
    tức) + key "outpaint" (prompt làm ảnh riêng của Page, None =
    dùng prompt chung) + "part2", "part2_reply" (chữ đầu comment PART 2 và
    câu trả lời dưới nó). Thiếu file page_prompts.py thì trả về mặc
    định. Page không phải tiếng Anh: prompt kèm lời dặn viết bằng tiếng
    của Page, comment có sẵn thì dùng bản dịch (translate: chưa có bản
    dịch thì nhờ AI dịch, có thể mất cả phút).
    Prompt được truyền theo tham số xuống pipeline (không sửa biến
    toàn cục) nên luồng xử lý và luồng comment không đụng nhau dù
    2 Page dùng prompt khác nhau."""
    if page_prompts is None:
        return {"outline": None, "part": None, "cut": None,
                "bait": poster.BAIT_COMMENTS if poster is not None else [],
                "link": poster.LINK_COMMENTS if poster is not None else [],
                "news_article": None, "news_caption_ai": None,
                "news_caption_rewrite": None,
                "news_link": (poster.NEWS_LINK_COMMENTS
                              if poster is not None else []),
                "outpaint": None, "part2": "PART 2", "part2_reply": PART2_REPLY_TEXT}
    overrides = db.get_page_prompts(page_db_id)
    eff = page_prompts.effective_prompts(overrides)
    eff["outpaint"] = page_prompts.effective_outpaint_prompt(overrides)
    eff.update(part2="PART 2", part2_reply=PART2_REPLY_TEXT)
    return page_language.apply(eff, overrides, (db.get_page(page_db_id) or {}).get("language"),
                               (lambda p: _ask_writer(p, json_mode=True)) if translate else None)


def get_us_tz():
    s = db.get_all_settings()
    name = s.get("us_tz") or "America/New_York"
    if poster is not None:
        return poster.get_tz(name)
    from zoneinfo import ZoneInfo
    try:
        return ZoneInfo(name)
    except Exception:
        from datetime import timezone, timedelta
        return timezone(timedelta(hours=-5))


US_ZONES = ("America/New_York", "America/Chicago", "America/Denver", "America/Los_Angeles")


def tz_name(page=None):
    """Tên múi giờ lên lịch: riêng của Page, không có thì theo Cài đặt."""
    return (page or {}).get("tz") or db.get_all_settings().get("us_tz") or "America/New_York"


def page_tz(page):
    name = (page or {}).get("tz")
    return poster.get_tz(name) if name and poster is not None else get_us_tz()


def tz_label(page=None):
    name = tz_name(page)
    return "giờ Mỹ" if name in US_ZONES else "giờ " + name.split("/")[-1].replace("_", " ")


def us_now():
    """Giờ Mỹ hiện tại (để giao diện mặc định đúng ngày/giờ Mỹ)."""
    now = datetime.now(get_us_tz())
    return {"date": now.strftime("%Y-%m-%d"),
            "time": now.strftime("%H:%M"),
            "tz": db.get_all_settings().get("us_tz") or "America/New_York",
            # giao diện dựa vào cờ này để biết tool đang chạy có tự ghi lại
            # ngày giờ bài cũ khi đổi múi giờ
            "retime": True}


# Khung giờ mặc định — khớp DEFAULT_PRESET trong index.html và
# DEFAULT của cột pages.slot_preset.
DEFAULT_SLOT_PRESET = ["08:00", "10:00", "12:00", "14:00",
                       "16:00", "18:00", "20:00", "22:00"]


def parse_preset(s):
    """Chuỗi preset của Page -> [HH:MM] đã chuẩn hóa, tăng dần, không
    trùng. Giống parsePreset() trong index.html (tách dấu phẩy, chỉ
    giữ dạng giờ), thêm kiểm tra khoảng giờ/phút. Rỗng hoặc không có
    giờ hợp lệ -> preset mặc định."""
    out = set()
    for part in str(s or "").split(","):
        part = part.strip()
        m = re.fullmatch(r"(\d{1,2}):(\d{2})", part)
        if not m:
            continue
        h, mi = int(m.group(1)), int(m.group(2))
        if 0 <= h <= 23 and 0 <= mi <= 59:
            out.add(f"{h:02d}:{mi:02d}")
    if not out:
        return list(DEFAULT_SLOT_PRESET)
    return sorted(out)


def find_next_free_slot(preset_times, occupied, now_dt, earliest_dt=None,
                        busy_ts=None, min_gap=0):
    """Khung giờ trống tiếp theo: cặp (slot_date, slot_time) đầu tiên
    sau earliest_dt (mặc định = now_dt, giờ Mỹ) mà không có trong
    occupied, và cách mọi mốc trong busy_ts (bài thật đã có — của tool
    hoặc đăng tay) tối thiểu min_gap giây. Quét từng ngày theo thứ tự
    preset; hết ngày thì sang ngày sau."""
    if not preset_times:
        return None
    floor = earliest_dt or now_dt
    start_date = now_dt.date()
    busy_ts = busy_ts or []
    for day_off in range(366):
        day = start_date + timedelta(days=day_off)
        date_s = day.isoformat()
        for t in preset_times:
            h, mi = int(t[:2]), int(t[3:5])
            cand = datetime(day.year, day.month, day.day, h, mi,
                            tzinfo=now_dt.tzinfo)
            if cand <= floor:
                continue
            if (date_s, t) in occupied:
                continue
            if min_gap and any(abs(cand.timestamp() - bt) < min_gap
                               for bt in busy_ts):
                continue
            return (date_s, t)
    return None


def move_to_next_free_slot(item, page, now_ts):
    """Dời bài sang khung giờ trống tiếp theo trong preset của Page,
    tính jitter mới như lúc thêm bài, lưu luôn slot mới vào DB.
    Khung mới phải đủ xa (tối thiểu 10 phút hẹn giờ + jitter) để sau
    khi trừ jitter giờ đăng vẫn còn trong tương lai — bài được hẹn
    giờ thật thay vì đăng ngay. Trả về (slot_date, slot_time,
    slot_ts) mới, hoặc None nếu không tìm được khung nào."""
    tz = page_tz(page)
    now_dt = datetime.fromtimestamp(now_ts, tz=tz)
    j = db.jitter_minutes()
    earliest = now_dt + timedelta(seconds=FB_MIN_SCHEDULE_SECONDS + j * 60)
    preset = parse_preset((page or {}).get("slot_preset"))
    occupied = db.list_slot_pairs(item["page_id"], exclude_id=item["id"])
    since_ts = now_ts - RECENT_POST_DAYS * 86400
    busy_ts = db.recent_post_timestamps(item["page_id"], since_ts)
    found = find_next_free_slot(preset, occupied, now_dt, earliest,
                                busy_ts, MIN_POST_GAP_SECONDS)
    if found is None:
        return None
    new_date, new_time = found
    marker = int(datetime.strptime(
        f"{new_date} {new_time}", "%Y-%m-%d %H:%M").replace(
            tzinfo=tz).timestamp())
    slot_ts = marker + (random.randint(-j * 60, j * 60) if j > 0 else 0)
    db.update_item(item["id"], slot_date=new_date, slot_time=new_time,
                   slot_ts=slot_ts)
    return (new_date, new_time, slot_ts)


LABEL_TITLE_MAX = 50


def item_label(item, page_name=None):
    """Nhãn bài trong nhật ký: [#id · tên Page · tên bài…]. Tên bài = tiêu
    đề bài (bài tuỳ chỉnh thì tiêu đề tự đặt), dài quá thì cắt + '…';
    chưa có tiêu đề thì dùng mã video."""
    name = page_name or item.get("page_name")
    if not name:
        try:
            pg = db.get_page(item["page_id"])
            name = pg["name"] if pg else ""
        except Exception:
            name = ""
    title = " ".join((item.get("video_title") or "").split())
    if not title:
        title = item.get("video_id") or ""
    if len(title) > LABEL_TITLE_MAX:
        title = title[:LABEL_TITLE_MAX].rstrip() + "…"
    parts = [f"#{item['id']}"]
    if name:
        parts.append(name)
    if title:
        parts.append(title)
    return "[" + " · ".join(parts) + "]"


def recover_stuck_items():
    """Bài kẹt ở 'processing' (tool tắt ngang lúc đang làm) -> về
    pending để làm lại. ensure_wp_post tự dùng lại bài WP đã tạo
    (qua wp_post_id) nên không viết lại story."""
    items = db.list_queue(status=db.STATUS_PROCESSING)
    for it in items:
        db.update_item(it["id"], status=db.STATUS_PENDING)
        db.add_log("warn", f"{item_label(it)} Bài kẹt ở trạng thái đang làm "
                           f"(tool tắt ngang) — đưa về chờ để làm lại.")
    return len(items)


class _LogCapture(io.TextIOBase):
    """Chặn print() của pipeline (chỉ trong worker thread) để ghi vào
    DB log, vừa hiện trên giao diện vừa giữ nguyên stdout cho luồng khác."""

    def __init__(self, worker_ident, on_line=None):
        self._ident = worker_ident
        self._buf = ""
        self._real = sys.stdout
        self._on_line = on_line   # gọi với mỗi dòng log (để lấy "bước đang làm")

    def write(self, s):
        if threading.get_ident() != self._ident:
            return self._real.write(s)
        self._buf += s
        while "\n" in self._buf:
            line, self._buf = self._buf.split("\n", 1)
            line = line.strip()
            if line:
                db.add_log("info", line)
                if self._on_line:
                    try:
                        self._on_line(line)
                    except Exception:
                        pass
        return len(s)

    def flush(self):
        if self._buf.strip():
            db.add_log("info", self._buf.strip())
            self._buf = ""


def resolve_image_override(item):
    """Ảnh ghép thủ công của bài, nếu bài đăng ảnh (make_photo) và đã
    chọn chế độ 'composite'. Trả về (bytes | None, lỗi | None): lỗi
    khi đã chọn ghép nhưng chưa lưu ảnh ghép — bài phải dừng với
    thông báo rõ ràng thay vì âm thầm đăng ảnh AI."""
    if not item.get("make_photo"):
        return None, None
    if item.get("image_mode") != "composite":
        return None, None
    blob = db.get_item_composite(item["id"])
    if blob is None:
        return None, ("Đã chọn 'Làm ảnh ghép' nhưng bài này chưa có ảnh "
                      "ghép — mở trình ghép ảnh, tạo và lưu ảnh ghép rồi "
                      "chạy lại bài.")
    return blob, None


def item_wait_reason(item, now_ts, grace_seconds, has_composite):
    """Lý do worker phải chờ bài này thay vì xử lý ngay (None = làm
    được): 'grace' = bài mới thêm chưa đủ N giây (để kịp tick chế
    độ ảnh); 'composite' = bài tick 'Làm ảnh ghép' nhưng chưa lưu
    ảnh ghép. Chỉ xét bài sớm nhất trong hàng đợi — các bài sau
    không được nhảy qua bài đang chờ."""
    if grace_seconds > 0:
        created = item.get("created_at") or 0
        if created and now_ts < created + grace_seconds:
            return "grace"
    if (item.get("make_photo") and item.get("image_mode") == "composite"
            and not has_composite):
        return "composite"
    return None


def composite_wait_expired(wait_started, now_ts, timeout_seconds):
    """Hết thời gian chờ ảnh ghép chưa? timeout <= 0 = chờ vô hạn
    (không bao giờ hết). wait_started None = chưa bắt đầu chờ."""
    if not timeout_seconds or timeout_seconds <= 0:
        return False
    if not wait_started:
        return False
    return now_ts - wait_started >= timeout_seconds


def append_extra_text(post_text, append_extra, extra_text):
    """Chèn dòng nội dung thêm vào cuối bài FB khi bài được tick.

    Không tick hoặc nội dung trống thì giữ nguyên bài đăng.
    Dòng chèn cách phần trên đúng 1 dòng trống."""
    if not append_extra:
        return post_text
    extra = (extra_text or "").strip()
    if not extra:
        return post_text
    return post_text.rstrip() + "\n\n" + extra


def load_wp_fallback_image(page):
    """Ảnh WP thay thế của Page (chỉ khi tick bật + file còn). Trả về
    (bytes, filename, mime) hoặc None. Chỉ dùng cho ảnh WP khi bài
    KHÔNG làm ảnh."""
    if not page.get("wp_fallback_on"):
        return None
    name = os.path.basename(page.get("wp_fallback_file") or "")
    if not name:
        return None
    path = os.path.join(paths.WP_IMAGE_DIR, name)
    try:
        with open(path, "rb") as f:
            blob = f.read()
    except OSError:
        return None
    mime = {".png": "image/png", ".webp": "image/webp"}.get(
        os.path.splitext(name)[1].lower(), "image/jpeg")
    return blob, name, mime


def load_video_assets(item):
    """Bài đăng video: (đường dẫn video, thumb (bytes, tên, mime) | None,
    lỗi | None). Không phải bài video -> (None, thumb | None, None): bài
    Youtube có thể chọn ảnh riêng thay thumb YTB dù không có video."""
    vpath = (item.get("video_file") or "").strip()
    tpath = (item.get("video_thumb") or "").strip()
    if not vpath and not tpath:
        return None, None, None
    # Chỉ lưu ĐƯỜNG DẪN file gốc trên máy (không copy vào thư mục tool,
    # không xoá file gốc).
    if vpath and not os.path.isfile(vpath):
        return None, None, (f"Không thấy file video '{vpath}' trên máy này "
                            f"(đã di chuyển/xoá, hoặc bài thêm từ máy khác — "
                            f"đường dẫn video không đồng bộ qua S3). "
                            f"Xoá bài rồi thêm lại.")
    thumb = None
    if tpath:
        try:
            with open(tpath, "rb") as f:
                blob = f.read()
        except OSError:
            return None, None, f"Không đọc được ảnh thumb '{tpath}'."
        mime = {".png": "image/png", ".webp": "image/webp"}.get(
            os.path.splitext(tpath)[1].lower(), "image/jpeg")
        thumb = (blob, os.path.basename(tpath), mime)
    return vpath or None, thumb, None


REVIEW_SECONDS = 300  # bài AI xào lại: chờ người xem trước tối đa 5 phút
PART2_DELAY_SECONDS = 30   # PART 2 sau khi bài lên; link trả lời sau comment link chính
PART2_REPLY_TEXT = "Full Rest of Story ❤️🔽 {link}"


def clean_multiline(text):
    """Giữ NGUYÊN cách xuống dòng + dòng trống người dùng đã dán (vd PART 2
    chia từng dòng); chỉ chuẩn hoá \\r\\n -> \\n, bỏ khoảng trắng thừa cuối
    dòng và dòng trống ở 2 đầu."""
    t = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
    return "\n".join(line.rstrip() for line in t.split("\n")).strip()


def build_part2_text(part2, append, extra):
    """Comment "PART 2:" + (nếu Page tick) câu kêu gọi ở cuối. PART 2 nhiều
    dòng thì câu cuối xuống dòng riêng, 1 dòng thì nối cùng dòng như cũ."""
    if not append:
        return part2
    extra = (extra or "").strip()
    if not extra:
        return part2
    return part2.rstrip() + ("\n" if "\n" in part2 else " ") + extra


def should_delete_item(err):
    """Lỗi nào thì XÓA BÀI khỏi hàng đợi thay vì đánh lỗi: phần story
    viết không đủ dài, hoặc lấy transcript hết 3 lần vẫn thất bại.
    Các lỗi khác (API, token, WP...) vẫn đánh lỗi để xem lại/thử lại."""
    return err.startswith("XÓA BÀI:") or err.startswith("LỖI transcript:")


AI_PROBE_SECONDS = 180   # máy chủ AI hỏng: bao lâu hỏi thăm lại 1 lần
AI_DOWN_MAX_BOUNCE = 2   # 1 bài được đưa về chờ vì máy chủ AI hỏng tối đa mấy lần


def item_needs_ai(item):
    """Bài còn phải gọi AI viết chữ không? Theo đúng thứ tự trong process_item."""
    if item.get("manual") and item.get("ai_rewrite") and not item.get("rewrite_done"):
        return True
    if item.get("brief") and item.get("brief_done") != 2:
        return True
    if item.get("manual") or item.get("fb_only"):
        return False
    return not (item.get("ready") and (item.get("fb_caption") or "").strip())


class Worker:
    def __init__(self):
        self._threads = []
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._current = None  # {"id","video_id","page_name"} đang xử lý
        self._waiting = None  # {"id","video_id","reason"} đang chờ (grace/composite)
        self._waited_key = None  # (item_id, reason) đã ghi log chờ
        self._wait_started = None  # timestamp bắt đầu lượt chờ hiện tại
        self._token_err_logged = {}  # page_db_id -> timestamp log lỗi token
        self._ai_down = None  # {"msg","since","next","sig"} khi máy chủ AI hỏng
        self._ai_bounce = {}  # item_id -> số lần đưa về chờ vì máy chủ AI hỏng
        self._last_prune = 0  # timestamp lần dọn bài xong cũ gần nhất
        self.sync = s3_sync.SyncManager() if s3_sync is not None else None
        if self.sync is not None:
            self.sync.current_item_fn = self.current_item

    @property
    def running(self):
        return any(t.is_alive() for t in self._threads)

    @property
    def stopping(self):
        return self._stop.is_set() and self.running

    def current_item(self):
        with self._lock:
            return dict(self._current) if self._current else None

    def status(self):
        with self._lock:
            current = self._current
            waiting = self._waiting
            down = self._ai_down
        sync = (self.sync.status() if self.sync is not None else
                {"enabled": False, "role": "off", "configured": False})
        return {"running": self.running, "stopping": self.stopping,
                "current": current, "waiting": waiting,
                "ai_down": {"msg": down["msg"], "since": int(down["since"])} if down else None,
                "import_error": _IMPORT_ERROR, "sync": sync}

    def _sync_on(self):
        return self.sync is not None and self.sync.enabled()

    def _may_process(self):
        """Được xử lý bài/comment không? Sync tắt -> được. Sync bật ->
        chỉ máy leader mới được (máy khác theo dõi, không làm trùng).
        Leader đang chờ chuyển worker sang máy khác thì cũng không
        bắt bài mới nữa — bài đang làm dở chạy nốt rồi nhả quyền."""
        if not self._sync_on():
            return True
        if self.sync.handover_pending:
            return False
        return self.sync.is_leader()

    def _sync_push(self):
        """Đẩy DB lên S3 ngay (khi là leader) — gọi sau khi xong 1 bài /
        xong 1 lượt comment để máy khác không làm trùng. Lỗi thì đánh
        dấu dirty để luồng sync thử lại."""
        if self.sync is None or not self.sync.is_leader():
            return
        ok, _err = self.sync.upload_all()
        if not ok:
            self.sync.mark_dirty()

    def start(self):
        if self.running:
            return False, "worker đang chạy rồi"
        if ytw is None or poster is None or poster.ytw is None:
            return False, ("thiếu file pipeline: "
                           + (_IMPORT_ERROR or "yt_to_wp_story.py")
                           + " — copy đủ file vào cùng thư mục rồi thử lại")
        if self.sync is not None:
            self.sync.reload_config()
            self.sync.role_ready.clear()
        self._stop.clear()
        self._ai_down, self._ai_bounce = None, {}
        self._threads = [
            threading.Thread(target=self._process_loop, daemon=True,
                             name="worker-process"),
            threading.Thread(target=self._comment_loop, daemon=True,
                             name="worker-comments"),
            threading.Thread(target=self._sync_loop, daemon=True,
                             name="worker-sync"),
        ]
        for t in self._threads:
            t.start()
        db.add_log("info", "Worker đã chạy.")
        return True, None

    def stop(self):
        if not self.running:
            return False, "worker không chạy"
        self._stop.set()
        WAKE.set()
        db.add_log("info", "Đang dừng worker (bài đang làm sẽ chạy nốt "
                           "tới khi xong rồi mới dừng hẳn)...")
        return True, None

    def _set_current(self, current):
        with self._lock:
            self._current = current

    _STAGE_RE = re.compile(
        r"^(Đang |Tiếp tục|Dùng lại|Phần \d|Teaser|Bài WP|Transcript|Tiêu đề|Dàn ý|Độ dài)")

    def _set_stage(self, line):
        """Ghi 'bước đang làm' (vd 'Đang viết phần 3/6: ...') vào bài hiện
        tại để giao diện hiện tiến độ thay vì chỉ 'đang làm'."""
        if not self._STAGE_RE.match(line):
            return
        with self._lock:
            if self._current is not None:
                self._current["stage"] = line[:100]

    def _note_waiting(self, item, reason):
        """Ghi nhận worker đang chờ bài này (để hiện ở header + ghi
        log 1 lần cho mỗi lượt chờ, khỏi spam mỗi vòng lặp)."""
        key = (item["id"], reason)
        with self._lock:
            changed = self._waited_key != key
            self._waited_key = key
            self._waiting = {"id": item["id"],
                             "video_id": item["video_id"],
                             "reason": reason}
            if changed:
                # Lượt chờ mới (bài khác hoặc đổi lý do) thì đồng
                # hồ chờ ảnh ghép chạy lại từ đầu.
                self._wait_started = time.time()
        if changed:
            if reason == "grace":
                db.add_log("info", f"{item_label(item)} Bài mới thêm — chờ "
                                   f"{ADD_GRACE_SECONDS} giây rồi mới xử lý "
                                   f"(để kịp tick chế độ ảnh).")
            elif COMPOSITE_WAIT_SECONDS > 0:
                db.add_log("info", f"{item_label(item)} Đang chờ ảnh ghép — "
                                   f"lưu ảnh ghép rồi worker sẽ làm tiếp; "
                                   f"quá {COMPOSITE_WAIT_SECONDS} giây thì "
                                   f"tự chuyển sang bài sau.")
            else:
                db.add_log("info", f"{item_label(item)} Đang chờ ảnh ghép — "
                                   f"lưu ảnh ghép rồi worker sẽ làm tiếp; "
                                   f"các bài sau đợi theo thứ tự.")

    def _clear_waiting(self):
        with self._lock:
            self._waited_key = None
            self._waiting = None
            self._wait_started = None

    def _sleep(self, seconds):
        self._stop.wait(seconds)

    def _idle(self, seconds):
        """Nghỉ giữa 2 lượt xem hàng đợi: có bài vừa duyệt thì dậy ngay."""
        if not self._stop.is_set():
            WAKE.wait(seconds)

    # ---------------- Máy chủ AI hỏng: tạm dừng các bài cần AI ----------------

    def _pause_for_ai(self, item_id, msg, prefix):
        """Đưa bài về chờ và tạm dừng các bài cần AI. Trả về False nếu bài này
        đã bị nhiều lần dù máy chủ vẫn trả lời câu hỏi thăm: lỗi ở riêng bài,
        phải đánh lỗi để không chặn cả hàng chờ."""
        n = self._ai_bounce.get(item_id, 0)
        if n >= AI_DOWN_MAX_BOUNCE:
            self._ai_bounce.pop(item_id, None)
            return False
        self._ai_bounce[item_id] = n + 1
        now = time.time()
        with self._lock:
            self._ai_down = {"msg": msg, "since": now, "next": now + AI_PROBE_SECONDS,
                             "sig": ytw.ai_signature()}
        db.update_item(item_id, status=db.STATUS_PENDING, error="")
        db.add_log("warn", f"{prefix} {msg}. Đã đưa bài về chờ và tạm dừng các bài cần AI, "
                           f"cứ {AI_PROBE_SECONDS // 60} phút kiểm tra lại, có AI là tự chạy tiếp.")
        return True

    def _ai_paused(self):
        """True khi máy chủ AI vẫn hỏng. Đổi nơi viết bài trong Cài đặt thì
        chạy lại ngay."""
        down = self._ai_down
        if down is None:
            return False
        if down["sig"] != ytw.ai_signature():
            why = "Đã đổi nơi viết bài"
        elif time.time() < down["next"]:
            return True
        else:
            msg = ytw.probe_ai(ytw.AI_PROVIDER)
            if msg:
                with self._lock:
                    self._ai_down = dict(down, msg=msg, next=time.time() + AI_PROBE_SECONDS)
                self._move_overdue_while_paused()
                return True
            why = "Máy chủ AI đã chạy lại"
        with self._lock:
            self._ai_down = None
        db.add_log("info", f"{why}, tiếp tục làm các bài đang chờ.")
        return False

    def _move_overdue_while_paused(self):
        """Bài tới giờ đăng khi đang tạm dừng thì dời sang khung trống kế tiếp,
        không để quá 2 tiếng rồi bị đánh lỗi."""
        now_ts = int(time.time())
        for it in db.list_queue(status=db.STATUS_PENDING):
            if it.get("approval") == "wait" or not item_needs_ai(it):
                continue
            page = db.get_page(it["page_id"])
            if page is None:
                continue
            _it, moved = self._move_overdue_if_needed(it, page, now_ts)
            if moved is not None:
                db.add_log("warn", f"{item_label(it)} tới giờ đăng mà máy chủ AI đang lỗi, "
                                   f"dời sang mốc {moved[1]} {moved[0]}.")

    @staticmethod
    def _next_without_ai():
        """Bài chờ sớm nhất không cần AI (vẫn làm được khi máy chủ AI hỏng)."""
        skip = set()
        while True:
            item = db.next_pending(exclude=skip)
            if item is None or not item_needs_ai(item):
                return item
            skip.add(item["id"])

    # ---------------- Vòng xử lý hàng đợi ----------------

    def _process_loop(self):
        # Sync bật: chờ luồng sync xác định role rồi mới đụng vào hàng
        # đợi — follower mà reset bài kẹt thì sẽ phá bài leader đang làm.
        if self._sync_on():
            self.sync.role_ready.wait(timeout=60)
        if self._may_process():
            try:
                recover_stuck_items()
            except Exception as e:
                # Vd DB vừa được khôi phục từ snapshot cũ thiếu cột: bổ sung
                # cột rồi thử lại; tuyệt đối không để luồng xử lý chết.
                db.add_log("warn", f"Dọn bài kẹt lỗi ({e}) — cập nhật cấu trúc DB, thử lại.")
                try:
                    db.init_db()
                    recover_stuck_items()
                except Exception as e2:
                    db.add_log("warn", f"Dọn bài kẹt vẫn lỗi: {e2}")
        while not self._stop.is_set():
            try:
                if not self._may_process():
                    # Theo dõi / không nối được S3: đứng yên, không làm.
                    self._sleep(30)
                    continue
                apply_settings()
                self._maybe_prune()
                WAKE.clear()        # trước khi đọc, để không lỡ bài duyệt sau đó
                item = self._next_without_ai() if self._ai_paused() else db.next_pending()
                if item is None:
                    self._clear_waiting()
                    self._idle(30)
                    continue
                page = db.get_page(item["page_id"])
                if page is None:
                    db.update_item(item["id"], status=db.STATUS_ERROR,
                                   error="Page đã bị xóa")
                    self._sync_push()
                    continue
                # Chờ bài mới thêm đủ N giây (để kịp tick chế độ
                # ảnh) và chờ ảnh ghép nếu bài tick ghép. Chỉ xét
                # bài sớm nhất — các bài sau không nhảy qua.
                has_composite = True
                if (item.get("make_photo")
                        and item.get("image_mode") == "composite"):
                    if item.get("group_primary"):
                        item = inherit_from_primary(item)
                    has_composite = (db.get_item_composite(item["id"])
                                     is not None)
                reason = item_wait_reason(item, time.time(),
                                          ADD_GRACE_SECONDS, has_composite)
                if reason:
                    self._note_waiting(item, reason)
                    if reason == "grace":
                        remaining = ((item.get("created_at") or 0)
                                     + ADD_GRACE_SECONDS - time.time())
                        self._sleep(max(1, min(remaining, 30)))
                    elif composite_wait_expired(
                            self._wait_started, time.time(),
                            COMPOSITE_WAIT_SECONDS):
                        # Quá thời gian chờ ảnh ghép: đánh lỗi rõ
                        # ràng rồi làm bài sau — không để 1 bài bị
                        # treo kẹt cả hàng đợi. Làm ảnh ghép xong
                        # bấm Thử lại là bài chạy tiếp.
                        db.update_item(item["id"], status=db.STATUS_ERROR,
                                       error=(f"Đã chờ ảnh ghép quá "
                                              f"{COMPOSITE_WAIT_SECONDS} giây "
                                              f"mà chưa có ảnh ghép — làm và "
                                              f"lưu ảnh ghép rồi bấm Thử lại."))
                        db.add_log("error", f"{item_label(item)} Hết thời gian "
                                            f"chờ ảnh ghép "
                                            f"({COMPOSITE_WAIT_SECONDS}s) — "
                                            f"chuyển sang bài sau.")
                        self._clear_waiting()
                        self._sync_push()
                    else:
                        self._sleep(10)
                    continue
                self._clear_waiting()
                self._set_current({"id": item["id"],
                                   "video_id": item["video_id"],
                                   "page_name": page["name"],
                                   "video_title": item.get("video_title") or "",
                                   "stage": "Bắt đầu...",
                                   "started": int(time.time())})
                try:
                    self.process_item(item, page)
                except Exception as e:
                    db.update_item(item["id"], status=db.STATUS_ERROR,
                                   error=f"Lỗi không ngờ: {e}")
                    db.add_log("error", f"{item_label(item)} Lỗi không ngờ: {e}")
                finally:
                    self._set_current(None)
                    # Xong 1 bài là đẩy DB lên S3 ngay để máy khác
                    # không làm trùng bài này nếu máy này tắt ngang.
                    self._sync_push()
                if poster is not None and poster.POST_DELAY > 0:
                    self._sleep(poster.POST_DELAY)
            except Exception as e:
                db.add_log("error", f"Lỗi vòng xử lý: {e}")
                self._sleep(30)
        db.add_log("info", "Luồng xử lý đã dừng.")

    def _maybe_prune(self):
        """Dọn bài đã xong quá 7 ngày, tối đa 1 lần/ngày (chỉ leader
        chạy tới đây nên follower không tự dọn DB của mình — DB dọn
        xong sẽ đồng bộ sang máy khác qua _sync_push)."""
        if time.time() - self._last_prune < 86400:
            return
        self._last_prune = time.time()
        try:
            n = db.prune_old_items(days=7)
        except Exception as e:
            db.add_log("error", f"Lỗi dọn bài cũ: {e}")
            return
        if n:
            db.add_log("info", f"Đã dọn {n} bài xong quá 7 ngày.")
            self._sync_push()
        try:
            k = paths.prune_pasted(in_use=db.thumb_path_in_use)
            if k:
                db.add_log("info", f"Đã dọn {k} ảnh dán quá 7 ngày.")
        except Exception as e:
            db.add_log("error", f"Lỗi dọn ảnh dán: {e}")
        try:
            k = ytw.prune_checkpoints()
            if k:
                db.add_log("info", f"Đã dọn {k} file checkpoint cũ.")
        except Exception as e:
            db.add_log("error", f"Lỗi dọn checkpoint: {e}")

    # ---------------- Vòng comment ----------------

    def _comment_loop(self):
        while not self._stop.is_set():
            try:
                if self._may_process():
                    apply_settings()
                    if self.comment_check():
                        self._sync_push()
            except Exception as e:
                db.add_log("error", f"Lỗi vòng comment: {e}")
            self._sleep(60)
        db.add_log("info", "Luồng comment đã dừng.")

    # ---------------- Vòng đồng bộ đa máy ----------------

    def _sync_loop(self):
        if self.sync is None:
            return
        while not self._stop.is_set():
            try:
                self.sync.tick(self._stop)
            except Exception as e:
                db.add_log("error", f"Lỗi vòng đồng bộ: {e}")
            self._stop.wait(s3_sync.SYNC_TICK)
        self._release_leadership()
        db.add_log("info", "Luồng đồng bộ đã dừng.")

    def _release_leadership(self):
        """Nhả quyền leader khi dừng worker: chờ bài đang làm chạy nốt
        (tối đa 20 phút) rồi mới đẩy DB lần cuối + ghi heartbeat
        'stopped' — máy khác tiếp quản ngay, khỏi đợi 10 phút."""
        if self.sync is None or not self.sync.is_leader():
            return
        me = threading.current_thread()
        deadline = time.time() + 20 * 60
        for t in list(self._threads):
            if t is me or not t.is_alive():
                continue
            remaining = deadline - time.time()
            if remaining <= 0:
                break
            t.join(timeout=remaining)
        self.sync.release()

    # ---------------- Xử lý 1 bài ----------------

    def _stage(self, text):
        with self._lock:
            if self._current is not None:
                self._current["stage"] = text[:100]

    def _rewrite_manual(self, item, prefix):
        """AI xào lại title + bài WP + caption FB + PART 2 của bài tuỳ
        chỉnh bằng prompt riêng của bài. Lỗi -> đánh lỗi bài (nội dung gốc
        giữ nguyên, bấm Thử lại là xào lại). Xong -> bài về 'pending' với
        hạn tự duyệt REVIEW_SECONDS."""
        item_id = item["id"]
        p_cap = (item.get("ai_prompt") or "").strip()
        p_wp = (item.get("ai_prompt_wp") or "").strip()
        if not p_cap and not p_wp:
            return self._fail(item_id, "Bài tick AI xào lại nhưng cả 2 prompt đều trống.", prefix)
        db.add_log("info", f"{prefix} AI xào lại: "
                           f"caption FB {'có AI' if p_cap else 'giữ nguyên'}, "
                           f"bài WP {'có AI' if p_wp else 'giữ nguyên'}.")
        prov = ytw.AI_PROVIDER
        call = ytw.call_ai
        article = db.get_item_manual_article(item_id)
        new_title = item.get("video_title") or ""
        new_caption = item.get("manual_caption") or ""
        new_p2 = item.get("part2_text") or ""
        new_article = article
        if p_wp:
            self._stage("AI xào lại: tiêu đề")
            new_title, err = rewrite_mod.rewrite_text(prov, p_wp, new_title, call,
                                                      kind="title")
            if err:
                return self._fail(item_id, f"AI xào lại tiêu đề lỗi: {err}", prefix)
            new_title = " ".join(new_title.split())
        if p_cap:
            self._stage("AI xào lại: caption Facebook")
            new_caption, err = rewrite_mod.rewrite_text(prov, p_cap, new_caption, call)
            if err:
                return self._fail(item_id, f"AI xào lại caption lỗi: {err}", prefix)
            if new_p2:
                self._stage("AI xào lại: PART 2")
                new_p2, err = rewrite_mod.rewrite_text(prov, p_cap, new_p2, call)
                if err:
                    return self._fail(item_id, f"AI xào lại PART 2 lỗi: {err}", prefix)
                new_p2 = clean_multiline(new_p2)
        if p_wp:
            new_article, err = rewrite_mod.rewrite_article(
                prov, p_wp, article, call, on_progress=self._stage)
            if err:
                return self._fail(item_id, f"AI xào lại bài WP lỗi: {err}", prefix)
        for label, val in (("tiêu đề", new_title), ("caption", new_caption),
                           ("bài WP", new_article), ("PART 2", new_p2)):
            if val and ytw.looks_like_api_error(val):
                return self._fail(item_id, f"Kết quả AI ({label}) là thông báo "
                                  f"lỗi API: {val[:150]!r}", prefix)
        page = db.get_page(item["page_id"]) or {}
        if needs_approval(item, page):
            return hold_for_approval(
                item_id, prefix, video_title=new_title, manual_caption=new_caption,
                manual_article=new_article, part2_text=new_p2, rewrite_done=1)
        db.update_item(item_id, video_title=new_title,
                       manual_caption=new_caption, manual_article=new_article,
                       part2_text=new_p2,
                       rewrite_done=1, review_ok=0,
                       review_until=int(time.time()) + REVIEW_SECONDS,
                       status=db.STATUS_PENDING, error="")
        db.add_log("info", f"{prefix} AI xào lại xong — bấm 'Xem trước' để "
                           f"kiểm tra/sửa; sau {REVIEW_SECONDS // 60} phút "
                           f"không duyệt thì tự đăng/lên lịch.")

    def _write_brief(self, item, page, prefix):
        """AI viết bài từ yêu cầu (ai_writer): bài WP + caption, rồi ảnh. Lỗi
        ở bước ảnh thì chữ đã viết vẫn giữ, bấm Thử lại chỉ làm lại ảnh."""
        item_id = item["id"]
        brief = ai_writer.load(item)
        if brief is None:
            return self._fail(item_id, "Yêu cầu viết bài bị hỏng, xoá bài rồi tạo lại.", prefix)
        caption = item.get("manual_caption") or ""
        if not item.get("brief_done"):
            fields = {}
            article = ""
            if not item.get("fb_only"):
                self._stage("AI viết bài WordPress")
                title, article, err = ai_writer.write_article(brief, page, ytw.call_ai)
                if err:
                    return self._fail(item_id, f"AI viết bài WP lỗi: {err}", prefix)
                fields.update(video_title=title, manual_article=article)
            if not caption or not brief.get("keep_caption"):
                self._stage("AI viết caption Facebook")
                caption, err = ai_writer.write_caption(brief, page, ytw.call_ai, article)
                if err:
                    return self._fail(item_id, f"AI viết caption lỗi: {err}", prefix)
            fields.setdefault("video_title", caption.split("\n")[0].strip()[:80])
            db.update_item(item_id, manual_caption=caption, brief_done=1, **fields)
            db.add_log("info", f"{prefix} AI viết xong: caption ~{len(caption.split())} từ"
                               + (f", bài WP ~{len(article.split())} từ." if article else "."))
        if brief.get("image") == "ai" and db.get_item_push_image(item_id) is None:
            self._stage("AI vẽ ảnh")
            desc, err = ai_writer.write_image_prompt(brief, page, ytw.call_ai, caption)
            blob = None
            if not err:
                with contextlib.redirect_stdout(
                        _LogCapture(threading.get_ident(), on_line=self._set_stage)):
                    blob, err = ai_writer.make_image(desc)
            if err or not blob:
                return self._fail(item_id, f"Vẽ ảnh lỗi: {err}. Chữ đã viết xong, "
                                  "bấm Thử lại để vẽ lại ảnh.", prefix)
            db.set_item_push_image(item_id, blob)
            db.update_item(item_id, make_photo=1, image_mode="wp",
                           push_wp_image=0 if item.get("fb_only") else 1)
        if needs_approval(item, page):
            return hold_for_approval(item_id, prefix, brief_done=2)
        db.update_item(item_id, brief_done=2, status=db.STATUS_PENDING, error="")
        db.add_log("info", f"{prefix} AI viết xong, tự duyệt theo cài đặt của Page.")

    def _fail(self, item_id, error, prefix):
        down = ytw.find_ai_down(error)
        if down and self._pause_for_ai(item_id, down, prefix):
            return
        db.update_item(item_id, status=db.STATUS_ERROR, error=error)
        db.add_log("error", f"{prefix} {error}")

    @staticmethod
    def _move_overdue_if_needed(item, page, now_ts):
        """Mốc đã qua nhưng trong 2 tiếng ân hạn -> dời sang khung giờ
        trống gần nhất thay vì đăng ngay (khỏi đăng dồn nhiều bài
        cùng 1 thời điểm khi hàng đợi tắc). Trả về (item mới sau khi
        dời, (slot_date, slot_time, slot_ts)) hoặc (item, None) nếu
        không cần/không dời được."""
        slot_ts = item.get("slot_ts") or 0
        if (not item.get("slot_date")
                or (item.get("slot_time") or "").lower() == "now"
                or slot_ts <= 0 or slot_ts > now_ts
                or now_ts - slot_ts > SLOT_GRACE_SECONDS):
            return item, None
        moved = move_to_next_free_slot(item, page, now_ts)
        if moved is None:
            return item, None
        return db.get_item(item["id"]), moved

    @staticmethod
    def _resolve_slot(item, now_ts):
        """Giờ đăng -> (scheduled_ts | None, error | None, note | None).
        None = đăng ngay: slot 'now', slot <10 phút tới, hoặc quá hạn
        trong 2 tiếng mà không dời được (lưới an toàn — process_item
        đã dời bài quá hạn sang khung trống trước khi tới đây)."""
        if (item.get("slot_time") or "").lower() == "now" or not item.get("slot_date"):
            return None, None, None
        slot_ts = item.get("slot_ts") or 0
        if slot_ts <= now_ts:
            if now_ts - slot_ts <= SLOT_GRACE_SECONDS:
                return None, None, "giờ đăng đã qua (do hàng đợi tắc) — đăng ngay"
            return None, "giờ đăng đã qua quá 2 tiếng", None
        if slot_ts <= now_ts + FB_MIN_SCHEDULE_SECONDS:
            return None, None, "giờ đăng quá gần (<10 phút) — đăng ngay thay vì hẹn giờ"
        return slot_ts, None, None

    def _process_fb_only(self, item, page, prefix):
        """Bài không làm bài WP: chỉ đăng lên Facebook (chữ, 1 ảnh, ảnh
        ghép hoặc video), hẹn giờ hoặc đăng ngay. Không comment câu tương
        tác, không comment link; PART 2 (nếu có) do luồng comment đăng.
        Đổi metadata ảnh (nếu bật) làm trong create_fb_photo_post."""
        item_id = item["id"]
        if item.get("group_primary"):
            item = inherit_from_primary(item)
        proxies = ytw.build_proxies(page["proxy"], page["protocol"])
        video_path, video_thumb, verr = load_video_assets(item)
        if verr:
            return self._fail(item_id, verr, prefix)
        photo = None
        if not video_path and item.get("make_photo"):
            if item.get("image_mode") == "composite":
                photo, err = resolve_image_override(item)
                if err:
                    return self._fail(item_id, err, prefix)
            else:
                photo = db.get_item_push_image(item_id)
            if not photo:
                return self._fail(item_id, "Bài tick đẩy ảnh lên FB nhưng "
                                  "chưa có ảnh.", prefix)
        # đăng đúng caption đã dán (không chèn thêm cuối bài của Page)
        caption = (item.get("manual_caption") or "").strip()
        if not caption and not photo and not video_path:
            return self._fail(item_id, "Bài không có caption, ảnh hay video.",
                              prefix)
        pt, err = poster.fetch_page_token(
            page["token"], page["cookies"], proxies, page["page_id"])
        if err:
            return self._fail(item_id, f"Không lấy được Page token: {err}", prefix)
        page_token, page_name = pt
        db.add_log("info", f"{prefix} Page token OK ({page_name}).")
        now_ts = int(datetime.now(get_us_tz()).timestamp())
        item, moved = self._move_overdue_if_needed(item, page, now_ts)
        if moved is not None:
            db.add_log("warn", f"{prefix} giờ đăng đã qua — dời sang mốc "
                               f"{moved[1]} {moved[0]} thay vì đăng ngay.")
        scheduled_ts, err, note = self._resolve_slot(item, now_ts)
        if err:
            return self._fail(item_id, err, prefix)
        if note:
            db.add_log("warn", f"{prefix} {note}.")
        if db.get_item(item_id) is None:
            db.add_log("warn", f"{prefix} Bài đã bị xóa trong lúc xử lý — dừng lại.")
            return
        if video_path:
            db.add_log("info", f"{prefix} Đang đẩy video lên Facebook "
                               f"({os.path.getsize(video_path) // 1048576} MB)...")
            self._stage("Đẩy video lên Facebook")
            post_id, err = poster.create_fb_video_post(
                page["page_id"], page_token, caption, video_path,
                video_thumb[0] if video_thumb else None, scheduled_ts,
                page["cookies"], proxies)
        elif photo:
            self._stage("Đăng ảnh lên Facebook")
            post_id, err = poster.create_fb_photo_post(
                page["page_id"], page_token, caption, photo, scheduled_ts,
                page["cookies"], proxies)
        else:
            self._stage("Đăng bài lên Facebook")
            post_id, err = poster.create_fb_post(
                page["page_id"], page_token, caption, scheduled_ts,
                page["cookies"], proxies)
        if err:
            return self._fail(item_id, f"Lỗi đăng Facebook: {err}", prefix)
        db.update_item(item_id, status=db.STATUS_SCHEDULED,
                       fb_caption=caption, fb_post_id=post_id,
                       fb_link=poster.fb_post_link(page["page_id"], post_id,
                                                   video=bool(video_path)),
                       scheduled_ts=scheduled_ts or int(time.time()),
                       bait_done=1)
        db.log_posted(item_id)
        self._delete_source_video(item, video_path, prefix)
        db.add_log("info", f"{prefix} Đã {'hẹn giờ' if scheduled_ts else 'đăng'} "
                           f"bài FB (không làm bài WP): {post_id}.")

    @staticmethod
    def _delete_source_video(item, video_path, prefix):
        """Tick "xoá video gốc sau khi đăng": chỉ xoá khi FB đã nhận và
        không còn bài nào khác (Page đăng chung) cần file này."""
        if not video_path or not item.get("video_delete"):
            return
        if db.video_path_in_use(video_path, item["id"]):
            db.add_log("info", f"{prefix} Còn bài khác dùng chung video "
                               f"này — chưa xoá file gốc.")
            return
        try:
            os.remove(video_path)
            db.add_log("info", f"{prefix} Đã xoá video gốc: {video_path}")
        except OSError as e:
            db.add_log("warn", f"{prefix} Không xoá được video gốc: {e}")

    def process_item(self, item, page):
        item_id = item["id"]
        video_id = item["video_id"]
        prefix = item_label(item, page["name"])
        db.update_item(item_id, status=db.STATUS_PROCESSING, error="")
        db.add_log("info", f"{prefix} Bắt đầu xử lý cho Page {page['name']}.")
        # Bài tuỳ chỉnh có tick "AI xào lại": xào xong thì dừng ở đây cho
        # người dùng xem trước (tối đa REVIEW_SECONDS), sau đó mới đăng.
        if (item.get("manual") and item.get("ai_rewrite")
                and not item.get("rewrite_done")):
            return self._rewrite_manual(item, prefix)
        if item.get("brief") and item.get("brief_done") != 2:
            return self._write_brief(item, page, prefix)
        # Bài AI làm ra thì dừng chờ duyệt. Bài tuỳ chỉnh đã đủ nội dung nên
        # dừng ngay; bài Youtube phải viết xong (WP để nháp) mới có cái để duyệt.
        hold = needs_approval(item, page)
        written = item.get("ready") and (item.get("fb_caption") or "").strip()
        if hold and (item.get("manual") or written):
            return hold_for_approval(item_id, prefix)
        if written:
            return self._publish_ready(item, page, prefix)
        if item.get("fb_only"):
            return self._process_fb_only(item, page, prefix)
        tz = get_us_tz()
        proxies = ytw.build_proxies(page["proxy"], page["protocol"])
        # Đăng chung: bài phụ dùng lại bài WP của bài chính.
        if item.get("group_primary"):
            item = inherit_from_primary(item)
            if item.get("wp_post_id"):
                db.add_log("info", f"{prefix} Đăng chung: dùng lại bài WP của "
                                   f"bài chính #{item['group_primary']} "
                                   f"(id={item['wp_post_id']}).")
        # Domain WordPress riêng của Page (None = cấu hình chung); bài
        # phụ dùng domain của Page bài chính.
        wp_page = group_wp_page(item, page)
        wp_cfg, err = resolve_page_wp_config(wp_page)
        if err:
            return self._fail(item_id, err, prefix)
        if wp_cfg:
            db.add_log("info", f"{prefix} Dùng domain WordPress riêng: "
                               f"{wp_cfg['site']}.")
        # 1. Kiểm tra token trước khi tốn lượt AI.
        page_token, err = poster.fetch_page_token(
            page["token"], page["cookies"], proxies, page["page_id"])
        if err:
            return self._fail(item_id, f"Không lấy được Page token: {err}", prefix)
        page_token, page_name = page_token
        db.add_log("info", f"{prefix} Page token OK ({page_name}).")
        # 2. Kiểm tra WordPress.
        ok, info = ytw.wp_check_auth(wp_cfg)
        if not ok:
            return self._fail(item_id,
                              f"Không đăng nhập được WordPress: {info}", prefix)
        # 3. Giờ đăng: mốc đã qua trong 2 tiếng thì dời sang khung
        # trống gần nhất thay vì đăng ngay (khỏi đăng dồn).
        now_us = datetime.now(tz)
        now_ts = int(now_us.timestamp())
        item, moved = self._move_overdue_if_needed(item, page, now_ts)
        if moved is not None:
            db.add_log("warn", f"{prefix} giờ đăng đã qua — dời sang mốc "
                               f"{moved[1]} {moved[0]} thay vì đăng ngay.")
        scheduled_ts, err, note = self._resolve_slot(item, now_ts)
        if err:
            return self._fail(item_id, err, prefix)
        if note:
            db.add_log("warn", f"{prefix} {note}.")
        # 4. Viết story + đăng WP (print của pipeline được ghi vào log).
        is_manual = bool(item.get("manual"))
        if is_manual:
            video_title = item.get("video_title") or f"Bài {item_id}"
        else:
            video_title = (ytw.fetch_video_title(video_id)
                           or item.get("video_title") or f"Video {video_id}")
        entry = {"wp_post_id": item.get("wp_post_id"),
                 "wp_link": item.get("wp_link"),
                 "wp_image_link": item.get("wp_image_link")}
        video_path, video_thumb, verr = load_video_assets(item)
        if verr:
            return self._fail(item_id, verr, prefix)
        # Bài video: FB đăng video (không ảnh); ảnh đại diện WP = thumb
        # nếu có, không thì ảnh WP thay thế của Page như bài thường.
        want_photo = bool(item.get("make_photo")) and not video_path
        # Bài chọn 'Làm ảnh ghép' thì phải có ảnh ghép đã lưu, nếu
        # không thì dừng bài với thông báo rõ ràng (không âm thầm
        # đăng ảnh AI thay thế).
        image_override, err = resolve_image_override(item)
        if err:
            return self._fail(item_id, err, prefix)
        prompts = effective_page_prompts(page["id"], translate=True)
        # Bài Youtube chọn ảnh riêng: thay thumb YTB trong bài WP
        custom_wp = None if is_manual else video_thumb
        wp_fallback = None if want_photo or custom_wp else (
            video_thumb or load_wp_fallback_image(page))
        # Proxy xoay lấy phụ đề (Cài đặt transcript_proxy): đọc lúc
        # chạy nên đổi trên web là bài sau dùng ngay.
        transcript_proxy = (db.get_all_settings().get("transcript_proxy")
                            or "").strip() or None
        # Chế độ tin tức: viết bài báo 1 lượt, checkpoint riêng (để bài
        # Story cũ không bị dùng nhầm), không lập dàn ý/chia phần.
        is_news = (page.get("prompt_mode") or "story") == "news"
        is_story2 = (page.get("prompt_mode") or "story") == "story2"
        if is_news:
            db.add_log("info", f"{prefix} Chế độ tin tức: viết bài báo "
                               f"1 lượt, không comment câu tương tác.")
        manual_img_45 = None
        if is_manual:
            # Bài tuỳ chỉnh: không AI. Ảnh: không tick làm ảnh -> FB chỉ
            # text, ảnh đại diện WP = ảnh thay thế của Page (nếu bật);
            # tick làm ảnh -> 'wp' dùng ảnh đẩy WP (đại diện WP + đăng FB),
            # 'composite' dùng ảnh ghép. Ảnh đẩy (nếu tick) luôn được chèn
            # vào thân bài WP.
            push_blob = (db.get_item_push_image(item_id)
                         if item.get("push_wp_image") else None)
            if item.get("push_wp_image") and push_blob is None:
                return self._fail(item_id, "Đã tick đẩy ảnh vào bài WP nhưng "
                                  "bài chưa có ảnh đẩy.", prefix)
            push_img = (push_blob, f"manual-{item_id}.jpg",
                        "image/jpeg") if push_blob else None
            featured = None
            if want_photo:
                if item.get("image_mode") == "composite":
                    featured = (image_override, f"manual-{item_id}.jpg",
                                "image/jpeg")
                    manual_img_45 = image_override
                else:
                    if push_blob is None:
                        return self._fail(
                            item_id, "Đã chọn 'Dùng ảnh đẩy WP' nhưng bài chưa "
                            "có ảnh đẩy (tick đẩy ảnh + chọn ảnh).", prefix)
                    featured = push_img
                    manual_img_45 = push_blob
            elif wp_fallback:
                featured = (wp_fallback[0], f"manual-{item_id}"
                            + os.path.splitext(wp_fallback[1])[1],
                            wp_fallback[2])
            article = db.get_item_manual_article(item_id)
            if not article.strip():
                return self._fail(item_id, "Bài tuỳ chỉnh chưa có nội dung bài WP.", prefix)
            if not (item.get("manual_caption") or "").strip():
                return self._fail(item_id, "Bài tuỳ chỉnh chưa có caption Facebook.", prefix)
            with contextlib.redirect_stdout(
                    _LogCapture(threading.get_ident(), on_line=self._set_stage)):
                wp_id, wp_link, wp_image_link, err = poster.ensure_manual_wp_post(
                    entry, video_title, article, featured=featured,
                    inline_image=push_img, wp_cfg=wp_cfg)
            fresh_story = article
            img_45 = manual_img_45
        else:
          with contextlib.redirect_stdout(
                _LogCapture(threading.get_ident(), on_line=self._set_stage)):
            if is_news:
                # Tiêu đề bài tin = tiêu đề video, nên phải đổi sang tiếng của Page.
                if not entry.get("wp_post_id"):
                    video_title = page_language.headline(video_title, page.get("language"), _ask_writer)
                wp_id, wp_link, fresh_story, img_45, wp_image_link, err = (
                    poster.ensure_wp_post(entry, video_id, video_title,
                                          want_photo, wp_cfg=wp_cfg,
                                          checkpoint_path=f"news_checkpoint_q{item_id}.json",
                                          image_override=image_override,
                                          wp_fallback_image=wp_fallback,
                                          custom_wp_image=custom_wp,
                                          article_template=prompts["news_article"],
                                          outpaint_prompt=prompts.get("outpaint"),
                                          transcript_proxy=transcript_proxy,
                                          draft=hold))
            else:
                wp_id, wp_link, fresh_story, img_45, wp_image_link, err = (
                    poster.ensure_wp_post(entry, video_id, video_title, want_photo,
                                          outline_template=prompts["outline"],
                                          part_template=prompts["part"],
                                          wp_cfg=wp_cfg,
                                          checkpoint_path=f"story_checkpoint_q{item_id}.json",
                                          image_override=image_override,
                                          wp_fallback_image=wp_fallback,
                                          custom_wp_image=custom_wp,
                                          outpaint_prompt=prompts.get("outpaint"),
                                          transcript_proxy=transcript_proxy,
                                          draft=hold))
        if err:
            # video AI đã tốn tiền làm: giữ bài để bấm Thử lại, không xoá
            if should_delete_item(err) and item.get("origin") not in ("video", "plan"):
                for kind in ("story", "news"):
                    ytw.delete_story_checkpoint(f"{kind}_checkpoint_q{item_id}.json")
                db.delete_item(item_id)
                db.add_log("warn", f"{prefix} {err} — đã xóa bài khỏi hàng đợi.")
                # Đẩy DB lên S3 ngay để máy khác cũng mất bài này
                # (không thì lần đồng bộ sau có thể kéo bài về lại).
                self._sync_push()
                return
            return self._fail(item_id, err, prefix)
        # Bài có thể đã bị xóa trong lúc viết story (mất ~10 phút) —
        # kiểm tra lại trước khi đăng Facebook.
        if db.get_item(item_id) is None:
            db.add_log("warn", f"{prefix} Bài đã bị xóa trong lúc xử lý — dừng lại.")
            return
        was_draft = hold or item.get("ready") == 1
        db.update_item(item_id, wp_post_id=wp_id, wp_link=wp_link,
                       wp_image_link=wp_image_link or "",
                       video_title=video_title, ready=1 if was_draft else 0)
        # 5. Lấy text bài WP + làm nội dung bài FB: Story thì cắt
        # teaser, Tin tức thì AI làm caption (không cắt teaser).
        if is_manual:
            story_text, err = "", None
        else:
            story_text, err = poster.fetch_wp_article_text(wp_id, wp_cfg)
        if err:
            if fresh_story:
                db.add_log("warn", f"{prefix} Không lấy được bài WP qua API "
                                   f"({err}), dùng bài vừa viết.")
                story_text = fresh_story
            else:
                return self._fail(
                    item_id, f"Không lấy được nội dung bài WP: {err}", prefix)
        if is_manual:
            post_text = item["manual_caption"].strip()
            db.add_log("info", f"{prefix} Bài tuỳ chỉnh: dùng caption tự dán "
                               f"(~{len(post_text.split())} từ).")
        elif is_news:
            caption, cap_err, _usage = poster.make_news_caption(
                ytw.AI_PROVIDER, video_title, story_text,
                page.get("news_caption_mode") or "ai_title",
                caption_ai_template=prompts["news_caption_ai"],
                caption_rewrite_template=prompts["news_caption_rewrite"])
            if cap_err:
                db.add_log("warn", f"{prefix} Làm caption tin tức lỗi: "
                                   f"{cap_err} — đăng bằng tiêu đề video.")
                caption = video_title
            post_text = caption
            db.add_log("info", f"{prefix} Caption tin tức: "
                               f"~{len(post_text.split())} từ.")
        else:
            ending, cut_err, _usage = poster.pick_cut_ai(
                ytw.AI_PROVIDER, story_text, cut_template=prompts["cut"])
            if cut_err:
                db.add_log("warn", f"{prefix} Chọn điểm cắt AI lỗi: {cut_err} "
                                   f"— dùng cách cắt theo luật.")
                ending = None
            post_text, _method = poster.cut_teaser(story_text, ending)
            db.add_log("info", f"{prefix} Teaser: ~{len(post_text.split())} từ.")
            if is_story2:
                part2 = poster.make_part2(story_text, post_text, prompts["part2"])
                if part2:
                    part2 = build_part2_text(part2, page.get("part2_append"),
                                             page.get("part2_extra_text"))
                    db.update_item(item_id, part2_text=part2)
                    db.add_log("info", f"{prefix} PART 2: ~{len(part2.split())} từ "
                                       f"(comment sau 30s).")
                else:
                    db.add_log("warn", f"{prefix} Bài quá ngắn để cắt PART 2 — "
                                       f"bỏ qua comment PART 2.")
        # Chèn thêm cuối bài FB nếu Page được tick (cả 2 chế độ).
        appended = append_extra_text(
            post_text, page.get("append_extra"), page.get("extra_text"))
        if appended != post_text:
            db.add_log("info", f"{prefix} Chèn thêm cuối bài FB.")
            post_text = appended
        # Chốt chặn cuối: tuyệt đối không đăng text rỗng / thông báo lỗi API.
        if not post_text.strip() or ytw.looks_like_api_error(post_text):
            return self._fail(
                item_id, f"Nội dung bài FB không hợp lệ (rỗng hoặc là thông báo "
                         f"lỗi API): {post_text.strip()[:200]!r} — KHÔNG đăng.", prefix)
        if was_draft:
            db.set_ready_image(item_id, img_45 if want_photo else None)
            if hold:
                return hold_for_approval(item_id, prefix, fb_caption=post_text)
            db.update_item(item_id, fb_caption=post_text)
            return self._publish_ready(db.get_item(item_id), page, prefix)
        self._publish_fb(item, page, prefix, page_token, post_text,
                         img_45 if want_photo else None, want_photo,
                         video_path, video_thumb, scheduled_ts)

    def _publish_ready(self, item, page, prefix):
        """Bài Youtube đã viết xong và được duyệt: chuyển bài WordPress từ nháp
        sang đăng, rồi đăng Facebook đúng nội dung đã duyệt."""
        item_id = item["id"]
        proxies = ytw.build_proxies(page["proxy"], page["protocol"])
        pt, err = poster.fetch_page_token(
            page["token"], page["cookies"], proxies, page["page_id"])
        if err:
            return self._fail(item_id, f"Không lấy được Page token: {err}", prefix)
        item, moved = self._move_overdue_if_needed(item, page, int(time.time()))
        if moved is not None:
            db.add_log("warn", f"{prefix} giờ đăng đã qua — dời sang mốc "
                               f"{moved[1]} {moved[0]} thay vì đăng ngay.")
        scheduled_ts, err, note = self._resolve_slot(item, int(time.time()))
        if err:
            return self._fail(item_id, err, prefix)
        if note:
            db.add_log("warn", f"{prefix} {note}.")
        video_path, video_thumb, err = load_video_assets(item)
        if err:
            return self._fail(item_id, err, prefix)
        if item["ready"] == 1:
            wp_cfg, err = resolve_page_wp_config(group_wp_page(item, page))
            if err:
                return self._fail(item_id, err, prefix)
            status = (wp_cfg.get("status") if wp_cfg else None) or ytw.WP_STATUS
            link = item["wp_link"]
            if status != "draft":
                post, err = ytw.wp_set_status(item["wp_post_id"], status, wp_cfg)
                if err:
                    return self._fail(item_id, f"Không đăng được bài WordPress nháp: {err}", prefix)
                link = post.get("link") or link
                db.add_log("info", f"{prefix} Đã đăng bài WordPress: {link}")
            db.update_item(item_id, wp_link=link, ready=2)
            item = db.get_item(item_id)
        self._publish_fb(item, page, prefix, pt[0], item["fb_caption"],
                         db.get_ready_image(item_id), bool(item.get("make_photo")),
                         video_path, video_thumb, scheduled_ts)

    def _publish_fb(self, item, page, prefix, page_token, post_text, img_45,
                    want_photo, video_path, video_thumb, scheduled_ts):
        """Đăng/hẹn giờ bài lên Facebook (video, ảnh hoặc chữ) + ghi kết quả."""
        item_id = item["id"]
        proxies = ytw.build_proxies(page["proxy"], page["protocol"])
        prompts = effective_page_prompts(page["id"], translate=True)
        is_manual = bool(item.get("manual"))
        is_news = (page.get("prompt_mode") or "story") == "news"
        is_story2 = (page.get("prompt_mode") or "story") == "story2"
        # 6. Đăng Facebook.
        if video_path:
            db.add_log("info", f"{prefix} Đang đẩy video lên Facebook "
                               f"({os.path.getsize(video_path) // 1048576} MB)...")
            self._stage("Đẩy video lên Facebook")
            post_id, err = poster.create_fb_video_post(
                page["page_id"], page_token, post_text, video_path,
                video_thumb[0] if video_thumb else None, scheduled_ts,
                page["cookies"], proxies)
        elif want_photo and img_45:
            post_id, err = poster.create_fb_photo_post(
                page["page_id"], page_token, post_text, img_45, scheduled_ts,
                page["cookies"], proxies)
        else:
            if want_photo and not img_45 and not video_path:
                db.add_log("warn", f"{prefix} Không có ảnh 4:5 — đăng bài text.")
            post_id, err = poster.create_fb_post(
                page["page_id"], page_token, post_text, scheduled_ts,
                page["cookies"], proxies)
        if err:
            return self._fail(item_id, f"Lỗi đăng Facebook: {err}", prefix)
        delay = poster.link_delay_for_page(page)
        db.update_item(item_id, status=db.STATUS_SCHEDULED,
                       fb_caption=post_text,
                       fb_post_id=post_id,
                       fb_link=poster.fb_post_link(page["page_id"], post_id,
                                                   video=bool(video_path)),
                       scheduled_ts=scheduled_ts or int(time.time()),
                       link_delay_hours=delay, ready=0)
        db.set_ready_image(item_id, None)
        db.log_posted(item_id)
        self._delete_source_video(item, video_path, prefix)
        delay_txt = (f"~{delay * 60:g} phút" if delay < 1
                     else f"~{delay:g} tiếng")
        db.add_log("info", f"{prefix} Đã "
                           f"{'hẹn giờ' if scheduled_ts else 'đăng'} bài FB: "
                           f"{post_id}. Link full story sẽ gắn sau {delay_txt}.")
        # 7. Đăng ngay thì comment câu tương tác luôn (chỉ Story;
        # Tin tức không có comment này).
        if scheduled_ts is None and not is_news and not is_story2 and not is_manual:
            bait = random.choice(prompts["bait"] or poster.BAIT_COMMENTS)
            _cid, err = poster.post_fb_comment(post_id, page_token, bait,
                                               page["cookies"], proxies)
            if err:
                db.add_log("warn", f"{prefix} Comment câu tương tác lỗi: {err} "
                                   f"(luồng comment sẽ thử lại).")
            else:
                db.update_item(item_id, bait_done=1)
                db.add_log("info", f"{prefix} Đã comment câu tương tác.")

    # ---------------- Kiểm tra comment ----------------

    def comment_check(self):
        """Kiểm tra + đăng comment tới lượt. Trả về số comment đã đăng
        thành công (để luồng gọi biết có thay đổi cần đẩy lên S3)."""
        items = db.items_needing_comments()
        if not items:
            return 0
        tz = get_us_tz()
        now = time.time()
        tokens = {}  # page_db_id -> (page_token, page, proxies) | None (lỗi)
        prompts_cache = {}  # page_db_id -> bộ prompt hiệu dụng của Page
        done = 0
        for item in items:
            page = db.get_page(item["page_id"])
            if page is None:
                continue
            if item["page_id"] not in tokens:
                proxies = ytw.build_proxies(page["proxy"], page["protocol"])
                pt, err = poster.fetch_page_token(
                    page["token"], page["cookies"], proxies, page["page_id"])
                if err:
                    last = self._token_err_logged.get(item["page_id"], 0)
                    if now - last > TOKEN_ERR_LOG_INTERVAL:
                        db.add_log("error", f"[{page['name']}] Không lấy được "
                                            f"Page token (comment): {err}")
                        self._token_err_logged[item["page_id"]] = now
                    tokens[item["page_id"]] = None
                    continue
                tokens[item["page_id"]] = (pt[0], page, proxies)
            token_entry = tokens[item["page_id"]]
            if token_entry is None:
                continue
            page_token, page, proxies = token_entry
            if item["page_id"] not in prompts_cache:
                prompts_cache[item["page_id"]] = effective_page_prompts(
                    item["page_id"], translate=True)
            prompts = prompts_cache[item["page_id"]]
            if item.get("fb_only"):
                # Bài không làm WP: không comment câu tương tác / link, chỉ
                # PART 2 nếu có; xong thì chuyển "Xong" (hoặc bài đã bị xoá tay).
                try:
                    sched = item.get("scheduled_ts") or 0
                    part2_wait = bool(item.get("part2_text")
                                      and not item.get("part2_done"))
                    if now >= sched + (PART2_DELAY_SECONDS if part2_wait else 0):
                        pub = poster.is_post_published(
                            item["fb_post_id"], page_token,
                            page["cookies"], proxies)
                        # None = FB không cho kiểm tra (vd bài đã bị xoá tay):
                        # sau 6 tiếng kể từ giờ đăng thì thôi, coi như xong.
                        if pub and part2_wait:
                            cid, err = poster.post_fb_comment(
                                item["fb_post_id"], page_token,
                                item["part2_text"], page["cookies"], proxies)
                            if err and not poster.is_object_gone_error(err):
                                db.add_log("error", f"{item_label(item)} Lỗi "
                                                    f"comment PART 2: {err}")
                                continue   # lượt sau thử lại
                            db.update_item(item["id"], link_done=1,
                                           part2_done=0 if err else 1,
                                           part2_cid=cid or "",
                                           status=db.STATUS_DONE)
                            if not err:
                                db.add_log("info", f"{item_label(item)} "
                                                   "Đã comment PART 2.")
                            done += 1
                        elif pub or (pub is None and now > sched + 6 * 3600):
                            db.update_item(item["id"], link_done=1,
                                           status=db.STATUS_DONE)
                            done += 1
                except Exception as e:
                    db.add_log("error", f"{item_label(item)} Lỗi kiểm tra bài FB: {e}")
                continue
            # Tin tức: không comment câu tương tác (danh sách rỗng),
            # comment link dùng mẫu tin tức.
            mode = page.get("prompt_mode") or "story"
            if item.get("manual"):
                # Bài tuỳ chỉnh: không câu tương tác; comment link full
                # story dùng mẫu "link" của Page; PART 2 nếu có tick.
                bait_list = []
                link_list = prompts["link"] or poster.LINK_COMMENTS
            elif mode == "news":
                bait_list = []
                link_list = (prompts["news_link"]
                             or poster.NEWS_LINK_COMMENTS)
            elif mode == "story2":
                # Story 2: không có câu tương tác; thay bằng comment
                # PART 2 (xử lý trong _comment_one).
                bait_list = []
                link_list = prompts["link"] or poster.LINK_COMMENTS
            else:
                bait_list = prompts["bait"] or poster.BAIT_COMMENTS
                link_list = prompts["link"] or poster.LINK_COMMENTS
            try:
                done += self._comment_one(item, page, page_token, proxies,
                                          tz, now, bait_list, link_list, prompts["part2_reply"])
            except Exception as e:
                db.add_log("error", f"{item_label(item)} Lỗi comment: {e}")
        return done

    @staticmethod
    def _comment_one(item, page, page_token, proxies, tz, now,
                     bait_comments, link_comments, part2_reply=PART2_REPLY_TEXT):
        """Đăng comment cho 1 bài. Trả về số comment đã đăng thành công.
        bait_comments/link_comments: mẫu của Page này (mặc định nếu
        Page chưa sửa riêng). bait_comments rỗng (chế độ tin tức) thì
        bỏ qua bước 1, không gọi API kiểm tra bài."""
        post_id = item["fb_post_id"]
        label = item_label(item, page["name"])
        sched_ts = item.get("scheduled_ts") or 0
        done = 0
        # 1. Comment câu tương tác khi bài đã lên.
        if bait_comments and not item.get("bait_done") and now >= sched_ts:
            published = poster.is_post_published(
                post_id, page_token, page["cookies"], proxies)
            if published:
                bait = random.choice(bait_comments)
                _cid, err = poster.post_fb_comment(
                    post_id, page_token, bait, page["cookies"], proxies)
                if err:
                    if poster.is_object_gone_error(err):
                        # Bài trên Page đã bị xóa (xóa tay): cả 2
                        # comment đều không đăng được nữa, bỏ qua luôn
                        # thay vì thử lại mãi.
                        db.update_item(item["id"], bait_done=1, link_done=1,
                                       status=db.STATUS_DONE)
                        db.add_log("info", f"{label} Bài trên Page đã bị xóa, bỏ qua comment.")
                        return done
                    else:
                        db.add_log("error", f"{label} Lỗi comment câu tương tác: {err}")
                else:
                    db.update_item(item["id"], bait_done=1)
                    db.add_log("info", f"{label} Đã comment câu tương tác.")
                    done += 1
        # 1b. Story 2: comment "PART 2:" sau khi bài lên 30s.
        if (item.get("part2_text") and not item.get("part2_done")
                and now >= sched_ts + PART2_DELAY_SECONDS):
            published = poster.is_post_published(
                post_id, page_token, page["cookies"], proxies)
            if published:
                cid, err = poster.post_fb_comment(
                    post_id, page_token, item["part2_text"],
                    page["cookies"], proxies)
                if err:
                    if poster.is_object_gone_error(err):
                        db.update_item(item["id"], bait_done=1, link_done=1,
                                       part2_done=1, status=db.STATUS_DONE)
                        db.add_log("info", f"{label} Bài trên Page đã bị xóa, bỏ qua comment.")
                        return done
                    db.add_log("error", f"{label} Lỗi comment PART 2: {err}")
                else:
                    db.update_item(item["id"], part2_done=1,
                                   part2_cid=cid or "")
                    item["part2_done"] = 1
                    item["part2_cid"] = cid or ""
                    db.add_log("info", f"{label} Đã comment PART 2.")
                    done += 1
        # 1c. Story 2: link chính đã đăng -> 30s sau trả lời dưới PART 2.
        if item.get("link_main_ts") and not item.get("link_done"):
            if now < item["link_main_ts"] + PART2_DELAY_SECONDS:
                return done
            if (item.get("part2_text") and not item.get("part2_done")
                    and now < item["link_main_ts"] + 600):
                return done   # PART 2 chưa đăng được: chờ thử lại (tối đa 10 phút)
            cid = item.get("part2_cid")
            if cid:
                _c, err = poster.post_fb_comment(
                    cid, page_token,
                    part2_reply.format(link=item["wp_link"]),
                    page["cookies"], proxies)
                if err:
                    db.add_log("error", f"{label} Lỗi trả lời link dưới PART 2: {err}")
                    return done
                db.add_log("info", f"{label} Đã trả lời link dưới PART 2.")
                done += 1
            db.update_item(item["id"], link_done=1, status=db.STATUS_DONE)
            return done
        # 2. Comment link full story khi tới lượt (khoảng phút riêng
        # của Page, nội suy theo khung giờ đăng; mặc định 180-420).
        if not item.get("link_done") and item.get("wp_link"):
            entry = {"scheduled_ts": sched_ts,
                     "link_delay_hours": item.get("link_delay_hours")}
            due, _delay = poster.link_due_ts(entry, tz)
            if now >= due:
                # Bài WP đã bị xóa thì link chết, khỏi comment link.
                if _wp_post_gone(item, page) is True:
                    fields = {"link_done": 1}
                    if item.get("bait_done"):
                        fields["status"] = db.STATUS_DONE
                    db.update_item(item["id"], **fields)
                    db.add_log("info", f"{label} Bài WordPress đã bị xóa, bỏ qua comment link.")
                    return done
                link_text = random.choice(link_comments).format(
                    link=item["wp_link"])
                _cid, err = poster.post_fb_comment(
                    post_id, page_token, link_text, page["cookies"], proxies)
                if err:
                    if poster.is_object_gone_error(err):
                        # Bài trên Page đã bị xóa (xóa tay): cả 2
                        # comment đều không đăng được nữa, bỏ qua luôn
                        # thay vì thử lại mãi.
                        db.update_item(item["id"], bait_done=1, link_done=1,
                                       status=db.STATUS_DONE)
                        db.add_log("info", f"{label} Bài trên Page đã bị xóa, bỏ qua comment link.")
                    else:
                        db.add_log("error", f"{label} Lỗi comment link: {err}")
                elif item.get("part2_text"):
                    # Story 2: chưa xong — 30s sau còn trả lời dưới PART 2.
                    db.update_item(item["id"], link_main_ts=int(now))
                    db.add_log("info", f"{label} Đã comment link bài viết "
                                       f"(30s nữa trả lời dưới PART 2).")
                    done += 1
                else:
                    db.update_item(item["id"], link_done=1,
                                   status=db.STATUS_DONE)
                    db.add_log("info", f"{label} Đã comment link bài viết.")
                    done += 1
        return done


WORKER = Worker()
