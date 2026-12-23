"""Tầng dữ liệu cho web app local (SQLite, chỉ dùng thư viện chuẩn).

Bảng:
  pages    — 1 Page Facebook = 1 via quản lý (token/cookie/proxy).
  queue    — hàng đợi video: mỗi dòng là 1 video + ngày/giờ đăng (giờ Mỹ).
  settings — cấu hình chung (WP, AI, proxy...) dạng key/value.
  logs     — nhật ký worker để hiện trên giao diện.

Mọi hàm mở connection riêng + khóa chung, an toàn khi HTTP server
(threaded) và worker thread cùng truy cập.
"""

import json
import os
import sqlite3
import threading
import time
from datetime import datetime, timezone

import paths

DB_PATH = paths.data_path("webapp.db")
_LOCK = threading.RLock()

# Trạng thái hàng đợi.
STATUS_PENDING = "pending"        # chờ xử lý
STATUS_PROCESSING = "processing"  # worker đang làm (viết story / đăng WP / hẹn FB)
STATUS_SCHEDULED = "scheduled"    # đã hẹn giờ (hoặc đã đăng) lên Facebook
STATUS_DONE = "done"              # đã gắn link full story, xong hẳn
STATUS_ERROR = "error"            # lỗi, cần xem lại (bấm Thử lại để chạy lại)


def _connect():
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    return conn


def _row_dict(row):
    return dict(row) if row is not None else None


# ---------------- Snapshot / restore (dong bo da may qua S3) ----------------

def snapshot_db(dest_path):
    """Chup anh DB hien tai ra file (nhat quan, dung SQLite backup API
    thay vi copy file tho — copy luc dang ghi co the hong)."""
    with _LOCK:
        src = _connect()
        try:
            if os.path.exists(dest_path):
                os.unlink(dest_path)
            dst = sqlite3.connect(dest_path)
            try:
                src.backup(dst)
            finally:
                dst.close()
        finally:
            src.close()
        # Snapshot có thể từ máy chạy bản cũ (thiếu cột mới) — bổ sung
        # cột ngay, không thì truy vấn báo "no such column".
        init_db()


