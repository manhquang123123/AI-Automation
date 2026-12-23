"""Danh sách video cần làm. Ba kiểu:

  reel     link Reel/video Facebook của Page khác -> làm lại thành video mới
  youtube  link YouTube -> viết kịch bản cảnh rồi tạo video mới
  text     chỉ có lời mô tả (chỉ làm được bằng aigiare)

Hai nơi làm (provider): "muse" = tài khoản Muse, chạy ở file này, mỗi tài khoản
1 video một lúc; "aigiare" = API trả tiền, chạy ở video_paid.py.
Làm xong thì video vào lịch đăng của Page đã chọn (AI viết caption, và bài
WordPress nếu Page có làm), dừng ở Chờ duyệt như mọi bài AI khác.

Trạng thái: waiting -> making -> done | error."""

import os
import re
import threading
import time
from urllib.parse import quote

import requests

import aigiare
import aigiare_models
import muse2api_link
import paths
import page_language
import posting
import webapp_db as db

VIDEO_DIR = paths.data_path("videos")
POLL_SECONDS = 6
SECONDS_CHOICES = (10, 15, 20, 30)
ASPECTS = ("auto", "9:16", "16:9")
PROVIDERS = {"muse": "tài khoản Muse", "aigiare": "aigiare"}
MAX_LINKS = 100
MAX_AUTO_RETRIES = 2
YT_ID_RE = re.compile(r"(?:v=|/shorts/|youtu\.be/|/embed/|/live/)([A-Za-z0-9_-]{11})")
REEL_ID_RE = re.compile(r"/(?:reels?|videos)/(?:[^/?#]+/)?(\d{6,})")
_QUOTA_RE = re.compile(r"limit|quota|credit|exceed|too many|429|hết lượt|giới hạn|"
                       r"insufficient|maximum|used up", re.I)
QUOTA_REST = 7 * 86400      # hết lượt tuần
ERROR_REST = 1800           # lỗi khác: nghỉ 30 phút rồi thử lại

_COLS = ("page_id", "state", "job_id", "account_id", "account_label", "step",
         "progress", "error", "source_caption", "title", "video_file",
         "queue_id", "auto_retries", "prompt", "payload", "idem", "cost", "model",
         "model_id", "seconds", "aspect", "resolution", "has_text")
_NEW_COLS = (("provider", "TEXT NOT NULL DEFAULT 'muse'"), ("resolution", "TEXT NOT NULL DEFAULT '720p'"),
             ("payload", "TEXT NOT NULL DEFAULT ''"), ("idem", "TEXT NOT NULL DEFAULT ''"),
             ("cost", "INTEGER NOT NULL DEFAULT 0"), ("model", "TEXT NOT NULL DEFAULT ''"),
             ("model_id", "TEXT NOT NULL DEFAULT ''"), ("has_text", "INTEGER NOT NULL DEFAULT 0"))
_wake = threading.Event()
_finish_lock = threading.Lock()     # nhiều video xong cùng lúc không giành 1 khung giờ
_thread = None


# ---------------- Dữ liệu ----------------

def init():
    db.run("""CREATE TABLE IF NOT EXISTS video_jobs (
        id INTEGER PRIMARY KEY,
        kind TEXT NOT NULL,
        url TEXT NOT NULL,
        source_id TEXT NOT NULL DEFAULT '',
        page_id INTEGER NOT NULL DEFAULT 0,
        make_wp INTEGER NOT NULL DEFAULT 0,
        seconds INTEGER NOT NULL DEFAULT 15,
        aspect TEXT NOT NULL DEFAULT 'auto',
        prompt TEXT NOT NULL DEFAULT '',
        slot_date TEXT NOT NULL DEFAULT '',
        slot_time TEXT NOT NULL DEFAULT 'auto',
        state TEXT NOT NULL DEFAULT 'waiting',
        job_id TEXT NOT NULL DEFAULT '',
        account_id TEXT NOT NULL DEFAULT '',
        account_label TEXT NOT NULL DEFAULT '',
        step TEXT NOT NULL DEFAULT '',
        progress INTEGER NOT NULL DEFAULT 0,
        error TEXT NOT NULL DEFAULT '',
        title TEXT NOT NULL DEFAULT '',
        source_caption TEXT NOT NULL DEFAULT '',
        video_file TEXT NOT NULL DEFAULT '',
        queue_id INTEGER NOT NULL DEFAULT 0,
        auto_retries INTEGER NOT NULL DEFAULT 0,
        created_at INTEGER NOT NULL,
        updated_at INTEGER NOT NULL)""")
    db.run("""CREATE TABLE IF NOT EXISTS account_marks (
        account_id TEXT PRIMARY KEY,
        until_ts INTEGER NOT NULL,
        note TEXT NOT NULL DEFAULT '')""")
    have = {r["name"] for r in db.run("PRAGMA table_info(video_jobs)", fetch=True)}
    for name, kind in _NEW_COLS:
        if name not in have:
            db.run(f"ALTER TABLE video_jobs ADD COLUMN {name} {kind}")
    aigiare.init()


