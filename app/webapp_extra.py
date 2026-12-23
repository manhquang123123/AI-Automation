"""Các đường API ghép thêm vào web app: duyệt bài, bài AI viết, cào bài/Reel,
video Muse, tab Muse, AI Agent, Telegram, báo cáo.

webapp.Handler kế thừa ExtraRoutes; hàm route_extra() được gọi trước khi báo
"không có API này"."""

import os
import re
import threading
from urllib.parse import unquote

import requests

import agent_files
import agent_skills
import aigiare
import aigiare_models
import fb_posts
import gemini_agent
import image_paid
import muse_tab
import paths
import planner
import posting
import reels
import reports
import telegram_bot
import video_paid
import videos
import webapp_db as db
import webapp_worker as worker_mod
import yt_to_wp_story as ytw

DEFAULT_REWRITE = ("Rewrite the idea of the source material as a brand-new original post for this Page: a strong first "
                   "line, short paragraphs, natural voice.")


NOTES_MAX = 4000                        # sổ tay nhóm, sổ tay Page, điều AI tự ghi
PLAN_MODES = ("ask", "auto", "off")


class ApiError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.message = message
        self.status = status


def init():
    fb_posts.init()
    reels.init()
    videos.init()
    agent_skills.init()
    agent_files.init()
    planner.init()
    worker_mod.on_wait = lambda item_id: threading.Thread(
        target=telegram_bot.send_approval, args=(item_id,), daemon=True).start()


def start(url, may_run=None, refresh_stats=None):
    """Bật mọi việc nền sau khi web đã mở được cổng."""
    planner.may_run = may_run or planner.may_run
    planner.refresh_stats = refresh_stats
    gemini_agent.BASE_URL = url
    gemini_agent.start()
    videos.start()
    reports.start()
    planner.start()
    threading.Thread(target=fb_posts.keepalive_loop, args=(threading.Event(),),
                     daemon=True, name="keepalive").start()


def video_settings_changed():
    """Vừa đổi key, hạn mức...: hỏi lại ví và cho các video đang chờ chạy ngay."""
    aigiare.forget_wallet()
    video_paid.wake()


def check_notes(text):
    """Sổ tay được gửi cho Google và AI viết bài nên không nhận token, mật khẩu."""
    text = str(text or "").strip()
    if len(text) > NOTES_MAX:
        raise ApiError(f"sổ tay tối đa {NOTES_MAX} ký tự")
    found = gemini_agent.find_secret(text)
    if found:
        raise ApiError(f"sổ tay có vẻ chứa {found}, hãy bỏ phần đó: sổ tay được gửi cho AI đọc")
    return text


def _int_list(value, what):
    if not isinstance(value, list):
        raise ApiError(f"{what} phải là danh sách")
    try:
        return list(dict.fromkeys(int(v) for v in value))
    except (TypeError, ValueError):
        raise ApiError(f"{what} không hợp lệ")


def _links(value):
    lines = value if isinstance(value, list) else str(value or "").splitlines()
    return list(dict.fromkeys(str(x).strip() for x in lines if str(x).strip()))


def _page_name_map():
    return {p["id"]: p["name"] for p in db.list_pages()}


