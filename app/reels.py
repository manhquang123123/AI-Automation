"""Cào danh sách Reel của một Page Facebook (link, lượt xem, caption, ngày
đăng) rồi chấm độ nổi so với mức thường của chính Page đó.

Facebook gửi sẵn dữ liệu trong khối "aggregated_fb_shorts": đợt đầu nằm
trong <script type="application/json">, các đợt sau trong gói /api/graphql/
khi cuộn. Nên chỉ cần cuộn và đọc gói dữ liệu, không mở từng reel.

Trình duyệt, đăng nhập và kho via dùng chung với fb_posts.py."""

import json
import random
import re
import statistics
import time

import fb_posts
import webapp_db as db

REEL_URL = "https://www.facebook.com/reel/{}/"
MAX_REELS = 2000            # giới hạn 1 Page mỗi lần cào
EMPTY_SCROLL_LIMIT = 8
MIN_POSTS_FOR_SCORE = 3     # ít hơn -> chưa đủ để tính trung vị

_SCRIPT_RE = re.compile(
    r'<script type="application/json"[^>]*>(.*?)</script>', re.DOTALL)
_UNITS = {
    "k": 10**3, "n": 10**3, "ng": 10**3, "nghìn": 10**3, "ngàn": 10**3,
    "m": 10**6, "tr": 10**6, "triệu": 10**6,
    "b": 10**9, "t": 10**9, "tỷ": 10**9, "tỉ": 10**9,
}


# ---------------- Đọc dữ liệu Facebook ----------------

def parse_view_count(text):
    """'33K' / '1,8 triệu' / '1.8M' / '1.234' -> số nguyên (None nếu chịu)."""
    s = str(text or "").replace("\xa0", " ").strip().lower()
    m = re.match(r"^(\d[\d.,]*)\s*([^\W\d_]*)", s)
    if not m:
        return None
    num, unit = m.group(1), m.group(2)
    mult = _UNITS.get(unit)
    if mult is None:
        return int(re.sub(r"\D", "", num))
    try:
        return int(round(float(num.replace(",", ".")) * mult))
    except ValueError:
        return None


def _reel_from_edge(edge):
    node = ((edge or {}).get("profile_reel_node") or {}).get("node") or {}
    video_id = (node.get("video") or {}).get("id")
    if not video_id or not str(video_id).isdigit():
        return None
    views_text = None
    for att in node.get("attachments") or []:
        views_text = ((att or {}).get("media") or {}).get("play_count_reduced")
        if views_text:
            break
    actors = node.get("actors") or []
    return {
        "reel_id": str(video_id),
        "page_name": (actors[0] or {}).get("name") if actors else None,
        "caption": (node.get("message") or {}).get("text") or "",
        "views": parse_view_count(views_text),
        "views_text": views_text,
        "created_time": node.get("creation_time"),
    }


def _extract(obj):
    """Duyệt 1 gói JSON -> (danh sách reel, has_next_page | None)."""
    reels, has_next = [], None
    stack = [obj]
    while stack:
        cur = stack.pop()
        if isinstance(cur, list):
            stack.extend(reversed(cur))
            continue
        if not isinstance(cur, dict):
            continue
        coll = cur.get("aggregated_fb_shorts")
        if isinstance(coll, dict):
            for edge in coll.get("edges") or []:
                reel = _reel_from_edge(edge)
                if reel:
                    reels.append(reel)
            info = coll.get("page_info") or {}
            if "has_next_page" in info:
                has_next = bool(info["has_next_page"])
        stack.extend(reversed(list(cur.values())))
    return reels, has_next


def reels_from_text(text):
    """Trang HTML hoặc gói graphql (nhiều dòng JSON) -> (reels, has_next)."""
    pieces = (_SCRIPT_RE.findall(text) if text.lstrip().startswith("<")
              else text.split("\n"))
    reels, has_next = [], None
    for piece in pieces:
        if "aggregated_fb_shorts" not in piece and "has_next_page" not in piece:
            continue
        try:
            chunk = json.loads(piece)
        except ValueError:
            continue
        found, nxt = _extract(chunk)
        reels.extend(found)
        if nxt is not None:
            has_next = nxt
        # Dạng @defer: {"path": [.., "aggregated_fb_shorts"], "data": {"page_info": ..}}
        if isinstance(chunk, dict) and "aggregated_fb_shorts" in (chunk.get("path") or []):
            info = (chunk.get("data") or {}).get("page_info") or {}
            if "has_next_page" in info:
                has_next = bool(info["has_next_page"])
    return reels, has_next