def provider():
    """Nơi làm video theo Cài đặt."""
    want = db.get_all_settings()["video_provider"]
    return want if want in PROVIDERS else "aigiare"


def parallel():
    try:
        return max(1, min(10, int(db.get_all_settings()["video_parallel"])))
    except ValueError:
        return 2


def choices(where, m=None, kind=None):
    """{seconds, resolutions, aspects} chọn được. Danh sách rỗng: không có gì để
    chọn. m là mô hình aigiare đang dùng."""
    if where == "aigiare":
        return aigiare_models.choices(m, kind)
    return {"seconds": list(SECONDS_CHOICES), "resolutions": [], "aspects": ["9:16", "16:9", "auto"]}


def check_settings(data):
    """Lỗi của các mục cài đặt video sắp lưu | None. Chỉ soi mục vừa đổi, để
    web aigiare chết hay gỡ mô hình cũ vẫn lưu được các mục khác."""
    now = db.get_all_settings()
    names = ("video_provider", "video_model", "video_seconds", "video_aspect", "video_resolution")
    new = {k: str(data[k]).strip() for k in names if k in data and str(data[k]).strip() != now[k]}
    data.update(new)
    if new.get("video_provider", "aigiare") not in PROVIDERS:
        return "nơi làm video phải là aigiare hoặc muse"
    if new:
        both = {**now, **new}
        where = both["video_provider"]
        try:
            if "video_model" in new:
                m = aigiare_models.get(both["video_model"])
                if m["type"] != "video" or not aigiare_models.choices(m)["kinds"]:
                    return f"tool không làm video được bằng mô hình {both['video_model']}"
            resolve(*(new.get(k) for k in ("video_seconds", "video_aspect", "video_resolution")),
                    where if where in PROVIDERS else None, both["video_model"])
        except ValueError as e:
            return str(e)
        except (aigiare.Wait, aigiare.Unsure):
            pass                    # web đang chết: cứ lưu, lúc làm video sẽ kiểm tra lại
    if "video_daily_limit" in data:
        text = str(data["video_daily_limit"]).strip()
        if re.fullmatch(r"\d{1,3}([.,]\d{3})+", text):      # 20.000
            text = re.sub(r"[.,]", "", text)
        if not re.fullmatch(r"\d{1,9}", text):
            return "hạn mức tiền mỗi ngày phải là số, ví dụ 20000"
        data["video_daily_limit"] = text
    return None


def get(job_id):
    rows = db.run("SELECT * FROM video_jobs WHERE id = ?", (job_id,), fetch=True)
    return rows[0] if rows else None


def list_jobs(limit=300):
    return db.run("SELECT v.*, p.name AS page_name FROM video_jobs v"
                  " LEFT JOIN pages p ON p.id = v.page_id"
                  " ORDER BY v.id DESC LIMIT ?", (limit,), fetch=True)


def update(row_id, /, **fields):       # "/" vì bảng cũng có cột tên job_id
    bad = set(fields) - set(_COLS)
    if bad:
        raise KeyError(f"cột lạ: {bad}")
    sets = ", ".join(f"{k} = ?" for k in fields)
    db.run(f"UPDATE video_jobs SET {sets}, updated_at = ? WHERE id = ?",
           (*fields.values(), int(time.time()), row_id))


