"""Muse (muse.ai) bằng Playwright.

Mỗi acc = 1 thư mục profile Chromium riêng (giữ đăng nhập) + 1 proxy riêng.
Làm video từ ảnh tham chiếu, hoặc làm lại video từ video gửi vào.
Mọi hàm công khai trả về (đường dẫn file | None, lỗi | None), không raise.

Dòng lệnh:
  py muse_pw.py login   <acc>                 # mở cửa sổ, TỰ đăng nhập 1 lần
  py muse_pw.py explore <acc>                 # tự làm tay 1 video, tool ghi lại
                                              # mạng + DOM vào data/muse_pw/explore_<acc>/
  py muse_pw.py video   <ảnh> "prompt" [-o out.mp4]       # ảnh -> video
  py muse_pw.py revideo <video> "prompt" [-o out.mp4]     # video -> video mới
  py muse_pw.py status                        # trạng thái các acc

Cấu hình acc: data/muse_pw/accounts.json (xem accounts.example.json):
  [{"name": "m01", "proxy": "http://user:pass@host:port"}, ...]
"""

import argparse
import json
import os
import sys
import time
from pathlib import Path

MUSE_URL = "https://muse.ai"
BASE = Path(os.environ.get("MUSE_PW_DIR", Path(__file__).parent.parent / "data" / "muse_pw"))
ACCOUNTS_FILE = BASE / "accounts.json"
STATE_FILE = BASE / "state.json"

RESULT_TIMEOUT = 1200    # giây chờ Muse trả video
MIN_VIDEO_BYTES = 150_000  # nhỏ hơn thế coi là preview/thumbnail, không nhận
QUOTA_COOLDOWN = 24 * 3600  # acc nghi hết quota: nghỉ từng này giây
QUOTA_HINTS = ("limit", "quota", "too many", "try again later", "upgrade",
               "giới hạn", "hết lượt")


# ───────────────────────── acc + trạng thái ─────────────────────────

def load_accounts():
    try:
        accs = json.loads(ACCOUNTS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [a for a in accs if a.get("name")]


def _load_state():
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save_state(st):
    BASE.mkdir(parents=True, exist_ok=True)
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(st, indent=1), encoding="utf-8")
    os.replace(tmp, STATE_FILE)


def _mark(name, **kw):
    st = _load_state()
    st.setdefault(name, {}).update(kw)
    _save_state(st)


def pick_accounts():
    """Acc dùng được (không đang nghỉ/hỏng), ít dùng nhất trước."""
    st, now = _load_state(), time.time()
    ok = []
    for a in load_accounts():
        s = st.get(a["name"], {})
        if s.get("dead"):
            continue
        if s.get("cooldown_until", 0) > now:
            continue
        ok.append((s.get("last_used", 0), a))
    ok.sort(key=lambda t: t[0])
    return [a for _, a in ok]


def profile_dir(name):
    return BASE / "profiles" / name


def _proxy_opt(proxy):
    """'http://user:pass@host:port' -> dict proxy của Playwright."""
    if not proxy:
        return None
    from urllib.parse import urlparse
    u = urlparse(proxy if "://" in proxy else "http://" + proxy)
    opt = {"server": f"{u.scheme}://{u.hostname}:{u.port}"}
    if u.username:
        opt["username"] = u.username
        opt["password"] = u.password or ""
    return opt


def open_context(pw, acc, headless=True):
    """Mở Chromium với profile + proxy của acc."""
    pdir = profile_dir(acc["name"])
    pdir.mkdir(parents=True, exist_ok=True)
    kw = dict(user_data_dir=str(pdir), headless=headless,
              viewport={"width": 1366, "height": 850},
              locale=acc.get("locale", "en-US"),
              args=["--disable-blink-features=AutomationControlled"],
              accept_downloads=True)
    p = _proxy_opt(acc.get("proxy"))
    if p:
        kw["proxy"] = p
    if acc.get("timezone"):
        kw["timezone_id"] = acc["timezone"]
    return pw.chromium.launch_persistent_context(**kw)


# ───────────────────────── thao tác trên trang ─────────────────────────

def _find_composer(page):
    for sel in ('textarea[placeholder*="essage"]', '[contenteditable="true"]',
                'div[role="textbox"]'):
        loc = page.locator(sel).first
        try:
            if loc.count() and loc.is_visible(timeout=2000):
                return loc
        except Exception:
            continue
    return None


def _new_chat(page):
    for sel in ('button:has-text("New chat")', 'a:has-text("New chat")',
                '[aria-label*="New chat"]'):
        try:
            b = page.locator(sel).first
            if b.count() and b.is_visible(timeout=1000):
                b.click()
                page.wait_for_timeout(1500)
                return
        except Exception:
            continue