def reels_url_for(slug):
    if slug.startswith("profile.php"):
        return f"https://www.facebook.com/{slug}&sk=reels_tab"
    return f"https://www.facebook.com/{slug}/reels/"


# ---------------- Dữ liệu ----------------

def init():
    db.run("""CREATE TABLE IF NOT EXISTS reels (
        reel_id TEXT PRIMARY KEY,
        page_slug TEXT NOT NULL,
        page_name TEXT,
        caption TEXT NOT NULL DEFAULT '',
        views INTEGER,
        views_text TEXT,
        created_time INTEGER,
        updated_at INTEGER NOT NULL)""")


def _save(reel, slug):
    db.run("INSERT INTO reels (reel_id, page_slug, page_name, caption, views,"
           " views_text, created_time, updated_at) VALUES (?,?,?,?,?,?,?,?)"
           " ON CONFLICT(reel_id) DO UPDATE SET"
           " page_slug = excluded.page_slug,"
           " views = COALESCE(excluded.views, views),"
           " views_text = COALESCE(excluded.views_text, views_text),"
           " caption = CASE WHEN length(excluded.caption) > 0"
           "   THEN excluded.caption ELSE caption END,"
           " updated_at = excluded.updated_at",
           (reel["reel_id"], slug, reel.get("page_name"), reel.get("caption") or "",
            reel.get("views"), reel.get("views_text"), reel.get("created_time"),
            int(time.time())))


def add_scores(rows):
    """score = lượt xem / trung vị lượt xem các reel KHÁC của cùng Page (bỏ
    chính nó để 1 reel viral không kéo trung vị lên). None = chưa đủ dữ liệu."""
    by_page = {}
    for r in rows:
        if r["views"] is not None:
            by_page.setdefault(r["page_slug"], []).append(r)
    for r in rows:
        r["score"] = None
    for group in by_page.values():
        if len(group) < MIN_POSTS_FOR_SCORE:
            continue
        for r in group:
            others = [x["views"] for x in group if x is not r]
            r["score"] = round(r["views"] / max(statistics.median(others), 1), 2)
    return rows


def list_reels():
    """Mọi reel, nổi nhất trên đầu. used = link đã đưa đi làm video."""
    rows = add_scores(db.run("SELECT * FROM reels", fetch=True))
    used = db.used_sources("reel")
    for r in rows:
        r["url"] = REEL_URL.format(r["reel_id"])
        r["used"] = r["reel_id"] in used
    rows.sort(key=lambda r: (r["score"] is not None, r["score"] or 0,
                             r["views"] or 0), reverse=True)
    return rows


def clear(slug=None):
    if slug:
        db.run("DELETE FROM reels WHERE page_slug = ?", (slug,))
    else:
        db.run("DELETE FROM reels")


# ---------------- Cào ----------------

def scrape_page(ctx, page, slug, max_reels, label=""):
    pending = []

    def on_response(response):
        if "/api/graphql" in response.url:
            pending.append(response)

    page.on("response", on_response)
    seen, empty = set(), 0
    try:
        page.goto(reels_url_for(slug), timeout=60000, wait_until="domcontentloaded")
        page.wait_for_timeout(3500)
        if not fb_posts._logged_in(ctx, page):
            raise fb_posts.SessionDead("Facebook đang đòi đăng nhập hoặc checkpoint — "
                                     "bấm Đăng nhập Facebook rồi cào lại.")
        texts = [page.content()]
        has_next = None
        while True:
            while pending:
                try:
                    texts.append(pending.pop(0).text())
                except Exception:  # noqa: BLE001
                    continue
            got = 0
            for text in texts:
                found, nxt = reels_from_text(text)
                if nxt is not None:
                    has_next = nxt
                for reel in found:
                    if reel["reel_id"] in seen or len(seen) >= max_reels:
                        continue
                    seen.add(reel["reel_id"])
                    got += 1
                    _save(reel, slug)
            texts = []
            empty = 0 if got else empty + 1
            fb_posts._set(message=f"{label}{slug}: đã thấy {len(seen)} reel")
            if (len(seen) >= max_reels or fb_posts._stop.is_set()
                    or (has_next is False and not got)
                    or empty >= EMPTY_SCROLL_LIMIT):
                return len(seen)
            page.evaluate("window.scrollBy(0, Math.round(window.innerHeight * 1.5))")
            if empty >= 3:      # kẹt: cuộn thẳng xuống đáy để kích tải thêm
                page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            page.wait_for_timeout(random.randint(1500, 3000))
    finally:
        page.remove_listener("response", on_response)