def parse_link(url):
    """(kind, source_id) hoặc None nếu không phải link làm được video."""
    url = (url or "").strip()
    if not re.match(r"^https?://\S+$", url):
        return None
    m = YT_ID_RE.search(url)
    if m and "youtu" in url:
        return "youtube", m.group(1)
    if re.search(r"^https?://([\w-]+\.)*(facebook\.com|fb\.watch)/", url):
        m = REEL_ID_RE.search(url)
        return "reel", m.group(1) if m else url
    return None


def resolve(seconds=None, aspect=None, resolution=None, where=None, model=None, kind=None, snap=False):
    """Điền chỗ trống theo Cài đặt rồi kiểm tra với mô hình sẽ dùng. Mục lấy từ
    Cài đặt mà mô hình không có thì lấy mức gần nhất; mục được yêu cầu rõ thì
    báo lỗi (snap=True: cũng lấy mức gần nhất).
    Trả về (nơi làm, giây, khung hình, độ nét, mô hình | None)."""
    s = db.get_all_settings()
    where = where or provider()
    if where not in PROVIDERS:
        raise ValueError("nơi làm video phải là muse hoặc aigiare")
    try:
        want_sec = int(seconds or s["video_seconds"])
    except (TypeError, ValueError):
        raise ValueError("thời lượng phải là số")
    want_asp = str(aspect or s["video_aspect"])
    want_res = str(resolution or s["video_resolution"])
    want_res = aigiare_models.canon_res(want_res) or want_res
    if where == "aigiare":
        m = aigiare_models.get(model or s["video_model"])
        c, who = aigiare_models.choices(m, kind), aigiare_models.name(m)
        if m["type"] != "video" or not c["kinds"]:
            raise ValueError(f"tool không làm video được bằng {who}, hãy chọn mô hình khác")
        got = aigiare_models.fit(m, want_sec, want_res, want_asp, kind)
    else:
        m, c, who = None, choices("muse"), "acc Muse"
        got = (min(SECONDS_CHOICES, key=lambda x: (abs(x - want_sec), x)), "720p",
               want_asp if want_asp in c["aspects"] else "9:16")
    for given, want, have, allowed, unit in ((seconds, want_sec, got[0], c["seconds"], " giây"),
                                             (resolution, want_res, got[1], c["resolutions"] or ["720p"], ""),
                                             (aspect, want_asp, got[2], c["aspects"], "")):
        if given and want != have and not snap:
            raise ValueError(f"{who} không có {want}{unit}, chọn " + ", ".join(map(str, allowed)) + unit)
    return where, got[0], got[2], got[1], m