class ExtraRoutes:
    def route_extra(self, method, path, query):
        """Trả về True nếu đã xử lý."""
        if path.startswith("/api/muse/"):
            try:
                self._muse(method, path[len("/api/muse/"):])
            except muse_tab.MuseError as e:
                raise ApiError(str(e), status=e.status)
            return True
        for want, pattern, name in ROUTES:
            m = re.fullmatch(pattern, path)
            if m and want == method:
                try:
                    getattr(self, name)(*[int(g) for g in m.groups()], **({"query": query} if want == "GET" else {}))
                except ValueError as e:
                    raise ApiError(str(e))
                return True
        return False

    def _ok(self, **data):
        return self._send_json({"ok": True, **data})

    # -- Duyệt bài --
    def _approve(self, item_id):
        self._require_leader()
        message = worker_mod.approve_item(item_id)
        self._mark_dirty()
        return self._ok(message=message)

    def _reject(self, item_id):
        self._require_leader()
        message = worker_mod.reject_item(item_id)
        self._mark_dirty()
        return self._ok(message=message)

    def _approve_many(self):
        self._require_leader()
        done, errors = 0, []
        for item_id in _int_list(self._read_json().get("ids"), "danh sách bài"):
            try:
                worker_mod.approve_item(item_id)
                done += 1
            except ValueError as e:
                errors.append(f"#{item_id}: {e}")
        self._mark_dirty()
        return self._ok(done=done, errors=errors)

    def _ready_image(self, item_id, query):
        """Ảnh sẽ đăng của bài (đã làm xong, đang chờ duyệt/chờ giờ)."""
        blob = db.get_ready_image(item_id) or db.get_item_push_image(item_id)
        if blob is None:
            raise ApiError("bài này chưa có ảnh", status=404)
        return self._send_bytes(blob, "image/jpeg")

    # -- Bài AI viết theo yêu cầu --
    def _create_ai(self):
        self._require_leader()
        data = self._read_json()
        page_ids = (_int_list(data["page_ids"], "danh sách Page") if "page_ids" in data
                    else _int_list([data.get("page_id")], "Page"))
        if not page_ids:
            raise ApiError("cần chọn Page")
        origin = "agent" if data.get("origin") == "agent" else "ai"
        # Ảnh hoặc video người dùng gửi cho AI Agent, dùng thay ảnh AI vẽ.
        row = agent_files.get(data["file_id"], "image", "video") if data.get("file_id") else None
        media = ({} if row is None else {"image": agent_files.blob(row)} if row["kind"] == "image"
                 else {"video_file": agent_files.path_of(row)})
        made, errors = [], []
        for pid in page_ids:
            try:
                new_id, d, t = posting.create_ai_post(
                    pid, data, origin, make_wp=None if data.get("make_wp") is None else bool(data["make_wp"]),
                    slot_date=str(data.get("slot_date") or ""), slot_time=str(data.get("slot_time") or "auto"), **media)
                made.append({"page_id": pid, "id": new_id, "slot_date": d, "slot_time": t})
            except ValueError as e:
                errors.append(str(e))
        if not made:
            raise ApiError("; ".join(dict.fromkeys(errors)))
        self._mark_dirty()
        return self._ok(**{k: made[0][k] for k in ("id", "slot_date", "slot_time")}, items=made, errors=errors)

    def _unposted(self, item_id):
        self._require_leader()
        item = db.get_item(item_id)
        if item is None:
            raise ApiError("không thấy bài", status=404)
        if item["status"] == "processing":
            raise ApiError("bài đang được viết hoặc đăng, đợi xong rồi đổi ảnh")
        if item["status"] not in ("pending", "error") or item.get("fb_post_id"):
            raise ApiError("bài đã lên Facebook nên không đổi được ảnh")
        return item

    def _set_image(self, item_id):
        """Gắn ảnh người dùng gửi cho AI Agent vào bài chưa đăng."""
        item = self._unposted(item_id)
        row = agent_files.get(self._read_json().get("file_id") or 0, "image")
        note = posting.set_image(item, agent_files.blob(row), agent_files.path_of(row))
        db.add_log("info", f"{worker_mod.item_label(item)} Đã gắn ảnh {row['name']}.")
        self._mark_dirty()
        return self._ok(note=note)

    def _ai_image(self, item_id):
        """Vẽ ảnh AI mới cho bài chưa lên Facebook (chạy nền)."""
        item = self._unposted(item_id)
        if item.get("video_file"):
            raise ApiError("bài này đăng video, không dùng ảnh")
        prompt = str(self._read_json().get("prompt") or "").strip()[:2000]
        worker_mod.apply_settings()
        threading.Thread(target=self._draw, args=(item_id, prompt), daemon=True).start()
        return self._ok()

    @staticmethod
    def _draw(item_id, prompt):
        import ai_writer
        item = db.get_item(item_id)
        label = worker_mod.item_label(item)
        page = db.get_page(item["page_id"])
        text = item.get("manual_caption") if item.get("manual") else item.get("fb_caption")
        try:
            if not prompt:
                prompt, err = ai_writer.write_image_prompt(
                    ai_writer.load(item) or {}, page, ytw.call_ai, text or item.get("video_title") or "")
                if err:
                    raise RuntimeError(err)
            blob, err = ai_writer.make_image(prompt)
            if err:
                raise RuntimeError(err)
        except Exception as e:  # noqa: BLE001 - luồng nền: ghi nhật ký thay vì chết
            db.add_log("error", f"{label} Vẽ ảnh lỗi: {str(e)[:300]}")
            return
        fresh = db.get_item(item_id)
        if fresh is None or fresh.get("fb_post_id"):
            return
        posting.set_image(fresh, blob)
        db.add_log("info", f"{label} Đã vẽ xong ảnh mới.")

    # -- AI viết bài: thử nhà cung cấp đang chọn --
    def _test_ai(self):
        """Thử 1 nhà cung cấp bằng khoá/model đã lưu."""
        provider = str(self._read_json().get("ai_provider") or "") or db.get_all_settings()["ai_provider"]
        worker_mod.apply_settings()
        text, err, _u = ytw._call_ai_once(provider, "Reply with exactly: OK", False)
        if err:
            raise ApiError(f"AI lỗi: {str(err)[:400]}")
        return self._ok(text=(text or "").strip()[:80], provider=provider)

    # -- Cào bài / Reel --
    def _scrape_list(self, query, what):
        rows = fb_posts.list_posts() if what == "posts" else reels.list_reels()
        sources = {}
        for r in rows:
            s = sources.setdefault(r["page_slug"], {"slug": r["page_slug"], "name": r["page_name"] or r["page_slug"], "n": 0})
            s["n"] += 1
        return self._ok(items=rows[:3000], total=len(rows), sources=sorted(sources.values(), key=lambda s: -s["n"]))

    def _scrape_posts(self, query):
        return self._scrape_list(query, "posts")

    def _scrape_reels(self, query):
        return self._scrape_list(query, "reels")

    def _scrape_status(self, query):
        return self._ok(status=fb_posts.status())

    def _scrape_start(self):
        data = self._read_json()
        what = "reels" if data.get("what") == "reels" else "posts"
        links = _links(data.get("links"))
        slugs, bad = [], []
        for link in links:
            slug = fb_posts.page_slug(link)
            (slugs.append(slug) if slug else bad.append(link[:80]))
        slugs = list(dict.fromkeys(slugs))
        if not slugs:
            raise ApiError("chưa có link Page Facebook hợp lệ" + (f": {', '.join(bad[:3])}" if bad else ""))
        if len(slugs) > 100:
            raise ApiError("tối đa 100 Page mỗi lần")
        try:
            count = max(1, min(1000, int(data.get("count") or 50)))
        except (TypeError, ValueError):
            raise ApiError("số bài phải là số")
        vias = _int_list(data["vias"], "danh sách luồng") if data.get("vias") else None
        err = fb_posts.start_scan(slugs, count, db.get_all_settings()["scrape_proxy"], vias, what)
        if err:
            raise ApiError(err, status=409)
        return self._ok(slugs=slugs, bad=bad)

    def _scrape_stop(self):
        fb_posts.stop()
        return self._ok()

    def _scrape_clear(self):
        data = self._read_json()
        (reels if data.get("what") == "reels" else fb_posts).clear(str(data.get("slug") or "") or None)
        return self._ok()

    def _scrape_use(self):
        """Bài đã cào -> bài mới: chia lần lượt cho các Page, hoặc Page nào
        cũng nhận mọi bài (every_page)."""
        self._require_leader()
        data = self._read_json()
        page_ids = _int_list(data.get("page_ids") or [], "danh sách Page")
        if not page_ids:
            raise ApiError("cần chọn Page để đăng")
        rows = {r["post_id"]: r for r in fb_posts.list_posts()}
        ids = [str(i) for i in (data.get("ids") or [])]
        if not ids:
            raise ApiError("chưa chọn bài nào")
        if len(ids) * (len(page_ids) if data.get("every_page") else 1) > 200:
            raise ApiError("tối đa 200 bài mới mỗi lần")
        made, skipped = [], []
        for n, pid in enumerate(ids):
            post = rows.get(pid)
            if post is None or not post["caption"].strip():
                skipped.append(f"{pid}: không có chữ để viết lại")
                continue
            ok = False
            for page_id in (page_ids if data.get("every_page") else [page_ids[n % len(page_ids)]]):
                try:
                    new_id, d, t = posting.create_ai_post(
                        page_id, {**data, "request": str(data.get("request") or "").strip() or DEFAULT_REWRITE,
                                  "source": post["caption"]}, "scrape",
                        make_wp=None if data.get("make_wp") is None else bool(data["make_wp"]),
                        slot_date=str(data.get("slot_date") or ""), slot_time=str(data.get("slot_time") or "auto"))
                    made.append({"post_id": new_id, "page_id": page_id, "us_time": f"{d} {t}".strip()})
                    ok = True
                except ValueError as e:
                    skipped.append(f"{pid}: {e}")
            if ok:
                db.mark_source("post", pid)
        self._mark_dirty()
        if not made:
            raise ApiError("; ".join(skipped[:3]) or "không tạo được bài nào")
        return self._ok(created=made, skipped=skipped)

    # -- Đăng nhập Facebook để cào, kho via --
    def _vias(self, query):
        s = db.get_all_settings()
        rows = [{**{k: v for k, v in via.items() if k != "proxy"}, "has_proxy": bool(via["proxy"])}
                for via in fb_posts.list_vias()]
        return self._ok(vias=rows, main=fb_posts.keepalive_state().get("main"),
                        main_ready=os.path.isdir(fb_posts.PROFILE_DIR),
                        settings={k: s[k] for k in s if k.startswith("scrape_") and k != "scrape_proxy"},
                        has_proxy=bool(s["scrape_proxy"]))

    def _via_save(self, via_id=0):
        data = self._read_json()
        proxy = str(data.get("proxy") or "").strip()
        if proxy:
            fb_posts.playwright_proxy(proxy)        # sai định dạng -> ValueError
        if via_id:
            old = fb_posts.get_via(via_id)
            if old is None:
                raise ApiError("không thấy via", status=404)
            # ô proxy để trống = giữ proxy cũ; muốn bỏ thì gửi clear_proxy
            keep = "" if data.get("clear_proxy") else proxy or old["proxy"]
            fb_posts.update_via(via_id, str(data.get("name") or old["name"]).strip(), keep, data.get("enabled"))
            return self._ok(id=via_id)
        return self._ok(id=fb_posts.add_via(data.get("name"), proxy))

    def _via_delete(self, via_id):
        if fb_posts.status()["running"]:
            raise ApiError("đang cào — bấm Dừng trước")
        fb_posts.delete_via(via_id)
        return self._ok()

    def _login_target(self):
        data = self._read_json()
        via_id = int(data.get("via_id") or 0)
        if via_id:
            via = fb_posts.get_via(via_id)
            if via is None:
                raise ApiError("không thấy via", status=404)
            return data, via["proxy"], via_id
        return data, db.get_all_settings()["scrape_proxy"], None

    def _scrape_login(self):
        _data, proxy, via_id = self._login_target()
        err = fb_posts.start_login(proxy, via_id)
        if err:
            raise ApiError(err, status=409)
        return self._ok()

    def _scrape_cookie(self):
        data, proxy, via_id = self._login_target()
        err = fb_posts.start_import_cookie(str(data.get("cookie") or ""), proxy, via_id)
        if err:
            raise ApiError(err, status=409)
        return self._ok()

    def _scrape_logout(self):
        fb_posts.logout_main()
        return self._ok()

    # -- Video --
    def _videos(self, query):
        rows = videos.list_jobs()
        for r in rows:
            r["has_file"] = bool(r["video_file"]) and os.path.isfile(r["video_file"])
            # đơn đã trả tiền mà chưa lấy được file: Làm lại không tốn thêm
            r["can_resume"] = r["state"] == "error" and bool(r["job_id"])
            r["can_switch"] = (r["provider"] == "aigiare" and r["state"] in ("waiting", "error")
                               and not r["job_id"] and not r["idem"])
            for k in ("video_file", "payload", "idem"):
                r.pop(k)
        return self._ok(items=rows)

    def _video_quote(self, query):
        """Giá 1 video với lựa chọn đang có trên giao diện, chưa tốn tiền."""
        only = "reel" if query.get("kind") == "reel" else None      # chỉ làm lại Reel
        try:
            where, seconds, aspect, resolution, m = videos.resolve(
                query.get("seconds"), query.get("aspect"), query.get("resolution"), query.get("provider"),
                query.get("model"), only, snap=query.get("snap") == "1")
        except (ValueError, aigiare.Wait, aigiare.Unsure) as e:
            return self._ok(error=str(e))
        out = {}
        for kind in aigiare_models.WHAT if m else ():
            try:
                q = aigiare_models.quote(m["id"], kind, seconds, resolution, aspect)
                out[kind] = {k: q[k] for k in ("name", "price", "eta", "down")}
            except (ValueError, aigiare.Wait, aigiare.Unsure) as e:
                out[kind] = {"error": getattr(e, "short", str(e))}
        if m:
            out.update(model=m["id"], name=aigiare_models.name(m), down=aigiare.down(m))
        return self._ok(provider=where, seconds=seconds, aspect=aspect, resolution=resolution,
                        choices=videos.choices(where, m, only), **out)

    def _aigiare_models(self, query):
        """Mô hình chọn được trên aigiare kèm giá. id=...: chỉ 1 mô hình, kể cả
        mã tự nhập."""
        kind, mid = "image" if query.get("type") == "image" else "video", (query.get("id") or "").strip()
        s, only = db.get_all_settings(), "reel" if query.get("kind") == "reel" else None
        if mid:
            try:
                rows, error = [aigiare_models.get(mid)], ""
            except (ValueError, aigiare.Wait, aigiare.Unsure) as e:
                return self._ok(items=[], error=str(e))
        else:
            rows, error = aigiare_models.load(kind)
        if kind == "image":
            items = [aigiare_models.image_card(m) for m in rows if m["type"] == kind]
        else:
            seconds = str(query.get("seconds") or s["video_seconds"])
            ask = (int(seconds) if seconds.isdigit() else 10, query.get("resolution") or s["video_resolution"],
                   query.get("aspect") or s["video_aspect"], only)
            items = [aigiare_models.video_card(m, *ask) for m in rows if m["type"] == kind]
        items = [i for i in items if i]
        if mid and not items:
            error = f"tool chưa dùng được mô hình {mid} để làm " + ("ảnh" if kind == "image" else "video")
        return self._ok(items=items, error=error)

    def _video_wallet(self, query):
        return self._ok(provider=videos.provider(), **aigiare.wallet(fresh=query.get("fresh") == "1"))

    def _videos_add(self):
        self._require_leader()
        data = self._read_json()
        links, page_ids = _links(data.get("links")), _int_list(data.get("page_ids") or [], "danh sách Page")
        if not links:           # không có link: làm từ lời mô tả
            if not str(data.get("prompt") or "").strip():
                raise ApiError("dán link video, hoặc viết mô tả video muốn làm")
            links = [""]
        share, ids, skipped = [[] for _ in page_ids or [0]], [], []
        for n, link in enumerate(links):
            for i in (range(len(share)) if data.get("every_page") else [n % len(share)]):
                share[i].append(link)
        choice = {k: str(data.get(k) or "") or None for k in ("seconds", "aspect", "resolution")}
        for page_id, part in zip(page_ids or [0], share):
            if not part:
                continue
            new, bad = videos.add(part, page_id, None if data.get("make_wp") is None else bool(data["make_wp"]),
                                  prompt=str(data.get("prompt") or ""), slot_date=str(data.get("slot_date") or ""),
                                  slot_time=str(data.get("slot_time") or "auto"),
                                  where=str(data.get("provider") or "") or None,
                                  model=str(data.get("model") or "") or None, **choice)
            ids += new
            skipped += bad
        if not ids:
            raise ApiError("; ".join(skipped[:3]) or "không thêm được video nào")
        return self._ok(ids=ids, skipped=list(dict.fromkeys(skipped)))

    def _video_of(self, video_id):
        item = videos.get(video_id)
        if item is None:
            raise ApiError("không thấy video", status=404)
        return item

    def _video_redo(self, video_id):
        self._read_json()
        item = self._video_of(video_id)
        if item["state"] == "making":
            raise ApiError("video đang làm dở")
        videos.remake(item)
        return self._ok(message="đã xếp làm lại")

    def _video_model(self, video_id):
        videos.set_model(self._video_of(video_id), str(self._read_json().get("model") or ""))
        return self._ok(message="đã đổi mô hình")

    def _video_schedule(self, video_id):
        self._require_leader()
        page_id = int(self._read_json().get("page_id") or 0)
        new_id = videos.schedule(self._video_of(video_id), page_id or None)
        self._mark_dirty()
        return self._ok(message=f"đã đưa vào lịch, bài #{new_id}", id=new_id)

    def _video_delete(self, video_id):
        videos.delete(self._video_of(video_id))
        return self._ok()

    def _video_file(self, video_id, query):
        path = self._video_of(video_id)["video_file"]
        if not path or not os.path.isfile(path):
            raise ApiError("video chưa có file", status=404)
        return self._send_media(path)

    def _queue_video(self, item_id, query):
        """Xem video sẽ đăng của 1 bài (chỉ file tool tự tạo hoặc gửi qua AI Agent)."""
        item = db.get_item(item_id)
        path = os.path.abspath((item or {}).get("video_file") or "")
        if (not item or os.path.dirname(path) not in (os.path.abspath(videos.VIDEO_DIR), os.path.abspath(agent_files.DIR))
                or not os.path.isfile(path)):
            raise ApiError("bài này không có video để xem", status=404)
        return self._send_media(path)

    def _send_media(self, path):
        """Gửi file video, hỗ trợ tua (Range)."""
        size = os.path.getsize(path)
        start, end, status = 0, size - 1, 200
        m = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range") or "")
        if m and (m.group(1) or m.group(2)):
            if m.group(1):
                start, end = int(m.group(1)), min(int(m.group(2) or end), end)
            else:
                start = max(0, size - int(m.group(2)))
            if start > end:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            status = 206
        self.send_response(status)
        self.send_header("Content-Type", agent_files.VIDEO_TYPES.get(os.path.splitext(path)[1].lower(), "video/mp4"))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()
        with open(path, "rb") as f:
            f.seek(start)
            left = end - start + 1
            try:
                while left > 0:
                    chunk = f.read(min(1 << 18, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
            except (ConnectionError, OSError):
                pass            # trình duyệt đóng/tua giữa chừng

    def _video_accounts(self, query):
        import muse2api_link
        running = bool(muse2api_link.status().get("running"))
        accounts, error = [], ""
        if running:
            try:
                accounts = videos.accounts()
            except Exception as e:  # noqa: BLE001 - chỉ để hiện lên giao diện
                error = str(e)[:300]
        return self._ok(running=running, accounts=accounts, error=error)

    def _muse(self, method, path):
        m = re.fullmatch(r"media/([^/]+)(/thumbnail)?", path)
        if m and method == "GET":
            return self._muse_media(m.group(1), bool(m.group(2)))
        body = self._read_json() if method in ("POST", "PUT") else {}
        return self._send_json({"ok": True, "data": muse_tab.handle(method, path, body)})

    def _muse_media(self, name, thumb):
        with muse_tab.media(name, thumb, self.headers.get("Range")) as resp:
            kind = resp.headers.get("Content-Type", "").split(";")[0]
            self.send_response(resp.status_code)
            self.send_header("Content-Type", kind if re.match(r"(image/(?!svg)|video/)", kind)
                             else "application/octet-stream")
            for h in ("Content-Length", "Content-Range", "Accept-Ranges"):
                if resp.headers.get(h):
                    self.send_header(h, resp.headers[h])
            self.send_header("Cache-Control", "private, max-age=3600")
            self.end_headers()
            try:
                for chunk in resp.iter_content(1 << 18):
                    self.wfile.write(chunk)
            except (OSError, requests.RequestException):
                self.close_connection = True    # trình duyệt đóng/tua giữa chừng

    def _video_wake(self):
        videos.clear_mark(str(self._read_json().get("id") or "") or None)
        return self._ok()

    # -- AI Agent --
    def _agent(self, query):
        s = db.get_all_settings()
        return self._ok(
            messages=[{"id": m["id"], "ts": m["ts"], "role": m["role"], "content": m["content"],
                       "files": [self._file_info(agent_files.find(i)) for i in agent_files.of_message(m)]}
                      for m in db.list_agent_messages(80)],
            live=gemini_agent.live(), memory=gemini_agent.read_memory(), has_key=bool(s["gemini_key"]),
            model=s["gemini_agent_model"], enabled=s["gemini_agent_enabled"] == "1",
            interval_hours=s["gemini_agent_interval_hours"], commands=agent_skills.list_commands(),
            schedules=[{**r, "next_run_text": agent_skills.fmt(r["next_run"]) if r["enabled"] else ""}
                       for r in agent_skills.list_schedules()],
            telegram=telegram_bot.ready())

    @staticmethod
    def _file_info(row):
        return {k: row[k] for k in ("id", "name", "kind", "note")} if row else None

    def _agent_upload(self):
        """Nhận 1 file gửi kèm: thân request là chính file, tên nằm ở X-File-Name."""
        left = int(self.headers.get("Content-Length") or 0)

        def read(n):
            nonlocal left
            chunk = self.rfile.read(min(n, left))
            left -= len(chunk)
            return chunk
        try:
            if left <= 0:
                raise ValueError("file rỗng")
            row = agent_files.save(unquote(self.headers.get("X-File-Name") or ""), read, left)
        except ValueError:
            while left > 0 and read(1 << 20):
                pass            # đọc nốt, không thì trình duyệt không nhận được câu báo lỗi
            raise
        return self._ok(file=self._file_info(row))

    def _agent_file(self, file_id, query):
        row = agent_files.find(file_id)
        if row is None:
            raise ApiError("không thấy file này", status=404)
        if row["kind"] == "video":
            return self._send_media(agent_files.path_of(row))
        return self._send_bytes(agent_files.blob(row), "image/jpeg" if row["kind"] == "image"
                                else "text/plain; charset=utf-8", "private, max-age=86400")

    def _agent_file_delete(self, file_id):
        row = agent_files.find(file_id)
        if row:
            agent_files.delete(row)
        return self._ok()

    def _agent_live(self, query):
        rows = db.list_agent_messages(1)
        return self._ok(live=gemini_agent.live(), last_id=rows[-1]["id"] if rows else 0)

    def _agent_chat(self):
        data = self._read_json()
        files = _int_list(data.get("file_ids") or [], "danh sách file")
        text = gemini_agent.check_message(data.get("message"), files)
        if gemini_agent.live()["busy"]:
            raise ApiError("AI đang làm việc trước — đợi xong rồi nhắn tiếp", status=409)
        gemini_agent._live.update(busy=True, steps=[])

        def work():
            try:
                gemini_agent.run_agent(text, files=files)
            except Exception as e:  # noqa: BLE001 - luồng nền: hiện lỗi vào khung chat
                db.add_agent_message("model", f"❌ {gemini_agent.scrub(str(e))}")
            finally:
                gemini_agent._live.update(busy=False)
        threading.Thread(target=work, daemon=True).start()
        return self._ok()

    def _agent_clear(self):
        gemini_agent.clear_chat()
        return self._ok()

    def _agent_memory(self):
        gemini_agent.write_memory(self._read_json().get("content"))
        return self._ok()

    def _agent_config(self):
        """Lưu key/model/tự chạy của Agent. Key chỉ ghi khi có gõ mới."""
        data, new = self._read_json(), {}
        key = str(data.get("gemini_key") or "").strip()
        model = str(data.get("model") or "").strip() or db.get_all_settings()["gemini_agent_model"]
        if not re.fullmatch(r"[\w.\-]{3,80}", model):
            raise ApiError("tên model không hợp lệ")
        if data.get("test"):
            use = key or db.get_all_settings()["gemini_key"]
            if not use:
                raise ApiError("chưa có Gemini API key")
            err = gemini_agent.test_connection(use, model)
            if err:
                raise ApiError(gemini_agent.scrub(err.replace(use, gemini_agent.HIDDEN)))
        if key:
            new["gemini_key"] = key
        new["gemini_agent_model"] = model
        if "enabled" in data:
            new["gemini_agent_enabled"] = "1" if data["enabled"] else "0"
        if "interval_hours" in data:
            try:
                hours = float(data["interval_hours"])
            except (TypeError, ValueError):
                raise ApiError("số giờ phải là số")
            if not 0.5 <= hours <= 168:
                raise ApiError("số giờ từ 0.5 đến 168")
            new["gemini_agent_interval_hours"] = f"{hours:g}"
        db.set_settings(new)
        worker_mod.apply_settings()
        return self._ok()

    def _agent_command(self):
        d = self._read_json()
        if d.get("delete"):
            agent_skills.delete_command(d.get("name"))
        else:
            found = gemini_agent.find_secret(f"{d.get('description')} {d.get('steps')}")
            if found:
                raise ApiError(f"nội dung có vẻ chứa {found}, không lưu được")
            agent_skills.save_command(d.get("name"), d.get("description"), d.get("steps"))
        return self._ok()

    def _agent_schedule(self):
        d = self._read_json()
        if d.get("delete"):
            agent_skills.delete_schedule(d["id"])
        elif "enabled" in d and d.get("id"):
            agent_skills.set_enabled(d["id"], d["enabled"])
        else:
            found = gemini_agent.find_secret(str(d.get("command") or ""))
            if found:
                raise ApiError(f"lệnh có vẻ chứa {found}, không lưu được")
            agent_skills.add_schedule(d.get("command"), d.get("at_time") or "", d.get("days"),
                                      d.get("once_date") or "", d.get("every_hours") or 0)
        return self._ok()

    # -- Telegram, báo cáo, nhập dữ liệu --
    def _telegram_test(self):
        d, s = self._read_json(), db.get_all_settings()
        err = telegram_bot.test_send(str(d.get("token") or "").strip() or s["tg_bot_token"],
                                     str(d.get("chat_id") or "").strip() or s["tg_chat_id"])
        if err:
            raise ApiError(err)
        return self._ok()

    def _telegram_find(self):
        """Tìm Chat ID: người dùng nhắn cho bot 1 tin rồi bấm nút này."""
        d = self._read_json()
        chat_id, err = telegram_bot.find_chat_id(
            str(d.get("token") or "").strip() or db.get_all_settings()["tg_bot_token"])
        if err:
            raise ApiError(err)
        return self._ok(chat_id=chat_id)

    # -- Sổ tay nhóm --
    def _group_notes(self, group_id):
        self._require_leader()
        data, fields = self._read_json(), {}
        if not any(g["id"] == group_id for g in db.list_page_groups()):
            raise ApiError("không thấy nhóm Page", status=404)
        if "notebook" in data:
            fields["notebook"] = check_notes(data["notebook"])
        if "plan_mode" in data:
            if data["plan_mode"] not in PLAN_MODES:
                raise ApiError("chế độ kế hoạch không hợp lệ")
            fields["plan_mode"] = data["plan_mode"]
        db.update_page_group(group_id, **fields)
        self._mark_dirty()
        return self._ok()

    # -- Kế hoạch --
    def _plan(self, query):
        return self._ok(**planner.view())

    def _plan_count(self, query):
        return self._ok(wait=planner.waiting())

    def _plan_start(self):
        self._require_leader()
        data = self._read_json()
        ids = _int_list(data["page_ids"], "danh sách Page") if data.get("page_ids") else None
        try:
            n = planner.start_run(ids, str(data.get("day") or "tomorrow"), check_notes(data.get("wish"))[:1000])
        except ValueError as e:
            raise ApiError(str(e))
        return self._ok(pages=n)

    def _plan_edit(self, item_id):
        self._require_leader()
        try:
            planner.edit(item_id, self._read_json())
        except ValueError as e:
            raise ApiError(str(e))
        self._mark_dirty()
        return self._ok()

    def _plan_approve(self):
        self._require_leader()
        res = planner.approve(_int_list(self._read_json().get("ids") or [], "danh sách bài"))
        if not res["done"] and not res["errors"]:
            raise ApiError("các bài này đã duyệt, đã bỏ hoặc đã được thay bằng kế hoạch mới")
        self._mark_dirty()
        return self._ok(**res)

    def _plan_drop(self):
        self._require_leader()
        n = planner.drop(_int_list(self._read_json().get("ids") or [], "danh sách bài"))
        self._mark_dirty()
        return self._ok(dropped=n)

    def _reports(self, query):
        try:
            days = int(query.get("days") or 7)
            page_id = int(query.get("page_id") or 0) or None
        except ValueError:
            raise ApiError("tham số không hợp lệ")
        return self._ok(report=reports.build(days, page_id))

    def _report_send(self):
        self._read_json()
        if not telegram_bot.ready():
            raise ApiError("chưa bật hoặc chưa cấu hình Telegram")
        telegram_bot.send(reports.daily_text())
        return self._ok()


ROUTES = [
    ("PUT", r"/api/page-groups/(\d+)/notebook", "_group_notes"),
    ("GET", r"/api/plan", "_plan"),
    ("GET", r"/api/plan/count", "_plan_count"),
    ("POST", r"/api/plan", "_plan_start"),
    ("POST", r"/api/plan/approve", "_plan_approve"),
    ("POST", r"/api/plan/drop", "_plan_drop"),
    ("PUT", r"/api/plan/(\d+)", "_plan_edit"),
    ("POST", r"/api/queue/(\d+)/approve", "_approve"),
    ("POST", r"/api/queue/(\d+)/reject", "_reject"),
    ("POST", r"/api/queue/approve", "_approve_many"),
    ("POST", r"/api/queue/ai", "_create_ai"),
    ("POST", r"/api/queue/(\d+)/ai-image", "_ai_image"),
    ("GET", r"/api/queue/(\d+)/image", "_ready_image"),
    ("POST", r"/api/queue/(\d+)/image", "_set_image"),
    ("GET", r"/api/queue/(\d+)/video", "_queue_video"),
    ("POST", r"/api/test-ai", "_test_ai"),
    ("GET", r"/api/scrape/posts", "_scrape_posts"),
    ("GET", r"/api/scrape/reels", "_scrape_reels"),
    ("GET", r"/api/scrape/status", "_scrape_status"),
    ("POST", r"/api/scrape/start", "_scrape_start"),
    ("POST", r"/api/scrape/stop", "_scrape_stop"),
    ("POST", r"/api/scrape/clear", "_scrape_clear"),
    ("POST", r"/api/scrape/use", "_scrape_use"),
    ("GET", r"/api/scrape/vias", "_vias"),
    ("POST", r"/api/scrape/vias", "_via_save"),
    ("PUT", r"/api/scrape/vias/(\d+)", "_via_save"),
    ("DELETE", r"/api/scrape/vias/(\d+)", "_via_delete"),
    ("POST", r"/api/scrape/login", "_scrape_login"),
    ("POST", r"/api/scrape/cookie", "_scrape_cookie"),
    ("POST", r"/api/scrape/logout", "_scrape_logout"),
    ("GET", r"/api/videos", "_videos"),
    ("POST", r"/api/videos", "_videos_add"),
    ("GET", r"/api/videos/quote", "_video_quote"),
    ("GET", r"/api/videos/wallet", "_video_wallet"),
    ("GET", r"/api/aigiare/models", "_aigiare_models"),
    ("GET", r"/api/videos/accounts", "_video_accounts"),
    ("POST", r"/api/videos/accounts/wake", "_video_wake"),
    ("POST", r"/api/videos/(\d+)/redo", "_video_redo"),
    ("POST", r"/api/videos/(\d+)/model", "_video_model"),
    ("POST", r"/api/videos/(\d+)/schedule", "_video_schedule"),
    ("GET", r"/api/videos/(\d+)/file", "_video_file"),
    ("DELETE", r"/api/videos/(\d+)", "_video_delete"),
    ("GET", r"/api/agent", "_agent"),
    ("GET", r"/api/agent/live", "_agent_live"),
    ("POST", r"/api/agent/chat", "_agent_chat"),
    ("POST", r"/api/agent/files", "_agent_upload"),
    ("GET", r"/api/agent/files/(\d+)", "_agent_file"),
    ("DELETE", r"/api/agent/files/(\d+)", "_agent_file_delete"),
    ("POST", r"/api/agent/clear", "_agent_clear"),
    ("PUT", r"/api/agent/memory", "_agent_memory"),
    ("PUT", r"/api/agent/config", "_agent_config"),
    ("POST", r"/api/agent/command", "_agent_command"),
    ("POST", r"/api/agent/schedule", "_agent_schedule"),
    ("POST", r"/api/telegram/test", "_telegram_test"),
    ("POST", r"/api/telegram/find", "_telegram_find"),
    ("GET", r"/api/reports", "_reports"),
    ("POST", r"/api/reports/send", "_report_send"),
]
