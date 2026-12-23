#!/usr/bin/env python3
"""
Đăng story lên Facebook Page theo Sheet "Đăng bài story US" (1 tab = 1 Page).

LUỒNG CHẠY (mỗi dòng trong Sheet = 1 video YouTube):
  Link YouTube -> lấy transcript -> AI viết story dài (dùng lại code
  của yt_to_wp_story.py) -> đăng bài lên WordPress -> lấy phần đầu
  bài WP, cắt ở chỗ cao trào gây tò mò nhất (AI chọn điểm cắt,
  ~1.200 từ, tối đa 1.500 từ, không quá 1/2 bài) -> tạo bài Facebook
  hẹn giờ đúng giờ cột G (giờ Mỹ) -> khi bài lên, tool tự comment
  câu tương tác -> 3-7 tiếng sau (tuỳ khung giờ đăng) comment link full story.

3 CHẾ ĐỘ:
  - schedule (mặc định): chạy 1 lần, làm hết các dòng chưa làm: viết
    story, đăng WP, hẹn giờ bài Facebook. Máy không cần mở liên tục
    sau đó, Facebook tự đăng đúng giờ.
  - comments: chạy 1 lần, lo phần comment: bài nào vừa lên thì comment
    câu tương tác, bài nào đủ 3-7 tiếng (tuỳ khung giờ đăng) thì comment link full story.
    Comment không hẹn giờ trước được qua API nên phải có tiến trình
    chạy định kỳ (chế độ comments qua Task Scheduler, hoặc watch).
  - watch: TREO MÁY — chạy liên tục không tắt. Mỗi 5 phút (WATCH_INTERVAL)
    tool đọc lại Sheet + kiểm tra comment: Sheet có dòng mới thì tự
    làm luôn (viết story, đăng WP, hẹn giờ FB); tới giờ thì tự comment.
    Nhấn Ctrl+C để dừng. Đây là chế độ khuyên dùng nếu bạn để máy
    chạy suốt.

  python fb_story_poster.py                 (chế độ schedule)
  python fb_story_poster.py comments        (chế độ comments)
  python fb_story_poster.py watch           (chế độ treo máy)
  python fb_story_poster.py --dry-run       (xem trước kế hoạch, không làm gì)
  python fb_story_poster.py --list          (xem các dòng trong Sheet + trạng thái)
  python fb_story_poster.py --test-proxy    (chẩn đoán proxy: còn sống không,
                                             tới được Facebook không, thử socks5h)
  python fb_story_poster.py --gid 123456    (chạy tab khác trong Sheet)

CÀI ĐẶT:
  1. File yt_to_wp_story.py phải ở CÙNG thư mục (tool dùng lại code
     viết story + cấu hình AI/WordPress trong file đó — điền API key,
     mật khẩu WP và WP_PROXY (proxy US, vì site chặn IP VN) ở file
     đó, không điền ở đây).
  2. pip install requests youtube-transcript-api curl_cffi tzdata Pillow
     (thêm yt-dlp nếu dùng playlist/kênh ở yt_to_wp_story.py;
     thêm pysocks nếu dùng proxy socks5 mà KHÔNG có curl_cffi)
     Pillow để cắt thumbnail thành ảnh 4:5 đăng kèm bài Facebook.
  3. Sheet "Đăng bài story US" share "Anyone with the link can view",
     dán link vào SHEET_URL ở dưới, SHEET_GID là id tab cần chạy.
  4. Chạy treo máy: python fb_story_poster.py watch (để cửa sổ đó chạy
     suốt, tool tự làm dòng mới + tự comment đúng giờ).
     Nếu không treo máy được thì dùng Task Scheduler (chạy 1 lần để
     tạo task, thay đường dẫn):
     - Comments mỗi 30 phút:
       schtasks /create /tn "FB Story Comments" /tr "\"C:\\Python312\\python.exe\" \"C:\\Duong\\Dan\\fb_story_poster.py\" comments" /sc minute /mo 30
     - Schedule mỗi ngày 19:00 (giờ VN, trước giờ đăng đầu ngày ở Mỹ):
       schtasks /create /tn "FB Story Schedule" /tr "\"C:\\Python312\\python.exe\" \"C:\\Duong\\Dan\\fb_story_poster.py\"" /sc daily /st 19:00

BỐ CỤC SHEET (1 tab = 1 Page):
  - Dòng 1 (nhãn cấu hình): A1 "ID Page", B1 "Token via", C1 "Cookie via",
    D1 "Proxy", E1 "Giao thức".
  - Dòng 2 (giá trị cấu hình): A2 = Page ID, B2 = token via (token user
    EAAB + cookie C2, HOẶC token Page vĩnh viễn lấy bằng
    get_permanent_page_token.py — token Page thì không cần cookie và
    không bị vô hiệu khi đổi mạng/đổi IP), C2 = cookie,
    D2 = proxy: host:port, hoặc host:port:user:pass (dạng phổ biến của
    các shop bán proxy), hoặc user:pass@host:port; để trống = không proxy.
    E2 = giao thức proxy (socks5/http/https, để trống = mặc định http).
    Nếu socks5 lỗi, tool tự thử lại bằng socks5h.
  - Dòng 3: để trống (ngăn cách khối cấu hình với bảng dữ liệu).
  - Dòng 4 (tiêu đề bảng): A4 "Link YouTube", B4 "Làm ảnh", C4 "Giờ đăng",
    D4 "Trạng thái", E4 "Link bài WP", F4 "Link bài FB", G4 "Link ảnh WP",
    H4 "Ghi chú".
  - Dòng 5 trở đi: A = link YouTube, B = nút gạt "Làm ảnh" (checkbox:
    tick = đăng kèm ảnh 4:5, bỏ tick = chỉ đăng text; để trống = theo
    FB_POST_PHOTO trong code), C = giờ đăng (giờ Mỹ, dạng HH:MM vd 08:00,
    hoặc "Now" = đăng ngay). Giờ đã qua trong ngày thì dòng đó bị bỏ qua.
  (Tool vẫn đọc được bố cục cũ: cấu hình ở dòng 1, dữ liệu từ dòng 3,
  giờ đăng ở cột G, nút gạt làm ảnh ở C1.)
  - Tiến độ (video nào đã làm, bài FB nào đã comment) nằm ở file
    fb_poster_state.json trên máy. Nếu đã cài đặt ghi Sheet (xem dưới),
    tool còn tự cập nhật cột D (Trạng thái: Đang làm / Đã làm /
    Đã gắn link / Lỗi), E (Link bài WP), F (Link bài FB), G (Link ảnh
    WP) vào đúng dòng. Bài đã hẹn giờ từ trước khi có chức năng này
    cũng được ghi lại link + trạng thái ở lần chạy sau.

GHI TIẾN ĐỘ LÊN SHEET (tùy chọn, cài 1 lần):
  Tool ghi qua 1 web app Apps Script chạy trong chính Sheet đó
  (file fb_sheet_write.gs đi kèm):
  1. Mở Sheet "Đăng bài story US" > Extensions > Apps Script.
     (Nếu báo lỗi không mở được: vào script.google.com > New project
     — script mở Sheet bằng ID nên tạo project độc lập vẫn chạy.)
  2. Xóa code mẫu, dán toàn bộ fb_sheet_write.gs vào, bấm Save.
  3. Project Settings (bánh răng bên trái) > Script Properties > Add
     property: tên SHEET_WRITE_KEY, giá trị = 1 chuỗi bí mật tự chọn
     (vd 20 ký tự ngẫu nhiên). Bấm Save.
  4. Deploy > New deployment > chọn loại Web app > Execute as: Me >
     Who has access: Anyone > Deploy. Copy URL web app.
     (Lần đầu Deploy sẽ hỏi quyền truy cập Sheet — bấm Allow.)
  5. Điền URL đó vào SHEET_WRITE_URL và chuỗi bí mật vào
     SHEET_WRITE_KEY ở đầu file này, rồi chạy lại tool (nếu đang chạy
     watch thì Ctrl+C rồi chạy lại để nhận cấu hình mới).
  Để trống SHEET_WRITE_URL/SHEET_WRITE_KEY thì tool chạy như cũ,
  không ghi gì lên Sheet. Lỗi ghi Sheet chỉ in cảnh báo, không làm
  hỏng dòng đang làm.

LƯU Ý:
  - Token + cookie nằm trong Sheet theo lựa chọn của bạn (nhiều via
    nhiều Page). Sheet share link thì ai có link cũng đọc được token
    — giữ link Sheet cẩn thận, đừng chia sẻ ra ngoài.
  - Giờ Mỹ mặc định là giờ miền Đông (US_TZ = America/New_York).
    Tháng 11 là EST (UTC-5): 8h ET = 20h VN, 22h ET = 10h sáng hôm
    sau VN.
  - CẢNH BÁO: fb_poster_state.json không chứa token, nhưng file
    yt_to_wp_story.py chứa API key + mật khẩu WP, đừng gửi cho ai khác.
"""

import argparse
import csv
import hashlib
import html
import io
import json
import os
import random
import re
import sys
import time
from datetime import datetime, time as dtime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import requests

try:
    import image_meta   # đổi metadata ảnh trước khi gửi ra ngoài (có công tắc)
except ImportError:
    image_meta = None

# Code viết story + cấu hình AI/WordPress + hàm xử lý proxy lấy từ
# yt_to_wp_story.py (cùng thư mục). Mọi chế độ đều cần file này
# (build_proxies dùng cho proxy Facebook của từng Page).
try:
    import yt_to_wp_story as ytw
    from yt_to_wp_story import build_proxies, proxy_display, _socks5h_variant
    _YTW_ERROR = None
except ImportError as e:
    ytw = None
    build_proxies = proxy_display = _socks5h_variant = None
    _YTW_ERROR = str(e)

# Thử dùng curl_cffi (giả TLS fingerprint của Chrome) nếu đã cài.
# Token EAAB đã chứng minh chỉ gọi được API khi kèm cookie session
# (+ curl_cffi), requests thường bị code 1.
# CurlMime đi kèm để upload ảnh: curl_cffi KHÔNG hỗ trợ files=
# (requests) mà bắt dùng multipart=CurlMime.
try:
    from curl_cffi import requests as cffi_requests
    from curl_cffi import CurlMime
    _CFFI_AVAILABLE = True
except ImportError:
    cffi_requests = None
    CurlMime = None
    _CFFI_AVAILABLE = False

# ================= CẤU HÌNH - ĐIỀN VÀO ĐÂY =================
SHEET_URL = ""   # link Google Sheets "Đăng bài story US" (đã share link)
SHEET_GID = "0"  # id tab cần chạy (1 tab = 1 Page; xem gid trên URL khi mở tab)
# --- Ghi tiến độ lên Sheet (tùy chọn; để trống cả 2 thì tool không ghi) ---
SHEET_WRITE_URL = ""  # URL web app Apps Script (xem fb_sheet_write.gs)
SHEET_WRITE_KEY = ""  # key trùng với Script Properties SHEET_WRITE_KEY
US_TZ = "America/New_York"  # múi giờ Mỹ dùng cho cột G (miền Đông)
FB_POST_WORDS = 1200      # độ dài mục tiêu của bài Facebook (từ)
FB_POST_MAX_WORDS = 1500  # tối đa từ trong bài Facebook
FB_POST_MIN_WORDS = 800   # tối thiểu từ trong bài Facebook
FB_POST_PHOTO = True      # True: đăng bài Facebook kèm ảnh 4:5 cắt từ
                          # thumbnail (ảnh đó cũng làm ảnh đại diện bài WP);
                          # False: chỉ đăng text như trước
LINK_DELAY_MIN_HOURS = 3   # bài đăng khung giữa ngày (12h-18h giờ Mỹ):
                           # gắn link full story sau 3 tiếng
LINK_DELAY_MAX_HOURS = 7   # bài đăng 8h sáng / 22h tối (giờ Mỹ):
                           # gắn link sau 7 tiếng; khung khác nội suy 3-7 tiếng
POST_PART2_COMMENT = False  # (để dành) True: thêm comment PART 2 (đoạn giữa story)
WATCH_INTERVAL = 300      # chế độ watch: kiểm tra lại sau từng này giây (5 phút)
WATCH_RETRY_MINUTES = 60  # chế độ watch: chạy lại schedule sau từng này phút
                          # dù Sheet không đổi, để thử lại các dòng bị lỗi
                          # (vd lỗi mạng/AI) thay vì đợi tới khi sửa Sheet
POST_DELAY = 5            # nghỉ giữa 2 bài đăng Facebook (giây)
# Nghỉ giữa các lần thử lại khi Facebook lỗi thoáng qua (lỗi mạng,
# 429/5xx, rate-limit): thử lại tối đa 3 lần, nghỉ 5s -> 15s -> 30s
# (giống cơ chế retry của fb_page_tool.py). Test có thể gán (0, 0, 0)
# để chạy nhanh.
FB_RETRY_BACKOFFS = (5, 15, 30)
STATE_FILE = "fb_poster_state.json"  # file ghi nhớ tiến độ (tool tự tạo)
# ============================================================

GRAPH_VERSION = "v27.0"
BASE_URL = f"https://graph.facebook.com/{GRAPH_VERSION}"

BROWSER_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "application/json",
}