def add(links, page_id=0, make_wp=None, seconds=None, aspect=None, prompt="",
        slot_date="", slot_time="auto", where=None, resolution=None, model=None):
    """Thêm link vào hàng đợi làm video. page_id = 0: chỉ làm, không lên lịch.
    Link rỗng ("") = làm từ lời mô tả ở prompt. Ô nào bỏ trống thì lấy theo Cài
    đặt. Trả về ([id], [dòng bị bỏ + lý do])."""
    page = db.get_page(int(page_id)) if page_id else None
    if page_id and page is None:
        raise ValueError("không thấy Page")
    where = where or provider()
    if where == "aigiare" and not aigiare.key():
        raise ValueError("chưa điền key aigiare ở Cài đặt. Điền key, hoặc chọn làm bằng acc Muse")
    try:
        where, seconds, aspect, resolution, m = resolve(seconds, aspect, resolution, where, model)
    except (aigiare.Wait, aigiare.Unsure) as e:
        raise ValueError(f"chưa xem được mô hình trên aigiare: {e}. Thử lại sau ít phút")
    prompt = (prompt or "").strip()[:4000]
    if len(links) > MAX_LINKS:
        raise ValueError(f"tối đa {MAX_LINKS} link mỗi lần")
    if make_wp is None:
        make_wp = bool(page and page.get("make_wp", 1))
    ids, skipped, now = [], [], int(time.time())
    for url in dict.fromkeys(u.strip() for u in links):
        found = parse_link(url) if url else ("text", "")
        if not url and (where != "aigiare" or not prompt):
            skipped.append("chưa có link video nào" if not prompt else
                           "làm video từ lời mô tả chỉ dùng được với aigiare")
            continue
        if found is None:
            skipped.append(f"{url[:80]} — không phải link video Facebook hoặc YouTube")
            continue
        kind, source_id = found
        if m:
            try:
                aigiare_models.plan(m, kind, seconds, resolution, "9:16" if aspect == "auto" else aspect)
            except ValueError as e:
                skipped.append(str(e))
                continue
        if url and db.run("SELECT 1 FROM video_jobs WHERE kind = ? AND source_id = ? AND page_id = ?"
                  " AND state IN ('waiting','making')", (kind, source_id, int(page_id or 0)),
                  fetch=True):
            skipped.append(f"{url[:80]} — đang có trong danh sách")
            continue
        ids.append(db.run(
            "INSERT INTO video_jobs (kind, url, source_id, page_id, make_wp, seconds,"
            " aspect, prompt, slot_date, slot_time, step, provider, resolution, model_id, model,"
            " created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (kind, url, source_id, int(page_id or 0), 1 if make_wp else 0, seconds,
             aspect, prompt, slot_date or "", slot_time or "auto",
             "Đang chờ tới lượt", where, resolution, m["id"] if m else "",
             aigiare_models.name(m) if m else "", now, now)))
        if url:
            db.mark_source(kind, source_id)
    if ids:
        _wake_up(where)
    return ids, skipped


def _wake_up(where, job_id=0):
    if where == "aigiare":
        import video_paid
        video_paid.wake(job_id)
    else:
        _wake.set()


def _drop_job(item):
    job_id = item["job_id"]
    if item["provider"] == "aigiare":
        import video_paid
        video_paid.drop(item)
    elif job_id:
        try:
            _api("DELETE", f"/studio/jobs/{job_id}", timeout=10)
        except requests.RequestException:
            pass        # muse2api đang tắt: việc cũ nằm lại, vô hại


def _drop_video(path):
    """Chỉ xoá file nằm trong data/videos và không còn bài nào cần."""
    if (not path or db.video_path_in_use(path)
            or os.path.dirname(os.path.abspath(path)) != os.path.abspath(VIDEO_DIR)):
        return
    try:
        os.remove(path)
    except OSError:
        pass


def remake(item):
    """Làm lại từ đầu. Riêng đơn aigiare đã trả tiền mà chưa lấy được file thì
    chỉ hỏi và tải lại đơn đó."""
    if item["provider"] == "aigiare" and item["state"] == "error" and item["job_id"]:
        update(item["id"], state="making", error="", step="Đang lấy lại video đã trả tiền")
        return _wake_up("aigiare", item["id"])
    _drop_job(item)
    _drop_video(item["video_file"])
    update(item["id"], state="waiting", job_id="", account_id="", account_label="",
           video_file="", progress=0, step="Đang chờ tới lượt", error="",
           auto_retries=0, queue_id=0, payload="", idem="", cost=0, model="")
    _wake_up(item["provider"], item["id"])


def set_model(item, mid):
    """Đổi mô hình cho video chưa đặt đơn (vd mô hình cũ đang bảo trì) rồi làm
    lại. Giây, nét, khung không có ở mô hình mới thì lấy mức gần nhất."""
    if item["provider"] != "aigiare" or item["state"] not in ("waiting", "error") or item["job_id"] or item["idem"]:
        raise ValueError("chỉ đổi được mô hình khi video chưa đặt đơn ở aigiare")
    try:
        _w, seconds, aspect, resolution, m = resolve(item["seconds"], item["aspect"], item["resolution"],
                                                     "aigiare", mid, item["kind"], snap=True)
    except (aigiare.Wait, aigiare.Unsure) as e:
        raise ValueError(f"chưa xem được mô hình này: {e}")
    aigiare_models.plan(m, item["kind"], seconds, resolution, "9:16" if aspect == "auto" else aspect)
    update(item["id"], model_id=m["id"], seconds=seconds, aspect=aspect, resolution=resolution)
    remake(get(item["id"]))
    update(item["id"], model=aigiare_models.name(m))


