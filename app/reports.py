"""Báo cáo: mỗi Page đã đăng bao nhiêu, còn chờ gì, bài nào nổi, có lỗi gì.

Số bài lấy từ sổ post_log của tool; lượt xem/tương tác là số Facebook trả về ở
lần cập nhật gần nhất (nút "Lấy số liệu mới")."""

import threading
import time
from datetime import datetime, timedelta

import telegram_bot
import webapp_db as db

_thread = None


def _engagement(st):
    return ((st.get("reactions") or 0) + 2 * (st.get("comments") or 0)
            + 3 * (st.get("shares") or 0))


def build(days=7, page_id=None):
    days = max(1, min(int(days), 90))
    now = int(time.time())
    since = now - days * 86400
    pages, total = [], {"posted": 0, "scheduled": 0, "waiting": 0, "error": 0, "working": 0}
    top, errors = [], []
    # Đếm và lọc ngay trong cơ sở dữ liệu, không đọc nội dung từng bài.
    counts, failed_by, logged_by = db.queue_counts(), {}, {}
    for i in db.list_failed():
        failed_by.setdefault(i["page_id"], []).append(i)
    for r in db.run("SELECT * FROM post_log WHERE ts BETWEEN ? AND ?"
                    " ORDER BY item_id", (since, now), fetch=True):
        logged_by.setdefault(r["page_id"], []).append(r)
    page_stats, item_stats = db.get_all_stats()
    for p in db.list_pages():
        if page_id and p["id"] != int(page_id):
            continue
        posted, failed = logged_by.get(p["id"], []), failed_by.get(p["id"], [])
        waiting = working = future = 0
        for c in counts.get(p["id"], []):
            if c["status"] == "scheduled":
                future += c["future"]
            elif c["status"] == "pending" and c["approval"] == "wait":
                waiting += c["n"]
            elif c["status"] in ("pending", "processing") and c["approval"] != "wait":
                working += c["n"]
        for r in posted:
            st = item_stats.get((p["id"], r["item_id"]))
            if st:
                top.append({"page": p["name"], "title": r["title"], "link": r["fb_link"],
                            "kind": r["kind"], "ts": r["ts"], "views": st.get("views"),
                            "reactions": st.get("reactions"), "comments": st.get("comments"),
                            "shares": st.get("shares"), "engagement": _engagement(st)})
        errors += [{"page": p["name"], "item_id": i["id"], "title": i.get("video_title") or "",
                    "error": i.get("error") or ""} for i in failed]
        row = {"page_id": p["id"], "name": p["name"],
               "token_status": p.get("token_status") or "unknown",
               "posted": len(posted), "scheduled": future, "waiting": waiting,
               "working": working, "error": len(failed),
               "kinds": {k: sum(r["kind"] == k for r in posted) for k in ("text", "photo", "video")},
               "with_wp": sum(bool(r["wp_link"]) for r in posted),
               "stats": page_stats.get(p["id"])}
        for k in total:
            total[k] += row[k]
        pages.append(row)
    top.sort(key=lambda r: ((r["views"] or 0), r["engagement"]), reverse=True)
    return {"days": days, "since": since, "now": now, "pages": pages, "total": total,
            "top": top[:15], "errors": errors[:30]}


def daily_text():
    """Tin báo cáo 24 giờ qua để gửi Telegram."""
    r = build(1)
    t = r["total"]
    lines = [f"📊 Báo cáo {time.strftime('%d/%m/%Y')} (24 giờ qua)",
             f"Đã đăng {t['posted']} · Đã hẹn giờ {t['scheduled']} · Chờ duyệt {t['waiting']}"
             f" · Lỗi {t['error']}", ""]
    for p in r["pages"]:
        if not (p["posted"] or p["scheduled"] or p["waiting"] or p["error"]):
            continue
        parts = [f"đăng {p['posted']}"]
        parts += [f"{label} {p[k]}" for k, label in
                  (("scheduled", "hẹn"), ("waiting", "chờ duyệt"), ("error", "lỗi")) if p[k]]
        lines.append(f"• {p['name']}: {', '.join(parts)}")
    bad = [p["name"] for p in r["pages"] if p["token_status"] == "error"]
    if bad:
        lines += ["", "⚠️ Token hỏng: " + ", ".join(bad)]
    if r["errors"]:
        lines += ["", "❌ Lỗi gần nhất:"]
        lines += [f"#{e['item_id']} {e['page']}: {e['error'][:120]}" for e in r["errors"][:5]]
    return "\n".join(lines)


def tick(now=None):
    """Tới giờ báo cáo trong ngày thì gửi 1 lần. Mở tool muộn vẫn gửi bù."""
    s = db.get_all_settings()
    if s["report_on"] != "1" or not telegram_bot.ready():
        return False
    now = now or datetime.now()
    try:
        at = datetime.strptime(s["report_time"], "%H:%M")
    except ValueError:
        return False
    due = now.replace(hour=at.hour, minute=at.minute, second=0, microsecond=0)
    today = now.strftime("%Y-%m-%d")
    if now < due or now - due > timedelta(hours=3) or s["report_last"] == today:
        return False
    db.set_settings({"report_last": today})
    telegram_bot.send(daily_text())
    return True


def _loop():
    while True:
        try:
            tick()
        except Exception as e:  # noqa: BLE001 - luồng nền không được chết
            db.add_log("warn", f"Báo cáo hằng ngày lỗi: {e}")
        time.sleep(60)


def start():
    global _thread
    if _thread is None:
        _thread = threading.Thread(target=_loop, daemon=True, name="reports")
        _thread.start()