# Mẫu comment câu tương tác (đăng khi bài vừa lên). Tool chọn ngẫu nhiên
# 1 mẫu mỗi bài. Viết mới, không copy nguyên văn mẫu của page khác.
# KHÔNG dùng câu kiểu "gõ YES / bấm Like / share để đọc tiếp": Meta xếp đó là
# engagement bait và giảm đề xuất bài. Dùng câu hỏi thật để người đọc kể ý
# kiến của họ.
BAIT_COMMENTS = [
    "What would you have done in this situation? Tell us in the comments 👇",
    "Which part of this story surprised you the most?",
    "Honestly, who was in the wrong here? Share your thoughts below 👇",
    "Have you ever been in a situation like this? We'd love to hear your story.",
    "Did you see that twist coming? Let us know what you were thinking while reading.",
    "What do you think happens next? Share your guess below — the full story is coming in the comments.",
    "If you were in their shoes, how would you have reacted?",
    "Whose side are you on? Tell us why in the comments 👇",
    "Be honest — would you have forgiven them? Tell us your answer below 👇",
    "What was the moment you knew something was off? Share it in the comments.",
    "Who do you feel sorry for the most in this story, and why?",
    "Would you have stayed or walked away? Let us know what you think 👇",
    "Has anyone here gone through something like this? Share your experience below.",
    "What would you say to them if you could talk to them right now?",
    "Tell us in the comments: was that the right call, or the biggest mistake?",
    "What's the one detail in this story that stuck with you? We're curious 👇",
]

# Mẫu comment link full story (đăng sau 3-7 tiếng tuỳ khung giờ đăng). {link} = link bài WP.
LINK_COMMENTS = [
    "**The full story is now available!** 🎉 Enjoy! ❤️ \nFULL ENDING 👇\n{link}",
    "**PART 3 — THE ENDING is live!** 👇 Tap the blue link below to read how it all ends. ❤️\n{link}",
    "The wait is over — **the complete story is here!** 📖 Tap the link below for the full ending. ❤️\nFULL STORY 👇\n{link}",
    "**The ending you've been waiting for!** 🎬 Read the full conclusion here 👇\n{link}\n",
    "It's here! **The FULL STORY with the ending** — tap the blue link below to keep reading. ❤️📖\n{link}",
    "**The complete story just dropped!** 👇 Follow the blue link to read the ending from start to finish.\n{link}",
    "You asked for it — **here's the full ending!** 🎉 Tap the link below to read the whole story. ❤️\n{link}",
    "**FULL ENDING now available!** 📖👇 Tap the blue link to read how it ends. \n{link}",
]

# Mẫu comment link bài báo (chế độ tin tức): cùng cấu trúc với
# LINK_COMMENTS (hướng dẫn đổi bộ lọc comment để thấy link) nhưng câu
# chữ theo giọng tin tức, không nhắc "Part 2/3" hay "ending".
NEWS_LINK_COMMENTS = [
    "**The full report is now available!** 🎉 Enjoy! ❤️\nFULL DETAILS 👇\n{link}",
    "**FULL COVERAGE is live!** 👇 Tap the blue link below to read the complete report. ❤️\n{link}",
    "The full details are here — **read the complete article!** 📖 Tap the link below. 👇\n{link}",
    "**The full story behind the headlines!** 🎬 Read the complete report here 👇\n{link}",
    "It's here! **The FULL REPORT with all the details** — tap the blue link below to keep reading. ❤️📖\n{link}",
    "**The complete coverage just dropped!** 👇 Follow the blue link to read the full article from start to finish.\n{link}",
    "You asked for the details — **here's the full report!** 🎉 Tap the link below to read everything. ❤️\n{link}",
    "**FULL ARTICLE now available!** 📖👇 Tap the blue link to read the whole report.\n{link}",
]

# Prompt làm caption Facebook cho tin tức, option 1: AI tạo 1 tiêu đề
# giật gân + đoạn mở đầu theo cấu trúc báo lá cải. {title} = tiêu đề
# video, {article} = nội dung bài báo vừa viết.
NEWS_CAPTION_AI_TEMPLATE = """Create ONE sensational headline in English based on the content below, and write the matching opening section for it. The opening is a tabloid-style introduction with a sarcastic, suggestive and dramatic tone, written as one flowing block. Include one sarcastic quote in quotation marks. You may add a few icons that fit the content, but never repeat the same icon and never place an icon in the middle of the headline. End with a pointing-down finger (👇). Do not hold back the tone: always push past emotional boundaries, emphasizing conflict, betrayal, surprise and unexpected twists. You may exaggerate for sensational effect as long as it stays plausible in a tabloid world, but write in a way that sparks the reader's curiosity and makes them want to learn more. Always answer with the headline and the introduction in English, no matter what language the original content is in.

Structure the caption as follows:
- Headline (use the bait and relief technique)
- Opening (introduce the unusual event)
- False climax (ramp up the drama with a negative hypothesis)
- Plot twist (an ordinary truth, framed as an unexpected surprise no one saw coming)
- Consequences / audience reaction (exaggerate the impact on the community)
- Open ending: ask curiosity-provoking questions that make the reader want to learn more (end with a metaphorical question / open ending that sparks curiosity)
- CTA (Details below👇 / Read more 👇👇👇 / Full Story Below 👇 or something similar that fits)

The headline needs no quotation marks. Do not write structural labels such as Intro, Opening 1:, or anything similar. Do not use semicolons; use periods and line breaks instead.

Video title: {title}

Article:
{article}
"""

# Prompt làm caption Facebook cho tin tức, option 2: giật title / xào
# lại từ title gốc YouTube cho hay hơn. {title} bắt buộc; {article}
# để AI có ngữ cảnh (bỏ ô này trong prompt sửa riêng vẫn chạy được).
NEWS_CAPTION_REWRITE_TEMPLATE = """Rewrite the YouTube video title below into a MORE sensational, curiosity-driven headline in English, in tabloid style. Keep the core facts and names from the original title, but make it punchier: emphasize conflict, betrayal, surprise or an unexpected twist. You may exaggerate for effect as long as it stays plausible. Always answer in English, no matter what language the original title is in. Return ONLY the rewritten headline, with no quotation marks, no labels and no explanation.

Original title: {title}

Article (for context only, do not copy from it verbatim):
{article}
"""

# Prompt nhờ AI chọn điểm cắt teaser: trả về câu kết (copy nguyên văn).
CUT_PROMPT_TEMPLATE = """You are an editor for a US news entertainment website.
Read the beginning of the story below. Find the most suspenseful, curiosity-driven moment within the first {max_words} words (after at least {min_words} words) — the perfect place to cut the story so readers desperately want to know what happens next.
Return ONLY a JSON object: {{"ending_sentence": "the exact sentence at which to cut, copied verbatim from the story, including its final punctuation"}}
Rules:
- The ending sentence must appear verbatim in the story text below.
- The cut must be after at least {min_words} words and before {max_words} words from the start.
- Prefer a sentence that ends a scene, a revelation, or a shocking moment — never a boring sentence.

Story beginning:
{first_part}
"""


_TZ_WARNED = set()


def get_tz(name: str):
    """ZoneInfo cho múi giờ Mỹ. Windows cần pip install tzdata; nếu chưa
    có thì dùng tạm UTC-5 (giờ miền Đông mùa đông, đúng từ tháng 11 tới
    tháng 3) để tool vẫn chạy được, kèm cảnh báo (mỗi tên múi giờ chỉ
    cảnh báo 1 lần trong 1 lần chạy, tránh spam log)."""
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError:
        if name not in _TZ_WARNED:
            _TZ_WARNED.add(name)
            print(f"CẢNH BÁO: không tìm thấy múi giờ '{name}' (chưa cài tzdata).")
            print("  Dùng tạm UTC-5 (giờ miền Đông mùa đông). Để giờ chính xác")
            print("  quanh năm, cài: py -m pip install tzdata")
        return timezone(timedelta(hours=-5))


# ---------------- Ghi tiến độ lên Sheet (qua Apps Script) ----------------

def sheet_write(gid, row, status=None, wp_link=None, fb_link=None, img_link=None):
    """Ghi trạng thái/link của 1 dòng lên Sheet qua Apps Script web app
    (fb_sheet_write.gs). Trả về (ok, err). Chưa điền SHEET_WRITE_URL/KEY
    thì bỏ qua (trả True, None). Lỗi ghi Sheet không làm hỏng dòng —
    bên gọi chỉ in cảnh báo."""
    if not SHEET_WRITE_URL or not SHEET_WRITE_KEY or gid is None:
        return True, None
    payload = {"key": SHEET_WRITE_KEY, "gid": str(gid), "row": row}
    if status is not None:
        payload["status"] = status
    if wp_link:
        payload["wp_link"] = wp_link
    if fb_link:
        payload["fb_link"] = fb_link
    if img_link:
        payload["img_link"] = img_link
    try:
        resp = requests.post(SHEET_WRITE_URL, json=payload, timeout=30)
    except requests.RequestException as e:
        return False, f"network error: {e}"
    if resp.status_code != 200:
        return False, f"HTTP {resp.status_code} - {resp.text[:200]}"
    try:
        data = resp.json()
    except ValueError:
        return False, f"Apps Script không trả JSON: {resp.text[:200]}"
    if not data.get("ok"):
        return False, data.get("error", "lỗi không rõ")
    return True, None


def _sheet_write_warn(gid, row, **kw):
    """Ghi Sheet, lỗi thì chỉ in cảnh báo (không raise, không dừng dòng)."""
    ok, err = sheet_write(gid, row, **kw)
    if not ok:
        print(f"  Cảnh báo ghi Sheet: {err}")
    return ok


# ---------------- HTTP: Facebook (curl_cffi + proxy + cookie) ----------------

def _do_request(method, url, kwargs):
    """1 lần GET/POST/DELETE qua curl_cffi (giả Chrome) nếu có, không thì
    requests."""
    try:
        lib = cffi_requests if _CFFI_AVAILABLE else requests
        fn = {"GET": lib.get, "POST": lib.post, "DELETE": lib.delete}[method]
        if _CFFI_AVAILABLE:
            return fn(url, impersonate="chrome", **kwargs)
        return fn(url, **kwargs)
    except requests.RequestException:
        raise
    except Exception as e:
        raise requests.RequestException(str(e)) from e


def _to_curl_mime(data, files):
    """Chuyển (data dict + files dict kiểu requests) thành CurlMime cho
    curl_cffi. files: {"field": ("ten.jpg", bytes, "image/jpeg")} hoặc
    {"field": bytes}. Gộp cả data (access_token, published...) vào
    multipart để body giống hệt requests (data + files) — và không
    truyền data= riêng nữa để khỏi bị trùng field trên các bản
    curl_cffi tự gộp data vào multipart."""
    mp = CurlMime()
    for k, v in (data or {}).items():
        if v is None:
            continue
        mp.addpart(name=str(k),
                   data=v if isinstance(v, bytes) else str(v).encode())
    for field, spec in (files or {}).items():
        if isinstance(spec, tuple):
            filename, content = spec[0], spec[1]
            ctype = spec[2] if len(spec) > 2 else None
        else:
            filename, content, ctype = None, spec, None
        if isinstance(content, os.PathLike):
            # File lớn (video): curl đọc thẳng từ đĩa, không nạp vào RAM.
            mp.addpart(name=field, filename=filename, content_type=ctype,
                       local_path=os.fspath(content))
            continue
        if isinstance(content, str):
            content = content.encode()
        mp.addpart(name=field, filename=filename, content_type=ctype,
                   data=content)
    return mp


def _requests_files(files):
    """files kiểu requests; nội dung là đường dẫn (video) thì mở file.
    Trả về (files_dict, [handle cần đóng])."""
    out, handles = {}, []
    for field, spec in files.items():
        if isinstance(spec, tuple) and len(spec) > 1 and isinstance(spec[1], os.PathLike):
            fh = open(spec[1], "rb")
            handles.append(fh)
            out[field] = (spec[0], fh) + tuple(spec[2:])
        else:
            out[field] = spec
    return out, handles


def _fb_request(method, url, params=None, data=None, timeout=60, cookies="", proxies=None,
                fallback_socks5h=True, files=None):
    """GET/POST qua curl_cffi (giả Chrome) nếu có, không thì requests.
    Cookie CHỈ gửi tới graph.facebook.com. Proxy (nếu có) chỉ dùng cho
    Facebook, không dùng cho Google Sheets / WordPress / AI.
    Nếu proxy socks5 lỗi (vd curl 97 'cannot complete SOCKS5 connection'
    vì máy phân giải graph.facebook.com ra IP mà proxy không tới được),
    tự thử lại 1 lần bằng socks5h (proxy tự phân giải DNS).
    Upload file: requests dùng files=, curl_cffi bắt dùng
    multipart=CurlMime (files= sẽ lỗi 'files is not supported')."""
    headers = dict(BROWSER_HEADERS)
    if cookies and "graph.facebook.com" in url:
        headers["Cookie"] = cookies.strip()
    kwargs = {"params": params, "data": data, "headers": headers, "timeout": timeout}
    _handles = []
    if files:
        if _CFFI_AVAILABLE:
            kwargs["multipart"] = _to_curl_mime(data, files)
            kwargs["data"] = None
        else:
            kwargs["files"], _handles = _requests_files(files)
    if proxies:
        kwargs["proxies"] = proxies
    try:
        try:
            return _do_request(method, url, kwargs)
        except requests.RequestException as e:
            if not fallback_socks5h:
                raise
            alt = _socks5h_variant(proxies)
            if alt is None:
                raise
            print("  Proxy socks5 lỗi, thử lại bằng socks5h...")
            kwargs["proxies"] = alt
            if "multipart" in kwargs:
                # CurlMime build lại cái mới cho lần thử lại.
                kwargs["multipart"] = _to_curl_mime(data, files)
            elif files and _handles:
                for fh in _handles:
                    fh.seek(0)
            try:
                resp = _do_request(method, url, kwargs)
            except requests.RequestException as e2:
                raise requests.RequestException(f"{e} (đã thử cả socks5h: {e2})") from e2
            print("  socks5h chạy được — nên đổi G1 thành socks5h để lần sau khỏi thử lại.")
            return resp
    finally:
        for fh in _handles:
            try:
                fh.close()
            except OSError:
                pass