def delete(item):
    _drop_job(item)
    _drop_video(item["video_file"])
    db.run("DELETE FROM video_jobs WHERE id = ?", (item["id"],))


# ---------------- Tài khoản Muse ----------------

def _api(method, path, timeout=60, **kw):
    _folder, port, key = muse2api_link._conn()
    return muse2api_link._session.request(
        method, muse2api_link._base(port) + path,
        headers=muse2api_link._headers(key), timeout=timeout, **kw)


def accounts():
    """[{id, label (email đã che), enabled, ok, note, rest_until}]"""
    resp = _api("GET", "/admin/accounts", timeout=10)
    if resp.status_code != 200:
        raise RuntimeError(muse2api_link._error_text(resp))
    marks = {r["account_id"]: r for r in db.run("SELECT * FROM account_marks", fetch=True)}
    out = []
    for n, a in enumerate(resp.json().get("accounts", []), 1):
        mark = marks.get(a["id"])
        active = bool(mark and mark["until_ts"] > time.time())
        label = re.sub(r"(?<=^..)[^@]*(?=@)", "***", str(a.get("label") or a["id"]))
        out.append({"id": a["id"], "label": f"#{n} {label}",
                    "enabled": bool(a.get("enabled", True)), "ok": a.get("ok"),
                    "note": (mark["note"] if active else a.get("note") or "")[:200],
                    "rest_until": mark["until_ts"] if active else 0})
    return out


def clear_mark(account_id=None):
    if account_id:
        db.run("DELETE FROM account_marks WHERE account_id = ?", (account_id,))
    else:
        db.run("DELETE FROM account_marks")
    _wake.set()


# ---------------- Vòng xử lý ----------------

def _submit(item, account):
    s = db.get_all_settings()
    prompt = " ".join(x for x in (item["prompt"].strip() or s["video_prompt"].strip(),
                                  page_language.speech(item["page_id"])) if x)
    if item["kind"] == "reel":
        body = {"parts": ["remake"], "urls": item["url"], "opts": {
            "proxy": s["scrape_proxy"].strip(),
            "remake": {"seconds": item["seconds"], "aspect": item["aspect"], "prompt": prompt,
                       "base_prompt": s["video_base_prompt"], "use_frames": True}}}
    else:
        body = {"parts": ["video"], "urls": item["url"], "opts": {
            "seconds": item["seconds"], "prompt": prompt, "max_chars": 3000, "use_thumb": True,
            "aspect": "9:16" if item["aspect"] == "auto" else item["aspect"]}}
    if account:
        body["opts"]["account_id"] = account["id"]
    resp = _api("POST", "/studio/jobs", json=body)
    if resp.status_code != 200:
        return _fail(item, muse2api_link._error_text(resp))
    data = resp.json()
    if not data.get("jobs"):
        return _fail(item, "; ".join(data.get("errors") or []) or "muse2api không nhận link")
    update(item["id"], state="making", job_id=data["jobs"][0]["id"], error="",
           account_id=account["id"] if account else "", progress=2,
           account_label=account["label"] if account else "", step="Đã gửi cho Muse")


def _download(item, filename):
    os.makedirs(VIDEO_DIR, exist_ok=True)
    dest = os.path.join(VIDEO_DIR, f"video_{item['id']}_{int(time.time())}.mp4")
    tmp = dest + ".tmp"
    try:
        with _api("GET", "/v1/media/" + quote(filename), timeout=600, stream=True) as resp:
            if resp.status_code != 200:
                raise RuntimeError(f"tải video lỗi HTTP {resp.status_code}")
            with open(tmp, "wb") as f:
                for chunk in resp.iter_content(1 << 20):
                    f.write(chunk)
        if not os.path.getsize(tmp):
            raise RuntimeError("video tải về bị rỗng")
        os.replace(tmp, dest)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    return dest