def _attach(page, path):
    inp = page.locator("input[type='file']").first
    if not inp.count():
        for sel in ('button[aria-label*="ttach"]', 'button[aria-label*="pload"]',
                    'button:has-text("+")'):
            try:
                b = page.locator(sel).first
                if b.count() and b.is_visible(timeout=1000):
                    b.click()
                    page.wait_for_timeout(1200)
                    break
            except Exception:
                continue
        inp = page.locator("input[type='file']").first
    if not inp.count():
        raise RuntimeError("không tìm thấy nút đính kèm file (giao diện Muse đổi?)")
    inp.set_input_files(str(path))


def _page_text(page):
    try:
        return page.evaluate("document.body ? document.body.innerText : ''") or ""
    except Exception:
        return ""


def _quota_hit(page, before_text):
    new = _page_text(page)[len(before_text):].lower() if before_text else ""
    return any(h in new for h in QUOTA_HINTS)


_FETCH_BLOB = """async (url) => {
  const r = await fetch(url); const b = new Uint8Array(await r.arrayBuffer());
  let s = ''; for (let i = 0; i < b.length; i += 8192)
    s += String.fromCharCode.apply(null, b.subarray(i, i + 8192));
  return btoa(s); }"""


_VIDEOS_JS = """() => [...document.querySelectorAll('video')].map(v => ({
  src: v.currentSrc || v.src, w: v.videoWidth || 0, h: v.videoHeight || 0,
  dur: v.duration || 0})).filter(x => x.src && x.src.startsWith('blob:'))"""
_STATUS_JS = """() => { for (const e of document.querySelectorAll('body *')) {
  if (e.children.length) continue; const t = (e.textContent || '').trim();
  if (t && t.length <= 50 && /(Connected|Recreating|Creating|Generating|Working|Thinking)/i.test(t)) return t; }
  return ''; }"""
OVERLOAD_HINTS = ("overloaded", "temporary server error", "nothing was created",
                  "couldn't generate", "could not generate", "upstream error",
                  "no clip was created", "animation step failed", "capacity error",
                  "503", "still overloaded")
RETRY_TEXT = "Try again."
MAX_RETRIES = 2


def _send(page, composer, text):
    composer.click()
    page.keyboard.type(text)
    page.keyboard.press("Enter")


def _run_job(ctx, src_file, prompt, out_path, timeout_s, min_dur=0, vertical=True):
    """Gửi file + prompt, chờ video MỚI (thẻ <video> blob), lưu ra out_path.
    Quan sát thực tế trên Muse: video ra dạng blob trong <video>; trạng thái ở
    góc phải ('Recreating video' / 'Generating continuation' -> 'Connected');
    Muse tự nối clip (~10s mỗi clip) nên 15s ra thành 1 file duy nhất, mất ~8 phút.
    Server Meta thỉnh thoảng báo 'overloaded' -> tool tự nhắn thử lại."""
    import base64
    page = ctx.new_page()
    try:
        page.goto(MUSE_URL, timeout=60000)
        page.wait_for_timeout(3000)
        if any(k in page.url.lower() for k in ("login", "auth")):
            raise RuntimeError("LOGIN: acc chưa đăng nhập / phiên hết hạn")
        _new_chat(page)
        composer = _find_composer(page)
        if composer is None:
            raise RuntimeError("không tìm thấy ô chat (giao diện Muse đổi?)")
        before = {v["src"] for v in (page.evaluate(_VIDEOS_JS) or [])}
        if src_file:
            _attach(page, src_file)
            page.wait_for_timeout(5000)  # chờ upload xong rồi mới gửi
        text0 = _page_text(page)
        _send(page, composer, prompt)

        def good(v):
            if v["src"] in before or v["w"] <= 0 or v["h"] <= 0:
                return False
            if vertical and v["h"] <= v["w"]:
                return False
            return v["dur"] >= (min_dur - 0.5)

        deadline = time.time() + timeout_s
        retries, seen_at, last_src, handled = 0, None, None, len(text0)
        while time.time() < deadline:
            page.wait_for_timeout(5000)
            cands = [v for v in (page.evaluate(_VIDEOS_JS) or []) if good(v)]
            status = page.evaluate(_STATUS_JS) or ""
            busy = bool(status) and "connected" not in status.lower()
            if cands and not busy:
                v = cands[-1]
                if v["src"] == last_src:
                    if time.time() - seen_at >= 8:  # ổn định rồi mới lấy
                        data = base64.b64decode(page.evaluate(_FETCH_BLOB, v["src"]))
                        if len(data) < MIN_VIDEO_BYTES:
                            raise RuntimeError("video tải về quá nhỏ")
                        Path(out_path).parent.mkdir(parents=True, exist_ok=True)
                        Path(out_path).write_bytes(data)
                        return str(out_path)
                else:
                    last_src, seen_at = v["src"], time.time()
                continue
            if not busy and not cands:
                new = _page_text(page)[handled:].lower()
                if any(h in new for h in OVERLOAD_HINTS):
                    if retries >= MAX_RETRIES:
                        raise RuntimeError("OVERLOAD: Muse báo quá tải nhiều lần")
                    retries += 1
                    handled = len(_page_text(page))
                    page.wait_for_timeout(20000)
                    composer = _find_composer(page) or composer
                    _send(page, composer, RETRY_TEXT)
                    handled = len(_page_text(page))
                elif any(h in new for h in QUOTA_HINTS):
                    raise RuntimeError("QUOTA: Muse báo hết lượt/giới hạn")
        raise RuntimeError(f"Muse không trả video trong {timeout_s}s")
    except Exception:
        try:
            BASE.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(BASE / "last_error.png"))
        except Exception:
            pass
        raise
    finally:
        try:
            page.close()
        except Exception:
            pass