def fb_error_text(resp) -> str:
    """Trích message + code thật của Facebook từ response."""
    try:
        data = resp.json()
        err = data.get("error", {})
        return f"code={err.get('code')} subcode={err.get('error_subcode')} type={err.get('type')} | {err.get('message')}"
    except Exception:
        return resp.text[:500]


def _is_rate_limit(text: str) -> bool:
    """Nhận biết lỗi giới hạn tốc độ của Facebook để retry sau.
    (Cùng cách nhận biết như fb_page_tool.py.)
    code=4/17/613/80004 phải là code CHÍNH của lỗi, không phải subcode:
    "subcode=452" (hết phiên EAAB) chứa chuỗi "code=4" nhưng retry
    cũng vô ích, nên chỉ khớp khi "code=" không nằm trong từ khác
    và số code không phải đầu của số dài hơn."""
    m = (text or "").lower()
    if ("429" in m or "rate" in m or "throttl" in m or "too many" in m):
        return True
    return re.search(r"(?<![a-z])code=(4|17|613|80004)(?![0-9])",
                     m) is not None


def is_object_gone_error(err_text: str) -> bool:
    """Lỗi bài viết không còn tồn tại: code=100 + subcode=33
    ('Object with ID ... does not exist, cannot be loaded due to
    missing permissions, or does not support this operation').
    Gặp khi người dùng đã xóa bài trên Page (hoặc bài không còn
    quyền xem) — thử lại cũng lỗi như cũ, nên worker bỏ qua
    comment đó thay vì thử mãi. Khớp cặp code+subcode chính xác
    như _is_rate_limit (số dài hơn như code=1000, subcode=330
    không tính)."""
    m = (err_text or "").lower()
    return (re.search(r"subcode=33(?![0-9])", m) is not None
            and re.search(r"(?<![a-z])code=100(?![0-9])", m) is not None)


def _is_retryable_fb_error(status, err_text: str) -> bool:
    """Lỗi có response có đáng thử lại không: 429/5xx hoặc lỗi
    rate-limit của Facebook. Lỗi khác (token sai, không có quyền,
    bài không tồn tại...) thì thử lại cũng lỗi như cũ."""
    return (status in (429, 500, 502, 503, 504)
            or _is_rate_limit(err_text))


def api_get(path: str, token: str, cookies: str, proxies, params: dict | None = None):
    """GET 1 endpoint Graph API. Trả về (ok, data_dict | error_text).
    Lỗi thoáng qua (lỗi mạng, 429/5xx, rate-limit của Facebook) thì tự
    thử lại tối đa len(FB_RETRY_BACKOFFS) lần, nghỉ theo FB_RETRY_BACKOFFS;
    lỗi khác trả về ngay, không retry vô ích."""
    params = dict(params or {})
    params["access_token"] = token
    last_err = None
    for attempt in range(len(FB_RETRY_BACKOFFS) + 1):
        try:
            resp = _fb_request("GET", f"{BASE_URL}{path}", params=params, timeout=30,
                               cookies=cookies, proxies=proxies)
        except requests.RequestException as e:
            last_err = f"network error: {e}"
            retry = True
        else:
            if resp.status_code == 200:
                return True, resp.json()
            last_err = f"HTTP {resp.status_code} - {fb_error_text(resp)}"
            retry = _is_retryable_fb_error(resp.status_code, last_err)
        if not retry or attempt >= len(FB_RETRY_BACKOFFS):
            return False, last_err
        wait = FB_RETRY_BACKOFFS[attempt]
        print(f"  [retry] GET {path} lỗi thoáng qua, thử lại sau {wait}s "
              f"({last_err[:150]})")
        time.sleep(wait)
    return False, last_err


def api_post(path: str, token: str, cookies: str, proxies, data: dict | None = None,
             files=None, timeout: int = 60):
    """POST 1 endpoint Graph API. Trả về (ok, data_dict | error_text).
    Bool phải đổi thành "true"/"false" vì form-encode True/False của
    Python ra "True"/"False" thì Facebook hiểu sai (vd: published=False
    mà thành "False" thì vẫn là đăng ngay).
    Retry như api_get. Lưu ý: retry sau lỗi MẠNG có rủi ro nhỏ là
    Facebook đã nhận request đầu nhưng response bị mất — lần thử lại
    có thể tạo trùng (vd 2 bài giống nhau). Lỗi có response
    (429/5xx/rate-limit) thì chắc chắn Facebook đã từ chối nên thử
    lại an toàn."""
    payload = {"access_token": token}
    for key, value in (data or {}).items():
        if isinstance(value, (dict, list)):
            payload[key] = json.dumps(value)
        elif value is True:
            payload[key] = "true"
        elif value is False:
            payload[key] = "false"
        else:
            payload[key] = value
    last_err = None
    for attempt in range(len(FB_RETRY_BACKOFFS) + 1):
        try:
            resp = _fb_request("POST", f"{BASE_URL}{path}", data=payload, timeout=timeout,
                               cookies=cookies, proxies=proxies, files=files)
        except requests.RequestException as e:
            last_err = f"network error: {e}"
            retry = True
        else:
            if resp.status_code == 200:
                return True, resp.json()
            last_err = f"HTTP {resp.status_code} - {fb_error_text(resp)}"
            retry = _is_retryable_fb_error(resp.status_code, last_err)
        if not retry or attempt >= len(FB_RETRY_BACKOFFS):
            return False, last_err
        wait = FB_RETRY_BACKOFFS[attempt]
        print(f"  [retry] POST {path} lỗi thoáng qua, thử lại sau {wait}s "
              f"({last_err[:150]})")
        time.sleep(wait)
    return False, last_err


def fetch_page_token(user_token: str, cookies: str, proxies, page_id: str):
    """Lấy Page access token. Token trong Sheet có thể là:
      - token Page vĩnh viễn (lấy bằng get_permanent_page_token.py):
        dùng luôn, không cần /me/accounts, không cần cookie;
      - token user (EAAB + cookie): lấy Page token qua /me/accounts.
    Phân biệt bằng /me: token Page trả về id của chính Page đó (kèm
    category), token user trả về id của user.
    Trả về ((token, name) | None, error)."""
    ok, me = api_get("/me", user_token, cookies, proxies,
                     {"fields": "id,name,category"})
    if ok:
        if str(me.get("id")) == str(page_id):
            return (user_token, me.get("name")), None
        if me.get("category"):
            return None, (f"token trong Sheet là token Page của Page "
                          f"{me.get('id')} ({me.get('name')}), không phải "
                          f"Page {page_id} trong Sheet. Kiểm tra lại token.")
    ok, data = api_get("/me/accounts", user_token, cookies, proxies,
                       {"fields": "id,name,access_token", "limit": 100})
    if not ok:
        return None, data
    for p in data.get("data", []):
        if str(p.get("id")) == str(page_id):
            return (p.get("access_token"), p.get("name")), None
    return None, (f"via này không quản lý Page {page_id} (không có trong "
                  "/me/accounts). Kiểm tra lại token/cookie của đúng via "
                  "quản lý Page này.")


_LIST_BASE_FIELDS = "id,message,created_time,permalink_url,full_picture"
_LIST_COUNT_FIELDS = ("shares,reactions.summary(true).limit(0),"
                      "comments.summary(true).limit(0)")
# tham số phân trang được phép chuyển qua lại với giao diện (KHÔNG có token)
LIST_CURSOR_KEYS = ("after", "until", "since", "offset", "__paging_token",
                    "pagination_token")


def _graph_ts(value) -> int:
    """created_time dạng ISO ('2026-11-28T13:00:00+0000') hoặc
    scheduled_publish_time dạng số unix -> unix."""
    if isinstance(value, (int, float)):
        return int(value)
    text = str(value or "")
    if text.isdigit():
        return int(text)
    try:
        return int(datetime.strptime(text, "%Y-%m-%dT%H:%M:%S%z").timestamp())
    except ValueError:
        return 0


def list_page_posts(page_id, page_token, cookies, proxies, since=None,
                    until=None, cursor=None, scheduled=False):
    """CHỈ ĐỌC: 1 lượt bài của Page (cả bài đăng tay). scheduled=True lấy
    bài đang hẹn giờ. Trả về (dict | None, error | None); dict gồm posts,
    next (tham số lượt sau, None là hết), no_counts (token không đủ quyền
    đọc số cảm xúc/bình luận)."""
    edge = "scheduled_posts" if scheduled else "published_posts"
    params = {"limit": 100 if scheduled else 25}
    if since:
        params["since"] = int(since)
    if until:
        params["until"] = int(until)
    params.update({k: v for k, v in (cursor or {}).items()
                   if k in LIST_CURSOR_KEYS})
    extra = "scheduled_publish_time" if scheduled else _LIST_COUNT_FIELDS
    params["fields"] = _LIST_BASE_FIELDS + "," + extra
    no_counts = False
    ok, data = api_get(f"/{page_id}/{edge}", page_token, cookies, proxies, params)
    if not ok and not scheduled and not _is_rate_limit(data) \
            and not data.startswith("network error"):
        params["fields"] = _LIST_BASE_FIELDS
        ok2, data2 = api_get(f"/{page_id}/{edge}", page_token, cookies,
                             proxies, params)
        if ok2:
            ok, data, no_counts = True, data2, True
    if not ok:
        # lỗi mạng của requests có thể kèm URL chứa token -> che đi
        return None, re.sub(r"access_token=[^&\s)'\"]+", "access_token=***", data)

    def total(p, key):
        return ((p.get(key) or {}).get("summary") or {}).get("total_count")

    posts = []
    for p in data.get("data", []):
        counted = not scheduled and not no_counts
        posts.append({
            "id": str(p.get("id") or ""),
            "ts": _graph_ts(p.get("scheduled_publish_time") if scheduled
                            else p.get("created_time")),
            "message": (p.get("message") or "")[:600],
            "link": p.get("permalink_url") or "",
            "picture": p.get("full_picture") or "",
            "reactions": total(p, "reactions") if counted else None,
            "comments": total(p, "comments") if counted else None,
            "shares": (p.get("shares") or {}).get("count", 0) if counted else None,
            "scheduled": bool(scheduled),
        })
    next_cursor = None
    paging = data.get("paging") or {}
    if paging.get("next") and posts:
        query = parse_qs(urlparse(paging["next"]).query)
        next_cursor = {k: v[0] for k, v in query.items() if k in LIST_CURSOR_KEYS}
    return {"posts": posts, "next": next_cursor or None,
            "no_counts": no_counts}, None


def delete_fb_object(object_id, page_token, cookies, proxies):
    """XOÁ HẲN 1 bài/video của Page (đã đăng hoặc đang hẹn giờ), không
    khôi phục được. Trả về (ok, error | None). Không tự thử lại: người
    dùng bấm lại nếu lỗi."""
    try:
        resp = _fb_request("DELETE", f"{BASE_URL}/{object_id}",
                           params={"access_token": page_token}, timeout=30,
                           cookies=cookies, proxies=proxies)
        if resp.status_code == 200:
            body = resp.json()
            if body is True or (isinstance(body, dict)
                                and body.get("success", True)):
                return True, None
            return False, f"Facebook không xác nhận đã xóa: {str(body)[:200]}"
        err = f"HTTP {resp.status_code} - {fb_error_text(resp)}"
    except (requests.RequestException, ValueError) as e:
        err = f"lỗi mạng: {e}"
    return False, re.sub(r"access_token=[^&\s)'\"]+", "access_token=***", err)


def create_fb_post(page_id: str, page_token: str, message: str,
                   scheduled_ts: int | None, cookies: str, proxies):
    """Đăng bài text lên Page, hẹn giờ nếu có scheduled_ts, không thì
    đăng ngay. Trả về (post_id | None, error)."""
    data = {"message": message}
    if scheduled_ts is not None:
        data["published"] = False
        data["scheduled_publish_time"] = scheduled_ts
    ok, result = api_post(f"/{page_id}/feed", page_token, cookies, proxies, data)
    if not ok:
        return None, result
    return result.get("id") or result.get("post_id"), None