def _source_text(item, job):
    """Chữ để AI dựa vào khi viết caption/bài: caption gốc của Reel, hoặc
    tiêu đề + lời thoại của video YouTube."""
    caption = (job.get("caption") or "").strip()
    title = (job.get("title") or item["title"] or "").strip()
    if item["kind"] == "youtube":
        import yt_to_wp_story as ytw
        proxy = db.get_all_settings()["transcript_proxy"].strip() or None
        text, err = ytw.fetch_transcript(item["source_id"], proxy=proxy)
        if not err and text:
            caption = text
            update(item["id"], has_text=1)
    return title, "\n\n".join(x for x in (title, caption) if x)


def schedule(item, page_id=None):
    """Đưa video đã xong vào lịch đăng của Page. Trả về id bài. Video từ link
    YouTube có lời thoại và có làm WordPress thì thành bài YouTube bình thường:
    story viết theo prompt của Page, caption cắt từ story, đăng kèm video này."""
    page_id = int(page_id or item["page_id"] or 0)
    if not page_id:
        raise ValueError("chưa chọn Page để đăng video này")
    if item["state"] != "done" or not os.path.isfile(item["video_file"]):
        raise ValueError("video chưa làm xong hoặc file đã bị xoá")
    page = db.get_page(page_id)
    if page and item["slot_date"] and ":" in item["slot_time"] and (
            posting.slot_marker(page, item["slot_date"], item["slot_time"]) <= time.time() + posting.LEAD_SECONDS):
        db.add_log("info", f"Video #{item['id']} xong thì giờ đăng đã qua, chuyển sang khung giờ trống kế tiếp.")
        item = {**item, "slot_date": "", "slot_time": "auto"}
    if item["kind"] == "youtube" and item["make_wp"] and item["has_text"]:
        new_id = posting.create_youtube_post(
            page_id, item["url"], item["source_id"], item["video_file"], item["title"],
            item["slot_date"], item["slot_time"])
        update(item["id"], queue_id=new_id, page_id=page_id)
        return new_id
    source = item["source_caption"].strip()
    request = ("The post carries a short video. Write for that video."
               + ("" if source else " No description of the video is available: write a short, "
                  "general line that invites people to watch, and claim nothing specific."))
    make_wp = bool(item["make_wp"]) and bool(source)
    new_id, _d, _t = posting.create_ai_post(
        page_id, {"request": request, "source": source}, "video", make_wp=make_wp,
        slot_date=item["slot_date"], slot_time=item["slot_time"],
        video_file=item["video_file"], title=item["title"] or f"Video #{item['id']}")
    update(item["id"], queue_id=new_id, page_id=page_id)
    return new_id


def _finish(item, job):
    filename = (job.get("result") or {}).get("filename")
    if not filename:
        return _fail(item, "muse2api báo xong nhưng không có file video")
    update(item["id"], step="Đang tải video về", progress=96)
    path = _download(item, filename)
    if get(item["id"]) is None:             # bị xoá trong lúc tải
        return _drop_video(path)
    finish_file(item, path, *_source_text(item, job))


def finish_file(item, path, title, source):
    """Đã có file video: ghi nhận xong và đưa vào lịch của Page đã chọn."""
    update(item["id"], state="done", video_file=path, title=title[:300], progress=100,
           source_caption=source[:20000], step="Xong", error="")
    db.add_log("info", f"Video #{item['id']} đã làm xong.")
    if item["page_id"]:
        try:
            with _finish_lock:
                schedule(get(item["id"]))
        except Exception as e:  # noqa: BLE001 - video đã xong, không làm lại từ đầu
            update(item["id"], error=f"Video xong nhưng chưa lên lịch được: {e}")


