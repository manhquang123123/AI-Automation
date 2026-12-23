"""Tạo bài mới từ phần tự động (AI Agent, bài cào về, video vừa làm xong).

Mọi bài đều vào chung hàng đợi `queue` của tool; worker lo viết, dừng chờ
duyệt, đăng WordPress rồi Facebook."""

import json
import os
import time
from datetime import datetime, timedelta

import ai_writer
import webapp_db as db
import webapp_worker as worker_mod

LEAD_SECONDS = worker_mod.FB_MIN_SCHEDULE_SECONDS


def free_slots(page, n=1, frm=""):
    """n khung giờ trống kế tiếp của Page (giờ của Page), bỏ khung đã qua / đã có
    bài. frm = YYYY-MM-DD: không lấy khung trước ngày này."""
    now_ts = int(time.time())
    tz = worker_mod.page_tz(page)
    now_dt = datetime.fromtimestamp(now_ts, tz=tz)
    floor = now_dt + timedelta(seconds=LEAD_SECONDS + db.jitter_minutes() * 60)
    if frm:
        day = datetime.strptime(frm, "%Y-%m-%d")
        day = datetime(day.year, day.month, day.day, tzinfo=tz)
        if day > floor:
            floor = day - timedelta(seconds=1)
    preset = worker_mod.parse_preset(page.get("slot_preset"))
    occupied = set(db.list_slot_pairs(page["id"]))
    busy_ts = db.recent_post_timestamps(
        page["id"], now_ts - worker_mod.RECENT_POST_DAYS * 86400)
    slots = []
    for _ in range(n):
        found = worker_mod.find_next_free_slot(
            preset, occupied, now_dt, floor, busy_ts,
            worker_mod.MIN_POST_GAP_SECONDS)
        if found is None:
            break
        occupied.add(found)
        slots.append({"date": found[0], "time": found[1]})
    return slots


def slot_marker(page, slot_date, slot_time):
    """Mốc giờ (giờ của Page) -> epoch."""
    return int(datetime.strptime(f"{slot_date} {slot_time}", "%Y-%m-%d %H:%M")
               .replace(tzinfo=worker_mod.page_tz(page)).timestamp())


def slot_timestamp(page, slot_date, slot_time):
    """Như slot_marker, có lệch ngẫu nhiên theo Cài đặt."""
    import random
    marker = slot_marker(page, slot_date, slot_time)
    j = db.jitter_minutes()
    return marker + (random.randint(-j * 60, j * 60) if j > 0 else 0)


def resolve_slot(page, slot_date, slot_time):
    """(ngày, giờ, epoch). slot_time: 'auto' = khung trống kế tiếp của Page,
    'now' = đăng ngay, hoặc HH:MM."""
    slot_time = (slot_time or "auto").strip().lower()
    slot_date = (slot_date or "").strip()
    if slot_time == "now":
        return "", "now", 0
    if slot_time == "auto":
        found = free_slots(page, 1, slot_date)
        if not found:
            raise ValueError(f"Page {page['name']} không còn khung giờ trống")
        slot_date, slot_time = found[0]["date"], found[0]["time"]
        return slot_date, slot_time, slot_timestamp(page, slot_date, slot_time)
    try:
        ts = slot_timestamp(page, slot_date, slot_time)
    except ValueError:
        raise ValueError("ngày/giờ đăng sai: ngày dạng YYYY-MM-DD, giờ dạng HH:MM")
    if ts <= time.time():
        raise ValueError(f"giờ đăng {slot_time} ngày {slot_date} ({worker_mod.tz_label(page)}) đã qua")
    return slot_date, slot_time, ts


def set_image(item, blob, path=""):
    """Gắn 1 ảnh JPEG vào bài chưa đăng, đúng chỗ từng loại bài lấy ảnh ra.
    path: file ảnh trên máy, cần khi bài đăng video (làm ảnh bìa). Trả về câu
    lưu ý, "" nếu không có gì phải lưu ý."""
    item_id = item["id"]
    if item.get("video_file"):
        if not path:
            raise ValueError("bài này đăng video, không dùng ảnh")
        db.update_item(item_id, video_thumb=path)
        return "bài đăng video nên ảnh này làm ảnh bìa video"
    if item.get("manual"):
        db.set_item_push_image(item_id, blob)
        db.update_item(item_id, make_photo=1, image_mode="wp", push_wp_image=0 if item.get("fb_only") else 1)
    elif item.get("ready") and (item.get("fb_caption") or "").strip():     # bài Youtube đã viết xong
        db.set_ready_image(item_id, blob)
        db.update_item(item_id, make_photo=1)
    else:                           # bài Youtube chưa viết: dùng thay ảnh AI
        db.set_item_composite(item_id, blob)
        db.update_item(item_id, make_photo=1, image_mode="composite")
    return "ảnh trên Facebook sẽ là ảnh mới, bài WordPress đã tạo vẫn giữ ảnh cũ" if item.get("wp_post_id") else ""


def create_youtube_post(page_id, url, video_id, video_file, title="", slot_date="", slot_time="auto",
                        origin="video", make_photo=False):
    """Bài YouTube như thêm tay ở Lịch đăng (story từ lời thoại, caption cắt từ
    story), Facebook đăng video_file, hoặc ảnh khi make_photo. Trả về id bài."""
    page = db.get_page(int(page_id))
    if page is None:
        raise ValueError("không thấy Page")
    d, t, ts = resolve_slot(page, slot_date, slot_time)
    return db.add_item(page["id"], url, video_id, d, t, ts, make_photo, title or f"Video {video_id}",
                       origin=origin, video_file=video_file)


def create_ai_post(page_id, data, origin, make_wp=None, slot_date="", slot_time="auto",
                   caption="", video_file="", title="", image=None):
    """Thêm 1 bài để AI viết. data: xem ai_writer.clean. image: ảnh JPEG có sẵn
    (thay cho ảnh AI vẽ). Trả về (id, ngày, giờ)."""
    page = db.get_page(int(page_id))
    if page is None:
        raise ValueError("không thấy Page")
    brief = ai_writer.clean(data)
    if video_file or image:
        brief["image"] = "none"
    if video_file:
        if not os.path.isfile(video_file):
            raise ValueError("không thấy file video")
    if caption:
        brief["keep_caption"] = True
    if make_wp is None:
        make_wp = bool(page.get("make_wp", 1))
    d, t, ts = resolve_slot(page, slot_date, slot_time)
    name = title or (caption or brief["request"] or brief["source"]).split("\n")[0]
    new_id = db.add_item(
        page["id"], "", f"ai-{int(time.time() * 1000)}-{page['id']}", d, t, ts, False,
        " ".join(name.split())[:80], manual=1, fb_only=0 if make_wp else 1,
        origin=origin, brief=json.dumps(brief, ensure_ascii=False),
        manual_caption=caption, image_mode="wp", video_file=video_file)
    if image:
        set_image(db.get_item(new_id), image)
    return new_id, d, t