def create_fb_photo_post(page_id: str, page_token: str, message: str, image_data: bytes,
                         scheduled_ts: int | None, cookies: str, proxies):
    """Đăng bài kèm ảnh lên Page theo 2 bước: (1) upload ảnh ở chế độ
    unpublished để lấy media_fbid, (2) đăng bài feed với attached_media.
    Cách này cho ra 1 bài feed bình thường (có post_id, hẹn giờ và
    comment như bài text), thay vì đăng thẳng qua /photos (trả về id
    ảnh, không phải id bài đăng). Trả về (post_id | None, error)."""
    if image_meta is not None:
        image_data, _n, _m = image_meta.maybe_sanitize(image_data)
    files = {"source": ("photo.jpg", image_data, "image/jpeg")}
    ok, result = api_post(f"/{page_id}/photos", page_token, cookies, proxies,
                          {"published": False}, files=files)
    if not ok:
        return None, result
    photo_id = result.get("id")
    if not photo_id:
        return None, "upload ảnh không trả về id"
    data = {"message": message,
            "attached_media": [{"media_fbid": photo_id}]}
    if scheduled_ts is not None:
        data["published"] = False
        data["scheduled_publish_time"] = scheduled_ts
    ok, result = api_post(f"/{page_id}/feed", page_token, cookies, proxies, data)
    if not ok:
        return None, result
    return result.get("id") or result.get("post_id"), None


def create_fb_video_post(page_id: str, page_token: str, message: str,
                         video_path: str, thumb_data: bytes | None,
                         scheduled_ts: int | None, cookies: str, proxies):
    """Đăng video (file local) lên Page kèm caption, hẹn giờ nếu có
    scheduled_ts. Dùng /{page}/videos (upload 1 lần, file lớn đọc thẳng
    từ đĩa). thumb_data: ảnh thumbnail tuỳ chọn. Trả về (video_id | None,
    error) — id này dùng để comment/sửa caption như id bài."""
    files = {"source": (os.path.basename(video_path), Path(video_path),
                        "video/mp4")}
    if thumb_data:
        if image_meta is not None:
            thumb_data, _n, _m = image_meta.maybe_sanitize(thumb_data)
        files["thumb"] = ("thumb.jpg", thumb_data, "image/jpeg")
    data = {"description": message}
    if scheduled_ts is not None:
        data["published"] = False
        data["scheduled_publish_time"] = scheduled_ts
    ok, result = api_post(f"/{page_id}/videos", page_token, cookies, proxies,
                          data, files=files, timeout=3600)
    if not ok:
        return None, result
    return result.get("id") or result.get("video_id"), None


def post_fb_comment(post_id: str, page_token: str, message: str, cookies: str, proxies):
    """Comment vào 1 bài (dưới tên Page). Trả về (comment_id | None, error)."""
    ok, result = api_post(f"/{post_id}/comments", page_token, cookies, proxies,
                          {"message": message})
    if not ok:
        return None, result
    return result.get("id"), None


def is_post_published(post_id: str, page_token: str, cookies: str, proxies):
    """Bài đã lên sóng chưa? Trả về True/False, None nếu không kiểm tra được."""
    ok, data = api_get(f"/{post_id}", page_token, cookies, proxies,
                       {"fields": "is_published"})
    if not ok:
        # id video (bài đăng video): node Video không có is_published,
        # chỉ có "published".
        ok, data = api_get(f"/{post_id}", page_token, cookies, proxies,
                           {"fields": "published"})
        if not ok:
            return None
        return bool(data.get("published"))
    return bool(data.get("is_published"))


def fb_post_link(page_id: str, post_id: str, video: bool = False) -> str:
    """Link xem bài Facebook từ post id (dạng {page_id}_{post_id});
    video=True: post_id là id video."""
    if video:
        return f"https://www.facebook.com/{page_id}/videos/{post_id}"
    parts = (post_id or "").split("_")
    short = parts[1] if len(parts) == 2 else post_id
    return f"https://www.facebook.com/{page_id}/posts/{short}"


# ---------------- Sheet ----------------

def fetch_sheet_csv(sheet_url: str, gid: str):
    """Lấy nội dung CSV của 1 tab Google Sheets (đã share 'Anyone with
    the link can view') hoặc file CSV local. Trả về (csv_text | None, error)."""
    if os.path.isfile(sheet_url):
        try:
            with open(sheet_url, encoding="utf-8-sig") as f:
                return f.read(), None
        except OSError as e:
            return None, f"không đọc được file {sheet_url}: {e}"
    m = re.search(r"/spreadsheets/d/([A-Za-z0-9_-]+)", sheet_url or "")
    if not m:
        return None, ("SHEET_URL chưa đúng. Dán link Google Sheets (dạng "
                      "https://docs.google.com/spreadsheets/d/...), hoặc đường dẫn file CSV local.")
    export_url = f"https://docs.google.com/spreadsheets/d/{m.group(1)}/export?format=csv&gid={gid}"
    try:
        resp = requests.get(export_url, timeout=30)
    except requests.RequestException as e:
        return None, f"network error: {e}"
    if resp.status_code != 200:
        return None, (f"không tải được sheet (HTTP {resp.status_code}). "
                      "Kiểm tra sheet đã share 'Anyone with the link can view' chưa.")
    text = resp.text
    if "<html" in text[:500].lower():
        return None, ("Google trả về trang HTML thay vì CSV — sheet chưa share "
                      "public ('Anyone with the link can view').")
    return text, None


def clean_token(token: str) -> str:
    """Bỏ khoảng trắng/newline/dấu ngoặc kép lỡ copy dính vào token."""
    return (token or "").strip().strip("\"'").strip()


def parse_toggle(text: str):
    """Ô nút gạt trên Sheet (checkbox TRUE/FALSE hoặc chữ BẬT/TẮT)
    -> True / False / None (để trống = chưa gạt, dùng mặc định)."""
    t = (text or "").strip().lower()
    if t in ("true", "1", "yes", "on", "bật", "bat", "có", "co", "x", "✓"):
        return True
    if t in ("false", "0", "no", "off", "tắt", "tat", "không", "khong"):
        return False
    return None


def parse_story_sheet(csv_text: str):
    """Parse CSV của tab 'Đăng bài story US'. Hỗ trợ 2 bố cục:
    - MỚI (dòng 1 là nhãn "ID Page"): dòng 2 = giá trị cấu hình
      (A2 page_id, B2 token, C2 cookie, D2 proxy, E2 giao thức);
      dòng 4 = tiêu đề bảng; dòng 5+ = dữ liệu (A link YouTube,
      B nút gạt "Làm ảnh", C giờ đăng).
    - CŨ: dòng 1 = giá trị cấu hình (A1 page_id, B1 token, C1 nút gạt
      làm ảnh, D1 cookie, F1 proxy, G1 giao thức); dòng 3+ = dữ liệu
      (A link YouTube, G giờ đăng).
    Trả về (config, rows, error). Mỗi row có thêm "post_photo"
    (True/False/None) từ nút gạt từng dòng (bố cục mới)."""
    try:
        reader = list(csv.reader(io.StringIO(csv_text)))
    except csv.Error as e:
        return None, [], f"CSV lỗi: {e}"
    if not reader:
        return None, [], "sheet trống"
    new_layout = (reader[0][0] if reader[0] else "").strip() == "ID Page"
    if new_layout:
        if len(reader) < 2:
            return None, [], "thiếu dòng 2 (giá trị cấu hình)"
        cfg = list(reader[1]) + [""] * 5
        config = {
            "page_id": cfg[0].strip(),
            "token": clean_token(cfg[1]),
            "post_photo": None,
            "cookies": cfg[2].strip(),
            "proxy": cfg[3].strip(),
            "proxy_protocol": cfg[4].strip(),
        }
        id_cell, token_cell = "A2", "B2"
        data_start, time_idx, photo_idx = 4, 2, 1
    else:
        row1 = list(reader[0]) + [""] * 7
        config = {
            "page_id": row1[0].strip(),
            "token": clean_token(row1[1]),
            "post_photo": parse_toggle(row1[2]),
            "cookies": row1[3].strip(),
            "proxy": row1[5].strip(),
            "proxy_protocol": row1[6].strip(),
        }
        id_cell, token_cell = "A1", "B1"
        data_start, time_idx, photo_idx = 2, 6, None
    if not config["page_id"]:
        return None, [], f"ô {id_cell} (Page ID) đang trống"
    if not config["token"]:
        return None, [], f"ô {token_cell} (token via) đang trống"
    rows = []
    for i, r in enumerate(reader[data_start:], start=data_start + 1):
        r = list(r) + [""] * 7
        url = r[0].strip()
        if not url:
            continue
        row = {"line": i, "youtube_url": url, "time_text": r[time_idx].strip()}
        if photo_idx is not None:
            row["post_photo"] = parse_toggle(r[photo_idx])
        rows.append(row)
    return config, rows, None


def parse_slot_time(time_text: str, tz, now_us):
    """Giờ đăng ở cột G -> (datetime | None, is_now, error).
    'Now' (không phân biệt hoa thường) = đăng ngay. 'HH:MM' hoặc giờ
    trần ('8', '13') = giờ hôm nay theo giờ Mỹ."""
    t = (time_text or "").strip()
    if not t:
        return None, False, "chưa điền giờ đăng (cột G)"
    if t.lower() == "now":
        return None, True, None
    m = re.match(r"^(\d{1,2})(?::(\d{2}))?$", t)
    if not m:
        return None, False, f"giờ '{t}' không hợp lệ (dạng HH:MM, vd 08:00, hoặc 'Now')"
    h, mi = int(m.group(1)), int(m.group(2) or 0)
    if not (0 <= h < 24 and 0 <= mi < 60):
        return None, False, f"giờ '{t}' không hợp lệ"
    return datetime.combine(now_us.date(), dtime(h, mi), tzinfo=tz), False, None


# ---------------- WordPress: lấy lại nội dung bài đã đăng ----------------

def wp_html_to_text(content_html: str, title_text: str) -> str:
    """HTML bài WP -> text thuần theo đoạn. Bỏ tiêu đề <h1> ở đầu bài
    và dòng disclaimer (nếu có) vì đó không phải nội dung story."""
    text = re.sub(r"</(h1|h2|p|div|li)>", "\n\n", content_html or "", flags=re.I)
    text = re.sub(r"<[^>]+>", "", text)
    text = html.unescape(text)
    paras = [re.sub(r"\s+", " ", p).strip() for p in text.split("\n\n")]
    paras = [p for p in paras if p]
    if paras and title_text and paras[0] == title_text.strip():
        paras = paras[1:]
    disc = (ytw.DISCLAIMER or "").strip() if ytw else ""
    if disc:
        paras = [p for p in paras if p != disc]
    return "\n\n".join(paras)


def fetch_wp_post_raw(wp_post_id: int, wp_cfg=None):
    """(title, content_html, error) của bài WP (qua proxy WP)."""
    site = ytw._wp_cfg(wp_cfg)["site"]
    try:
        resp = _wp_get_post(site, wp_post_id, wp_cfg)
    except requests.RequestException as e:
        return None, None, f"network error: {e}"
    if resp.status_code != 200:
        return None, None, f"HTTP {resp.status_code}"
    d = resp.json()
    title = html.unescape(re.sub(r"<[^>]+>", "", d.get("title", {}).get("rendered", "") or "")).strip()
    return title, d.get("content", {}).get("rendered", "") or "", None


def _insight_last(data):
    """{metric: giá trị mới nhất} từ phản hồi /insights."""
    out, lifetime = {}, set()
    for m in (data or {}).get("data", []):
        vals = m.get("values") or []
        name = m.get("name")
        # Cùng 1 metric có thể trả 2 lần (lifetime + theo ngày): ưu tiên lifetime.
        if vals and name not in lifetime:
            out[name] = vals[-1].get("value")
            if m.get("period") == "lifetime":
                lifetime.add(name)
    return out


def _insight_sum(data):
    out = {}
    for m in (data or {}).get("data", []):
        vals = [v.get("value") for v in (m.get("values") or [])
                if isinstance(v.get("value"), (int, float))]
        out[m.get("name")] = sum(vals)
    return out


def fetch_post_stats(post_id, page_token, cookies, proxies):
    """Thống kê 1 bài: lượt xem, người xem, click, cảm xúc, bình luận,
    chia sẻ. Trả về (dict | None, error | None). Metric nào Facebook không
    trả thì bỏ qua (Meta hay đổi tên metric)."""
    out = {}
    ok, d = api_get(f"/{post_id}", page_token, cookies, proxies, {
        "fields": "reactions.summary(true).limit(0),"
                  "comments.summary(true).limit(0),shares"})
    if not ok:
        return None, d
    out["reactions"] = ((d.get("reactions") or {}).get("summary") or {}).get("total_count")
    out["comments"] = ((d.get("comments") or {}).get("summary") or {}).get("total_count")
    out["shares"] = (d.get("shares") or {}).get("count", 0)
    ok, d = api_get(f"/{post_id}/insights", page_token, cookies, proxies, {
        "metric": "post_media_view,post_total_media_view_unique,post_clicks,"
                  "post_reactions_by_type_total,post_reactions_like_total,"
                  "post_reactions_love_total"})
    if ok:
        m = _insight_last(d)
        out["views"] = m.get("post_media_view")
        out["viewers"] = m.get("post_total_media_view_unique")
        out["clicks"] = m.get("post_clicks")
        out["likes"] = m.get("post_reactions_like_total")
        out["loves"] = m.get("post_reactions_love_total")
        by = m.get("post_reactions_by_type_total")
        if isinstance(by, dict):
            out["reaction_types"] = by
    else:
        out["insight_error"] = d[:160]
    return out, None