def _fail(item, err_text, mark=True):
    """Lỗi: cho tài khoản nghỉ, tự gửi lại vài lần rồi mới báo lỗi thật."""
    if item["account_id"] and mark:
        quota = bool(_QUOTA_RE.search(err_text or ""))
        db.run("INSERT OR REPLACE INTO account_marks (account_id, until_ts, note) VALUES (?,?,?)",
               (item["account_id"], int(time.time()) + (QUOTA_REST if quota else ERROR_REST),
                ("Hết lượt: " if quota else "Lỗi: ") + err_text[:150]))
    _drop_job(item)
    tries = item["auto_retries"]
    if tries < MAX_AUTO_RETRIES:
        db.add_log("warn", f"Video #{item['id']}: {err_text[:300]} — tự làm lại "
                           f"({tries + 1}/{MAX_AUTO_RETRIES}).")
        return update(item["id"], state="waiting", job_id="", account_id="", account_label="",
                      auto_retries=tries + 1, progress=0, error="",
                      step=f"Bị lỗi, tự làm lại lần {tries + 1}")
    update(item["id"], state="error", error=err_text[:400], step="Lỗi")
    db.add_log("error", f"Video #{item['id']}: {err_text}")


def _poll(making):
    resp = _api("GET", "/studio/jobs")
    if resp.status_code != 200:
        raise RuntimeError(muse2api_link._error_text(resp))
    jobs = {j["id"]: j for j in resp.json().get("jobs", [])}
    for item in making:
        fresh = get(item["id"])
        if fresh is None or fresh["job_id"] != item["job_id"]:
            continue                        # vừa bị xoá / bấm làm lại
        job = jobs.get(item["job_id"])
        try:
            if job is None:
                _fail(item, "Không còn thấy việc này trong muse2api", mark=False)
            elif job["status"] == "failed":
                _fail(item, f"Muse làm lỗi — {job.get('error') or 'không rõ lý do'}")
            elif job["status"] == "completed":
                _finish(item, job)
            else:
                update(item["id"], step=str(job.get("step") or "")[:200],
                       progress=min(95, int(job.get("progress") or 0)))
        except Exception as e:  # noqa: BLE001 - 1 video lỗi không chặn video khác
            _fail(item, str(e), mark=False)


def _assign(waiting, making):
    limit = parallel()
    usable = [a for a in accounts() if a["enabled"] and a["ok"] is not False]
    busy = {i["account_id"] for i in making}
    free = [a for a in usable if not a["rest_until"] and a["id"] not in busy]
    # tài khoản làm gần đây nhất xếp cuối để chia đều
    last = {r["account_id"]: r["t"] for r in db.run(
        "SELECT account_id, MAX(updated_at) AS t FROM video_jobs GROUP BY account_id", fetch=True)}
    free.sort(key=lambda a: last.get(a["id"], 0))
    room = limit - len(making)
    for item in waiting:
        if room <= 0:
            break
        if not free:
            why = ("chưa có tài khoản Muse nào dùng được" if not usable else
                   "các tài khoản Muse đang bận hoặc đang nghỉ")
            update(item["id"], step=f"Đang chờ: {why}")
            continue
        _submit(item, free.pop(0))
        room -= 1


def tick():
    todo = db.run("SELECT * FROM video_jobs WHERE provider = 'muse' AND state IN ('waiting','making')"
                  " ORDER BY id", fetch=True)
    if not todo:
        return
    err = muse2api_link.ensure_running()
    if err:
        for item in todo:
            update(item["id"], step=f"Chờ muse2api: {err}"[:300])
        return
    making = [i for i in todo if i["state"] == "making"]
    if making:
        _poll(making)
        making = db.run("SELECT * FROM video_jobs WHERE provider = 'muse' AND state = 'making'", fetch=True)
    waiting = db.run("SELECT * FROM video_jobs WHERE provider = 'muse' AND state = 'waiting' ORDER BY id",
                     fetch=True)
    if waiting:
        _assign(waiting, making)


def _loop():
    while True:
        try:
            tick()
        except Exception as e:  # noqa: BLE001 - luồng không được chết
            db.add_log("warn", f"Hàng đợi video: {str(e)[:300]}")
            _wake.wait(60)
        _wake.wait(POLL_SECONDS)
        _wake.clear()


def start():
    global _thread
    if _thread is None:
        _thread = threading.Thread(target=_loop, daemon=True, name="videos")
        _thread.start()
    import video_paid
    video_paid.start()