def restore_db(src_path):
    """Ghi de DB hien tai bang noi dung file snapshot (dung SQLite
    backup API — khong can thay file, khong vuong lock Windows).
    File snapshot phai la DB SQLite hop le."""
    if not os.path.exists(src_path):
        raise OSError(f"không thấy file snapshot {src_path}")
    with _LOCK:
        src = sqlite3.connect(src_path)
        try:
            # Kiem tra nhanh file co phai DB cua tool khong.
            tables = {r[0] for r in src.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
            if not {"pages", "queue", "settings", "logs"} <= tables:
                raise ValueError("file snapshot không phải DB của tool")
            dst = _connect()
            try:
                src.backup(dst)
            finally:
                dst.close()
        finally:
            src.close()


def run(sql, params=(), fetch=False):
    """Chạy 1 câu lệnh. fetch=True -> list dict; không thì id dòng vừa thêm.
    Dùng cho các module ghép vào (cào bài, video, AI Agent)."""
    with _LOCK:
        conn = _connect()
        try:
            cur = conn.execute(sql, params)
            rows = [dict(r) for r in cur.fetchall()] if fetch else None
            conn.commit()
            return rows if fetch else cur.lastrowid
        finally:
            conn.close()


def log_posted(item_id):
    """Ghi 1 bài vừa đăng/hẹn giờ lên Facebook vào sổ báo cáo."""
    it = get_item(item_id)
    if it is None or not it.get("fb_post_id"):
        return
    kind = "video" if it.get("video_file") else "photo" if it.get("make_photo") else "text"
    run("INSERT OR REPLACE INTO post_log (item_id, page_id, ts, kind, title,"
        " fb_post_id, fb_link, wp_link) VALUES (?,?,?,?,?,?,?,?)",
        (item_id, it["page_id"], it.get("scheduled_ts") or int(time.time()), kind,
         (it.get("video_title") or "")[:300], it["fb_post_id"],
         it.get("fb_link") or "", it.get("wp_link") or ""))


def mark_source(kind, source_id):
    """Ghi nhớ bài/Reel/video gốc đã lấy làm bài, để không lấy trùng."""
    run("INSERT OR IGNORE INTO used_sources (kind, source_id, ts) VALUES (?,?,?)",
        (kind, str(source_id), int(time.time())))


def used_sources(kind):
    return {r["source_id"] for r in run(
        "SELECT source_id FROM used_sources WHERE kind = ?", (kind,), fetch=True)}


def get_ready_image(item_id):
    rows = run("SELECT ready_image FROM queue WHERE id = ?", (item_id,), fetch=True)
    blob = rows[0]["ready_image"] if rows else None
    return bytes(blob) if blob is not None else None


def set_ready_image(item_id, blob):
    run("UPDATE queue SET ready_image = ? WHERE id = ?", (blob, item_id))


def list_waiting_approval(page_db_id=None):
    """Bài đang chờ duyệt, giờ đăng sớm nhất trước."""
    return [i for i in list_queue(page_db_id=page_db_id, status=STATUS_PENDING)
            if i["approval"] == "wait"]


# ---------------- Hội thoại với AI Agent ----------------

def add_agent_message(role, content, files=()):
    run("INSERT INTO agent_messages (ts, role, content, files) VALUES (?,?,?,?)",
        (int(time.time()), role, content, ",".join(str(i) for i in files)))


def list_agent_messages(limit=100):
    rows = run("SELECT * FROM agent_messages ORDER BY id DESC LIMIT ?",
               (limit,), fetch=True)
    return rows[::-1]


def clear_agent_messages():
    run("DELETE FROM agent_messages")


def recover_stuck_items_older_than(seconds):
    """Bai ket o 'processing' ma updated_at cu hon `seconds` giay ->
    ve pending de lam lai. Dung khi tiep quan worker tu may chet
    (bai moi chuyen sang processing thi khong dung toi — co the may
    leader van dang lam). Tra ve so bai reset."""
    cutoff = int(time.time()) - int(seconds)
    with _LOCK:
        conn = _connect()
        try:
            cur = conn.execute(
                "UPDATE queue SET status = ?, updated_at = ?"
                " WHERE status = ? AND updated_at < ?",
                (STATUS_PENDING, int(time.time()), STATUS_PROCESSING,
                 cutoff))
            conn.commit()
            return cur.rowcount
        finally:
            conn.close()


def init_db():
    with _LOCK:
        conn = _connect()
        try:
            conn.executescript("""
            CREATE TABLE IF NOT EXISTS pages (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                page_id TEXT NOT NULL UNIQUE,
                token TEXT NOT NULL DEFAULT '',
                cookies TEXT NOT NULL DEFAULT '',
                proxy TEXT NOT NULL DEFAULT '',
                protocol TEXT NOT NULL DEFAULT 'http',
                slot_preset TEXT NOT NULL DEFAULT '08:00,10:00,12:00,14:00,16:00,18:00,20:00,22:00',
                token_status TEXT NOT NULL DEFAULT 'unknown',
                token_checked_at INTEGER,
                prompts TEXT NOT NULL DEFAULT '',
                wp_domain_id TEXT NOT NULL DEFAULT '',
                note TEXT NOT NULL DEFAULT '',
                link_delay_min INTEGER NOT NULL DEFAULT 180,
                link_delay_max INTEGER NOT NULL DEFAULT 420,
                prompt_mode TEXT NOT NULL DEFAULT 'story',
                news_caption_mode TEXT NOT NULL DEFAULT 'ai_title',
                append_extra INTEGER NOT NULL DEFAULT 0,
                extra_text TEXT NOT NULL DEFAULT '',
                created_at INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS queue (
                id INTEGER PRIMARY KEY,
                page_id INTEGER NOT NULL REFERENCES pages(id),
                video_url TEXT NOT NULL,
                video_id TEXT NOT NULL,
                video_title TEXT NOT NULL DEFAULT '',
                slot_date TEXT NOT NULL DEFAULT '',
                slot_time TEXT NOT NULL DEFAULT 'now',
                slot_ts INTEGER NOT NULL DEFAULT 0,
                make_photo INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'pending',
                wp_post_id INTEGER,
                wp_link TEXT NOT NULL DEFAULT '',
                fb_post_id TEXT NOT NULL DEFAULT '',
                fb_link TEXT NOT NULL DEFAULT '',
                wp_image_link TEXT NOT NULL DEFAULT '',
                scheduled_ts INTEGER,
                bait_done INTEGER NOT NULL DEFAULT 0,
                link_done INTEGER NOT NULL DEFAULT 0,
                link_delay_hours REAL,
                error TEXT NOT NULL DEFAULT '',
                notes TEXT NOT NULL DEFAULT '',
                created_at INTEGER NOT NULL,
                updated_at INTEGER NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_queue_slot
                ON queue(status, slot_ts);
            CREATE INDEX IF NOT EXISTS idx_queue_page_video
                ON queue(page_id, video_id);
            CREATE TABLE IF NOT EXISTS fb_stats (
                kind TEXT NOT NULL,          -- 'page' | 'item'
                ref_id INTEGER NOT NULL,     -- pages.id | queue.id
                data TEXT NOT NULL DEFAULT '{}',
                ts INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (kind, ref_id)
            );
            -- Mọi bài thật trên Page lấy TỪ TOKEN (Graph API /feed), không
            -- chỉ bài đăng từ tool — để Trạng thái Page hiện đủ cả bài đăng
            -- tay, và để lên lịch né giờ bài đã có thật (giãn cách tối thiểu).
            CREATE TABLE IF NOT EXISTS fb_recent_posts (
                page_id INTEGER NOT NULL,
                fb_post_id TEXT NOT NULL,
                created_ts INTEGER NOT NULL DEFAULT 0,
                permalink TEXT NOT NULL DEFAULT '',
                title TEXT NOT NULL DEFAULT '',
                is_tool INTEGER NOT NULL DEFAULT 0,
                stats TEXT NOT NULL DEFAULT '{}',
                fetched_at INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (page_id, fb_post_id)
            );
            CREATE INDEX IF NOT EXISTS idx_fb_recent_posts_page
                ON fb_recent_posts(page_id, created_ts);
            CREATE TABLE IF NOT EXISTS page_group (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL DEFAULT '',
                co_on INTEGER NOT NULL DEFAULT 1, -- tick "Đăng chung"
                color TEXT NOT NULL DEFAULT '#1877f2'
            );
            CREATE TABLE IF NOT EXISTS co_post (
                page_id INTEGER NOT NULL,
                with_page_id INTEGER NOT NULL,
                cnt INTEGER NOT NULL DEFAULT 0,
                last_ts INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (page_id, with_page_id)
            );
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS logs (
                id INTEGER PRIMARY KEY,
                ts INTEGER NOT NULL,
                level TEXT NOT NULL,
                msg TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_logs_id ON logs(id);
            -- Mọi bài đã lên/hẹn lên Facebook, giữ lại cho Báo cáo (hàng đợi
            -- tự dọn bài xong quá 7 ngày).
            CREATE TABLE IF NOT EXISTS post_log (
                item_id INTEGER PRIMARY KEY,
                page_id INTEGER NOT NULL,
                ts INTEGER NOT NULL,
                kind TEXT NOT NULL,
                title TEXT NOT NULL DEFAULT '',
                fb_post_id TEXT NOT NULL DEFAULT '',
                fb_link TEXT NOT NULL DEFAULT '',
                wp_link TEXT NOT NULL DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS used_sources (
                kind TEXT NOT NULL,
                source_id TEXT NOT NULL,
                ts INTEGER NOT NULL,
                PRIMARY KEY (kind, source_id)
            );
            CREATE TABLE IF NOT EXISTS agent_messages (
                id INTEGER PRIMARY KEY,
                ts INTEGER NOT NULL,
                role TEXT NOT NULL,
                content TEXT NOT NULL
            );
            -- Nghiên cứu trends (trends.py): danh sách tài khoản theo
            -- dõi + bài thu về (tự quét hoặc nhập tay).
            CREATE TABLE IF NOT EXISTS trend_watch (
                id INTEGER PRIMARY KEY,
                platform TEXT NOT NULL,      -- instagram|threads|tiktok|facebook
                username TEXT NOT NULL,
                niche TEXT NOT NULL DEFAULT '',
                active INTEGER NOT NULL DEFAULT 1,
                followers INTEGER,
                last_fetch_ts INTEGER NOT NULL DEFAULT 0,
                last_error TEXT NOT NULL DEFAULT '',
                created_at INTEGER NOT NULL,
                UNIQUE (platform, username)
            );
            CREATE TABLE IF NOT EXISTS trend_posts (
                id INTEGER PRIMARY KEY,
                platform TEXT NOT NULL,
                post_key TEXT NOT NULL,      -- id bài của nền tảng / URL
                url TEXT NOT NULL DEFAULT '',
                author TEXT NOT NULL DEFAULT '',
                niche TEXT NOT NULL DEFAULT '',
                text TEXT NOT NULL DEFAULT '',
                media_type TEXT NOT NULL DEFAULT '',
                posted_ts INTEGER NOT NULL DEFAULT 0,
                followers INTEGER,
                views INTEGER,
                likes INTEGER NOT NULL DEFAULT 0,
                comments INTEGER NOT NULL DEFAULT 0,
                shares INTEGER NOT NULL DEFAULT 0,
                score REAL,                  -- tương tác / trung vị của tác giả
                source TEXT NOT NULL DEFAULT 'auto',   -- auto|manual
                fetched_ts INTEGER NOT NULL DEFAULT 0,
                UNIQUE (platform, post_key)
            );
            CREATE INDEX IF NOT EXISTS idx_trend_posts_author
                ON trend_posts(platform, author);
            """)
            # Migration cho DB tạo từ bản cũ (thiếu cột mới): thêm cột
            # nếu chưa có, dữ liệu cũ giữ nguyên.
            for table, cols in (
                    ("pages", {
                        "slot_preset": "TEXT NOT NULL DEFAULT '08:00,10:00,12:00,14:00,16:00,18:00,20:00,22:00'",
                        "token_status": "TEXT NOT NULL DEFAULT 'unknown'",
                        "token_checked_at": "INTEGER",
                        "prompts": "TEXT NOT NULL DEFAULT ''",
                        "wp_domain_id": "TEXT NOT NULL DEFAULT ''",
                        "note": "TEXT NOT NULL DEFAULT ''",
                        "link_delay_min": "INTEGER NOT NULL DEFAULT 180",
                        "link_delay_max": "INTEGER NOT NULL DEFAULT 420",
                        # Chế độ prompt của Page: 'story' (dàn ý + từng
                        # phần + teaser + comment câu tương tác) hoặc
                        # 'news' (1 lượt viết bài báo + caption, không
                        # comment câu tương tác).
                        "prompt_mode": "TEXT NOT NULL DEFAULT 'story'",
                        # Caption Facebook ở chế độ tin tức: 'ai_title'
                        # (AI làm title dài + mở đầu) hoặc
                        # 'rewrite_title' (xào lại title YouTube gốc).
                        "news_caption_mode": "TEXT NOT NULL DEFAULT 'ai_title'",
                        # Tick chèn thêm nội dung cuối bài FB của Page
                        # (0 = không chèn, mặc định) + nội dung chèn.
                        "append_extra": "INTEGER NOT NULL DEFAULT 0",
                        "extra_text": "TEXT NOT NULL DEFAULT ''",
                        # Thứ tự Page do người dùng kéo thả trên sidebar
                        # (nhỏ lên trước). Page cũ = 0 hết -> vẫn xếp
                        # theo tên cho tới khi người dùng kéo.
                        "sort_order": "INTEGER NOT NULL DEFAULT 0",
                        "group_id": "INTEGER NOT NULL DEFAULT 0",
                        # Prompt Story 2: tick chèn câu cuối comment
                        # "PART 2:" (mặc định tắt) + nội dung câu đó.
                        "part2_append": "INTEGER NOT NULL DEFAULT 0",
                        # Ảnh WP thay thế (áp dụng cả 3 chế độ prompt):
                        # tick + tên file trong data/wp_images/.
                        "wp_fallback_on": "INTEGER NOT NULL DEFAULT 0",
                        "wp_fallback_file": "TEXT NOT NULL DEFAULT ''",
                        "part2_extra_text": "TEXT NOT NULL DEFAULT ''"}),
                    ("queue", {
                        "notes": "TEXT NOT NULL DEFAULT ''",
                        # Chế độ ảnh của bài: 'ai' (chuỗi Muse /
                        # Gemini / cắt Pillow, mặc định) hoặc
                        # 'composite' (dùng ảnh ghép thủ công đã lưu).
                        "image_mode": "TEXT NOT NULL DEFAULT 'ai'",
                        # Ảnh ghép JPEG của bài (NULL = chưa có).
                        # Cột BLOB nên KHÔNG nằm trong _QUEUE_COLS:
                        # list/get bài không kéo blob theo (nặng, và
                        # bytes không JSON được); đọc riêng qua
                        # get_item_composite.
                        "composite_image": "BLOB",
                        # Tick chèn thêm nội dung cuối bài FB (0 =
                        # không chèn, mặc định) + nội dung chèn.
                        "append_extra": "INTEGER NOT NULL DEFAULT 0",
                        "extra_text": "TEXT NOT NULL DEFAULT ''",
                        # Prompt Story 2: nội dung comment "PART 2:"
                        # (đã gồm câu cuối nếu tick), id comment đó,
                        # đã đăng chưa, giờ đăng comment link chính
                        # (để 30s sau trả lời dưới PART 2).
                        # Bài tuỳ chỉnh (không AI): cờ, caption FB tự
                        # dán, bài WP đã xử lý ngắt dòng (cột lớn nên
                        # KHÔNG nằm trong _QUEUE_COLS), tick đẩy ảnh vào
                        # bài WP + ảnh đẩy (BLOB, đọc riêng).
                        # AI xào lại (bài tuỳ chỉnh): tick + prompt của
                        # bài, đã xào chưa, hạn tự duyệt (epoch), đã duyệt
                        # tay chưa; fb_caption = caption đã đăng (mọi bài).
                        "ai_rewrite": "INTEGER NOT NULL DEFAULT 0",
                        "ai_prompt": "TEXT NOT NULL DEFAULT ''",
                        "ai_prompt_wp": "TEXT NOT NULL DEFAULT ''",
                        "rewrite_done": "INTEGER NOT NULL DEFAULT 0",
                        "review_until": "INTEGER NOT NULL DEFAULT 0",
                        "review_ok": "INTEGER NOT NULL DEFAULT 0",
                        "fb_caption": "TEXT NOT NULL DEFAULT ''",
                        "manual": "INTEGER NOT NULL DEFAULT 0",
                        "manual_caption": "TEXT NOT NULL DEFAULT ''",
                        "manual_article": "TEXT NOT NULL DEFAULT ''",
                        "push_wp_image": "INTEGER NOT NULL DEFAULT 0",
                        "push_image": "BLOB",
                        "part2_text": "TEXT NOT NULL DEFAULT ''",
                        "part2_cid": "TEXT NOT NULL DEFAULT ''",
                        "part2_done": "INTEGER NOT NULL DEFAULT 0",
                        "link_main_ts": "INTEGER NOT NULL DEFAULT 0",
                        # Đăng chung: id bài CHÍNH (bài tạo bài WP); 0 = bài
                        # thường hoặc chính bài chính.
                        "group_primary": "INTEGER NOT NULL DEFAULT 0",
                        # Đăng video lên FB: tên file trong data/videos/ (video
                        # + ảnh thumb tuỳ chọn). Rỗng = bài thường.
                        "video_file": "TEXT NOT NULL DEFAULT ''",
                        "video_thumb": "TEXT NOT NULL DEFAULT ''",
                        # Tick "xoá video gốc sau khi đăng" (mặc định 0).
                        "video_delete": "INTEGER NOT NULL DEFAULT 0",
                        # Bài "đăng ảnh thẳng lên Page": chỉ 1 ảnh + caption
                        # lên Facebook, không video, không AI, không bài WP.
                        "fb_only": "INTEGER NOT NULL DEFAULT 0"}),
                    ("pages", {
                        # Tick "Làm bài WP" ở form bài tuỳ chỉnh, nhớ theo
                        # từng Page (mặc định bật).
                        "make_wp": "INTEGER NOT NULL DEFAULT 1",
                        # AI Automation: tự duyệt, định hướng nội dung + ngôn
                        # ngữ AI viết cho Page này.
                        "auto_approve": "INTEGER NOT NULL DEFAULT 0",
                        "content_focus": "TEXT NOT NULL DEFAULT ''",
                        "language": "TEXT NOT NULL DEFAULT 'English'",
                        # content_focus là SỔ TAY của Page (người dùng viết),
                        # learned là phần AI tự ghi thêm. plan_mode: '' = theo
                        # nhóm, ask = lên kế hoạch rồi chờ duyệt, auto = tự
                        # làm luôn, off = tắt. tz: '' = múi giờ ở Cài đặt.
                        "learned": "TEXT NOT NULL DEFAULT ''",
                        "plan_mode": "TEXT NOT NULL DEFAULT ''",
                        "tz": "TEXT NOT NULL DEFAULT ''"}),
                    ("page_group", {
                        "notebook": "TEXT NOT NULL DEFAULT ''",
                        "plan_mode": "TEXT NOT NULL DEFAULT 'ask'"}),
                    ("queue", {
                        # Duyệt bài: '' = chưa xét, 'wait' = chờ duyệt (worker
                        # không đụng tới), 'ok' = đã duyệt.
                        "approval": "TEXT NOT NULL DEFAULT ''",
                        # Bài Youtube đã viết xong, bài WP đang là bản nháp,
                        # caption nằm ở fb_caption, ảnh ở ready_image.
                        "ready": "INTEGER NOT NULL DEFAULT 0",
                        "ready_image": "BLOB",
                        # Bài do AI viết từ yêu cầu (JSON): worker viết caption +
                        # bài WP + ảnh rồi mới tới bước duyệt.
                        "brief": "TEXT NOT NULL DEFAULT ''",
                        "brief_done": "INTEGER NOT NULL DEFAULT 0",
                        # Bài từ đâu ra: '' = tự thêm, agent, video, scrape.
                        "origin": "TEXT NOT NULL DEFAULT ''"}),
                    # Mã các file gửi kèm tin (agent_files.py), cách nhau dấu phẩy.
                    ("agent_messages", {"files": "TEXT NOT NULL DEFAULT ''"}),
                    ("trend_watch", {
                        # Mức tương tác "thường" của tài khoản (nhập tay, dùng
                        # khi chưa đủ bài để tính trung vị). 0 = không đặt.
                        "baseline": "INTEGER NOT NULL DEFAULT 0"}),
                    ("trend_posts", {
                        # Lúc đã thêm bài viết từ trend này (0 = chưa).
                        "used_ts": "INTEGER NOT NULL DEFAULT 0",
                        # Số bài dùng làm mốc so sánh khi chấm điểm (độ tin cậy).
                        "score_n": "INTEGER NOT NULL DEFAULT 0"})):
                existing = {r[1] for r in conn.execute(
                    f"PRAGMA table_info({table})").fetchall()}
                for col, ddl in cols.items():
                    if col not in existing:
                        conn.execute(
                            f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")
                if table == "page_group" and "plan_mode" not in existing:
                    conn.execute("UPDATE page_group SET plan_mode = 'off' WHERE name LIKE '%dừng%'"
                                 " OR name LIKE '%DỪNG%'")
            # Tạo sau khi đã đủ cột. idx_queue_counts chứa mọi cột mà
            # queue_counts cần, nên đếm bài không phải đọc nội dung bài.
            conn.execute("CREATE INDEX IF NOT EXISTS idx_queue_counts ON queue"
                         "(page_id, status, approval, slot_date, slot_ts,"
                         " scheduled_ts)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_queue_date"
                         " ON queue(slot_date)")
            # Cách làm ảnh "muse" (nối HT Browser) đã bỏ khỏi tool.
            conn.execute("DELETE FROM settings WHERE key IN"
                         " ('muse_cdp_urls', 'ht_studio_url')")
            conn.execute("UPDATE settings SET value = 'muse2api'"
                         " WHERE key = 'image_mode' AND value = 'muse'")
            # Mặc định làm ảnh chuyển sang aigiare, Runware đã bỏ. Máy đang để
            # Muse chỉ chuyển 1 lần và khi chưa có key aigiare, để không máy
            # nào tự dưng tốn tiền.
            conn.execute("UPDATE settings SET value = 'aigiare' WHERE key = 'image_mode'"
                         " AND (value = 'runware' OR (value = 'muse2api' AND NOT EXISTS"
                         " (SELECT 1 FROM settings WHERE key = 'image_aigiare_moved'"
                         " OR (key = 'aigiare_key' AND TRIM(value) <> ''))))")
            conn.execute("INSERT OR IGNORE INTO settings (key, value)"
                         " VALUES ('image_aigiare_moved', '1')")
            # Nơi làm video không còn "auto": chốt đúng nơi máy này đang dùng.
            conn.execute("UPDATE settings SET value = CASE WHEN EXISTS (SELECT 1 FROM settings"
                         " WHERE key = 'aigiare_key' AND TRIM(value) <> '') THEN 'aigiare' ELSE 'muse' END"
                         " WHERE key = 'video_provider' AND value NOT IN ('aigiare', 'muse')")
            # Máy đang làm video bằng acc Muse mà chưa lưu lựa chọn: giữ Muse.
            if conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'video_jobs'").fetchone():
                conn.execute("INSERT OR IGNORE INTO settings (key, value) SELECT 'video_provider', 'muse'"
                             " WHERE EXISTS (SELECT 1 FROM video_jobs) AND NOT EXISTS (SELECT 1 FROM settings"
                             " WHERE key = 'aigiare_key' AND TRIM(value) <> '')")
            conn.commit()
        finally:
            conn.close()


# ---------------- Pages ----------------

# Cột prompts (JSON, có thể dài) không lấy theo SELECT * — đọc riêng
# qua get_page_prompts. has_prompts = 1 khi Page đã sửa prompt riêng.
_PAGE_COLS = ("id, name, page_id, token, cookies, proxy, protocol,"
              " slot_preset, token_status, token_checked_at, wp_domain_id,"
              " note, link_delay_min, link_delay_max, prompt_mode,"
              " news_caption_mode, append_extra, extra_text,"
              " part2_append, part2_extra_text, wp_fallback_on,"
              " wp_fallback_file, make_wp, created_at,"
              " auto_approve, content_focus, language, learned, plan_mode, tz,"
              " sort_order, group_id, (prompts <> '') AS has_prompts")


def list_pages():
    with _LOCK:
        conn = _connect()
        try:
            rows = conn.execute(
                f"SELECT {_PAGE_COLS} FROM pages"
                " ORDER BY sort_order, name, id").fetchall()
            return [_row_dict(r) for r in rows]
        finally:
            conn.close()


def reorder_pages(ordered_ids):
    """Lưu thứ tự Page theo danh sách id (id đầu = trên cùng). Page không
    nằm trong danh sách được xếp tiếp phía sau, giữ nguyên thứ tự cũ.
    Id lạ bị bỏ qua. Trả về số Page đã xếp."""
    seen, ids = set(), []
    for i in ordered_ids:
        if i not in seen:
            seen.add(i)
            ids.append(i)
    with _LOCK:
        conn = _connect()
        try:
            existing = [r[0] for r in conn.execute(
                "SELECT id FROM pages ORDER BY sort_order, name, id").fetchall()]
            known = set(existing)
            final = [i for i in ids if i in known] + \
                    [i for i in existing if i not in seen]
            conn.executemany("UPDATE pages SET sort_order = ? WHERE id = ?",
                             [(n + 1, pid) for n, pid in enumerate(final)])
            conn.commit()
            return len(final)
        finally:
            conn.close()


def get_page(page_db_id):
    with _LOCK:
        conn = _connect()
        try:
            return _row_dict(conn.execute(
                f"SELECT {_PAGE_COLS} FROM pages WHERE id = ?",
                (page_db_id,)).fetchone())
        finally:
            conn.close()


def get_page_by_fb_id(fb_page_id):
    with _LOCK:
        conn = _connect()
        try:
            return _row_dict(conn.execute(
                f"SELECT {_PAGE_COLS} FROM pages WHERE page_id = ?",
                (str(fb_page_id),)).fetchone())
        finally:
            conn.close()


def get_page_prompts(page_db_id):
    """Ghi đè prompt của Page (dict, {} = chưa sửa gì, dùng mặc định).
    JSON lỗi thì coi như chưa sửa (không làm hỏng worker)."""
    with _LOCK:
        conn = _connect()
        try:
            row = conn.execute("SELECT prompts FROM pages WHERE id = ?",
                               (page_db_id,)).fetchone()
        finally:
            conn.close()
    if row is None:
        return {}
    try:
        data = json.loads(row[0] or "")
    except (ValueError, TypeError):
        return {}
    return data if isinstance(data, dict) else {}


def set_page_prompts(page_db_id, overrides):
    """Lưu ghi đè prompt của Page (dict — chỉ key khác mặc định).
    Dict rỗng thì xóa hết ghi đè (về mặc định)."""
    raw = json.dumps(overrides or {}, ensure_ascii=False) \
        if overrides else ""
    with _LOCK:
        conn = _connect()
        try:
            conn.execute("UPDATE pages SET prompts = ? WHERE id = ?",
                         (raw, page_db_id))
            conn.commit()
        finally:
            conn.close()


def add_page(name, page_id, token="", cookies="", proxy="", protocol="http",
             slot_preset="", wp_domain_id="", note="",
             link_delay_min=180, link_delay_max=420):
    now = int(time.time())
    preset = (slot_preset or "").strip()
    with _LOCK:
        conn = _connect()
        try:
            cur = conn.execute(
                "INSERT INTO pages (name, page_id, token, cookies, proxy,"
                " protocol, slot_preset, wp_domain_id, note,"
                " link_delay_min, link_delay_max, created_at, sort_order)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,"
                " (SELECT COALESCE(MAX(sort_order), 0) + 1 FROM pages))",
                (name.strip(), str(page_id).strip(), token.strip(),
                 cookies.strip(), proxy.strip(), protocol.strip(),
                 preset or "08:00,10:00,12:00,14:00,16:00,18:00,20:00,22:00",
                 (wp_domain_id or "").strip(), note or "",
                 int(link_delay_min), int(link_delay_max), now))
            conn.commit()
            return cur.lastrowid
        finally:
            conn.close()


def set_token_status(page_db_id, status):
    """Ghi kết quả kiểm tra token lần cuối (ok/error) để dashboard hiện."""
    with _LOCK:
        conn = _connect()
        try:
            conn.execute("UPDATE pages SET token_status = ?,"
                         " token_checked_at = ? WHERE id = ?",
                         (status, int(time.time()), page_db_id))
            conn.commit()
        finally:
            conn.close()


def update_page(page_db_id, **fields):
    allowed = {"name", "page_id", "token", "cookies", "proxy", "protocol",
               "slot_preset", "wp_domain_id", "note",
               "link_delay_min", "link_delay_max",
               "prompt_mode", "news_caption_mode",
               "append_extra", "extra_text",
               "part2_append", "part2_extra_text",
               "wp_fallback_on", "wp_fallback_file", "make_wp",
               "auto_approve", "content_focus", "language", "learned",
               "plan_mode", "tz"}
    fields = {k: v for k, v in fields.items() if k in allowed}
    if not fields:
        return
    sets = ", ".join(f"{k} = ?" for k in fields)
    with _LOCK:
        conn = _connect()
        try:
            conn.execute(f"UPDATE pages SET {sets} WHERE id = ?",
                         (*fields.values(), page_db_id))
            conn.commit()
        finally:
            conn.close()


def delete_page(page_db_id):
    with _LOCK:
        conn = _connect()
        try:
            conn.execute("DELETE FROM queue WHERE page_id = ?",
                         (page_db_id,))
            conn.execute("DELETE FROM post_log WHERE page_id = ?",
                         (page_db_id,))
            conn.execute("DELETE FROM pages WHERE id = ?",
                         (page_db_id,))
            conn.commit()
        finally:
            conn.close()


# ---------------- Nhóm Page ----------------

def list_page_groups():
    with _LOCK:
        conn = _connect()
        try:
            rows = conn.execute("SELECT id, name, co_on, color, notebook, plan_mode FROM page_group"
                                " ORDER BY id").fetchall()
            return [_row_dict(r) for r in rows]
        finally:
            conn.close()


def update_page_group(group_id, **fields):
    """Sửa sổ tay / chế độ kế hoạch của 1 nhóm."""
    fields = {k: v for k, v in fields.items() if k in ("notebook", "plan_mode")}
    if fields:
        run(f"UPDATE page_group SET {', '.join(k + ' = ?' for k in fields)} WHERE id = ?",
            (*fields.values(), group_id))


def page_notes(page):
    """Sổ tay áp cho 1 Page: {"group": của nhóm, "page": của Page, "learned": AI tự ghi}."""
    group = next((g for g in list_page_groups() if g["id"] == page.get("group_id")), {})
    return {"group": (group.get("notebook") or "").strip(), "page": (page.get("content_focus") or "").strip(),
            "learned": (page.get("learned") or "").strip()}


def save_page_groups(groups):
    """Lưu toàn bộ danh sách nhóm (thay thế). groups: [{id (0 = mới),
    name, co_on, color, page_ids}]. Nhóm không có trong danh sách bị xoá; mỗi
    Page chỉ thuộc 1 nhóm (trùng thì lấy nhóm đứng sau)."""
    with _LOCK:
        conn = _connect()
        try:
            old = {r[0] for r in conn.execute("SELECT id FROM page_group")}
            kept = set()
            conn.execute("UPDATE pages SET group_id = 0")
            for g in groups:
                gid = g.get("id") or 0
                co = 1 if g.get("co_on") else 0
                if gid in old:
                    conn.execute("UPDATE page_group SET name = ?, co_on = ?,"
                                 " color = ? WHERE id = ?",
                                 (g["name"], co, g["color"], gid))
                else:
                    gid = conn.execute(
                        "INSERT INTO page_group (name, co_on, color)"
                        " VALUES (?, ?, ?)",
                        (g["name"], co, g["color"])).lastrowid
                kept.add(gid)
                conn.executemany("UPDATE pages SET group_id = ? WHERE id = ?",
                                 [(gid, p) for p in g.get("page_ids") or []])
            conn.executemany("DELETE FROM page_group WHERE id = ?",
                             [(i,) for i in old - kept])
            conn.commit()
        finally:
            conn.close()


# ---------------- Queue ----------------

# Cột queue trả về khi list/get bài — mọi cột TRỪ composite_image
# (BLOB). has_composite được SELECT thêm để UI biết bài đã có ảnh
# ghép hay chưa mà không cần kéo blob về.
_QUEUE_COLS = ("id", "page_id", "video_url", "video_id", "video_title",
               "slot_date", "slot_time", "slot_ts", "make_photo",
               "status", "wp_post_id", "wp_link", "fb_post_id",
               "fb_link", "wp_image_link", "scheduled_ts", "bait_done",
               "link_done", "link_delay_hours", "error", "notes",
               "image_mode", "append_extra", "extra_text",
               "part2_text", "part2_cid", "part2_done", "link_main_ts",
               "manual", "manual_caption", "push_wp_image",
               "ai_rewrite", "ai_prompt", "ai_prompt_wp", "rewrite_done",
               "review_until", "review_ok", "fb_caption", "group_primary",
               "video_file", "video_thumb", "video_delete", "fb_only",
               "approval", "ready", "brief", "brief_done", "origin",
               "created_at", "updated_at")
_QUEUE_SELECT = ", ".join(_QUEUE_COLS)


def queue_counts(today=""):
    """Đếm bài theo Page + trạng thái + duyệt, không đọc nội dung bài.
    {page_id: [{status, approval, n, today, next_ts, future}]}: today = số
    bài có slot_date đó, next_ts = giờ đăng sắp tới gần nhất, future = số
    bài hẹn trên Facebook chưa tới giờ."""
    now = int(time.time())
    out = {}
    for r in run("SELECT page_id, status, approval, COUNT(*) AS n,"
                 " SUM(slot_date = ?) AS today,"
                 " MIN(CASE WHEN slot_ts >= ? THEN slot_ts END) AS next_ts,"
                 " SUM(COALESCE(scheduled_ts, 0) > ?) AS future"
                 " FROM queue GROUP BY page_id, status, approval",
                 (today, now, now), fetch=True):
        out.setdefault(r["page_id"], []).append(r)
    return out


def list_failed():
    """Bài lỗi của mọi Page, chỉ các cột Báo cáo cần."""
    return run("SELECT id, page_id, video_title, error FROM queue"
               " WHERE status = 'error' ORDER BY"
               " CASE WHEN slot_ts > 0 THEN slot_ts ELSE created_at END, id",
               fetch=True)


def list_fb_ids(page_db_id):
    """[{id, fb_post_id}] mọi bài của Page đã lên Facebook: lịch chỉ tải
    bài trong khoảng đang xem, vẫn cần biết bài nào trên Page là của tool."""
    return run("SELECT id, fb_post_id FROM queue"
               " WHERE page_id = ? AND fb_post_id <> ''",
               (page_db_id,), fetch=True)


def list_queue(slot_date=None, page_db_id=None, status=None, days=None):
    """days = (từ ngày, đến ngày): chỉ lấy bài quanh khoảng đó, dư ra để đúng
    với mọi múi giờ hiển thị; giao diện tự lọc lại theo ngày."""
    query = ("SELECT " + ", ".join("q." + c for c in _QUEUE_COLS)
             + ", (q.composite_image IS NOT NULL) AS has_composite"
             ", (q.push_image IS NOT NULL) AS has_push_image"
             ", (q.ready_image IS NOT NULL) AS has_ready_image"
             ", p.name AS page_name, p.page_id AS fb_page_id"
             " FROM queue q JOIN pages p ON p.id = q.page_id")
    conds, args = [], []
    if slot_date:
        conds.append("q.slot_date = ?")
        args.append(slot_date)
    if page_db_id:
        conds.append("q.page_id = ?")
        args.append(page_db_id)
    if status:
        conds.append("q.status = ?")
        args.append(status)
    if days:
        a, b = (int(datetime.strptime(d, "%Y-%m-%d").replace(
            tzinfo=timezone.utc).timestamp()) for d in days)
        conds.append(
            "(q.slot_date BETWEEN ? AND ? OR"
            " COALESCE(NULLIF(q.scheduled_ts, 0), NULLIF(q.slot_ts, 0),"
            " q.created_at) BETWEEN ? AND ? OR"
            " (q.slot_date = '' AND q.created_at BETWEEN ? AND ?))")
        # ngày theo múi giờ hiển thị lệch UTC từ -12 tới +14 tiếng
        lo, hi = a - 14 * 3600, b + 36 * 3600
        args += [*days, lo, hi, lo, hi]
    if conds:
        query += " WHERE " + " AND ".join(conds)
    # Thứ tự hiển thị nhất quán theo thời gian: bài lên lịch xếp theo
    # slot_ts; bài "Đăng ngay" có slot_ts = 0 nên xếp theo created_at
    # (lúc thêm bài) — xếp theo slot_ts thì 0 luôn đứng đầu bảng, trên
    # cả bài lên lịch từ nhiều ngày trước. Worker lấy bài làm
    # (next_pending) vẫn ưu tiên slot_ts = 0 trước — chỉ thứ tự HIỂN
    # THỊ thay đổi, thứ tự LÀM không đổi.
    query += (" ORDER BY CASE WHEN q.slot_ts > 0 THEN q.slot_ts"
              " ELSE q.created_at END, q.id")
    with _LOCK:
        conn = _connect()
        try:
            rows = conn.execute(query, args).fetchall()
            return [_row_dict(r) for r in rows]
        finally:
            conn.close()


def set_stats(kind, ref_id, data):
    """Lưu thống kê Facebook (insight) đã lấy — bản đệm để giao diện hiện
    ngay, không gọi Facebook mỗi lần mở trang."""
    with _LOCK:
        conn = _connect()
        try:
            conn.execute(
                "INSERT INTO fb_stats (kind, ref_id, data, ts) VALUES (?,?,?,?)"
                " ON CONFLICT(kind, ref_id) DO UPDATE SET"
                " data = excluded.data, ts = excluded.ts",
                (kind, ref_id, json.dumps(data, ensure_ascii=False),
                 int(time.time())))
            conn.commit()
        finally:
            conn.close()


def _load_stats(data, ts):
    try:
        d = json.loads(data)
    except ValueError:
        d = {}
    d["ts"] = ts
    return d


def get_all_stats():
    """Như get_stats_for_page nhưng đọc 1 lần cho mọi Page:
    ({page_id: stats}, {(page_id, item_id): stats})."""
    pages = run("SELECT ref_id, data, ts FROM fb_stats WHERE kind = 'page'",
                fetch=True)
    items = run("SELECT q.page_id, s.ref_id, s.data, s.ts FROM fb_stats s"
                " JOIN queue q ON q.id = s.ref_id WHERE s.kind = 'item'",
                fetch=True)
    return ({r["ref_id"]: _load_stats(r["data"], r["ts"]) for r in pages},
            {(r["page_id"], r["ref_id"]): _load_stats(r["data"], r["ts"])
             for r in items})


def get_stats_for_page(page_db_id):
    """({page stats | None}, {item_id: stats}) của 1 Page; mỗi stats kèm 'ts'."""
    with _LOCK:
        conn = _connect()
        try:
            prow = conn.execute(
                "SELECT data, ts FROM fb_stats WHERE kind='page' AND ref_id=?",
                (page_db_id,)).fetchone()
            rows = conn.execute(
                "SELECT s.ref_id, s.data, s.ts FROM fb_stats s"
                " JOIN queue q ON q.id = s.ref_id"
                " WHERE s.kind='item' AND q.page_id=?", (page_db_id,)).fetchall()
        finally:
            conn.close()
    page = _load_stats(prow[0], prow[1]) if prow else None
    return page, {r[0]: _load_stats(r[1], r[2]) for r in rows}


def get_stat_posts(page_db_id):
    """Bài có thống kê: {id: {title, fb_link, posted_ts}} (cho bảng top bài)."""
    with _LOCK:
        conn = _connect()
        try:
            rows = conn.execute(
                "SELECT q.id, q.video_title, q.fb_link,"
                " CASE WHEN q.slot_ts > 0 THEN q.slot_ts ELSE q.created_at END"
                " FROM queue q JOIN fb_stats s ON s.kind='item' AND s.ref_id=q.id"
                " WHERE q.page_id = ?", (page_db_id,)).fetchall()
        finally:
            conn.close()
    return {r[0]: {"title": r[1], "fb_link": r[2], "posted_ts": r[3]} for r in rows}


def list_stat_targets(page_db_id, since_ts, limit=100):
    """Bài của Page đã lên FB (có fb_post_id, tới giờ đăng) trong khoảng
    gần đây — cần cập nhật thống kê."""
    now = int(time.time())
    with _LOCK:
        conn = _connect()
        try:
            rows = conn.execute(
                "SELECT id, fb_post_id FROM queue WHERE page_id = ?"
                " AND fb_post_id <> '' AND status IN ('scheduled','done')"
                " AND (slot_ts = 0 OR (slot_ts <= ? AND slot_ts >= ?))"
                " ORDER BY CASE WHEN slot_ts > 0 THEN slot_ts ELSE created_at END DESC"
                " LIMIT ?", (page_db_id, now, since_ts, limit)).fetchall()
        finally:
            conn.close()
    return [(r[0], r[1]) for r in rows]


def save_recent_posts(page_db_id, posts, tool_post_ids):
    """Lưu/đè danh sách bài lấy từ token (fetch_recent_feed) cho 1 Page.
    posts: [{id, created_ts, permalink, title}]; tool_post_ids: set fb_post_id
    đã biết là đăng từ tool (để đánh dấu is_tool, phân biệt với bài đăng tay)."""
    now = int(time.time())
    with _LOCK:
        conn = _connect()
        try:
            for p in posts:
                if not p.get("id"):
                    continue
                conn.execute(
                    "INSERT INTO fb_recent_posts (page_id, fb_post_id, created_ts,"
                    " permalink, title, is_tool, fetched_at)"
                    " VALUES (?,?,?,?,?,?,?)"
                    " ON CONFLICT(page_id, fb_post_id) DO UPDATE SET"
                    " created_ts=excluded.created_ts, permalink=excluded.permalink,"
                    " title=excluded.title, is_tool=excluded.is_tool,"
                    " fetched_at=excluded.fetched_at",
                    (page_db_id, p["id"], p.get("created_ts") or 0,
                     p.get("permalink") or "", p.get("title") or "",
                     1 if p["id"] in tool_post_ids else 0, now))
            conn.commit()
        finally:
            conn.close()


def set_recent_post_stats(page_db_id, fb_post_id, stats):
    with _LOCK:
        conn = _connect()
        try:
            conn.execute(
                "UPDATE fb_recent_posts SET stats=? WHERE page_id=? AND fb_post_id=?",
                (json.dumps(stats, ensure_ascii=False), page_db_id, fb_post_id))
            conn.commit()
        finally:
            conn.close()


def list_recent_posts(page_db_id, since_ts=0, limit=200):
    """Mọi bài đã lưu (tool + đăng tay) của 1 Page, mới nhất trước.
    Mỗi item: {fb_post_id, created_ts, permalink, title, is_tool, stats}."""
    with _LOCK:
        conn = _connect()
        try:
            rows = conn.execute(
                "SELECT fb_post_id, created_ts, permalink, title, is_tool, stats"
                " FROM fb_recent_posts WHERE page_id = ? AND created_ts >= ?"
                " ORDER BY created_ts DESC LIMIT ?",
                (page_db_id, since_ts, limit)).fetchall()
        finally:
            conn.close()
    out = []
    for r in rows:
        try:
            stats = json.loads(r[5]) if r[5] else {}
        except ValueError:
            stats = {}
        out.append({"fb_post_id": r[0], "created_ts": r[1], "permalink": r[2],
                    "title": r[3], "is_tool": bool(r[4]), "stats": stats})
    return out


def recent_post_timestamps(page_db_id, since_ts):
    """[created_ts, ...] của mọi bài THẬT đã biết trên Page (tool + đăng
    tay) từ since_ts tới nay — để lên lịch bài mới né giờ, giãn cách tối
    thiểu với bài đã có thật, không chỉ với bài của riêng tool."""
    with _LOCK:
        conn = _connect()
        try:
            rows = conn.execute(
                "SELECT created_ts FROM fb_recent_posts"
                " WHERE page_id = ? AND created_ts >= ?",
                (page_db_id, since_ts)).fetchall()
        finally:
            conn.close()
    return [r[0] for r in rows if r[0]]


def retime_slots(old_tz, new_tz, page_id=None):
    """Đổi múi giờ lên lịch: ghi lại slot_date/slot_time của mọi bài theo
    múi giờ mới. slot_ts (thời điểm đăng thật) giữ nguyên. Không làm bước
    này thì bảng xếp bài sai ngày và việc tìm khung giờ trống bị lệch.
    page_id: chỉ bài của Page này; None = mọi Page dùng múi giờ chung.
    Trả về số bài đã đổi."""
    changed = []
    with _LOCK:
        conn = _connect()
        try:
            rows = conn.execute(
                "SELECT id, slot_date, slot_time FROM queue"
                " WHERE slot_date <> '' AND LOWER(slot_time) <> 'now' AND page_id "
                + ("= ?" if page_id else "IN (SELECT id FROM pages WHERE tz = '')"),
                (page_id,) if page_id else ()
            ).fetchall()
            for r in rows:
                try:
                    old = datetime.strptime(
                        f"{r['slot_date']} {r['slot_time']}",
                        "%Y-%m-%d %H:%M").replace(tzinfo=old_tz)
                except ValueError:
                    continue
                new = old.astimezone(new_tz)
                pair = (new.strftime("%Y-%m-%d"), new.strftime("%H:%M"))
                if pair != (r["slot_date"], r["slot_time"]):
                    changed.append((*pair, int(time.time()), r["id"]))
            conn.executemany(
                "UPDATE queue SET slot_date = ?, slot_time = ?,"
                " updated_at = ? WHERE id = ?", changed)
            conn.commit()
        finally:
            conn.close()
    return len(changed)


def list_slot_pairs(page_db_id, exclude_id=None):
    """Các cặp (slot_date, slot_time) đang có bài của Page — để tìm
    khung giờ trống khi dời lịch. Mọi trạng thái đều tính (bài lỗi
    giữ mốc tương lai thì mốc đó vẫn bận); trừ bài đang xét."""
    query = ("SELECT slot_date, slot_time FROM queue"
             " WHERE page_id = ? AND slot_date <> ''"
             " AND LOWER(slot_time) <> 'now'")
    args = [page_db_id]
    if exclude_id is not None:
        query += " AND id <> ?"
        args.append(exclude_id)
    with _LOCK:
        conn = _connect()
        try:
            return {(r[0], r[1])
                    for r in conn.execute(query, args).fetchall()}
        finally:
            conn.close()


def get_item(item_id):
    with _LOCK:
        conn = _connect()
        try:
            return _row_dict(conn.execute(
                f"SELECT {_QUEUE_SELECT}, (composite_image IS NOT NULL)"
                " AS has_composite, (push_image IS NOT NULL)"
                " AS has_push_image, (ready_image IS NOT NULL)"
                " AS has_ready_image FROM queue WHERE id = ?",
                (item_id,)).fetchone())
        finally:
            conn.close()


def find_active_item(page_db_id, video_id):
    """Bài đang chờ/đang làm/đã hẹn của cùng Page + video (chống trùng)."""
    with _LOCK:
        conn = _connect()
        try:
            return _row_dict(conn.execute(
                f"SELECT {_QUEUE_SELECT} FROM queue"
                " WHERE page_id = ? AND video_id = ?"
                " AND status IN ('pending','processing','scheduled')",
                (page_db_id, video_id)).fetchone())
        finally:
            conn.close()


def exclude_video_ids(page_db_id, days=7):
    """Video của Page mà Thư viện nên bỏ qua khi tick 'tránh lặp':
    bài đang chờ/đang làm/đã hẹn (mọi tuổi) + bài có động tĩnh trong
    `days` ngày qua (mọi trạng thái — kể cả bài đã xong). Trả về set
    video_id."""
    cutoff = int(time.time()) - days * 86400
    with _LOCK:
        conn = _connect()
        try:
            rows = conn.execute(
                "SELECT DISTINCT video_id FROM queue WHERE page_id = ?"
                " AND (status IN ('pending','processing','scheduled')"
                " OR updated_at >= ?)",
                (page_db_id, cutoff)).fetchall()
            return {r[0] for r in rows if r[0]}
        finally:
            conn.close()


def prune_old_items(days=7):
    """Xóa bài đã xong ('done') quá `days` ngày — chỉ giữ lịch sử 1
    tuần để DB không phình vô hạn (Robert: lưu 1 tuần thôi). Bài lỗi
    giữ lại để còn xem/thử lại. Trả về số bài đã xóa."""
    cutoff = int(time.time()) - days * 86400
    with _LOCK:
        conn = _connect()
        try:
            cur = conn.execute(
                "DELETE FROM queue WHERE status = 'done'"
                " AND updated_at < ?", (cutoff,))
            conn.commit()
            return cur.rowcount or 0
        finally:
            conn.close()


def next_pending(exclude=()):
    """Bài pending có slot sớm nhất (slot_ts=0 = đăng ngay, ưu tiên trước).
    exclude: id các bài bỏ qua."""
    skip = ",".join(str(int(i)) for i in exclude)
    with _LOCK:
        conn = _connect()
        try:
            return _row_dict(conn.execute(
                f"SELECT {_QUEUE_SELECT} FROM queue"
                " WHERE status = 'pending' AND approval <> 'wait'"
                + (f" AND id NOT IN ({skip})" if skip else "") +
                # Bài vừa AI xào lại đang chờ người xem trước (tối đa 5
                # phút) thì chưa làm, không chặn các bài khác.
                " AND NOT (rewrite_done = 1 AND review_ok = 0"
                "          AND review_until > ?)"
                # Đăng chung: bài phụ chỉ chạy khi bài chính đã có bài WP
                # (hoặc bài chính không còn trong hàng đợi).
                " AND (group_primary = 0"
                "      OR NOT EXISTS (SELECT 1 FROM queue p"
                "                     WHERE p.id = queue.group_primary)"
                "      OR EXISTS (SELECT 1 FROM queue p"
                "                 WHERE p.id = queue.group_primary"
                "                 AND p.wp_post_id IS NOT NULL"
                "                 AND p.approval <> 'wait' AND p.ready <> 1"
                "                 AND p.wp_link != '')"
                # Bài chính không làm WP: bài phụ chạy luôn; riêng có AI
                # xào lại thì chờ bài chính đăng xong để lấy nội dung đã xào.
                "      OR EXISTS (SELECT 1 FROM queue p"
                "                 WHERE p.id = queue.group_primary"
                "                 AND p.fb_only = 1 AND p.approval <> 'wait'"
                "                 AND (p.brief = '' OR p.status IN ('scheduled','done'))"
                "                 AND (p.ai_rewrite = 0"
                "                      OR p.status IN ('scheduled','done'))))"
                " ORDER BY slot_ts, id LIMIT 1", (int(time.time()),)).fetchone())
        finally:
            conn.close()


def bump_co_post(page_ids):
    """Ghi nhận các Page vừa đăng chung 1 bài (mọi cặp, 2 chiều)."""
    ids = sorted({int(i) for i in page_ids})
    now = int(time.time())
    with _LOCK:
        conn = _connect()
        try:
            for a in ids:
                for b in ids:
                    if a == b:
                        continue
                    conn.execute(
                        "INSERT INTO co_post (page_id, with_page_id, cnt,"
                        " last_ts) VALUES (?,?,1,?)"
                        " ON CONFLICT(page_id, with_page_id) DO UPDATE SET"
                        " cnt = cnt + 1, last_ts = excluded.last_ts",
                        (a, b, now))
            conn.commit()
        finally:
            conn.close()


def get_co_post(page_db_id):
    """[{page_id, cnt, last_ts}] các Page từng đăng chung với Page này."""
    with _LOCK:
        conn = _connect()
        try:
            rows = conn.execute(
                "SELECT with_page_id, cnt, last_ts FROM co_post"
                " WHERE page_id = ? ORDER BY cnt DESC, last_ts DESC",
                (page_db_id,)).fetchall()
            return [{"page_id": r[0], "cnt": r[1], "last_ts": r[2]}
                    for r in rows]
        finally:
            conn.close()


def items_needing_comments():
    """Bài đã có fb_post_id mà chưa gắn link xong (để worker kiểm tra)."""
    with _LOCK:
        conn = _connect()
        try:
            rows = conn.execute(
                f"SELECT {_QUEUE_SELECT} FROM queue"
                " WHERE fb_post_id != ''"
                " AND link_done = 0 AND status IN ('scheduled','done')"
                " ORDER BY scheduled_ts").fetchall()
            return [_row_dict(r) for r in rows]
        finally:
            conn.close()


def add_item(page_db_id, video_url, video_id, slot_date, slot_time,
             slot_ts, make_photo, video_title="", **extra):
    """extra: các cột cần có NGAY lúc thêm (vd approval, brief), để worker
    không kịp lấy bài khi các cột đó còn trống."""
    now = int(time.time())
    extra = {k: v for k, v in extra.items()
             if k in ("approval", "brief", "origin", "manual", "fb_only",
                      "manual_caption", "manual_article", "image_mode",
                      "video_file")}
    names = "".join(f", {k}" for k in extra)
    with _LOCK:
        conn = _connect()
        try:
            cur = conn.execute(
                "INSERT INTO queue (page_id, video_url, video_id, video_title,"
                " slot_date, slot_time, slot_ts, make_photo, status,"
                f" created_at, updated_at{names})"
                f" VALUES (?,?,?,?,?,?,?,?,?,?,?{',?' * len(extra)})",
                (page_db_id, video_url, video_id, video_title,
                 slot_date, slot_time, slot_ts, 1 if make_photo else 0,
                 STATUS_PENDING, now, now, *extra.values()))
            conn.commit()
            return cur.lastrowid
        finally:
            conn.close()


def update_item(item_id, **fields):
    allowed = {"video_title", "slot_date", "slot_time", "slot_ts",
               "make_photo", "status", "wp_post_id", "wp_link",
               "fb_post_id", "fb_link", "wp_image_link", "scheduled_ts",
               "bait_done", "link_done", "link_delay_hours", "error",
               "notes", "image_mode", "append_extra", "extra_text",
               "part2_text", "part2_cid", "part2_done", "link_main_ts",
               "manual", "manual_caption", "manual_article",
               "push_wp_image", "ai_rewrite", "ai_prompt", "ai_prompt_wp",
               "rewrite_done", "review_until", "review_ok", "fb_caption",
               "group_primary", "video_file", "video_thumb", "video_delete",
               "fb_only", "approval", "ready", "brief", "brief_done", "origin"}
    fields = {k: v for k, v in fields.items() if k in allowed}
    if not fields:
        return
    fields["updated_at"] = int(time.time())
    sets = ", ".join(f"{k} = ?" for k in fields)
    with _LOCK:
        conn = _connect()
        try:
            conn.execute(f"UPDATE queue SET {sets} WHERE id = ?",
                         (*fields.values(), item_id))
            conn.commit()
        finally:
            conn.close()


def video_path_in_use(path, exclude_id=0):
    """Còn bài KHÁC chưa đăng xong (chờ/đang xử lý/lỗi) dùng file video này?"""
    with _LOCK:
        conn = _connect()
        try:
            return conn.execute(
                "SELECT 1 FROM queue WHERE id <> ? AND video_file = ? AND "
                "status IN ('pending','processing','error') LIMIT 1",
                (exclude_id, path)).fetchone() is not None
        finally:
            conn.close()


def thumb_path_in_use(path):
    """Còn bài chưa đăng xong (chờ/đang xử lý/lỗi) dùng file ảnh này làm thumb?"""
    with _LOCK:
        conn = _connect()
        try:
            return conn.execute(
                "SELECT 1 FROM queue WHERE video_thumb = ? AND "
                "status IN ('pending','processing','error') LIMIT 1",
                (path,)).fetchone() is not None
        finally:
            conn.close()


def relocate_pasted_thumbs():
    """Thumb dán (Ctrl+V) lưu đường dẫn đầy đủ. Khi thư mục tool bị đổi
    tên / data/ chép sang máy khác thì trỏ lại vào data/pasted/ hiện tại,
    chỉ khi file có thật ở đó. Trả về số bài đã sửa."""
    n = 0
    with _LOCK:
        conn = _connect()
        try:
            rows = conn.execute("SELECT id, video_thumb FROM queue "
                                "WHERE video_thumb <> ''").fetchall()
            for item_id, old in [(r[0], r[1]) for r in rows]:
                folder, _, name = old.replace("\\", "/").rpartition("/")
                if not folder.lower().endswith("/data/pasted") or os.path.isfile(old):
                    continue
                new = os.path.join(paths.PASTED_DIR, name)
                if os.path.isfile(new):
                    conn.execute("UPDATE queue SET video_thumb = ? WHERE id = ?",
                                 (new, item_id))
                    n += 1
            conn.commit()
        finally:
            conn.close()
    return n


def set_item_composite(item_id, blob):
    """Lưu (bytes JPEG) hoặc xóa (None) ảnh ghép thủ công của bài.
    Ảnh ghép lưu trong DB nên đồng bộ sang máy khác qua S3 cùng
    dữ liệu bài, như mọi cột queue khác."""
    with _LOCK:
        conn = _connect()
        try:
            conn.execute("UPDATE queue SET composite_image = ?,"
                         " updated_at = ? WHERE id = ?",
                         (blob, int(time.time()), item_id))
            conn.commit()
        finally:
            conn.close()


def get_item_composite(item_id):
    """Bytes JPEG ảnh ghép của bài, hoặc None nếu bài chưa có."""
    with _LOCK:
        conn = _connect()
        try:
            row = conn.execute("SELECT composite_image FROM queue"
                               " WHERE id = ?", (item_id,)).fetchone()
        finally:
            conn.close()
    return bytes(row[0]) if row and row[0] is not None else None


def get_item_push_image(item_id):
    """Bytes JPEG ảnh đẩy vào bài WP của bài tuỳ chỉnh, hoặc None."""
    with _LOCK:
        conn = _connect()
        try:
            row = conn.execute("SELECT push_image FROM queue"
                               " WHERE id = ?", (item_id,)).fetchone()
        finally:
            conn.close()
    return bytes(row[0]) if row and row[0] is not None else None


def set_item_push_image(item_id, blob):
    with _LOCK:
        conn = _connect()
        try:
            conn.execute("UPDATE queue SET push_image = ?, updated_at = ?"
                         " WHERE id = ?", (blob, int(time.time()), item_id))
            conn.commit()
        finally:
            conn.close()


def get_item_manual_article(item_id):
    with _LOCK:
        conn = _connect()
        try:
            row = conn.execute("SELECT manual_article FROM queue"
                               " WHERE id = ?", (item_id,)).fetchone()
        finally:
            conn.close()
    return row[0] if row else ""


def delete_item(item_id):
    with _LOCK:
        conn = _connect()
        try:
            conn.execute("DELETE FROM queue WHERE id = ?", (item_id,))
            conn.commit()
        finally:
            conn.close()


# ---------------- Settings ----------------

DEFAULTS = {
    "wp_site": "",
    "wp_user": "",
    "wp_app_password": "",
    "wp_status": "publish",
    "wp_proxy": "",
    "wp_proxy_protocol": "http",
    # Danh sách domain WordPress riêng cho từng Page (JSON): mỗi domain
    # là {id, site, user, app_password, proxy, protocol, status}. Page
    # nào chọn domain thì đăng bài lên domain đó; Page không chọn thì
    # dùng cấu hình chung wp_site/wp_user/... ở trên. Rỗng = chưa có
    # domain riêng nào, mọi Page dùng cấu hình chung như trước.
    "wp_domains": "[]",
    # AI viết bài: gemini | openai | deepseek | anthropic | custom | sub2api
    # | muse_spark | muse2api. Mặc định gemini: 1 key dùng cho cả AI Agent.
    "ai_provider": "gemini",
    "gemini_model": "gemini-3.5-flash-lite",
    "openai_key": "",
    "openai_model": "gpt-5-mini",
    "deepseek_key": "",
    "deepseek_model": "deepseek-chat",
    "anthropic_key": "",
    "anthropic_model": "claude-sonnet-5-6",
    # Dịch vụ bất kỳ nói chuẩn OpenAI (OpenRouter, Groq, relay riêng...).
    "custom_base_url": "",
    "custom_key": "",
    "custom_model": "",
    # AI Agent (Gemini) — dùng chung gemini_key ở dưới.
    "gemini_agent_model": "gemini-3.5-flash-lite",
    "gemini_agent_enabled": "0",
    "gemini_agent_interval_hours": "6",
    "gemini_agent_last_run": "0",
    # Duyệt bài: "1" = mọi bài AI làm ra dừng ở Chờ duyệt (trừ Page bật tự duyệt).
    "approval_on": "1",
    # Telegram
    "tg_enabled": "0",
    "tg_bot_token": "",
    "tg_chat_id": "",
    # Báo cáo hằng ngày gửi Telegram (giờ máy)
    "report_on": "1",
    "report_time": "21:00",
    "report_last": "",
    # Giờ (của máy) tự lên kế hoạch cho ngày mai theo sổ tay; trống = không tự lên.
    "plan_time": "07:00",
    "plan_last": "",
    # Cào bài / cào Reel (chung 1 lần đăng nhập + kho via)
    "scrape_headless": "1",
    "scrape_block_media": "1",
    "scrape_trim_dom": "1",
    "scrape_concurrent": "3",
    "scrape_use_main": "1",
    "scrape_keepalive_hours": "24",
    "scrape_proxy": "",
    # Tạo video: aigiare (trả tiền) hoặc muse (tài khoản Muse). Giây, nét,
    # khung phải là thứ mô hình đang chọn có, xem aigiare_models.py.
    "video_provider": "aigiare",
    "video_model": "grok-imagine-video-1.5",
    "aigiare_key": "",
    "video_daily_limit": "20000",
    "video_parallel": "2",
    "video_seconds": "10",
    "video_resolution": "720p",
    "video_aspect": "9:16",
    "video_prompt": "",
    "video_base_prompt": (
        "Remake a NEW original video closely inspired by the attached "
        "reference video: keep the same story beat, setting, characters' "
        "look, art style, colour grading, camera movement and pacing, but "
        "generate fresh footage — do not copy frames. No text overlays, "
        "subtitles, logos or watermarks. "),
    "sub2api_key": "",
    "sub2api_base_url": "https://api.mwapi.dev",
    "sub2api_model": "claude-sonnet-4-6",
    "gemini_key": "",
    # Làm ảnh: aigiare chung key với phần video (aigiare_key); chưa có key
    # hoặc lỗi thì tự dùng tài khoản Muse. level: mức nét/chất lượng của mô
    # hình, để trống là mức rẻ nhất.
    "image_mode": "aigiare",
    "image_aigiare_model": "gpt-image-2-3",
    "image_aigiare_level": "",
    # Outpaint 4:5 bằng Muse Image API chính thức của Meta (chế độ
    # "muse_api" của image_mode): key tạo ở dev.meta.ai, phải thêm
    # thẻ thanh toán ở Billing trước. $0.01/ảnh, trả sau theo dùng.
    "muse_api_key": "",
    # Model CHỮ viết story của Muse Spark (provider "muse_spark"):
    # nhập tên model, để trống = muse-spark-1.3. Dùng chung key
    # muse_api_key với đường làm ảnh (cùng Meta Model API).
    "muse_spark_model": "",
    # Proxy xoay lấy phụ đề YouTube (tránh YouTube chặn IP máy khi
    # lấy transcript): dạng http://user:pass@host:port. Rỗng = đi
    # thẳng, không qua proxy. Chỉ dùng cho lấy phụ đề (API + yt-dlp),
    # không dùng cho WordPress/Facebook.
    "transcript_proxy": "",
    # Phân giải ảnh ghép thủ công (trình ghép ảnh trong webapp):
    # mặc định 1200x1500 như tool gốc, sửa được tùy ý rồi lưu.
    "collage_width": "1200",
    "collage_height": "1500",
    # Kiểu ghép ảnh (top-bottom/left-right/corner/circle), góc của
    # hình vuông (tl/tr/bl/br), font + màu chữ trên ảnh ghép.
    "collage_layout": "top-bottom",
    "collage_corner": "br",
    "collage_font": "impact",
    "collage_color": "#fff600",
    "collage_divider_color": "#ffffff",
    "collage_divider_size": "6",
    "collage_stroke": "6",
    # Toàn bộ "form" trình ghép ảnh tự lưu: chữ trên ảnh, cỡ chữ
    # (0 = tự động theo phân giải), chế độ Cắt/Chọn vùng, hình
    # chọn, bán kính mờ, màu tô/viền, độ dày + vị trí viền vùng
    # chọn. Riêng danh sách "Vùng đã sửa" KHÔNG lưu (theo từng
    # ảnh, đặt lại mỗi lần mở).
    "collage_text": "",
    # Nội dung chèn thêm dùng lần gần nhất — mở tick bài mới
    # mà ô đang trống thì điền sẵn giá trị này (rỗng = chưa
    # từng gõ, giao diện dùng "Detail below👇").
    "extra_text_default": "",
    # Prompt "AI xào lại" của Thêm bài tuỳ chỉnh (tự lưu, độc lập
    # với mọi prompt khác).
    "manual_rewrite_prompt": "",        # prompt cho caption FB (+ PART 2)
    "manual_rewrite_prompt_wp": "",     # prompt cho bài WP (+ tiêu đề)
    # Story (chế độ Story): số từ tối đa + số phần chia ra
    # (đổi trong tab Cài đặt).
    "story_max_words": "20000",
    "story_parts": "6",
    "collage_text_size": "0",
    "collage_letter_spacing": "0",
    "collage_line_spacing": "1.15",
    "collage_edit_mode": "crop",
    "collage_marquee_shape": "rect",
    "collage_blur_radius": "17",
    "collage_fill_color": "#ffffff",
    "collage_stroke_width": "5",
    "collage_stroke_location": "center",
    "us_tz": "America/New_York",
    "fb_post_photo": "1",
    # Đổi metadata ảnh trước khi đăng (image_meta.py): xoá EXIF cũ, ghi EXIF
    # máy ảnh mới, crop nhẹ, nhiễu nhẹ. Áp cho MỌI ảnh gửi ra ngoài (AI,
    # ảnh ghép, thumb, ảnh đẩy, ảnh WP thay thế, ảnh dán). Mặc định tắt.
    "image_meta_on": "0",
    "slot_jitter_minutes": "30",
    # Số giây worker chờ sau khi bài được thêm rồi mới xử lý — để
    # kịp tick chế độ ảnh ("Làm ảnh ghép") trước khi bài bị lấy
    # đi. 0 = không chờ (như trước).
    "add_grace_seconds": "10",
    # Số giây tối đa worker chờ ảnh ghép cho bài đã tick ghép:
    # quá thời gian này mà chưa có ảnh ghép thì bài bị đánh lỗi
    # và worker chuyển sang bài sau (khỏi kẹt cả hàng đợi khi
    # bạn để treo). 0 = chờ tới khi có ảnh ghép, không tự chuyển.
    "composite_wait_seconds": "600",
    "worker_autostart": "1",
    "fb_app_id": "",
    "fb_app_secret": "",
    # Công cụ Facebook ở tab Tổng quan (như các ô cấu hình trong
    # fb_page_tool.py). Lưu trong DB nên đồng bộ sang máy khác qua S3
    # cùng Page token — máy nào cũng dùng được.
    "fbtool_token": "",
    "fbtool_page_id": "",
    "fbtool_cookies": "",
    "fbtool_app_id": "",
    "fbtool_app_secret": "",
    "fbtool_graph_version": "",
    # Nghiên cứu trends (tab Trends): token Instagram Graph API
    # (token Page có IG Business liên kết, hoặc user token), id IG
    # Business của bạn (bấm "Tìm IG Business" để tự điền), số giờ
    # giữa 2 lần tự quét (0 = chỉ quét khi bấm), số ngày giữ bài.
    "trend_ig_token": "",
    "trend_ig_user_id": "",
    "trend_scan_hours": "12",
    "trend_keep_days": "30",
    # TikTok quét bằng cửa sổ trình duyệt hiện lên: có tự quét theo
    # lịch không (0 = chỉ quét khi bấm, vì sẽ bật cửa sổ lên màn hình)
    # + số giây chờ bạn tự giải captcha trước khi dừng lượt quét.
    "trend_tiktok_auto": "0",
    # Proxy US cho bộ quét trends (TikTok mở trình duyệt qua proxy này
    # để TikTok coi như người xem ở Mỹ). Nhận http://user:pass@host:port,
    # socks5://host:port, hoặc dạng host:port:user:pass. Rỗng = đi thẳng.
    "trend_proxy": "",
    # Prompt AI xào lại khi bấm "Viết bài từ trend" (điền sẵn vào form
    # Thêm bài tuỳ chỉnh; KHÔNG ghi đè prompt xào lại thường của bạn).
    # Bài trend chỉ là Ý TƯỞNG — prompt bắt AI viết mới, không chép câu.
    "trend_draft_prompt": (
        "Use the text below only as the idea. Write a brand-new, original "
        "Facebook post in English for a US audience: open with a strong "
        "emotional hook in the first line, tell the setup in short "
        "paragraphs, and stop at a cliffhanger so readers want the full "
        "story. 120-200 words. Do not copy any sentence from the original "
        "and do not mention TikTok, Instagram, Threads or the original "
        "author."),
    "trend_draft_prompt_wp": (
        "Use the text below only as the story idea. Write a brand-new, "
        "original story in English for US readers, at least 1500 words, "
        "with a clear beginning, rising conflict and a satisfying ending, "
        "natural dialogue and short paragraphs. Do not copy any sentence "
        "from the original and do not mention TikTok, Instagram, Threads "
        "or the original author."),
    "trend_tiktok_captcha_wait": "300",
    # Báo cáo "AI phân tích trend" gần nhất (JSON: ts, n, filters, text).
    "trend_report": "",
}


def parse_wp_domains(raw):
    """Parse danh sách domain WordPress (chuỗi JSON hoặc list) thành
    list dict đã chuẩn hóa. Trả về (domains, error).
    Mỗi domain: id, site, user, app_password, proxy, protocol, status.
    - raw rỗng/None -> ([], None).
    - JSON hỏng / không phải list / item thiếu site -> lỗi nêu rõ.
    - id: giữ nếu có và duy nhất; thiếu/trùng thì tự sinh d1, d2...
    - status rỗng -> "publish"."""
    if raw is None or raw == "" or raw == []:
        return [], None
    if isinstance(raw, str):
        try:
            data = json.loads(raw)
        except ValueError:
            return None, "wp_domains không phải JSON hợp lệ"
    else:
        data = raw
    if not isinstance(data, list):
        return None, "wp_domains phải là danh sách domain"
    used_ids = set()
    domains = []
    for i, item in enumerate(data, 1):
        if not isinstance(item, dict):
            return None, f"domain thứ {i} không phải object"
        site = str(item.get("site") or "").strip()
        if not site:
            return None, f"domain thứ {i} chưa điền site"
        did = str(item.get("id") or "").strip()
        if not did or did in used_ids:
            n = 1
            while f"d{n}" in used_ids:
                n += 1
            did = f"d{n}"
        used_ids.add(did)
        domains.append({
            "id": did,
            "site": site,
            "user": str(item.get("user") or "").strip(),
            "app_password": str(item.get("app_password") or "").strip(),
            "proxy": str(item.get("proxy") or "").strip(),
            "protocol": str(item.get("protocol") or "http").strip() or "http",
            "status": str(item.get("status") or "publish").strip() or "publish",
        })
    return domains, None


def get_wp_domains():
    """Danh sách domain WordPress hiệu dụng (từ setting wp_domains).
    JSON hỏng thì trả [] để worker không crash — lỗi sẽ lộ khi lưu
    Cài đặt (lúc đó parse_wp_domains báo lỗi rõ ràng)."""
    try:
        domains, err = parse_wp_domains(get_all_settings().get("wp_domains", ""))
        return domains if err is None else []
    except Exception:
        return []


def get_all_settings():
    with _LOCK:
        conn = _connect()
        try:
            rows = conn.execute("SELECT key, value FROM settings").fetchall()
        finally:
            conn.close()
    out = dict(DEFAULTS)
    for r in rows:
        out[r["key"]] = r["value"]
    return out


def jitter_minutes():
    """Số phút random ± quanh mốc giờ (mặc định 30, đổi trong Cài đặt).
    Dùng chung cho webapp (tính slot_ts lúc thêm/đổi lịch) và worker
    (dời bài sang khung trống)."""
    try:
        return max(0, int(get_all_settings().get(
            "slot_jitter_minutes", "30") or 30))
    except ValueError:
        return 30


def set_settings(values):
    values = {k: str(v) for k, v in values.items() if k in DEFAULTS}
    if not values:
        return
    with _LOCK:
        conn = _connect()
        try:
            conn.executemany(
                "INSERT INTO settings (key, value) VALUES (?, ?)"
                " ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                list(values.items()))
            conn.commit()
        finally:
            conn.close()


def get_stored_settings():
    """Chỉ các khóa thật sự đã lưu trong DB (không gộp DEFAULTS).

    Giao diện dùng bản này để hiện ô trống khi người dùng chưa
    đặt gì, thay vì hiện giá trị mặc định như thể họ đã nhập."""
    with _LOCK:
        conn = _connect()
        try:
            rows = conn.execute("SELECT key, value FROM settings").fetchall()
        finally:
            conn.close()
    return {r["key"]: r["value"] for r in rows}


def delete_settings(keys):
    """Xóa khóa đã lưu để lần đọc sau về giá trị mặc định.

    Chỉ nhận khóa có trong DEFAULTS; khóa lạ bị bỏ qua."""
    keys = [k for k in keys if k in DEFAULTS]
    if not keys:
        return
    with _LOCK:
        conn = _connect()
        try:
            conn.executemany("DELETE FROM settings WHERE key = ?",
                             [(k,) for k in keys])
            conn.commit()
        finally:
            conn.close()


# ---------------- Logs ----------------

MAX_LOGS = 2000


def add_log(level, msg):
    msg = (msg or "").strip()
    if not msg:
        return
    with _LOCK:
        conn = _connect()
        try:
            conn.execute("INSERT INTO logs (ts, level, msg) VALUES (?,?,?)",
                         (int(time.time()), level, msg))
            conn.execute(
                "DELETE FROM logs WHERE id NOT IN"
                " (SELECT id FROM logs ORDER BY id DESC LIMIT ?)",
                (MAX_LOGS,))
            conn.commit()
        finally:
            conn.close()


def list_logs(since_id=0, limit=200):
    with _LOCK:
        conn = _connect()
        try:
            rows = conn.execute(
                "SELECT * FROM logs WHERE id > ? ORDER BY id DESC LIMIT ?",
                (since_id, limit)).fetchall()
            return [_row_dict(r) for r in reversed(rows)]
        finally:
            conn.close()


def clear_logs():
    """Xóa toàn bộ nhật ký. Trả về số dòng đã xóa.
    Lưu ý: bảng logs không dùng AUTOINCREMENT nên sau khi xóa hết,
    id sẽ chạy lại từ 1 — giao diện phải load lại từ đầu (since=0)
    sau khi dọn, không dùng lastLogId cũ."""
    with _LOCK:
        conn = _connect()
        try:
            cur = conn.execute("DELETE FROM logs")
            conn.commit()
            return cur.rowcount
        finally:
            conn.close()