def fetch_page_stats(fb_page_id, page_token, cookies, proxies):
    """Thống kê Page: người theo dõi + 28 ngày gần nhất (lượt xem, người
    xem, tương tác, follow mới, lượt vào trang)."""
    out = {}
    ok, d = api_get(f"/{fb_page_id}", page_token, cookies, proxies,
                    {"fields": "followers_count,fan_count"})
    if not ok:
        return None, d
    out["followers"] = d.get("followers_count", d.get("fan_count"))
    ok, d = api_get(f"/{fb_page_id}/insights", page_token, cookies, proxies, {
        "metric": "page_media_view,page_total_media_view_unique,"
                  "page_post_engagements", "period": "days_28"})
    if ok:
        m = _insight_last(d)
        out["views28"] = m.get("page_media_view")
        out["viewers28"] = m.get("page_total_media_view_unique")
        out["engage28"] = m.get("page_post_engagements")
    else:
        out["insight_error"] = d[:160]
    since = int(time.time()) - 28 * 86400
    ok, d = api_get(f"/{fb_page_id}/insights", page_token, cookies, proxies, {
        "metric": "page_daily_follows,page_views_total", "period": "day",
        "since": since, "until": int(time.time())})
    if ok:
        m = _insight_sum(d)
        out["follows28"] = m.get("page_daily_follows")
        out["visits28"] = m.get("page_views_total")
    # Số liệu phụ: gọi riêng để 1 metric Facebook đổi tên không làm mất
    # các số chính ở trên.
    ok, d = api_get(f"/{fb_page_id}/insights", page_token, cookies, proxies, {
        "metric": "page_daily_unfollows_unique", "period": "day",
        "since": since, "until": int(time.time())})
    if ok:
        out["unfollows28"] = _insight_sum(d).get("page_daily_unfollows_unique")
    ok, d = api_get(f"/{fb_page_id}/insights", page_token, cookies, proxies, {
        "metric": "page_total_actions,page_actions_post_reactions_total,"
                  "page_video_views,page_video_view_time", "period": "days_28"})
    if ok:
        m = _insight_last(d)
        out["actions28"] = m.get("page_total_actions")
        rt = m.get("page_actions_post_reactions_total")
        out["reactions28"] = sum(v for v in rt.values()
                                 if isinstance(v, (int, float))) if isinstance(rt, dict) else rt
        out["videoviews28"] = m.get("page_video_views")
        out["videotime28"] = m.get("page_video_view_time")   # mili giây
    return out, None


def fetch_recent_feed(fb_page_id, page_token, cookies, proxies, since_ts, limit=100):
    """Mọi bài đã lên Page trong khoảng since_ts -> hiện tại, LẤY TỪ TOKEN
    (Graph API /feed) — không chỉ bài đăng từ tool: cả bài chủ Page tự
    đăng tay bằng ứng dụng Facebook cũng về đủ. Dùng để (1) hiện vào
    Trạng thái Page, (2) tránh lên lịch bài mới sát giờ 1 bài đã có thật
    trên Page (giãn cách tối thiểu). Trả về (list[{id, created_ts,
    permalink, title}] | None, error | None)."""
    out = []
    after = None
    while True:
        params = {"fields": "id,message,story,created_time,permalink_url",
                  "since": since_ts, "limit": min(limit, 100)}
        if after:
            params["after"] = after
        ok, d = api_get(f"/{fb_page_id}/feed", page_token, cookies, proxies, params)
        if not ok:
            return (out or None), d
        for p in d.get("data", []):
            ts = p.get("created_time")
            try:
                created_ts = int(datetime.strptime(
                    ts, "%Y-%m-%dT%H:%M:%S%z").timestamp()) if ts else 0
            except ValueError:
                created_ts = 0
            title = (p.get("message") or p.get("story") or "").strip()
            out.append({"id": p.get("id"), "created_ts": created_ts,
                       "permalink": p.get("permalink_url") or "",
                       "title": title[:200]})
        after = ((d.get("paging") or {}).get("cursors") or {}).get("after")
        if not after or len(out) >= limit:
            break
    return out, None


def update_fb_post_message(post_id: str, page_token: str, message: str,
                           cookies: str, proxies, video: bool = False):
    """Sửa caption bài FB đã đăng/hẹn giờ. Trả về (ok, error | None).
    video=True: bài là video (caption nằm ở trường description)."""
    ok, result = api_post(f"/{post_id}", page_token, cookies, proxies,
                          {"description" if video else "message": message})
    return (True, None) if ok else (False, result)


def get_fb_post_message(post_id: str, page_token: str, cookies: str, proxies,
                        video: bool = False):
    ok, data = api_get(f"/{post_id}", page_token, cookies, proxies,
                       {"fields": "description" if video else "message"})
    if not ok:
        return None
    return (data.get("description" if video else "message") or "")


def _wp_get_post(site, wp_post_id, wp_cfg):
    """Đọc bài WP; bài nháp (chờ duyệt) thì phải đăng nhập mới đọc được."""
    url = f"{ytw.wp_base(site)}/wp-json/wp/v2/posts/{wp_post_id}"
    args = dict(params={"_fields": "title,content"}, timeout=30, wp_cfg=wp_cfg)
    resp = ytw.wp_request("GET", url, **args)   # qua ytw để dùng WP proxy
    if resp.status_code in (401, 403, 404):
        resp = ytw.wp_request("GET", url, auth=ytw.wp_auth(wp_cfg), **args)
    return resp


def fetch_wp_article_text(wp_post_id: int, wp_cfg=None):
    """Lấy nội dung bài WP qua API công khai (không cần đăng nhập).
    Trả về (text | None, error).
    wp_cfg: dict cấu hình domain riêng của Page (None = cấu hình chung)."""
    site = ytw._wp_cfg(wp_cfg)["site"]
    try:
        # Qua ytw.wp_request để dùng WP proxy (site chặn IP VN).
        resp = _wp_get_post(site, wp_post_id, wp_cfg)
    except requests.RequestException as e:
        return None, f"network error: {e}"
    if resp.status_code != 200:
        return None, f"HTTP {resp.status_code}"
    data = resp.json()
    title = html.unescape(re.sub(r"<[^>]+>", "", data.get("title", {}).get("rendered", "") or "")).strip()
    content_html = data.get("content", {}).get("rendered", "") or ""
    text = wp_html_to_text(content_html, title)
    if not text:
        return None, "bài WP không có nội dung text"
    return text, None


# ---------------- Cắt teaser: AI chọn điểm cắt + fallback theo luật ----------------