def generate(src_file, prompt, out_path, timeout_s=RESULT_TIMEOUT, max_accs=3,
             headless=True, min_dur=0, vertical=True):
    """Làm video từ ảnh HOẶC video (src_file). Thử lần lượt các acc."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return None, "chưa cài playwright (py -m pip install playwright)"
    accs = pick_accounts()
    if not accs:
        return None, f"không có acc dùng được — kiểm tra {ACCOUNTS_FILE}"
    errors = []
    with sync_playwright() as pw:
        for acc in accs[:max_accs]:
            name = acc["name"]
            ctx = None
            try:
                ctx = open_context(pw, acc, headless=headless)
                _mark(name, last_used=time.time())
                out = _run_job(ctx, src_file, prompt, out_path, timeout_s,
                               min_dur=min_dur, vertical=vertical)
                return out, None
            except Exception as e:
                msg = str(e)
                errors.append(f"{name}: {msg}")
                if msg.startswith("QUOTA"):
                    _mark(name, cooldown_until=time.time() + QUOTA_COOLDOWN)
                elif msg.startswith("LOGIN"):
                    _mark(name, dead=True)
            finally:
                if ctx is not None:
                    try:
                        ctx.close()  # đóng nhẹ, profile tự lưu phiên
                    except Exception:
                        pass
    return None, " | ".join(errors)


def video_from_image(image_path, prompt, out_path, min_dur=15, **kw):
    return generate(image_path, prompt, out_path, min_dur=min_dur, **kw)


def video_from_video(video_path, prompt, out_path, min_dur=15, **kw):
    return generate(video_path, prompt, out_path, min_dur=min_dur, **kw)


# ───────────────────────── login / explore (làm tay) ─────────────────────────

def _acc(name):
    for a in load_accounts():
        if a["name"] == name:
            return a
    sys.exit(f"không có acc '{name}' trong {ACCOUNTS_FILE}")


def cmd_login(name):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        ctx = open_context(pw, _acc(name), headless=False)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.goto(MUSE_URL)
        input(f"[{name}] Đăng nhập Muse trong cửa sổ vừa mở (tự nhập, tool không "
              "đụng mật khẩu), xong bấm Enter ở đây... ")
        ctx.close()
    _mark(name, dead=False)
    print("Đã lưu phiên.")


def cmd_explore(name):
    """Mở cửa sổ có đăng nhập; bạn tự làm 1 video (ảnh→video, rồi thử video→video).
    Tool ghi mọi request/response + DOM để tôi chỉnh selector cho đúng."""
    from playwright.sync_api import sync_playwright
    out = BASE / f"explore_{name}"
    out.mkdir(parents=True, exist_ok=True)
    log = []
    with sync_playwright() as pw:
        ctx = open_context(pw, _acc(name), headless=False)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()

        def on_resp(r):
            try:
                log.append({"t": round(time.time()), "method": r.request.method,
                            "status": r.status, "url": r.url[:300],
                            "ct": r.headers.get("content-type", ""),
                            "len": r.headers.get("content-length", "")})
            except Exception:
                pass
        page.on("response", on_resp)
        page.goto(MUSE_URL)
        input("Tự làm video trên Muse (gửi ảnh+prompt, chờ ra video, tải nếu có nút). "
              "Xong bấm Enter... ")
        (out / "network.json").write_text(json.dumps(log, indent=1), encoding="utf-8")
        (out / "page.html").write_text(page.content(), encoding="utf-8")
        page.screenshot(path=str(out / "page.png"), full_page=False)
        ctx.close()
    print(f"Đã ghi {out} — gửi tôi biết là xong.")


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    for c in ("login", "explore"):
        sub.add_parser(c).add_argument("acc")
    for c in ("video", "revideo"):
        p = sub.add_parser(c)
        p.add_argument("src")
        p.add_argument("prompt")
        p.add_argument("-o", "--out", default="muse_out.mp4")
        p.add_argument("--show", action="store_true", help="hiện cửa sổ trình duyệt")
    sub.add_parser("status")
    a = ap.parse_args()
    if a.cmd == "login":
        cmd_login(a.acc)
    elif a.cmd == "explore":
        cmd_explore(a.acc)
    elif a.cmd == "status":
        st = _load_state()
        for acc in load_accounts():
            print(acc["name"], st.get(acc["name"], {}))
    else:
        out, err = generate(a.src, a.prompt, a.out, headless=not a.show,
                            min_dur=15)
        print(out if err is None else f"LỖI: {err}")
        sys.exit(0 if err is None else 1)


if __name__ == "__main__":
    main()