def cut_limits(total_words: int):
    """Giới hạn từ cho teaser: [min, max], max không quá 1/2 bài."""
    max_cut = min(FB_POST_MAX_WORDS, total_words // 2)
    min_cut = min(FB_POST_MIN_WORDS, max_cut)
    return min_cut, max_cut


def pick_cut_ai(provider: str, story_text: str, cut_template=None):
    """Nhờ AI chọn câu kết cho teaser. Trả về (ending_sentence | None, error, usage).
    cut_template: prompt cắt riêng của Page (web app) — None thì dùng
    mặc định CUT_PROMPT_TEMPLATE."""
    cut_tpl = cut_template or CUT_PROMPT_TEMPLATE
    total_words = len(story_text.split())
    min_cut, max_cut = cut_limits(total_words)
    if max_cut < 200:
        return None, "bài quá ngắn để cắt teaser", None
    words = story_text.split()[:max_cut + 200]
    prompt = cut_tpl.format(min_words=min_cut, max_words=max_cut,
                            first_part=" ".join(words))
    text, err, usage = ytw.call_ai(provider, prompt, json_mode=True)
    if err:
        return None, err, usage
    obj = None
    try:
        obj = json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", text, re.DOTALL)
        if m:
            try:
                obj = json.loads(m.group(0))
            except json.JSONDecodeError:
                obj = None
    if isinstance(obj, dict) and obj.get("ending_sentence"):
        return obj["ending_sentence"].strip(), None, usage
    return None, "AI không trả về ending_sentence", usage


def make_news_caption(provider: str, video_title: str, article_text: str,
                      caption_mode: str, caption_ai_template=None,
                      caption_rewrite_template=None):
    """Caption Facebook cho bài tin tức (không cắt teaser). Trả về
    (caption | None, error, usage). caption_mode: 'ai_title' = AI làm
    title dài + mở đầu; 'rewrite_title' = xào lại title YouTube gốc.
    Mode lạ thì dùng 'ai_title'. Template None thì dùng mặc định."""
    if caption_mode == "rewrite_title":
        tpl = caption_rewrite_template or NEWS_CAPTION_REWRITE_TEMPLATE
    else:
        tpl = caption_ai_template or NEWS_CAPTION_AI_TEMPLATE
    prompt = tpl.format(title=video_title, article=article_text)
    text, err, usage = ytw.call_ai(provider, prompt, json_mode=False)
    if err:
        return None, err, usage
    caption = (text or "").strip()
    if not caption:
        return None, "AI trả về caption rỗng", usage
    return caption, None, usage


def find_sentence_ends(text: str, sentence: str):
    """Tìm mọi vị trí kết thúc của 1 câu trong text (so khớp theo từ
    để không bị lệch khoảng trắng). Trả về list vị trí ký tự sau câu."""
    text_words = text.split()
    sent_words = sentence.split()
    if not sent_words or len(sent_words) > len(text_words):
        return []
    ends = []
    for i in range(len(text_words) - len(sent_words) + 1):
        if text_words[i:i + len(sent_words)] == sent_words:
            target = i + len(sent_words)
            count = 0
            for m in re.finditer(r"\S+", text):
                count += 1
                if count == target:
                    ends.append(m.end())
                    break
    return ends


def cut_at_sentence(text: str, max_words: int) -> str:
    """Cắt text ở dấu kết câu gần nhất trong max_words từ đầu."""
    chunk = " ".join(text.split()[:max_words])
    matches = list(re.finditer(r"[.!?…][\"”']?\s", chunk))
    if matches:
        return chunk[:matches[-1].end()].strip()
    return chunk.strip()


def rule_cut(story_text: str, max_cut: int) -> str:
    """Cắt theo luật: lấy các đoạn (tách bằng dòng trống) cho tới gần
    FB_POST_WORDS từ, không vượt max_cut; nếu đoạn đầu đã quá dài thì
    cắt ở câu."""
    paras = [p.strip() for p in re.split(r"\n\s*\n", story_text) if p.strip()]
    out = []
    words = 0
    for p in paras:
        pw = len(p.split())
        if words + pw > max_cut:
            if not out:
                # Đoạn đầu đã dài hơn giới hạn: cắt ở câu trong đoạn đó.
                return cut_at_sentence(p, max_cut)
            break
        out.append(p)
        words += pw
        if words >= FB_POST_WORDS:
            break
    teaser = "\n\n".join(out).strip()
    if not teaser:
        teaser = cut_at_sentence(story_text, max_cut)
    return teaser


def cut_teaser(story_text: str, ending_sentence: str | None):
    """Cắt teaser từ story. Ưu tiên cắt ở cuối câu AI chọn (nếu câu
    đó có trong story và độ dài nằm trong giới hạn), không thì cắt
    theo luật. Trả về (teaser_text, method) với method 'ai'/'rule'."""
    total_words = len(story_text.split())
    min_cut, max_cut = cut_limits(total_words)
    if ending_sentence:
        for end_pos in find_sentence_ends(story_text, ending_sentence):
            teaser = story_text[:end_pos].strip()
            w = len(teaser.split())
            if min_cut <= w <= max_cut:
                return teaser, "ai"
    return rule_cut(story_text, max_cut), "rule"


PART2_MAX_WORDS = 200   # trần số từ của comment "PART 2:"
PART2_MIN_WORDS = 60


def make_part2(story_text: str, teaser: str, label="PART 2"):
    """Lần cắt teaser thứ 2 (Prompt Story 2): đoạn NGAY SAU teaser đăng
    trên bài FB, ngắn hơn (~1/2 teaser, trong khoảng 60-200 từ), cắt ở
    cuối câu. Trả về "PART 2: ..." hoặc None nếu bài không đủ dài.
    label: chữ PART 2 bằng tiếng của Page."""
    n_teaser = len(teaser.split())
    if len(story_text.split()) <= n_teaser + PART2_MIN_WORDS:
        return None
    pos = 0
    for i, m in enumerate(re.finditer(r"\S+", story_text), 1):
        if i == n_teaser:
            pos = m.end()
            break
    rest = story_text[pos:].strip()
    target = max(PART2_MIN_WORDS, min(PART2_MAX_WORDS, n_teaser // 2))
    chunk = cut_at_sentence(rest, target)
    if len(chunk.split()) < PART2_MIN_WORDS // 2:
        return None
    return f"{label}: " + re.sub(r"\s+", " ", chunk).strip()


# ---------------- State ----------------

def load_state(path: str):
    """fb_poster_state.json: {"{page_id}:{video_id}": {"wp_post_id",
    "wp_link", "fb_post_id", "scheduled_ts", "bait_done", "link_done", ...}}."""
    if not os.path.isfile(path):
        return {}
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def save_state(path: str, state: dict) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


# ---------------- Chế độ schedule ----------------

IMAGE_TEXT_CHARS = 3000     # lời thoại kèm vào prompt ảnh: đa số mô hình ảnh chỉ nhận 4000 ký tự


def image_prompt(outpaint_prompt, title, transcript):
    """Prompt làm ảnh + nội dung video, để AI vẽ thêm đúng bối cảnh. Phần nội
    dung nằm cuối: mô hình nhận ít chữ thì chỉ mất phần này."""
    base = (outpaint_prompt or "").strip() or ytw.DEFAULT_OUTPAINT_PROMPT
    text = " ".join((transcript or "").split())
    if not text:
        return base
    head = (f"{base}\n\nNội dung video, chỉ để hiểu bối cảnh, không viết chữ nào trong này lên ảnh:\n"
            f"{(title or '').strip()[:200]}\n")
    return head + text[:max(0, min(IMAGE_TEXT_CHARS, 4000 - len(head)))]


def _get_4_5_image(video_id: str, outpaint_prompt=None, title="", transcript=""):
    """Tải thumbnail + làm ảnh 4:5 (outpaint AI, dự phòng cắt Pillow)
    để đăng Facebook / làm ảnh đại diện WP. outpaint_prompt: prompt
    làm ảnh riêng của Page (None = dùng prompt chung); title, transcript:
    nội dung video, kèm vào prompt để ảnh đúng chuyện. Trả về (bytes
    ảnh | None, url thumbnail | None). Nếu làm 4:5 lỗi thì trả về ảnh
    gốc; nếu tải thumbnail lỗi thì trả về (None, None) và dòng đó đăng
    text (không lỗi cả dòng)."""
    img_data, thumb_url, img_err = ytw.download_thumbnail(video_id)
    if img_err:
        print(f"  Cảnh báo ảnh: {img_err} — đăng bài không có ảnh.")
        return None, None
    img_45, conv_err = ytw.make_4_5_image(img_data, image_prompt(outpaint_prompt, title, transcript))
    if conv_err:
        print(f"  Cảnh báo ảnh 4:5: {conv_err} — dùng ảnh gốc.")
        return img_data, thumb_url
    return img_45, thumb_url


def ensure_wp_post(entry: dict, video_id: str, video_title: str, want_photo: bool = True,
                   outline_template=None, part_template=None, wp_cfg=None,
                   checkpoint_path=None, image_override=None,
                   article_template=None, transcript_proxy=None,
                   outpaint_prompt=None, wp_fallback_image=None,
                   custom_wp_image=None, draft=False):
    """Đảm bảo đã có bài WP cho video này: có rồi thì dùng lại, chưa có
    thì lấy transcript -> AI viết story -> đăng WP. Trả về
    (wp_post_id, wp_link, story_text | None, image_4_5_bytes | None,
    wp_image_link | None, error). story_text chỉ có khi vừa viết xong
    (để dùng lại nếu không lấy được từ WP API). image_4_5_bytes để đăng
    kèm bài Facebook (None nếu dòng này không làm ảnh). wp_image_link là
    link ảnh đại diện trên WP (để ghi vào cột "Link ảnh WP" của Sheet).
    Dòng không làm ảnh vẫn có ảnh đại diện WP là thumbnail gốc (không
    outpaint, khỏi tốn lượt gọi AI ảnh).
    outline_template/part_template: prompt viết bài riêng của Page
    (web app) — None thì dùng mặc định của yt_to_wp_story.
    outpaint_prompt: prompt làm ảnh riêng của Page — None thì dùng
    prompt chung (Cài đặt / mặc định trong code).
    article_template: prompt viết bài báo 1 lượt (chế độ tin tức) —
    khi có thì dùng generate_news_article thay cho generate_story,
    phần còn lại (ảnh, đăng WP) giữ nguyên.
    wp_cfg: dict cấu hình domain WordPress riêng của Page (None = cấu
    hình chung). checkpoint_path: file checkpoint của generate_story /
    generate_news_article (None = không checkpoint); đăng WP xong thì
    checkpoint tự xóa.
    image_override: bytes ảnh ghép thủ công của bài (None = không có).
    Khi có, ảnh này thay thế toàn bộ chuỗi làm ảnh 4:5 (Muse/Gemini/
    cắt): vừa làm ảnh đại diện WP, vừa đăng kèm bài Facebook.
    custom_wp_image: (bytes, tên, mime) ảnh người dùng chọn thay thumb
    YouTube trong bài WP (đại diện + chèn trong bài); không đổi ảnh đăng
    Facebook.
    draft: tạo bài WP ở dạng nháp (chờ duyệt) dù cấu hình là đăng luôn."""
    if entry.get("wp_post_id") and entry.get("wp_link"):
        print(f"  Dùng lại bài WP đã có (id={entry['wp_post_id']}).")
        if want_photo:
            if image_override is not None:
                img_45 = image_override
            else:
                transcript, _err = ytw.fetch_transcript(video_id, proxy=transcript_proxy)
                img_45, _url = _get_4_5_image(video_id, outpaint_prompt, video_title, transcript)
        else:
            img_45 = None
        return (entry["wp_post_id"], entry["wp_link"], None, img_45,
                entry.get("wp_image_link"), None)
    transcript, err = ytw.fetch_transcript(video_id, proxy=transcript_proxy)
    if err:
        return None, None, None, None, None, f"LỖI transcript: {err}"
    print(f"  Transcript: ~{len(transcript.split())} từ.")
    if len(transcript) > ytw.TRANSCRIPT_MAX_CHARS:
        transcript = transcript[:ytw.TRANSCRIPT_MAX_CHARS]
        print(f"  (Transcript quá dài, đã cắt còn {ytw.TRANSCRIPT_MAX_CHARS} ký tự.)")
    if article_template is not None:
        title, story, usage, err = ytw.generate_news_article(
            ytw.AI_PROVIDER, transcript, video_title,
            article_template=article_template,
            checkpoint_path=checkpoint_path)
    else:
        title, story, usage, err = ytw.generate_story(
            ytw.AI_PROVIDER, transcript, video_title,
            outline_template=outline_template, part_template=part_template,
            checkpoint_path=checkpoint_path)
    if err:
        return None, None, None, None, None, f"LỖI AI: {err}"
    if usage and usage[0] is not None:
        print(f"  Token: {usage[0]} in / {usage[1]} out.")
    print(f"  Tiêu đề: {title}")
    print(f"  {'Bài báo' if article_template is not None else 'Story'}: "
          f"~{len(story.split())} từ.")
    featured_id = None
    thumb_url = None
    img_url = None
    if want_photo:
        if image_override is not None:
            print("  Dùng ảnh ghép thủ công (bỏ qua chuỗi ảnh AI).")
            img_45 = image_override
            featured_bytes = image_override
            # Vẫn tải thumbnail để lấy URL chèn trong thân bài WP;
            # chỉ bỏ qua bước làm ảnh 4:5 bằng AI/cắt.
            _td, thumb_url, _te = ytw.download_thumbnail(video_id)
            if _te:
                thumb_url = None
        else:
            img_45, thumb_url = _get_4_5_image(video_id, outpaint_prompt, video_title, transcript)
            featured_bytes = img_45
    elif custom_wp_image:
        img_45 = None             # ảnh WP gán ở dưới, khỏi tải thumb YTB
        featured_bytes = None
    else:
        img_45 = None
        img_data, thumb_url, img_err = ytw.download_thumbnail(video_id)
        if img_err:
            print(f"  Cảnh báo ảnh: {img_err} — đăng bài không có ảnh đại diện.")
            featured_bytes = None
        else:
            featured_bytes = img_data
    feat_name, feat_mime = f"{video_id}.jpg", "image/jpeg"
    if not want_photo and wp_fallback_image:
        # Bài không làm ảnh: dùng ảnh thay thế của Page làm ảnh đại
        # diện WP (chỉ WP, không đăng kèm Facebook).
        featured_bytes, _n, feat_mime = wp_fallback_image
        feat_name = f"{video_id}{os.path.splitext(_n)[1] or '.jpg'}"
        print("  Dùng ảnh WP thay thế của Page làm ảnh đại diện.")
    if custom_wp_image:
        featured_bytes, _n, feat_mime = custom_wp_image
        feat_name = f"{video_id}{os.path.splitext(_n)[1] or '.jpg'}"
        thumb_url = None          # không chèn thumb YTB trong bài
        print("  Dùng ảnh tự chọn thay thumb YouTube.")
    if featured_bytes is not None:
        featured_id, img_url, up_err = ytw.wp_upload_image(
            feat_name, featured_bytes, feat_mime, wp_cfg)
        if up_err:
            print(f"  Cảnh báo upload ảnh: {up_err} — đăng bài không có ảnh đại diện.")
            featured_id = None
        elif img_url:
            print(f"  Link ảnh WP: {img_url}")
    if custom_wp_image and featured_id:
        thumb_url = img_url       # chèn chính ảnh tự chọn trong thân bài
    category_id = None
    if ytw.WP_CATEGORY:
        category_id, cat_err = ytw.wp_resolve_category(ytw.WP_CATEGORY, wp_cfg)
        if cat_err:
            print(f"  Cảnh báo chuyên mục: {cat_err} — đăng không có chuyên mục.")
            category_id = None
    wp_status = "draft" if draft else (
        (wp_cfg.get("status") if wp_cfg else None) or ytw.WP_STATUS)
    post, err = ytw.wp_create_post(title, ytw.story_to_html(title, story, thumb_url),
                                   wp_status, featured_id, category_id, wp_cfg)
    if err:
        return None, None, None, None, None, f"LỖI đăng WordPress: {err}"
    print(f"  Đã tạo bài WP id={post.get('id')} ({wp_status}): {post.get('link')}")
    ytw.delete_story_checkpoint(checkpoint_path)
    return post.get("id"), post.get("link"), story, img_45, img_url, None


def ensure_manual_wp_post(entry: dict, title: str, article: str,
                          featured=None, inline_image=None, wp_cfg=None):
    """Đăng bài WP cho "Thêm bài tuỳ chỉnh" (không AI). article: các
    đoạn cách nhau dòng trống. featured/inline_image: (bytes, tên file,
    mime) hoặc None — featured làm ảnh đại diện WP, inline_image được
    chèn 1-5 lần trong thân bài tuỳ độ dài. Trả về
    (wp_post_id, wp_link, featured_img_url, error)."""
    if entry.get("wp_post_id") and entry.get("wp_link"):
        print(f"  Dùng lại bài WP đã có (id={entry['wp_post_id']}).")
        return (entry["wp_post_id"], entry["wp_link"],
                entry.get("wp_image_link"), None)
    featured_id = img_url = inline_url = None
    if featured:
        featured_id, img_url, up_err = ytw.wp_upload_image(
            featured[1], featured[0], featured[2], wp_cfg)
        if up_err:
            print(f"  Cảnh báo upload ảnh đại diện: {up_err} — đăng không có ảnh đại diện.")
            featured_id = img_url = None
        elif img_url:
            print(f"  Link ảnh WP: {img_url}")
    if inline_image:
        if featured and featured[0] is inline_image[0] and img_url:
            inline_url = img_url
        else:
            _id, inline_url, up_err = ytw.wp_upload_image(
                inline_image[1], inline_image[0], inline_image[2], wp_cfg)
            if up_err:
                print(f"  Cảnh báo upload ảnh chèn bài: {up_err} — bài không có ảnh chèn.")
                inline_url = None
    category_id = None
    if ytw.WP_CATEGORY:
        category_id, cat_err = ytw.wp_resolve_category(ytw.WP_CATEGORY, wp_cfg)
        if cat_err:
            print(f"  Cảnh báo chuyên mục: {cat_err} — đăng không có chuyên mục.")
            category_id = None
    wp_status = (wp_cfg.get("status") if wp_cfg else None) or ytw.WP_STATUS
    post, err = ytw.wp_create_post(
        title, ytw.story_to_html(title, article, inline_url),
        wp_status, featured_id, category_id, wp_cfg)
    if err:
        return None, None, None, f"LỖI đăng WordPress: {err}"
    print(f"  Đã tạo bài WP id={post.get('id')} ({wp_status}): {post.get('link')}")
    return post.get("id"), post.get("link"), img_url, None


def run_schedule(args, config, rows, tz):
    """Chế độ schedule: xử lý từng dòng — viết story, đăng WP, hẹn giờ bài FB."""
    if ytw is None:
        print(f"Không import được yt_to_wp_story.py ({_YTW_ERROR}).")
        print("File yt_to_wp_story.py phải ở cùng thư mục với file này.")
        sys.exit(1)
    page_id = config["page_id"]
    gid = getattr(args, "gid", None) or SHEET_GID
    proxies = build_proxies(config["proxy"], config["proxy_protocol"])
    if proxies:
        print(f"Proxy Facebook: {proxy_display(config['proxy'], config['proxy_protocol'])}.")
    if proxies and (config["proxy_protocol"] or "").lower().startswith("socks") and not _CFFI_AVAILABLE:
        print("  Lưu ý: proxy socks5 với requests thường cần: pip install pysocks")
    if ytw.WP_PROXY:
        print(f"Proxy WordPress: {ytw.proxy_display(ytw.WP_PROXY, ytw.WP_PROXY_PROTOCOL)}.")
    else:
        print("CẢNH BÁO: WP_PROXY trống — site chặn IP VN nên đăng nhập WP có thể lỗi.")
    if not config["cookies"]:
        print("CẢNH BÁO: ô Cookie (C2) đang trống — token user (EAAB) thường")
        print("lỗi code 1 nếu không kèm cookie; token Page vĩnh viễn thì")
        print("không cần cookie. Vẫn thử tiếp.")

    # Kiểm tra đăng nhập WordPress + lấy Page token trước khi tốn lượt AI.
    if not args.dry_run:
        ok, info = ytw.wp_check_auth()
        if not ok:
            print(f"Không đăng nhập được WordPress: {info}")
            sys.exit(1)
        print(f"Đăng nhập WordPress OK (user: {info}).")
    page_token, err = fetch_page_token(config["token"], config["cookies"],
                                       proxies, page_id)
    if err:
        print(f"Không lấy được Page token: {err}")
        sys.exit(1)
    page_token, page_name = page_token
    print(f"Page token OK ({page_name}, id={page_id}).")
    sheet_photo = config.get("post_photo")
    if sheet_photo is not None:
        print(f"Đăng kèm ảnh: {'BẬT' if sheet_photo else 'TẮT'} (nút gạt C1 trên Sheet, bố cục cũ).")
    else:
        print(f"Đăng kèm ảnh: theo nút gạt 'Làm ảnh' từng dòng "
              f"(dòng chưa gạt: {'BẬT' if FB_POST_PHOTO else 'TẮT'} theo code).")
    if args.dry_run:
        print("\nChế độ --dry-run: chỉ xem trước, không viết story / không đăng gì.\n")
    if getattr(args, "limit", None):
        rows = rows[:args.limit]
        print(f"Giới hạn --limit {args.limit}: chỉ làm {len(rows)} dòng đầu.")

    state = load_state(STATE_FILE)
    total_done = total_failed = total_skipped = 0
    for row in rows:
        line = row["line"]
        url = row["youtube_url"]
        video_id = ytw.extract_video_id(url)
        print(f"\n===== Dòng {line}: {url} =====")
        if not video_id:
            print("  LỖI: không lấy được video id từ link này.")
            _sheet_write_warn(gid, line, status="Lỗi")
            total_failed += 1
            continue
        key = f"{page_id}:{video_id}"
        entry = state.get(key, {})
        if entry.get("fb_post_id") and not args.force:
            print(f"  Bỏ qua: video này đã hẹn giờ/đăng FB rồi (post={entry['fb_post_id']}).")
            # Ghi lại link + trạng thái lên Sheet (cho bài đã hẹn giờ từ
            # lần chạy trước khi chưa có chức năng ghi Sheet). Chỉ ghi
            # khi trạng thái trên Sheet chưa đúng (tránh gọi thừa).
            desired = "Đã gắn link" if entry.get("link_done") else "Đã làm"
            if entry.get("sheet_status") != desired and not args.dry_run:
                if _sheet_write_warn(gid, line, status=desired,
                                     wp_link=entry.get("wp_link"),
                                     fb_link=entry.get("fb_link"),
                                     img_link=entry.get("wp_image_link")):
                    entry["sheet_status"] = desired
                    state[key] = entry
                    save_state(STATE_FILE, state)
            total_skipped += 1
            continue
        now_us = datetime.now(tz)
        slot_dt, is_now, err = parse_slot_time(row["time_text"], tz, now_us)
        if err:
            print(f"  LỖI giờ đăng: {err}")
            _sheet_write_warn(gid, line, status="Lỗi")
            total_failed += 1
            continue
        scheduled_ts = None
        if is_now:
            print("  Giờ đăng: Now (đăng ngay).")
        else:
            if slot_dt <= now_us:
                print(f"  Bỏ qua: giờ đăng {slot_dt.strftime('%H:%M')} (giờ Mỹ) đã qua hôm nay.")
                total_skipped += 1
                continue
            if slot_dt <= now_us + timedelta(minutes=10):
                print(f"  Giờ đăng {slot_dt.strftime('%H:%M')} quá gần (<10 phút), đăng ngay thay vì hẹn giờ.")
            else:
                scheduled_ts = int(slot_dt.timestamp())
                print(f"  Giờ đăng: {slot_dt.strftime('%d/%m %H:%M')} (giờ Mỹ).")
        if args.dry_run:
            print(f"  [dry-run] Sẽ làm: story -> WP -> FB {'đăng ngay' if scheduled_ts is None else 'hẹn giờ'}.")
            continue

        video_title = ytw.fetch_video_title(video_id) or f"Video {video_id}"
        print(f"  Video: {video_title}")
        _sheet_write_warn(gid, line, status="Đang làm")
        row_photo = row.get("post_photo")
        if row_photo is None:
            row_photo = config.get("post_photo")
        want_photo = FB_POST_PHOTO if row_photo is None else row_photo
        wp_id, wp_link, fresh_story, img_45, wp_image_link, err = ensure_wp_post(
            entry, video_id, video_title, want_photo,
            checkpoint_path=f"story_checkpoint_{page_id}_{video_id}.json")
        if err:
            print(f"  {err}")
            _sheet_write_warn(gid, line, status="Lỗi")
            total_failed += 1
            continue
        entry.update({"wp_post_id": wp_id, "wp_link": wp_link,
                      "wp_image_link": wp_image_link,
                      "page_id": page_id, "video_id": video_id})
        state[key] = entry
        save_state(STATE_FILE, state)

        # Lấy text bài WP (từ API; nếu lỗi thì dùng story vừa viết).
        story_text, err = fetch_wp_article_text(wp_id)
        if err:
            if fresh_story:
                print(f"  Cảnh báo: không lấy được bài WP qua API ({err}), dùng story vừa viết.")
                story_text = fresh_story
            else:
                print(f"  LỖI: không lấy được nội dung bài WP: {err}")
                _sheet_write_warn(gid, line, status="Lỗi")
                total_failed += 1
                continue
        print(f"  Bài WP: ~{len(story_text.split())} từ.")
        ending, cut_err, usage = pick_cut_ai(ytw.AI_PROVIDER, story_text)
        if cut_err:
            print(f"  Cảnh báo chọn điểm cắt: {cut_err} — dùng cách cắt theo luật.")
            ending = None
        elif usage and usage[0] is not None:
            print(f"  Token (chọn điểm cắt): {usage[0]} in / {usage[1]} out.")
        teaser, method = cut_teaser(story_text, ending)
        print(f"  Teaser: ~{len(teaser.split())} từ (cắt bằng {'AI' if method == 'ai' else 'luật'}).")
        print(f"  Đoạn mở đầu: {teaser[:200].replace(chr(10), ' ')}...")

        if want_photo and img_45:
            print("  Đăng bài Facebook kèm ảnh 4:5.")
            post_id, err = create_fb_photo_post(page_id, page_token, teaser, img_45,
                                                scheduled_ts, config["cookies"], proxies)
        else:
            if want_photo and not img_45:
                print("  Không có ảnh 4:5 — đăng bài text.")
            post_id, err = create_fb_post(page_id, page_token, teaser, scheduled_ts,
                                          config["cookies"], proxies)
        if err:
            print(f"  LỖI đăng Facebook: {err}")
            _sheet_write_warn(gid, line, status="Lỗi")
            total_failed += 1
            continue
        pub_dt = slot_dt if scheduled_ts is not None else now_us
        delay = link_delay_hours(pub_dt.hour + pub_dt.minute / 60)
        entry.update({"fb_post_id": post_id,
                      "fb_link": fb_post_link(page_id, post_id),
                      "scheduled_ts": scheduled_ts or int(time.time()),
                      "link_delay_hours": delay,
                      "title": video_title})
        state[key] = entry
        save_state(STATE_FILE, state)
        print(f"  Đã {'hẹn giờ' if scheduled_ts is not None else 'đăng'} bài FB: {post_id}")
        print(f"  Link: {entry['fb_link']}")
        print(f"  Link full story sẽ gắn sau ~{delay:g} tiếng.")
        if _sheet_write_warn(gid, line, status="Đã làm",
                             wp_link=wp_link, fb_link=entry["fb_link"],
                             img_link=wp_image_link):
            entry["sheet_status"] = "Đã làm"
            save_state(STATE_FILE, state)
        total_done += 1
        # Bài đăng ngay thì comment câu tương tác luôn trong lần chạy này.
        if scheduled_ts is None and not entry.get("bait_done"):
            bait = random.choice(BAIT_COMMENTS)
            comment_id, err = post_fb_comment(post_id, page_token, bait,
                                              config["cookies"], proxies)
            if err:
                print(f"  Cảnh báo comment câu tương tác lỗi: {err} (chế độ comments sẽ thử lại).")
            else:
                entry["bait_done"] = True
                save_state(STATE_FILE, state)
                print(f"  Đã comment câu tương tác ({comment_id}).")
        if POST_DELAY > 0:
            time.sleep(POST_DELAY)

    print(f"\n===== XONG: {total_done} bài đã hẹn giờ/đăng, {total_failed} lỗi, "
          f"{total_skipped} bỏ qua. =====")
    if args.dry_run:
        print("(Chế độ --dry-run: chưa làm gì cả, state không đổi.)")
    elif getattr(args, "mode", "schedule") == "schedule" and total_done:
        print("Lưu ý: để tool tự comment câu tương tác ngay khi bài lên + gắn link")
        print("đúng giờ, chạy treo máy: python fb_story_poster.py watch")


# ---------------- Chế độ comments ----------------

def link_delay_hours(publish_hour: float,
                     min_hours: float = LINK_DELAY_MIN_HOURS,
                     max_hours: float = LINK_DELAY_MAX_HOURS) -> float:
    """Số tiếng chờ trước khi comment link full story, theo giờ đăng
    (giờ Mỹ): bài 8h sáng / 22h tối thì max_hours, bài khung giữa ngày
    (12h-18h) thì min_hours, các khung khác nội suy tuyến tính.
    Mặc định min/max là hằng số toàn cục (3/7 tiếng, hành vi cũ);
    web app truyền khoảng phút riêng của từng Page (đổi ra tiếng)."""
    if publish_hour <= 8 or publish_hour >= 22:
        return max_hours
    if 12 <= publish_hour <= 18:
        return min_hours
    if publish_hour < 12:
        return max_hours - (max_hours - min_hours) * (publish_hour - 8) / 4
    return min_hours + (max_hours - min_hours) * (publish_hour - 18) / 4


def link_delay_for_page(page) -> float:
    """Số tiếng chờ gắn link cho 1 Page (web app): RANDOM đều giữa
    link_delay_min..link_delay_max (phút) của Page — mỗi bài 1 số
    phút khác nhau, không phụ thuộc giờ đăng. Thiếu/không hợp lệ thì
    dùng mặc định 180-420 phút. Không bao giờ ném lỗi — giá trị lạ
    thì chặn về khoảng an toàn. Delay này được tính 1 lần lúc đăng
    bài rồi lưu vào cột link_delay_hours, nên giờ gắn link không
    đổi khi worker kiểm tra lại."""
    lo, hi = 180, 420
    if page:
        try:
            v = page.get("link_delay_min")
            lo = 180 if v is None else int(v)
        except (TypeError, ValueError):
            lo = 180
        try:
            v = page.get("link_delay_max")
            hi = 420 if v is None else int(v)
        except (TypeError, ValueError):
            hi = 420
    lo = max(0, lo)
    hi = max(lo, hi)
    return random.randint(lo, hi) / 60


def link_due_ts(entry: dict, tz):
    """(timestamp tới lượt gắn link, số tiếng chờ) cho 1 bài đã đăng.
    Ưu tiên số tiếng đã lưu lúc hẹn giờ; bài cũ (chưa lưu) thì tính
    lại từ giờ đăng theo link_delay_hours()."""
    sched_ts = entry.get("scheduled_ts") or 0
    delay = entry.get("link_delay_hours")
    if delay is None:
        if sched_ts:
            pub = datetime.fromtimestamp(sched_ts, tz=tz)
            delay = link_delay_hours(pub.hour + pub.minute / 60)
        else:
            delay = LINK_DELAY_MAX_HOURS
    return sched_ts + delay * 3600, delay


def run_comments(args, config, tz, rows=None):
    """Chế độ comments: bài nào vừa lên thì comment câu tương tác,
    bài nào đủ 3-7 tiếng (tuỳ khung giờ đăng) thì comment link full story.
    Gắn link xong thì ghi "Đã gắn link" vào đúng dòng trên Sheet (cần
    rows để biết video nằm ở dòng nào)."""
    page_id = config["page_id"]
    gid = getattr(args, "gid", None) or SHEET_GID
    line_by_video = {}
    for r in (rows or []):
        vid = ytw.extract_video_id(r["youtube_url"]) if ytw else None
        if vid:
            line_by_video[vid] = r["line"]
    proxies = build_proxies(config["proxy"], config["proxy_protocol"])
    page_token, err = fetch_page_token(config["token"], config["cookies"],
                                       proxies, page_id)
    if err:
        print(f"Không lấy được Page token: {err}")
        sys.exit(1)
    page_token, page_name = page_token
    print(f"Page: {page_name} (id={page_id}). Kiểm tra comment...")

    state = load_state(STATE_FILE)
    now = time.time()
    bait_done = link_done = pending = 0
    for key, entry in state.items():
        if entry.get("page_id") != page_id or not entry.get("fb_post_id"):
            continue
        post_id = entry["fb_post_id"]
        sched_ts = entry.get("scheduled_ts") or 0
        label = f"[{entry.get('video_id')}] post={post_id}"
        # 1. Comment câu tương tác khi bài đã lên.
        if not entry.get("bait_done"):
            if now >= sched_ts:
                published = is_post_published(post_id, page_token,
                                              config["cookies"], proxies)
                if published:
                    if args.dry_run:
                        print(f"  [dry-run] {label}: sẽ comment câu tương tác.")
                    else:
                        bait = random.choice(BAIT_COMMENTS)
                        comment_id, err = post_fb_comment(
                            post_id, page_token, bait, config["cookies"], proxies)
                        if err:
                            print(f"  {label}: LỖI comment câu tương tác: {err}")
                        else:
                            entry["bait_done"] = True
                            save_state(STATE_FILE, state)
                            bait_done += 1
                            print(f"  {label}: đã comment câu tương tác.")
                elif published is None:
                    print(f"  {label}: không kiểm tra được bài đã lên chưa, để lần sau.")
                    pending += 1
                else:
                    pending += 1
            else:
                pending += 1
        # 2. Comment link full story sau 3-7 tiếng (tuỳ khung giờ đăng).
        if not entry.get("link_done") and entry.get("wp_link"):
            due, _delay = link_due_ts(entry, tz)
            if now >= due:
                if args.dry_run:
                    print(f"  [dry-run] {label}: sẽ comment link full story.")
                else:
                    link_text = random.choice(LINK_COMMENTS).format(link=entry["wp_link"])
                    comment_id, err = post_fb_comment(
                        post_id, page_token, link_text, config["cookies"], proxies)
                    if err:
                        print(f"  {label}: LỖI comment link: {err}")
                    else:
                        entry["link_done"] = True
                        save_state(STATE_FILE, state)
                        link_done += 1
                        print(f"  {label}: đã comment link full story.")
                        vid = entry.get("video_id")
                        if not vid and ":" in key:
                            vid = key.split(":", 1)[1]
                        line = line_by_video.get(vid) if vid else None
                        if line and not args.dry_run:
                            if _sheet_write_warn(gid, line, status="Đã gắn link"):
                                entry["sheet_status"] = "Đã gắn link"
                                save_state(STATE_FILE, state)
            else:
                pending += 1
    print(f"\n===== XONG: {bait_done} comment câu tương tác, {link_done} comment link, "
          f"{pending} bài chưa tới lượt. =====")
    if args.dry_run:
        print("(Chế độ --dry-run: chưa comment gì cả, state không đổi.)")


# ---------------- Chẩn đoán proxy ----------------

def run_test_proxy(config):
    """Chẩn đoán proxy của Page trong Sheet: thử kết nối trực tiếp +
    qua proxy tới Facebook và tới 1 site thường, rồi in kết luận.
    Chỉ kiểm tra kết nối, không gọi API bằng token."""
    proxies = build_proxies(config["proxy"], config["proxy_protocol"])
    print(f"Proxy: {proxy_display(config['proxy'], config['proxy_protocol'])}")
    print()

    def probe(label, url, use_proxies, timeout=15):
        """Thử GET 1 URL. Có HTTP response (kể cả 400 của Facebook khi
        thiếu token) là đường kết nối OK; chỉ exception mới là FAIL."""
        try:
            # Chẩn đoán cần phân biệt socks5 với socks5h nên tắt fallback tự động.
            resp = _fb_request("GET", url, timeout=timeout, proxies=use_proxies,
                               fallback_socks5h=False)
            print(f"  [{label}] HTTP {resp.status_code} — OK (tới được)")
            return True, resp
        except requests.RequestException as e:
            print(f"  [{label}] FAIL: {e}")
            return False, None

    print("1. Kết nối TRỰC TIẾP (không proxy) tới graph.facebook.com:")
    direct_ok, _ = probe("trực tiếp", "https://graph.facebook.com/v27.0/", None)
    print()
    if not proxies:
        print("Không có proxy (F1 trống).")
        if direct_ok:
            print("Kết nối trực tiếp tới Facebook OK — nếu vẫn lỗi Page token")
            print("thì vấn đề nằm ở token/cookie, không phải mạng.")
        else:
            print("Kết nối trực tiếp tới Facebook cũng lỗi — kiểm tra mạng máy bạn.")
        return

    print("2. Qua PROXY tới graph.facebook.com:")
    proxy_ok, _ = probe("proxy", "https://graph.facebook.com/v27.0/", proxies)
    print()
    print("3. Qua PROXY tới 1 site thường (api.ipify.org — xem IP của proxy):")
    ip_ok, resp = probe("proxy", "https://api.ipify.org", proxies)
    if ip_ok and resp is not None:
        print(f"  IP qua proxy: {resp.text.strip()}")
    print()
    h_ok = None
    if (config["proxy_protocol"] or "").lower() == "socks5":
        print("4. Thử socks5h (proxy tự phân giải DNS) tới graph.facebook.com:")
        proxies_h = {"http": proxies["http"].replace("socks5://", "socks5h://", 1),
                     "https": proxies["https"].replace("socks5://", "socks5h://", 1)}
        h_ok, _ = probe("socks5h", "https://graph.facebook.com/v27.0/", proxies_h)
        print()
    print("KẾT LUẬN:")
    if proxy_ok:
        print("  Proxy tới được Facebook. Lỗi trước đó có thể do token/cookie,")
        print("  chạy lại --dry-run để kiểm tra Page token.")
    elif h_ok:
        # socks5 lỗi nhưng socks5h được: vấn đề ở phân giải DNS.
        print("  socks5h tới được Facebook — đổi G1 thành socks5h rồi chạy lại.")
    elif ip_ok:
        print("  Proxy còn sống (ra được internet) nhưng KHÔNG tới được Facebook.")
        print("  Có thể proxy bị Facebook chặn hoặc mạng của proxy chặn Facebook.")
        print("  -> Đổi proxy khác cho Page này, hoặc tạm xóa F1 để chạy không proxy.")
    else:
        print("  Proxy không ra được cả internet — proxy chết, hết hạn hoặc")
        print("  sai user/pass. Kiểm tra lại proxy với bên bán.")


# ---------------- Chế độ watch (treo máy) ----------------

def run_watch(args, sheet_url: str, gid: str, tz, max_iterations=None):
    """Treo máy: lặp vô hạn (Ctrl+C để dừng). Mỗi vòng:
    - Đọc lại Sheet. Sheet thay đổi (thêm/sửa dòng) thì chạy schedule
      để làm các dòng mới; Sheet không đổi thì bỏ qua cho nhẹ.
    - Kiểm tra comment (bài vừa lên -> câu tương tác, đủ 3-7 tiếng ->
      link full story).
    Lỗi ở 1 vòng (mất mạng, sheet lỗi, API lỗi) chỉ in ra rồi thử lại
    vòng sau, tool không tự tắt. max_iterations chỉ dùng cho test."""
    interval = args.interval if args.interval is not None else WATCH_INTERVAL
    if getattr(args, "force", False):
        args.force = False  # trong watch không bao giờ làm lại dòng đã xong
        print("Lưu ý: chế độ watch bỏ qua --force (tránh đăng trùng bài).")
    print("===== CHẾ ĐỘ TREO MÁY (watch) =====")
    print(f"Kiểm tra mỗi {interval} giây. Nhấn Ctrl+C để dừng.")
    print("Thêm dòng mới vào Sheet là tool tự làm, tới giờ tự comment.")
    last_hash = None
    last_schedule_ts = None
    config = rows = None
    iteration = 0
    while True:
        iteration += 1
        now_local = datetime.now().strftime("%H:%M:%S")
        try:
            csv_text, err = fetch_sheet_csv(sheet_url, gid)
            if err:
                print(f"[{now_local}] Không đọc được sheet: {err} — thử lại vòng sau.")
            else:
                new_config, new_rows, perr = parse_story_sheet(csv_text)
                if perr:
                    print(f"[{now_local}] Sheet lỗi: {perr} — thử lại vòng sau.")
                else:
                    config, rows = new_config, new_rows
                    h = hashlib.md5(csv_text.encode("utf-8")).hexdigest()
                    now_ts = time.time()
                    due_retry = (last_schedule_ts is None
                                 or now_ts - last_schedule_ts >= WATCH_RETRY_MINUTES * 60)
                    if h != last_hash or due_retry:
                        reason = "Sheet thay đổi" if h != last_hash else "thử lại định kỳ"
                        print(f"[{now_local}] {reason} ({len(rows)} dòng) — chạy schedule...")
                        try:
                            run_schedule(args, config, rows, tz)
                        except SystemExit as e:
                            # run_schedule gọi sys.exit khi lỗi nặng
                            # (vd không lấy được Page token) — ở watch
                            # chỉ log, KHÔNG ghi nhận hash để vòng sau
                            # thử lại schedule.
                            print(f"[{now_local}] Schedule dừng sớm (exit {e.code}) — thử lại vòng sau.")
                        else:
                            last_hash = h
                        last_schedule_ts = time.time()
                    else:
                        print(f"[{now_local}] Sheet không đổi, bỏ qua schedule.")
            if config is not None:
                try:
                    run_comments(args, config, tz, rows)
                except SystemExit as e:
                    print(f"[{now_local}] Comments dừng sớm (exit {e.code}) — thử lại vòng sau.")
        except KeyboardInterrupt:
            print("\nĐã dừng watch (Ctrl+C). Tiến độ vẫn lưu trong "
                  f"{STATE_FILE}, chạy lại bất cứ lúc nào.")
            return
        except Exception as e:
            print(f"[{now_local}] Lỗi không ngờ: {e} — thử lại vòng sau.")
        if max_iterations is not None and iteration >= max_iterations:
            return
        try:
            time.sleep(interval)
        except KeyboardInterrupt:
            print("\nĐã dừng watch (Ctrl+C). Tiến độ vẫn lưu trong "
                  f"{STATE_FILE}, chạy lại bất cứ lúc nào.")
            return


# ---------------- Main ----------------

def main():
    parser = argparse.ArgumentParser(
        description="Đăng story lên Facebook Page theo Sheet (1 tab = 1 Page)")
    parser.add_argument("mode", nargs="?", choices=["schedule", "comments", "watch"],
                        default="schedule",
                        help="schedule: viết story + đăng WP + hẹn giờ bài FB; "
                             "comments: comment câu tương tác + link full story; "
                             "watch: treo máy, tự làm dòng mới + tự comment")
    parser.add_argument("--dry-run", action="store_true",
                        help="Chỉ xem trước, không viết story / đăng / comment gì")
    parser.add_argument("--list", action="store_true",
                        help="Chỉ in cấu hình Page + các dòng trong Sheet, rồi dừng")
    parser.add_argument("--test-proxy", action="store_true",
                        help="Chẩn đoán proxy của Page: còn sống không, tới được "
                             "Facebook không, thử cả socks5h")
    parser.add_argument("--force", action="store_true",
                        help="Làm lại cả dòng đã hẹn giờ/đăng rồi")
    parser.add_argument("--limit", type=int, default=None,
                        help="Chỉ làm N dòng đầu (để test, vd --limit 1)")
    parser.add_argument("--gid", default=None, help="Ghi đè SHEET_GID (chạy tab khác)")
    parser.add_argument("--sheet-url", default=None, help="Ghi đè SHEET_URL")
    parser.add_argument("--interval", type=int, default=None,
                        help="Chế độ watch: kiểm tra lại sau từng này giây "
                             f"(mặc định {WATCH_INTERVAL})")
    args = parser.parse_args()

    sheet_url = args.sheet_url or SHEET_URL
    gid = args.gid or SHEET_GID
    if not sheet_url:
        print("Chưa điền SHEET_URL. Dán link Google Sheets 'Đăng bài story US'")
        print("(đã share 'Anyone with the link can view') vào đầu file.")
        sys.exit(1)
    tz = get_tz(US_TZ)

    if ytw is None:
        print(f"Không import được yt_to_wp_story.py ({_YTW_ERROR}).")
        print("File yt_to_wp_story.py phải ở cùng thư mục với file này.")
        sys.exit(1)

    if args.mode == "watch":
        # watch tự đọc Sheet mỗi vòng, không đọc trước ở đây.
        run_watch(args, sheet_url, gid, tz)
        return

    csv_text, err = fetch_sheet_csv(sheet_url, gid)
    if err:
        print(f"Không đọc được sheet: {err}")
        sys.exit(1)
    config, rows, err = parse_story_sheet(csv_text)
    if err:
        print(f"Sheet lỗi: {err}")
        sys.exit(1)
    photo_cfg = config.get("post_photo")
    photo_txt = "BẬT" if photo_cfg is True else ("TẮT" if photo_cfg is False
                                                else "theo từng dòng")
    print(f"Page ID: {config['page_id']} | {len(rows)} dòng video | "
          f"Proxy: {'có' if config['proxy'] else 'không'} | "
          f"Cookie: {'có' if config['cookies'] else 'KHÔNG CÓ'} | Ảnh: {photo_txt}")
    if args.test_proxy:
        run_test_proxy(config)
        return
    if args.list:
        state = load_state(STATE_FILE)
        for r in rows:
            vid = ytw.extract_video_id(r["youtube_url"]) if ytw else None
            key = f"{config['page_id']}:{vid}" if vid else ""
            entry = state.get(key, {})
            status = "—"
            if entry.get("fb_post_id"):
                status = "FB xong"
                if entry.get("link_done"):
                    status += " + đủ comment"
                elif entry.get("bait_done"):
                    status += " + chờ comment link"
            elif entry.get("wp_post_id"):
                status = "đã có bài WP, chưa đăng FB"
            print(f"  - Dòng {r['line']}: {r['youtube_url']} | giờ {r['time_text'] or '?'} "
                  f"(giờ Mỹ) | {status}")
        return

    if args.mode == "comments":
        run_comments(args, config, tz, rows)
    else:
        run_schedule(args, config, rows, tz)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nĐã dừng (Ctrl+C).")
        sys.exit(130)
