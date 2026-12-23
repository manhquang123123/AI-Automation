#!/usr/bin/env python3
"""
Làm bài WordPress từ transcript YouTube bằng AI: lấy phụ đề video ->
AI viết lại thành story DÀI (~20.000 từ) -> đăng lên WordPress.

ĐỘ DÀI STORY THEO ĐỘ DÀI VIDEO: 20.000 từ là TỐI ĐA cả bài, không
phải bài nào cũng 20.000. Độ dài story tính theo độ dài transcript:
video trên 40 phút (transcript ~6.000 từ trở lên) -> 20.000 từ;
video ngắn hơn thì giảm dần theo tỉ lệ (vd transcript 3.000 từ ->
~10.000 từ, transcript 1.500 từ -> ~5.000 từ); tối thiểu 2.000 từ.

VÌ SAO VIẾT THEO PHẦN: không AI nào viết story dài ngon trong 1 lần
gọi (hay bị cụt, loãng, lạc đề). Tool viết theo 2 bước:
  1. Gọi AI 1 lần để lập DÀN Ý: tiêu đề giật gân + chia story thành
     nhiều phần (~2.500 từ/phần), mỗi phần có tóm tắt nội dung.
  2. Gọi AI từng phần một, mỗi phần viết tiếp từ chỗ phần trước dừng
     (dựa vào dàn ý + đoạn cuối phần trước + toàn bộ transcript để
     giữ đúng sự thật), rồi nối các phần lại thành 1 bài.
Phần nào viết quá ngắn (< 40% độ dài yêu cầu) thì báo lỗi để xóa bài luôn, không viết lại.

QUOTA FREE TIER: 1 bài dài nhất (20.000 từ) tốn ~9 lần gọi API
(1 dàn ý + 8 phần); bài ngắn tốn ít hơn (vd bài 5.000 từ chỉ 3 lần
gọi). Model mặc định gemini-3.5-flash-lite có free tier ~500
request/ngày. Muốn chữ hay hơn: đổi GEMINI_MODEL sang bản Flash
thường (free tier chỉ ~20 request/ngày) hoặc nạp $5 lên paid. Mỗi
bài dài mất khoảng 10 phút để viết xong.

CÁCH DÙNG:
  1. Lấy API key MIỄN PHÍ của Gemini: vào aistudio.google.com (đăng nhập
     tài khoản Google) -> Get API key -> Create API key. Không cần thẻ.
     Free tier dùng model gemini-3.5-flash-lite. Hết quota ngày thì API báo
     429, đợi qua ngày (reset lúc 0h giờ Thái Bình Dương) rồi chạy tiếp.
  2. Tạo Application Password trong WordPress: WP Admin -> Users ->
     Profile -> Application Passwords -> đặt tên vd "AI Tool" -> Add New
     -> copy mật khẩu 16 ký tự (chỉ hiện 1 lần). KHÔNG dùng mật khẩu
     đăng nhập thường (REST API không nhận mật khẩu thường).
  3. Điền cấu hình ở dưới (API key, WP_USER, WP_APP_PASSWORD, WP_PROXY,
     VIDEO_URLS). Site chặn IP VN nên mọi request WordPress phải qua
     proxy US (WP_PROXY) thì mới tới được site.
  4. Cài thư viện: pip install requests youtube-transcript-api Pillow
     (thêm yt-dlp nếu muốn lấy video theo kênh/playlist: pip install yt-dlp)
     Pillow để cắt thumbnail thành ảnh 4:5 (ảnh đại diện WP + đăng Facebook).
  5. Chạy thử:  python yt_to_wp_story.py --dry-run
     (lấy transcript + AI viết bài, in ra xem trước, chưa đăng WP)
     Chạy thật: python yt_to_wp_story.py
     (mặc định ĐĂNG THẲNG lên site; muốn nháp cho 1 lần chạy thì
     thêm --status draft)

NGUỒN VIDEO (dùng cả 2 cách cùng lúc đều được):
  - VIDEO_URLS: dán link video thủ công, mỗi link 1 dòng (để test).
  - PLAYLIST_URLS: link playlist YouTube (vd .../playlist?list=PL...).
  - CHANNEL_URLS: link kênh (vd https://www.youtube.com/@tenkenh/videos
    hoặc .../channel/UC.../videos). Tool lấy video mới nhất của kênh.
  Playlist/kênh dùng yt-dlp để liệt kê video (không tải video về),
  và giới hạn MAX_VIDEOS_PER_SOURCE video mỗi nguồn mỗi lần chạy để
  khỏi đốt hết quota free tier trong 1 lần. Video đã làm rồi thì
  processed.json ghi nhớ, chạy lại chỉ làm video mới.

ĐỔI AI KHÁC: tool hỗ trợ sẵn 5 provider, chỉ cần đổi AI_PROVIDER +
API key tương ứng trong cấu hình, không sửa code:
  - sub2api (mặc định, Claude qua trung gian Sub2API): SUB2API_API_KEY
  - gemini (có free tier): GEMINI_API_KEY, GEMINI_MODEL
  - openai: OPENAI_API_KEY, OPENAI_MODEL
  - deepseek (rẻ nhất, API tương thích OpenAI): DEEPSEEK_API_KEY
  - anthropic (Claude trực tiếp): ANTHROPIC_API_KEY

LƯU Ý:
  - Video phải có phụ đề (tự động hoặc thủ công) thì mới lấy được
    transcript. Video không có phụ đề / bị tắt phụ đề sẽ báo lỗi.
  - Free tier của Google: prompt có thể được Google dùng để cải thiện
    sản phẩm (theo điều khoản của họ). Nội dung ở đây là transcript
    YouTube công khai nên không nhạy cảm.
  - ẢNH: thumbnail YouTube được làm thành 4:5 (1080x1350) làm ảnh đại
    diện bài WP + đăng kèm Facebook. Mặc định vẽ mở rộng bằng acc
    Muse qua muse2api; lỗi thì cắt giữa bằng Pillow. Đổi IMAGE_MODE="ai"
    để dùng Gemini (cần GEMINI_API_KEY), "crop" để luôn cắt bằng Pillow,
    không gọi AI. Trong bài chèn 1-5 ảnh thumbnail gốc (link
    trực tiếp từ i.ytimg.com) tuỳ độ dài, rải đều trong thân bài.
  - CẢNH BÁO: File này chứa API key + mật khẩu WP, đừng gửi cho ai khác.
  - CHECKPOINT: khi viết story, tiến độ (dàn ý + các phần đã viết
    xong) được lưu vào file story_checkpoint_<video_id>.json cạnh
    processed.json. Lỗi giữa chừng (AI lỗi, mất mạng, tắt ngang) thì
    chạy lại sẽ viết tiếp từ phần chưa xong thay vì làm lại từ đầu.
    Đăng WP xong thì file checkpoint tự xóa. Xóa tay file đó = viết
    lại từ đầu ở lần chạy sau.
"""

import argparse
import base64
import glob
import hashlib
import html
import io
import json
import os
import random
import re
import sys
import threading
import time
import uuid
from urllib.parse import quote, urlsplit

import requests

try:
    import image_meta   # đổi metadata ảnh trước khi gửi ra ngoài (có công tắc)
except ImportError:
    image_meta = None

try:
    from PIL import Image
    _PIL_AVAILABLE = True
except ImportError:  # chưa cài Pillow: dùng ảnh gốc, không cắt 4:5
    Image = None
    _PIL_AVAILABLE = False

# ================= CẤU HÌNH - ĐIỀN VÀO ĐÂY =================
AI_PROVIDER = "sub2api"  # sub2api | gemini | openai | deepseek | anthropic | muse_spark | muse2api
# --- Sub2API: Claude qua trung gian (vd api.mwapi.dev) ---
SUB2API_API_KEY = ""   # <-- key Sub2API (bắt đầu bằng sk-...)
SUB2API_BASE_URL = "https://api.mwapi.dev"
SUB2API_MODEL = "claude-sonnet-4-6"
GEMINI_API_KEY = ""     # <-- lấy miễn phí ở aistudio.google.com
GEMINI_MODEL = "gemini-3.5-flash-lite"  # free tier rộng nhất (~500 request/ngày)
# Model dự phòng: model chính lỗi 429/503/404 (quá tải/hết quota) thì
# tool tự thử lần lượt các model này thay vì báo lỗi ngay.
GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta"
GEMINI_FALLBACK_MODELS = ["gemini-3.6-flash", "gemini-3.8-flash"]
# --- Ảnh 4:5: outpaint bằng AI (Muse/Gemini) hoặc cắt bằng Pillow ---
IMAGE_MODE = "muse2api"  # "muse2api": acc Muse qua muse2api (lỗi ->
                     # cắt Pillow); "aigiare": API trả tiền aigiare (lỗi ->
                     # acc Muse -> cắt Pillow); "muse_api": Muse Image API
                     # chính thức của Meta (lỗi -> cắt Pillow); "ai":
                     # outpaint bằng Gemini (lỗi -> cắt Pillow); "crop":
                     # cắt luôn.
GEMINI_IMAGE_MODEL = "gemini-2.5-flash-image"  # model ảnh của Gemini (Nano Banana)
# Outpaint bằng Muse Image API chính thức của Meta (Model API):
# rẻ nhất trong các API ảnh đã so ($0.01/ảnh), không cần trình duyệt.
# Key tạo ở dev.meta.ai (mục API keys), phải thêm thẻ thanh toán
# ở Billing trước (trả sau theo dùng, không nạp trước được).
# Đã test live 20/11: outpaint đúng (giữ nguyên ảnh giữa, vẽ thêm
# trên/dưới liền mạch, chữ banner còn đủ).
MUSE_API_KEY = ""
MUSE_API_MODEL = "muse-image-1.0"
MUSE_API_URL = "https://api.meta.ai/v1/images/edits"
# --- Viet story bang Muse Spark (model CHU cua Meta) ---
MUSE_SPARK_URL = "https://api.meta.ai/v1/responses"
MUSE_SPARK_MODEL = "muse-spark-1.3"  # doi trong Settings (trong = mac
                     # dinh nay); dung chung MUSE_API_KEY voi anh.
MUSE_SPARK_REASONING_EFFORT = "low"  # muc suy luan cua Spark: "low" |
                     # "medium" | "high". Mac dinh cua API la "high" —
                     # viet bai dai thi on, nhung viec nho (chon diem
                     # cat teaser) suy luan het 8192 token ma chua kip
                     # viet chu nao -> incomplete, khong co message.
OUTPAINT_PROMPT = (
    "Hãy mở rộng (outpaint) khung hình ảnh này sang tỷ lệ dọc 4:5 bằng cách "
    "tạo thêm nội dung bối cảnh phía trên và phía dưới khớp tự nhiên với ảnh "
    "gốc (ánh sáng, phong cách, không gian). Giữ nguyên toàn bộ cảnh gốc ở "
    "giữa, tuyệt đối không crop, không làm mờ viền, không thay đổi nhân vật. "
    "Nếu ảnh gốc có chữ, logo hay watermark thì xóa chúng đi.")
# Prompt mặc định cho outpaint (đổi được trong Cài đặt -> "Prompt làm
# ảnh"; để trống trong Cài đặt = dùng prompt này).
DEFAULT_OUTPAINT_PROMPT = OUTPAINT_PROMPT
OPENAI_API_KEY = ""
OPENAI_MODEL = "gpt-5-mini"
OPENAI_BASE_URL = "https://api.openai.com/v1"
DEEPSEEK_API_KEY = ""
DEEPSEEK_MODEL = "deepseek-chat"
DEEPSEEK_BASE_URL = "https://api.deepseek.com/v1"
ANTHROPIC_API_KEY = ""
ANTHROPIC_MODEL = "claude-sonnet-5-6"
ANTHROPIC_BASE_URL = "https://api.anthropic.com"
# Dịch vụ bất kỳ nói chuẩn OpenAI (điền trên web: Cài đặt → AI viết bài)
CUSTOM_API_KEY = ""
CUSTOM_BASE_URL = ""
CUSTOM_MODEL = ""

WP_SITE = ""
WP_USER = ""     # <-- username WordPress của bạn
WP_APP_PASSWORD = ""   # <-- Application Password (16 ký tự), KHÔNG phải mật khẩu đăng nhập
WP_STATUS = "publish"  # publish (đăng thẳng) hoặc draft (để nháp, duyệt trước)
WP_CATEGORY = ""       # slug chuyên mục, vd "news" — để trống = Uncategorized
WP_PROXY = ""  # proxy US cho WordPress (site chặn IP VN, phải qua proxy US):
               # host:port, host:port:user:pass, hoặc user:pass@host:port
WP_PROXY_PROTOCOL = "http"  # giao thức proxy cho WordPress (http/https/socks5)
VIDEO_URLS = [         # <-- dán link YouTube thủ công vào đây, mỗi link 1 dòng
]
PLAYLIST_URLS = [      # <-- link playlist YouTube (cần yt-dlp)
]
CHANNEL_URLS = [       # <-- link kênh YouTube, vd https://www.youtube.com/@tenkenh/videos
]
MAX_VIDEOS_PER_SOURCE = 20  # giới hạn video lấy từ mỗi playlist/kênh mỗi lần chạy
MAX_STORY_WORDS = 20000  # độ dài story TỐI ĐA (từ) — video trên 40 phút
MIN_STORY_WORDS = 2000   # độ dài story TỐI THIỂU (từ)
TRANSCRIPT_WORDS_FOR_MAX = 6000  # transcript đạt từng này từ (~40 phút
# video, tốc độ nói ~150 từ/phút) thì story đạt tối đa; ngắn hơn thì
# độ dài story giảm dần theo tỉ lệ transcript/6000.
STORY_PARTS = 6  # story chia thành từng này phần (mỗi phần AI viết
               # trong 1 lần gọi — AI chỉ xuất ~3.000 từ 1 lần nên
               # 20.000 từ chia 6 phần ≈ 3.300 từ/phần là vừa)
# Dòng disclaimer ở đầu bài (sau tiêu đề), như bài mẫu trên site.
# Đổi ADD_DISCLAIMER thành True nếu muốn thêm dòng này vào mọi bài.
DISCLAIMER = ("Some names and details in this story have been changed for "
              "anonymity and confidentiality. Not all photographs are from "
              "the actual scene.")
ADD_DISCLAIMER = False
AI_DELAY = 15          # nghỉ giữa 2 lần gọi AI (giây) để khỏi chạm giới hạn free tier
STATE_FILE = "processed.json"  # file ghi nhớ video nào đã làm rồi
# ============================================================

# Prompt lập dàn ý. Sửa thoải mái theo style bạn muốn. AI phải trả về
# JSON đúng dạng {"title": "...", "parts": [{"title": "...", "summary": "..."}]}.
OUTLINE_PROMPT_TEMPLATE = """You are a professional story writer for a US news entertainment website.
Given the YouTube video transcript below, plan a long dramatic narrative story article of around {words} words, divided into {n_parts} parts of around {part_words} words each.

Also create a clickbait-style headline for the article (dramatic, curiosity-driven, under 150 characters).

Return ONLY a JSON object with this exact shape:
{{"title": "the headline", "parts": [{{"title": "Part 1 title", "summary": "2-3 sentences: what happens in this part"}}, ...]}}

Rules for the outline:
- The parts must follow the transcript's real events in order; keep the real names, places and facts; do not invent new facts.
- Each part must end with a hook or cliffhanger, except the last part, which brings the story to a dramatic conclusion.
- Part 1 must start with a mysterious, dramatic hook.

Transcript:
{transcript}
"""

# Prompt viết 1 phần story. {previous_section} = hướng dẫn nối tiếp phần
# trước (phần 1 mở đầu, phần sau viết tiếp), {final_instruction} = chỉ
# dẫn kết bài cho phần cuối. AI trả về text thuần, không JSON.
PART_PROMPT_TEMPLATE = """You are a professional story writer for a US news entertainment website.
Write part {part_no} of {n_parts} of a long dramatic narrative story (around {part_words} words) based on the YouTube transcript below.

Full story outline:
{outline}

This part: "{part_title}" — {part_summary}

{previous_section}
{final_instruction}

Style rules:
- Tell the story as a vivid narrative with scenes, dialogue and emotions — not a summary.
- Build suspense gradually, use short paragraphs.
- Keep the real names, places and facts from the transcript; do not invent new facts.
- Do NOT mention YouTube, subscribing, liking, commenting, or the video itself.
- Write in fluent, natural American English.

Return ONLY the story text for this part (plain text, paragraphs separated by blank lines). No title, no preamble, no markdown.

Transcript:
{transcript}
"""

TRANSCRIPT_MAX_CHARS = 100000  # cắt transcript quá dài để đỡ tốn token

# Prompt viết bài báo 1 lượt (chế độ tin tức): không lập dàn ý, không
# chia phần — bê transcript viết thẳng thành bài báo. {words} = độ dài
# mục tiêu, {title} = tiêu đề video (làm tiêu đề bài WP), {transcript}.
NEWS_ARTICLE_TEMPLATE = """Write a {words}-word article in English, adopting the tone and style of a professional journalist. The piece should reflect an American journalistic voice and feature an opening designed to pique the reader's curiosity.
Please start a new line after every period.
Keep the real names, places and facts from the transcript; do not invent new facts. Do NOT mention YouTube, subscribing, liking, commenting, or the video itself.
Return ONLY the article text (plain text). No headline, no preamble, no markdown.

Video title: {title}

Transcript:
{transcript}
"""

NEWS_ARTICLE_WORDS = 3000   # độ dài mục tiêu của bài báo tin tức
NEWS_MIN_WORDS = 1000       # bài ngắn hơn thì viết lại 1 lần, giữ bản dài hơn


def extract_video_id(url: str):
    """Lấy video id từ link YouTube (watch / youtu.be / shorts / embed / live)."""
    m = re.search(r"(?:v=|youtu\.be/|/shorts/|/embed/|/live/)([A-Za-z0-9_-]{11})", url or "")
    return m.group(1) if m else None


def _read_shorts_views(ydl):
    """yt-dlp chưa đọc được lượt xem Shorts vì YouTube đã chuyển số này sang
    câu mô tả "<tên>, 1.4 million views - play Short". Trả về dict
    {video_id: lượt xem}, tự đầy dần khi ydl liệt kê kênh. Không gắn được
    (yt-dlp đổi cấu trúc) thì dict rỗng, danh sách video vẫn lấy bình thường."""
    views = {}
    try:
        tab = ydl.get_info_extractor("YoutubeTab")
        read = tab._rich_entries
    except Exception:
        return views

    def rich_entries(item):
        try:
            short = item["content"]["shortsLockupViewModel"]
            vid = short["onTap"]["innertubeCommand"]["reelWatchEndpoint"]["videoId"]
            m = re.search(r"\b(No|\d[\d.,]*) ?(K|M|B|thousand|million|billion)? ?views? - play Short",
                          short["accessibilityText"], re.I)
            if m and m.group(1).lower() == "no":
                views[vid] = 0
            elif m:
                unit = (m.group(2) or " ")[0].lower()
                views[vid] = round(float(m.group(1).replace(",", ""))
                                   * {"k": 1e3, "t": 1e3, "m": 1e6, "b": 1e9}.get(unit, 1))
        except (KeyError, TypeError, ValueError):
            pass
        return read(item)

    tab._rich_entries = rich_entries
    return views


def _flat_videos(entries):
    """Link kênh không có đuôi thì yt-dlp trả về từng mục (Videos, Shorts...),
    video nằm bên trong mục."""
    for e in entries or []:
        if e and e.get("entries") is not None:
            yield from _flat_videos(e["entries"])
        elif e and re.fullmatch(r"[A-Za-z0-9_-]{11}", str(e.get("id") or "")):
            yield e


def expand_channel_entries(url: str):
    """Liệt kê video của 1 playlist/kênh YouTube (dùng yt-dlp, chỉ liệt
    kê, không tải video). Trả về (entries | None, error); mỗi entry là
    {"id", "title", "view_count"} (view_count có thể None), giữ đúng
    thứ tự kênh trả về (mới nhất trước; kênh không có đuôi: hết mục Videos
    rồi tới Shorts)."""
    try:
        import yt_dlp
    except ImportError:
        return None, "cần cài yt-dlp (chạy: pip install yt-dlp) để lấy video từ playlist/kênh."
    ydl_opts = {"quiet": True, "extract_flat": True, "skip_download": True,
                "socket_timeout": 30, "no_warnings": True}
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            shorts_views = _read_shorts_views(ydl)
            info = ydl.extract_info(url, download=False)
            # URL là 1 video đơn lẻ thì info chính là video đó.
            found = list(_flat_videos([info]))
    except Exception as e:
        return None, f"yt-dlp lỗi: {e}"
    entries, seen = [], set()
    for e in found:
        if e["id"] not in seen:
            seen.add(e["id"])
            views = e.get("view_count")
            entries.append({"id": e["id"], "title": e.get("title") or "",
                            "view_count": shorts_views.get(e["id"]) if views is None else views})
    if not entries:
        return None, "link này không có video nào — dán link kênh, playlist hoặc video YouTube"
    return entries, None


def expand_source(url: str):
    """Mở rộng 1 playlist/kênh YouTube thành list video id.
    Trả về (ids | None, error)."""
    entries, err = expand_channel_entries(url)
    if err is not None:
        return None, err
    return [e["id"] for e in entries], None


def pick_library_videos(entries, mode, count, exclude_ids=None):
    """Chọn video từ danh sách kênh theo chế độ Thư viện:
    "last" = mới nhất trước (đúng thứ tự kênh trả về); "popular" =
    nhiều lượt xem nhất trước (view_count None tính là 0); "random" =
    ngẫu nhiên. Video trong exclude_ids bị bỏ qua. Trả về
    (picked, n_excluded) — picked là list entry đã chọn (tối đa count),
    n_excluded là số video bị loại do nằm trong exclude_ids."""
    exclude = set(exclude_ids or [])
    pool = [e for e in (entries or []) if e and e.get("id")]
    n_excluded = sum(1 for e in pool if e["id"] in exclude)
    pool = [e for e in pool if e["id"] not in exclude]
    if mode == "popular":
        pool.sort(key=lambda e: e.get("view_count") or 0, reverse=True)
    elif mode == "random":
        random.shuffle(pool)
    elif mode != "last":
        raise ValueError(f"chế độ Thư viện không hợp lệ: {mode}")
    return pool[:max(0, int(count))], n_excluded


def fetch_video_title(video_id: str):
    """Lấy tiêu đề video qua YouTube oEmbed (miễn phí, không cần key).
    Trả về title hoặc None nếu không lấy được."""
    try:
        resp = requests.get("https://www.youtube.com/oembed",
                            params={"url": f"https://www.youtube.com/watch?v={video_id}",
                                    "format": "json"}, timeout=20)
        if resp.status_code == 200:
            return resp.json().get("title")
    except requests.RequestException:
        pass
    return None


# Lấy transcript thất bại thì thử lại 2 lần, mỗi lần đợi 3 giây
# (chỉ để qua lỗi thoáng qua; chặn IP thì đã có proxy xoay lo).
TRANSCRIPT_RETRY_DELAYS = (3, 3)
TRANSCRIPT_MAX_ATTEMPTS = 3


def _fetch_transcript_once(api_factory, video_id):
    """Một lần thử lấy phụ đề: thử API mới rồi API cũ, mỗi cái thử
    phụ đề tiếng Anh trước rồi phụ đề bất kỳ. api_factory: hàm trả về
    1 instance YouTubeTranscriptApi (đã gắn proxy nếu có). Trả về
    (transcript_text | None, errors)."""
    errors = []
    api = None
    # API mới (v1.x): YouTubeTranscriptApi().fetch(...)
    try:
        api = api_factory()
        if hasattr(api, "fetch"):
            for langs in (["en", "en-US"], None):
                try:
                    t = api.fetch(video_id, languages=langs) if langs else api.fetch(video_id)
                    return " ".join(s.text for s in t), errors
                except Exception as e:
                    errors.append(str(e))
    except Exception as e:
        errors.append(str(e))
    # API cũ (v0.x): YouTubeTranscriptApi.get_transcript(...)
    try:
        if api is not None and hasattr(api, "get_transcript"):
            for langs in (["en", "en-US"], None):
                try:
                    t = (api.get_transcript(video_id, languages=langs)
                         if langs else api.get_transcript(video_id))
                    return " ".join(s["text"] for s in t), errors
                except Exception as e:
                    errors.append(str(e))
    except Exception as e:
        errors.append(str(e))
    return None, errors


def fetch_transcript(video_id: str, proxy=None):
    """Lấy phụ đề video bằng youtube-transcript-api. Ưu tiên phụ đề
    tiếng Anh, không có thì lấy phụ đề đầu tiên có. Lấy thất bại thì
    thử lại 2 lần, mỗi lần đợi 3 giây; hết 3 lần mà API vẫn lỗi thì
    thử đường khác: yt-dlp (client khác, endpoint khác nên YouTube
    chặn IP của API chưa chắc chặn được yt-dlp). proxy: URL proxy
    xoay (http://user:pass@host:port) — None thì đi thẳng, không qua
    proxy. Trả về (transcript_text | None, error)."""
    proxy = (proxy or "").strip() or None
    try:
        from youtube_transcript_api import YouTubeTranscriptApi
    except ImportError:
        return None, "chưa cài youtube-transcript-api (chạy: pip install youtube-transcript-api)"
    proxy_config = None
    if proxy:
        try:
            from youtube_transcript_api.proxies import GenericProxyConfig
            proxy_config = GenericProxyConfig(http_url=proxy, https_url=proxy)
        except ImportError:
            proxy_config = None  # thư viện cũ không hỗ trợ proxy: đi thẳng
    errors = []
    for attempt in range(1, TRANSCRIPT_MAX_ATTEMPTS + 1):
        if proxy_config is not None:
            factory = lambda: YouTubeTranscriptApi(proxy_config=proxy_config)
        else:
            factory = lambda: YouTubeTranscriptApi()
        text, errors = _fetch_transcript_once(factory, video_id)
        if text is not None:
            return text, None
        if attempt < TRANSCRIPT_MAX_ATTEMPTS:
            delay = TRANSCRIPT_RETRY_DELAYS[attempt - 1]
            delay_txt = (f"{delay // 60} phút" if delay >= 60
                         else f"{delay} giây")
            print(f"  Lấy transcript lần {attempt} thất bại, đợi {delay_txt} rồi thử lại...")
            time.sleep(delay)
    detail = errors[0][:200] if errors else "không rõ nguyên nhân"
    # API bị chặn thì thử yt-dlp trước khi bỏ bài.
    print("  API phụ đề bị chặn/lỗi, thử lấy bằng yt-dlp...")
    text, ytdlp_err = _fetch_transcript_ytdlp(video_id, proxy=proxy)
    if text is not None:
        print(f"  Lấy được phụ đề bằng yt-dlp (~{len(text.split())} từ).")
        return text, None
    print(f"  yt-dlp cũng không lấy được ({ytdlp_err}).")
    return None, (f"không lấy được transcript (video có thể không có phụ đề): {detail}")


def _parse_subtitle_file(path):
    """Đọc file phụ đề .vtt/.srt thành text: bỏ header, timestamp,
    số thứ tự cue, tag; bỏ dòng trùng liên tiếp."""
    try:
        with open(path, encoding="utf-8", errors="ignore") as f:
            raw = f.read()
    except OSError:
        return ""
    lines = []
    started = False  # chỉ đọc từ cue đầu tiên (bỏ header WEBVTT +
    # Kind/Language/NOTE... ở đầu file; .srt cũng vậy: số thứ tự
    # cue đứng trước timestamp đầu tiên).
    for line in raw.splitlines():
        line = line.strip()
        if "-->" in line:
            started = True
            continue
        if not started or not line or line.isdigit():
            continue
        line = re.sub(r"<[^>]+>", "", line)  # tag <c>, <i>...
        line = html.unescape(line).strip()
        if line and (not lines or lines[-1] != line):
            lines.append(line)
    return " ".join(lines)


def _fetch_transcript_ytdlp(video_id, proxy=None):
    """Lấy phụ đề bằng yt-dlp (dự phòng khi youtube-transcript-api
    bị YouTube chặn IP): tải file phụ đề (thủ công + tự động, tiếng
    Anh rồi tiếng Tây Ban Nha) rồi đọc text. proxy: URL proxy xoay
    (None = đi thẳng). Trả về (transcript_text | None, error | None)."""
    proxy = (proxy or "").strip() or None
    try:
        import yt_dlp
    except ImportError:
        return None, "chưa cài yt-dlp"
    import glob
    import tempfile
    url = f"https://www.youtube.com/watch?v={video_id}"
    with tempfile.TemporaryDirectory(prefix="ytdlp_subs_") as tmp:
        opts = {
            "skip_download": True,
            "writesubtitles": True,
            "writeautomaticsub": True,
            "subtitleslangs": ["en.*", "es.*"],
            "subtitlesformat": "vtt/srt/best",
            "outtmpl": os.path.join(tmp, "%(id)s"),
            "quiet": True,
            "no_warnings": True,
        }
        if proxy:
            opts["proxy"] = proxy
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                ydl.download([url])
        except Exception as e:
            return None, f"yt-dlp lỗi: {e}"
        files = sorted(glob.glob(os.path.join(tmp, "*.vtt"))
                       + glob.glob(os.path.join(tmp, "*.srt")))

        def _rank(path):
            name = os.path.basename(path).lower()
            if ".en" in name:
                return 0
            if ".es" in name:
                return 1
            return 2

        files.sort(key=_rank)
        for path in files:
            text = _parse_subtitle_file(path)
            if text:
                return text, None
        return None, "yt-dlp không tìm thấy phụ đề nào"


_PROBE = threading.local()   # .on = True: đang hỏi thăm máy chủ AI, không thử lại


def _post_with_retry(url, headers, payload, timeout=300, max_retries=5):
    """POST với retry khi gặp lỗi mạng, 429 (hết quota) hoặc lỗi 5xx.
    Trả về response cuối cùng (kể cả khi vẫn lỗi).
    Hết quota NGÀY (429 có 'per day') thì không retry (đợi tới 0h
    giờ Thái Bình Dương mới reset) mà trả về ngay để khỏi mất thời gian."""
    if getattr(_PROBE, "on", False):
        timeout, max_retries = 60, 0
    resp = None
    for attempt in range(max_retries + 1):
        try:
            resp = requests.post(url, headers=headers, json=payload, timeout=timeout)
        except requests.RequestException as e:
            if attempt == max_retries:
                raise
            wait = min(20 * (attempt + 1), 120)
            print(f"  Lỗi mạng ({e}), đợi {wait}s rồi thử lại...")
            time.sleep(wait)
            continue
        if resp.status_code == 429 and "per day" in resp.text.lower():
            print("  Hết quota ngày (reset lúc 0h giờ Thái Bình Dương), không thử lại.")
            return resp
        if resp.status_code != 429 and resp.status_code < 500:
            return resp
        if attempt < max_retries:
            wait = min(20 * (attempt + 1), 120)
            print(f"  API trả {resp.status_code}, đợi {wait}s rồi thử lại...")
            time.sleep(wait)
    return resp


def call_gemini(api_key: str, model: str, prompt: str, json_mode: bool = True):
    """Gọi Gemini API. Trả về (text | None, error, (input_tokens, output_tokens)).
    Model chính lỗi 429/503/404 (quá tải/hết quota/không có model) thì
    tự thử các model trong GEMINI_FALLBACK_MODELS."""
    models = [model] + [m for m in GEMINI_FALLBACK_MODELS if m != model]
    headers = {"x-goog-api-key": api_key, "Content-Type": "application/json"}
    gen_config = {"temperature": 0.9, "maxOutputTokens": 16384}
    if json_mode:
        gen_config["responseMimeType"] = "application/json"
    payload = {"contents": [{"parts": [{"text": prompt}]}],
               "generationConfig": gen_config}
    last_err = None
    for i, m in enumerate(models):
        url = f"{GEMINI_API_BASE}/models/{m}:generateContent"
        try:
            resp = _post_with_retry(url, headers, payload)
        except requests.RequestException as e:
            return None, f"network error: {e}", None
        if resp.status_code == 200:
            data = resp.json()
            try:
                text = "".join(p.get("text", "") for p in
                               data["candidates"][0]["content"]["parts"]
                               if not p.get("thought"))
            except (KeyError, IndexError, TypeError, AttributeError):
                text = ""
            if not text:
                return None, f"Gemini không trả về nội dung: {str(data)[:500]}", None
            usage = data.get("usageMetadata", {})
            return text, None, (usage.get("promptTokenCount"), usage.get("candidatesTokenCount"))
        last_err = f"HTTP {resp.status_code} - {resp.text[:500]}"
        if resp.status_code in (429, 503, 404) and i < len(models) - 1:
            print(f"  Model {m} lỗi {resp.status_code}, thử model {models[i + 1]}...")
            continue
        return None, last_err, None
    return None, last_err, None


def _drop_bad_param(payload, message):
    """Sửa payload theo lời chê của API. Trả về False nếu không có gì để sửa."""
    msg = (message or "").lower()
    if "max_tokens" in payload and "max_tokens" in msg:
        value = payload.pop("max_tokens")
        if "max_completion_tokens" in msg:
            payload["max_completion_tokens"] = value * 2   # gồm cả phần "nghĩ"
        return True
    for name in ("temperature", "response_format"):
        if name in payload and (name in msg or (name == "response_format"
                                                and "json_object" in msg)):
            payload.pop(name)
            return True
    return False


def call_openai_compatible(base_url: str, api_key: str, model: str, prompt: str,
                           json_mode: bool = True):
    """Gọi API chuẩn OpenAI (dùng cho cả OpenAI lẫn DeepSeek).
    Trả về (text | None, error, (input_tokens, output_tokens))."""
    url = base_url.rstrip("/") + "/chat/completions"
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    payload = {"model": model,
               "messages": [{"role": "user", "content": prompt}],
               "temperature": 0.9, "max_tokens": 8192}
    if json_mode:
        payload["response_format"] = {"type": "json_object"}
    # Mỗi model nhận một bộ tham số khác nhau (vd gpt-5 không nhận max_tokens
    # và temperature): bị chê tham số nào thì đổi/bỏ tham số đó rồi gửi lại.
    for _ in range(4):
        try:
            resp = _post_with_retry(url, headers, payload)
        except requests.RequestException as e:
            return None, f"network error: {e}", None
        if resp.status_code != 400 or not _drop_bad_param(payload, resp.text):
            break
    if resp.status_code != 200:
        return None, f"HTTP {resp.status_code} - {resp.text[:500]}", None
    try:
        data = resp.json()
    except ValueError:
        return None, ("địa chỉ API không trả về JSON — kiểm tra lại Base URL "
                      f"(thường kết thúc bằng /v1): {resp.text[:200]}"), None
    try:
        text = data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError):
        return None, f"API không trả về nội dung: {str(data)[:500]}", None
    usage = data.get("usage", {})
    return text, None, (usage.get("prompt_tokens"), usage.get("completion_tokens"))


def call_anthropic(base_url: str, api_key: str, model: str, prompt: str,
                   json_mode: bool = True, base_label: str = "ANTHROPIC_BASE_URL"):
    """Gọi Anthropic API (Claude) hoặc API tương thích Anthropic (vd Sub2API).
    Trả về (text | None, error, (in, out)).
    Anthropic không có chế độ JSON riêng nên json_mode chỉ để đồng bộ
    chữ ký hàm; prompt đã yêu cầu trả JSON khi cần.
    base_label: tên biến cấu hình base URL để gợi ý khi lỗi 401."""
    url = base_url.rstrip("/") + "/v1/messages"
    headers = {"x-api-key": api_key, "anthropic-version": "2023-06-01",
               "Content-Type": "application/json"}
    # Không gửi temperature: Claude đời mới trả lỗi 400 nếu có. Model luôn
    # "nghĩ" trước khi viết và phần đó tính vào max_tokens nên để trần cao.
    payload = {"model": model, "max_tokens": 16000,
               "messages": [{"role": "user", "content": prompt}]}
    try:
        resp = _post_with_retry(url, headers, payload)
    except requests.RequestException as e:
        return None, f"network error: {e}", None
    if resp.status_code != 200:
        err = f"HTTP {resp.status_code} - {resp.text[:500]}"
        if resp.status_code == 401:
            err += (" — key không đúng với endpoint này: key trực tiếp của Anthropic "
                    "phải bắt đầu bằng sk-ant-api03- (lấy ở console.anthropic.com); "
                    "key qua trung gian (vd Sub2API, bắt đầu bằng sk-...) chỉ dùng "
                    f"được ở địa chỉ của trung gian đó — kiểm tra {base_label}.")
        return None, err, None
    data = resp.json()
    parts = _anthropic_text_parts(data)
    if not parts and _anthropic_has_thinking(data):
        # Gateway bật thinking mặc định: model "nghĩ" tốn hết max_tokens rồi
        # trả toàn khối thinking, KHÔNG có khối text -> không có chữ nào để
        # đăng. Thử lại đúng 1 lần với thinking tắt.
        try:
            resp2 = _post_with_retry(url, headers, dict(payload, thinking={"type": "disabled"}))
        except requests.RequestException as e:
            return None, f"network error: {e}", None
        if resp2.status_code == 200:
            data2 = resp2.json()
            parts2 = _anthropic_text_parts(data2)
            if parts2:
                data, parts = data2, parts2
    if not parts:
        return None, (f"Claude không trả về nội dung (stop_reason="
                      f"{data.get('stop_reason')}, "
                      f"{'chỉ có khối thinking' if _anthropic_has_thinking(data) else 'rỗng'}): "
                      f"{str(data)[:300]}"), None
    usage = data.get("usage", {})
    return "".join(parts), None, (usage.get("input_tokens"), usage.get("output_tokens"))


def _anthropic_text_parts(data):
    return [b.get("text", "") for b in (data.get("content") or [])
            if isinstance(b, dict) and b.get("type") == "text" and b.get("text")]


def _anthropic_has_thinking(data):
    return any(isinstance(b, dict) and b.get("type") in ("thinking", "redacted_thinking")
               for b in (data.get("content") or []))


def call_muse_spark(api_key: str, model: str, prompt: str,
                    json_mode: bool = True):
    """Gọi Muse Spark (model CHỮ của Meta) qua Responses API.
    Trả về (text | None, error, (input_tokens, output_tokens)).
    Meta không có chế độ JSON riêng nên json_mode chỉ để đồng bộ
    chữ ký hàm; prompt đã yêu cầu trả JSON khi cần (giống Anthropic).
    Output là LIST các item (reasoning, message, ...) — phải lọc item
    type == 'message' rồi nối các block type == 'output_text', không
    lấy theo vị trí."""
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    payload = {"model": model, "input": prompt,
               "temperature": 0.9, "max_output_tokens": 8192,
               "reasoning": {"effort": MUSE_SPARK_REASONING_EFFORT}}
    try:
        resp = _post_with_retry(MUSE_SPARK_URL, headers, payload, timeout=600)
    except requests.RequestException as e:
        return None, f"network error: {e}", None
    if resp.status_code != 200:
        return None, f"HTTP {resp.status_code} - {resp.text[:500]}", None
    data = resp.json()
    if data.get("status") == "incomplete":
        reason = (data.get("incomplete_details") or {}).get("reason") or "?"
        return None, (f"Muse Spark dừng giữa chừng (incomplete: {reason}) "
                      f"— chưa kịp viết nội dung."), None
    if isinstance(data.get("output_text"), str) and data["output_text"]:
        text = data["output_text"]
    else:
        parts = []
        for item in data.get("output") or []:
            if item.get("type") != "message":
                continue
            for block in item.get("content") or []:
                if block.get("type") == "output_text" and block.get("text"):
                    parts.append(block["text"])
        text = "".join(parts)
    if not text:
        return None, f"Muse Spark không trả về nội dung: {str(data)[:500]}", None
    usage = data.get("usage", {})
    return text, None, (usage.get("input_tokens"), usage.get("output_tokens"))


def _clean_key(key: str) -> str:
    """Dọn key API khi dán: bỏ khoảng trắng/xuống dòng/dấu ngoặc kép
    thừa ở 2 đầu (lỗi dán key hay gặp, gây 401)."""
    return (key or "").strip().strip("\"'")


def _muse2api():
    try:
        import muse2api_link
    except ImportError:
        return None
    return muse2api_link


def _call_ai_raw(provider: str, prompt: str, json_mode: bool = True):
    """Gọi AI theo provider đã chọn. Trả về (text | None, error, usage).
    json_mode=True: yêu cầu AI trả JSON (dùng cho dàn ý);
    json_mode=False: trả text thuần (dùng cho từng phần story)."""
    if provider == "sub2api":
        key = _clean_key(SUB2API_API_KEY)
        if not key:
            return None, "chưa điền SUB2API_API_KEY.", None
        return call_anthropic(SUB2API_BASE_URL, key, SUB2API_MODEL, prompt, json_mode,
                              base_label="SUB2API_BASE_URL")
    if provider == "gemini":
        key = _clean_key(GEMINI_API_KEY)
        if not key:
            return None, "chưa điền GEMINI_API_KEY (lấy miễn phí ở aistudio.google.com).", None
        return call_gemini(key, GEMINI_MODEL, prompt, json_mode)
    if provider == "openai":
        key = _clean_key(OPENAI_API_KEY)
        if not key:
            return None, "chưa điền OPENAI_API_KEY.", None
        return call_openai_compatible(OPENAI_BASE_URL, key, OPENAI_MODEL, prompt, json_mode)
    if provider == "deepseek":
        key = _clean_key(DEEPSEEK_API_KEY)
        if not key:
            return None, "chưa điền DEEPSEEK_API_KEY.", None
        return call_openai_compatible(DEEPSEEK_BASE_URL, key, DEEPSEEK_MODEL, prompt, json_mode)
    if provider == "anthropic":
        key = _clean_key(ANTHROPIC_API_KEY)
        if not key:
            return None, "chưa điền ANTHROPIC_API_KEY.", None
        return call_anthropic(ANTHROPIC_BASE_URL, key, ANTHROPIC_MODEL, prompt, json_mode)
    if provider == "custom":
        if not (CUSTOM_BASE_URL or "").strip() or not (CUSTOM_MODEL or "").strip():
            return None, "chưa điền Base URL hoặc tên model của API tự chọn.", None
        return call_openai_compatible(CUSTOM_BASE_URL.strip(), _clean_key(CUSTOM_API_KEY) or "none",
                                      CUSTOM_MODEL.strip(), prompt, json_mode)
    if provider == "muse_spark":
        key = _clean_key(MUSE_API_KEY)
        if not key:
            return None, ("chưa điền Muse API key (Cài đặt → Muse API key, "
                          "dùng chung cho ảnh và viết truyện — lấy ở dev.meta.ai)."), None
        model = (MUSE_SPARK_MODEL or "").strip() or "muse-spark-1.3"
        return call_muse_spark(key, model, prompt, json_mode)
    if provider == "muse2api":
        link = _muse2api()
        if link is None:
            return None, "chưa có file muse2api_link.py trong thư mục tool", None
        return link.chat(prompt)
    return None, f"AI_PROVIDER '{provider}' không hợp lệ (sub2api | gemini | openai | deepseek | anthropic | custom | muse_spark | muse2api).", None


# Thông báo lỗi mà gateway/trung gian (Sub2API, reseller...) trả về với
# HTTP 200 như một câu trả lời bình thường — vd "Out of tokens — this key
# has 0 tokens remaining ... contact your reseller". Nếu không chặn, text
# này bị coi là nội dung AI viết và bị đăng thẳng lên WP/Facebook.
_API_ERROR_PATTERNS = re.compile(
    r"out of tokens|tokens? remaining|contact your (reseller|provider|administrator)"
    r"|insufficient (quota|balance|credits?|funds)"
    r"|(quota|credits?|balance) (has been |is |was )?(exceeded|exhausted|depleted)"
    r"|exceeded your (current )?quota|so [\w.\-]+ can'?t run"
    r"|invalid api[ _-]?key|api[ _-]?key (is )?(invalid|expired|revoked)"
    r"|overloaded_error",
    re.IGNORECASE)
API_ERROR_MAX_WORDS = 80  # chỉ nghi là báo lỗi khi text ngắn hơn ngưỡng này


def looks_like_api_error(text) -> bool:
    """True nếu text là thông báo lỗi của API/gateway chứ không phải nội
    dung AI viết: ngắn (< API_ERROR_MAX_WORDS từ) VÀ khớp mẫu lỗi. Bài
    thật dài hơn nhiều nên không bao giờ dính; câu nhắc 'rate limit' trong
    một bài tin dài cũng không dính."""
    t = (text or "").strip()
    if not t or len(t.split()) >= API_ERROR_MAX_WORDS:
        return False
    return bool(_API_ERROR_PATTERNS.search(t))


# AI từ chối hoặc hỏi ngược lại cũng trả về như 1 câu trả lời bình thường;
# không chặn thì câu đó bị đăng thẳng lên WP/Facebook. Chỉ bắt câu nói
# với NGƯỜI RA LỆNH, để lời thoại trong truyện không bị bắt nhầm.
_REFUSAL_START = re.compile(
    r"^(?:(?:i'm sorry|i am sorry|sorry|unfortunately|apologies)[,.!:]?\s+"
    r"(?:but\s+)?)?"
    r"(?:i\s+(?:can(?:no|')t|won't|will not|am (?:not able|unable) to|"
    r"'m (?:not able|unable) to|do not feel comfortable|don't feel comfortable)"
    r"|i'm (?:not able|unable) to)\s+(?:\w+\s+){0,2}?"
    r"(?:help|assist|write|create|generate|produce|make|fulfill|fulfil|"
    r"complete|comply|do that|do this|provide|continue|share|rewrite|"
    r"process|access|open|view|watch)\b"
    r"|^as an ai\b|^(?:很?抱歉|对不起|我无法|我不能)"
    r"|^(?:xin lỗi[,.]?\s+)?(?:tôi|mình) không thể\s+(?:giúp|viết|tạo|hỗ trợ)",
    re.IGNORECASE)
_ASKS_BACK = re.compile(
    r"\b(?:could|can|would) you (?:please )?(?:clarify|confirm which|"
    r"share the (?:transcript|text|article|story)|"
    r"provide (?:the|me|more)|paste|send me|tell me (?:which|more|what you))"
    r"|\bwould you like me to\b|\bdo you want me to\b"
    r"|\bshall i (?:continue|write|proceed|rewrite)\b"
    r"|\bshould i (?:continue|write|proceed|rewrite)\b[^.!]*\?"
    r"|\blet me know (?:if you(?:'d| would)? (?:like|want|prefer|need)|"
    r"which (?:version|option)|how you(?:'d| would) like)",
    re.IGNORECASE)
REFUSAL_SHORT_WORDS = 150  # ngắn hơn ngưỡng này thì xét cả bài


def looks_like_refusal(text):
    """Lý do (str) nếu text là AI từ chối / hỏi ngược / mời viết tiếp,
    ngược lại None. Bài dài chỉ xét câu mở đầu và đoạn cuối."""
    t = (text or "").strip().replace("\u2019", "'")
    t = t.replace("<<<BEGIN>>>", "").replace("<<<END>>>", "").strip()
    if not t:
        return None
    if _REFUSAL_START.search(t):
        return "AI từ chối viết"
    short = len(t.split()) < REFUSAL_SHORT_WORDS
    if _ASKS_BACK.search(t if short else t[-250:]):
        return ("AI hỏi ngược lại" if short
                else "cuối bài có câu AI hỏi/mời viết tiếp")
    return None


AI_RETRY_WAIT = 10   # giây chờ trước khi tự thử lại 1 lần khi AI lỗi


def _call_ai_once(provider: str, prompt: str, json_mode: bool = True):
    """1 lần gọi AI; thông báo lỗi giả dạng nội dung (HTTP 200) được coi
    là LỖI thật: trả (None, error, usage)."""
    text, err, usage = _call_ai_raw(provider, prompt, json_mode)
    if not err and looks_like_api_error(text):
        return None, f"API trả về thông báo lỗi (không phải nội dung): {text.strip()[:300]}", usage
    if not err:
        why = looks_like_refusal(text)
        if not why and provider == "muse2api" and _muse2api() is not None:
            why = _muse2api().check_text(text, json_mode)
        if why:
            shown = " ".join((text or "").split())[:200]
            return None, f"{why}, không dùng nội dung này: {shown}", usage
    return text, err, usage


def ai_host(provider: str) -> str:
    """Tên máy chủ AI để hiện trong thông báo lỗi (không kèm key)."""
    url = {"sub2api": SUB2API_BASE_URL, "gemini": GEMINI_API_BASE, "openai": OPENAI_BASE_URL,
           "deepseek": DEEPSEEK_BASE_URL, "anthropic": ANTHROPIC_BASE_URL,
           "custom": CUSTOM_BASE_URL, "muse_spark": MUSE_SPARK_URL}.get(provider) or ""
    url = url.strip()
    return urlsplit(url if "://" in url else "//" + url).hostname or provider


def ai_signature():
    """Nơi viết bài đang chọn: đổi mô hình, key hay địa chỉ thì khác đi."""
    return (AI_PROVIDER, SUB2API_API_KEY, SUB2API_BASE_URL, SUB2API_MODEL,
            GEMINI_API_KEY, GEMINI_MODEL, OPENAI_API_KEY, OPENAI_MODEL,
            DEEPSEEK_API_KEY, DEEPSEEK_MODEL, ANTHROPIC_API_KEY, ANTHROPIC_MODEL,
            CUSTOM_API_KEY, CUSTOM_BASE_URL, CUSTOM_MODEL, MUSE_API_KEY, MUSE_SPARK_MODEL)


# Chỉ khớp lỗi do các hàm gọi AI ở trên trả về: máy chủ hỏng (5xx) hoặc
# không nối được. Sai key, hết tiền, hết quota (4xx) không tính.
_AI_DOWN_RE = re.compile(r"^(?:HTTP (5\d\d) - |network error: )")
_AI_DOWN_MSG_RE = re.compile(r"Máy chủ AI \S+ (?:đang lỗi \(HTTP 5\d\d\)|không kết nối được)")


def ai_down_message(provider, err):
    """Câu báo gọn nếu err là lỗi máy chủ AI hỏng, ngược lại None."""
    m = _AI_DOWN_RE.match(err or "")
    if not m:
        return None
    what = f"đang lỗi (HTTP {m[1]})" if m[1] else "không kết nối được"
    return f"Máy chủ AI {ai_host(provider)} {what}"


def find_ai_down(err):
    """Lấy lại câu báo máy chủ AI hỏng nằm trong một lỗi dài, hoặc None."""
    m = _AI_DOWN_MSG_RE.search(err or "")
    return m[0] if m else None


def probe_ai(provider):
    """Hỏi thăm máy chủ AI bằng 1 câu ngắn. Trả về None nếu nó đã trả lời
    (kể cả trả lời là sai key), hoặc câu báo nếu vẫn hỏng."""
    _PROBE.on = True
    try:
        _text, err, _usage = _call_ai_raw(provider, "Reply with the single word OK.", False)
    finally:
        _PROBE.on = False
    return ai_down_message(provider, err)


def _strip_html(err):
    """Bỏ mã trang web trong lỗi, chỉ giữ phần trước nó (vd 'HTTP 403')."""
    return re.sub(r"[\s-]*<(?:!doctype|html)\b.*", "", err or "", flags=re.I | re.S)


def call_ai(provider: str, prompt: str, json_mode: bool = True):
    """Gọi AI; lỗi thì chờ AI_RETRY_WAIT giây rồi tự thử lại ĐÚNG 1 lần,
    vẫn lỗi thì trả lỗi để bên gọi dừng bài và báo. Lỗi cấu hình (chưa
    điền key, provider sai) thì không thử lại vì chắc chắn lỗi lại."""
    text, err, usage = _call_ai_once(provider, prompt, json_mode)
    # Máy chủ hỏng: _post_with_retry đã thử lại khoảng 5 phút rồi, không thử nữa.
    down = ai_down_message(provider, err)
    if down:
        return None, down, usage
    if err:
        err = _strip_html(err)
    if err and not err.startswith(("chưa điền", "AI_PROVIDER")):
        print(f"  AI lỗi ({err[:120]}) — chờ {AI_RETRY_WAIT}s rồi thử lại 1 lần...")
        time.sleep(AI_RETRY_WAIT)
        text2, err2, usage2 = _call_ai_once(provider, prompt, json_mode)
        if not err2:
            print("  Thử lại thành công.")
            return text2, None, usage2
        down = ai_down_message(provider, err2)
        if down:
            return None, down, usage2
        return None, f"{_strip_html(err2)} (đã thử lại sau {AI_RETRY_WAIT}s vẫn lỗi)", usage2
    return text, err, usage


def parse_outline(text: str, fallback_title: str, n_parts: int):
    """Parse JSON dàn ý {"title": ..., "parts": [{"title", "summary"}]}.
    Nếu AI không trả đúng JSON thì dùng tiêu đề video + dàn ý chung
    (mỗi phần viết tiếp theo transcript). Trả về (title, parts)."""
    title = fallback_title
    parts = None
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
    if isinstance(obj, dict):
        if obj.get("title"):
            title = obj["title"].strip()
        raw = obj.get("parts")
        if isinstance(raw, list) and raw:
            parts = [{"title": (p.get("title") or f"Part {i + 1}").strip(),
                      "summary": (p.get("summary") or "").strip()}
                     for i, p in enumerate(raw) if isinstance(p, dict)]
    if not parts:
        parts = [{"title": f"Part {i + 1}",
                  "summary": "Continue the story following the transcript."}
                 for i in range(n_parts)]
    # Giới hạn số phần để khỏi đốt quota nếu AI chia quá nhiều phần.
    if len(parts) > n_parts + 2:
        print(f"  (Dàn ý có {len(parts)} phần, cắt còn {n_parts + 2} phần.)")
        parts = parts[:n_parts + 2]
    return title, parts


def story_target_words(transcript_words: int) -> int:
    """Độ dài story mục tiêu theo độ dài transcript: transcript đạt
    TRANSCRIPT_WORDS_FOR_MAX từ (~40 phút video) thì story đạt tối đa
    MAX_STORY_WORDS; ngắn hơn thì giảm dần theo tỉ lệ; tối thiểu
    MIN_STORY_WORDS."""
    target = round(transcript_words * MAX_STORY_WORDS / TRANSCRIPT_WORDS_FOR_MAX)
    return max(MIN_STORY_WORDS, min(MAX_STORY_WORDS, target))


def story_part_plan(story_words):
    """(số phần, số từ mỗi phần) từ độ dài story mục tiêu: chia
    thành STORY_PARTS phần, mỗi phần AI viết trong 1 lần gọi."""
    n_parts = max(1, STORY_PARTS)
    return n_parts, round(story_words / n_parts)


def _checkpoint_fingerprint(transcript, outline_tpl, part_tpl, extra=""):
    """Dấu vân tay để biết checkpoint có còn khớp với lần chạy này
    không: transcript đổi, prompt đổi hoặc thông số đổi (extra: vd
    số từ/số phần của story) thì checkpoint cũ vô giá trị, phải
    viết lại từ đầu. extra rỗng thì dấu vân tay như cũ."""
    head = (transcript or "")[:200]
    material = (f"{len((transcript or '').split())}\n{head}\n"
                f"{outline_tpl}\n---\n{part_tpl}")
    if extra:
        material += f"\n---\n{extra}"
    return hashlib.sha256(material.encode("utf-8")).hexdigest()[:32]


try:
    import paths as _paths
    CHECKPOINT_DIR = _paths.CHECKPOINT_DIR
except ImportError:
    CHECKPOINT_DIR = "checkpoints"   # gom file checkpoint vào 1 thư mục, khỏi bừa thư mục gốc
CHECKPOINT_MAX_FILES = 50        # tối đa ngần này file; ghi file thứ 51 thì xóa file cũ nhất
CHECKPOINT_MAX_AGE_DAYS = 7      # checkpoint cũ hơn ngần này ngày thì tự dọn


def _ckpt_path(path):
    """Đưa đường dẫn checkpoint không có thư mục (vd 'story_checkpoint_q1.json')
    vào CHECKPOINT_DIR. Nếu file cũ còn nằm ở thư mục gốc thì chuyển vào
    luôn để không mất tiến độ."""
    if not path or os.path.dirname(path):
        return path
    new = os.path.join(CHECKPOINT_DIR, path)
    if os.path.isfile(path) and not os.path.isfile(new):
        try:
            os.makedirs(CHECKPOINT_DIR, exist_ok=True)
            os.replace(path, new)
        except OSError:
            return path
    return new


def prune_checkpoints(days=CHECKPOINT_MAX_AGE_DAYS):
    """Xóa checkpoint (và .tmp mồ côi) không đổi quá `days` ngày, cả trong
    CHECKPOINT_DIR lẫn file cũ ở thư mục gốc. Trả về số file đã xóa."""
    cutoff = time.time() - days * 86400
    n = 0
    for pattern in (os.path.join(CHECKPOINT_DIR, "*checkpoint_*.json*"),
                    "story_checkpoint_*.json*", "news_checkpoint_*.json*"):
        for f in glob.glob(pattern):
            try:
                if os.path.getmtime(f) < cutoff:
                    os.remove(f)
                    n += 1
            except OSError:
                pass
    return n


def enforce_checkpoint_limit(keep_path=None, limit=CHECKPOINT_MAX_FILES):
    """Giữ tối đa `limit` file checkpoint: nhiều hơn thì xóa file cũ nhất
    (theo giờ sửa), không bao giờ xóa `keep_path` (file vừa ghi)."""
    files = glob.glob(os.path.join(CHECKPOINT_DIR, "*checkpoint_*.json"))
    if len(files) <= limit:
        return 0
    keep = os.path.abspath(keep_path) if keep_path else None
    def mt(f):
        try:
            return os.path.getmtime(f)
        except OSError:
            return 0
    n = 0
    for f in sorted(files, key=mt):
        if len(files) - n <= limit:
            break
        if keep and os.path.abspath(f) == keep:
            continue
        try:
            os.remove(f)
            n += 1
        except OSError:
            pass
    return n


def _load_checkpoint(path):
    """Đọc checkpoint (JSON) của generate_story. File hỏng/thiếu
    trường/sai dạng thì trả None (viết lại từ đầu, không crash)."""
    path = _ckpt_path(path)
    if not path or not os.path.isfile(path):
        return None
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("version") != 1:
        return None
    if not isinstance(data.get("parts"), list) or not data["parts"]:
        return None
    if not isinstance(data.get("done"), list):
        return None
    if len(data["done"]) > len(data["parts"]):
        return None
    if not isinstance(data.get("title"), str):
        return None
    return data


def _save_checkpoint(path, data):
    """Ghi checkpoint (nguyên tử, qua file .tmp). Lỗi ghi chỉ in cảnh
    báo — không làm hỏng bài đang viết."""
    path = _ckpt_path(path)
    if not path:
        return
    tmp = path + ".tmp"
    try:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        os.replace(tmp, path)
        enforce_checkpoint_limit(path)
    except OSError as e:
        print(f"  Cảnh báo: không ghi được checkpoint {path}: {e}")


def delete_story_checkpoint(path):
    """Xóa checkpoint sau khi bài đã đăng WordPress thành công (bên
    gọi generate_story tự xóa). Lỗi thì bỏ qua."""
    if not path:
        return
    for p in {path, _ckpt_path(path)}:
        try:
            os.remove(p)
        except OSError:
            pass


def generate_story(provider: str, transcript: str, fallback_title: str,
                   outline_template=None, part_template=None,
                   checkpoint_path=None):
    """Viết story dài: lập dàn ý rồi viết từng phần, nối lại.
    Trả về (title, story, (total_in, total_out), error).
    outline_template/part_template: prompt riêng của Page (web app) —
    None thì dùng mặc định OUTLINE_PROMPT_TEMPLATE/PART_PROMPT_TEMPLATE.
    checkpoint_path: file JSON lưu tiến độ (dàn ý + các phần đã viết
    xong). Có checkpoint khớp thì lần chạy lại tiếp tục từ phần chưa
    viết thay vì làm lại từ dàn ý, khỏi tốn quota AI. Checkpoint được
    giữ lại cả khi viết xong — bên gọi xóa sau khi đăng WP thành công
    (delete_story_checkpoint), để lỡ đăng WP lỗi thì chạy lại vẫn dùng
    ngay story đã viết xong mà không gọi AI nữa."""
    outline_tpl = outline_template or OUTLINE_PROMPT_TEMPLATE
    part_tpl = part_template or PART_PROMPT_TEMPLATE
    story_words = story_target_words(len(transcript.split()))
    n_parts, part_words = story_part_plan(story_words)
    total_in = total_out = 0

    # Checkpoint: chỉ dùng khi khớp đúng transcript + prompt + thông
    # số số từ/số phần lần này (đổi cài đặt thì viết lại từ đầu).
    fingerprint = _checkpoint_fingerprint(
        transcript, outline_tpl, part_tpl,
        extra=f"words={story_words} parts={n_parts}")
    ckpt = _load_checkpoint(checkpoint_path) if checkpoint_path else None
    if ckpt is not None and ckpt.get("fingerprint") != fingerprint:
        ckpt = None
    if ckpt is not None and len(ckpt["done"]) >= len(ckpt["parts"]):
        # Đã viết xong hết từ lần trước (vd đăng WP lỗi rồi chạy lại):
        # trả ngay, không gọi AI nữa.
        print(f"  Dùng lại story đã viết xong trong checkpoint "
              f"({len(ckpt['done'])} phần, không gọi AI).")
        return (ckpt["title"], "\n\n".join(ckpt["done"]),
                (ckpt.get("total_in", 0), ckpt.get("total_out", 0)), None)

    if ckpt is not None:
        # Tiếp tục từ checkpoint: bỏ qua dàn ý + các phần đã viết.
        title, parts = ckpt["title"], ckpt["parts"]
        story_parts = list(ckpt["done"])
        total_in = ckpt.get("total_in", 0) or 0
        total_out = ckpt.get("total_out", 0) or 0
        print(f"  Tiếp tục từ checkpoint: đã có {len(story_parts)}/"
              f"{len(parts)} phần, bỏ qua dàn ý + phần đã viết.")
    else:
        # Bước 1: dàn ý.
        print(f"  Độ dài story mục tiêu: ~{story_words} từ "
              f"({n_parts} phần x ~{part_words} từ).")
        print(f"  Đang lập dàn ý...")
        outline_prompt = outline_tpl.format(
            words=story_words, n_parts=n_parts, part_words=part_words,
            transcript=transcript)
        outline_text, err, usage = call_ai(provider, outline_prompt, json_mode=True)
        if err:
            return None, None, None, f"LỖI lập dàn ý: {err}"
        if usage and usage[0] is not None:
            total_in += usage[0] or 0
            total_out += usage[1] or 0
        title, parts = parse_outline(outline_text, fallback_title, n_parts)
        print(f"  Tiêu đề: {title}")
        print(f"  Dàn ý: {len(parts)} phần.")
        story_parts = []
    outline_text = "\n".join(
        f"Part {i + 1}: {p['title']} — {p['summary']}" for i, p in enumerate(parts))

    # Bước 2: viết từng phần, nối tiếp nhau.
    n_done = len(story_parts)
    prev_tail = story_parts[-1][-800:] if story_parts else ""
    for i, part in enumerate(parts):
        if i < n_done:
            continue  # phần này đã có trong checkpoint
        part_no = i + 1
        is_last = part_no == len(parts)
        if part_no == 1:
            previous_section = ("This is the opening part: start with a mysterious, "
                                "dramatic hook that makes the reader want to keep reading.")
        else:
            previous_section = ("Continue directly from where the previous part ended "
                                "(its ending is below). Do NOT repeat the ending, do NOT "
                                "re-introduce the story, do NOT add a new opening.\n"
                                f"Previous part ending:\n...{prev_tail}")
        final_instruction = ("This is the final part: bring the story to a satisfying, "
                             "dramatic conclusion." if is_last else
                             "End this part with a hook or cliffhanger that leads into the next part.")
        prompt = part_tpl.format(
            part_no=part_no, n_parts=len(parts), part_words=part_words,
            outline=outline_text, part_title=part["title"],
            part_summary=part["summary"], previous_section=previous_section,
            final_instruction=final_instruction, transcript=transcript)
        print(f"  Đang viết phần {part_no}/{len(parts)}: {part['title']}...")
        text, err, usage = call_ai(provider, prompt, json_mode=False)
        if err:
            return None, None, None, f"LỖI viết phần {part_no}: {err}"
        if usage and usage[0] is not None:
            total_in += usage[0] or 0
            total_out += usage[1] or 0
        words = len(text.split())
        # Phần quá ngắn thì BÁO LỖI để xóa bài luôn, không viết lại:
        # viết lại cũng ra bản ngắn như cũ, chỉ tốn tiền/tốn thời gian.
        if words < part_words * 0.4:
            need = int(part_words * 0.4)
            return None, None, None, (
                f"XÓA BÀI: phần {part_no} chỉ viết được {words} từ "
                f"(cần tối thiểu {need} từ)")
        print(f"  Phần {part_no}: ~{words} từ.")
        story_parts.append(text.strip())
        prev_tail = text.strip()[-800:]
        if checkpoint_path:
            _save_checkpoint(checkpoint_path, {
                "version": 1, "fingerprint": fingerprint,
                "title": title, "parts": parts, "done": story_parts,
                "total_in": total_in, "total_out": total_out})
        if not is_last and AI_DELAY > 0:
            time.sleep(AI_DELAY)

    story = "\n\n".join(story_parts)
    return title, story, (total_in, total_out), None


def _normalize_news_lines(text):
    """Bài báo AI trả về thường 1 câu 1 dòng (theo prompt 'new line
    after every period'). Đổi mỗi dòng không rỗng thành 1 đoạn để
    story_to_html tách <p> đúng — không thì cả bài dính thành 1 đoạn."""
    return "\n\n".join(line.strip() for line in (text or "").split("\n")
                       if line.strip())


def generate_news_article(provider: str, transcript: str, fallback_title: str,
                          article_template=None, checkpoint_path=None):
    """Viết bài báo 1 lượt từ transcript (chế độ tin tức): không dàn ý,
    không chia phần. Trả về (title, article, (total_in, total_out),
    error). title = tiêu đề video (làm tiêu đề bài WP). article_template:
    prompt riêng của Page — None thì dùng NEWS_ARTICLE_TEMPLATE.
    Checkpoint dùng chung định dạng với generate_story (1 phần duy
    nhất): bài đã viết xong thì chạy lại dùng ngay, không gọi AI nữa;
    transcript hoặc prompt đổi thì checkpoint cũ bị bỏ."""
    tpl = article_template or NEWS_ARTICLE_TEMPLATE
    total_in = total_out = 0
    fingerprint = _checkpoint_fingerprint(transcript, tpl, "")
    ckpt = _load_checkpoint(checkpoint_path) if checkpoint_path else None
    if ckpt is not None and ckpt.get("fingerprint") != fingerprint:
        ckpt = None
    if ckpt is not None and len(ckpt["done"]) >= len(ckpt["parts"]):
        print(f"  Dùng lại bài báo đã viết xong trong checkpoint "
              f"(không gọi AI).")
        return (ckpt["title"], "\n\n".join(ckpt["done"]),
                (ckpt.get("total_in", 0), ckpt.get("total_out", 0)), None)
    print(f"  Độ dài bài báo mục tiêu: ~{NEWS_ARTICLE_WORDS} từ (1 lượt).")
    prompt = tpl.format(words=NEWS_ARTICLE_WORDS, title=fallback_title,
                        transcript=transcript)
    text, err, usage = call_ai(provider, prompt, json_mode=False)
    if err:
        return None, None, None, f"LỖI viết bài báo: {err}"
    if usage and usage[0] is not None:
        total_in += usage[0] or 0
        total_out += usage[1] or 0
    text = _normalize_news_lines(text)
    words = len(text.split())
    if words < NEWS_MIN_WORDS:
        # Bài quá ngắn thì viết lại 1 lần, giữ bản dài hơn.
        print(f"  Bài báo chỉ có ~{words} từ — viết lại 1 lần.")
        text2, err2, usage2 = call_ai(provider, prompt, json_mode=False)
        if not err2:
            if usage2 and usage2[0] is not None:
                total_in += usage2[0] or 0
                total_out += usage2[1] or 0
            text2 = _normalize_news_lines(text2)
            if len(text2.split()) > words:
                text, words = text2, len(text2.split())
    print(f"  Bài báo: ~{words} từ.")
    # Chốt chặn: bài quá ngắn (AI từ chối/cụt/lỗi) thì báo lỗi, KHÔNG lưu
    # checkpoint và không đăng. Đánh lỗi (không xóa) để thử lại được.
    if words < NEWS_MIN_WORDS * 0.4:
        return None, None, None, (f"LỖI viết bài báo: chỉ được {words} từ "
                                  f"(cần tối thiểu {int(NEWS_MIN_WORDS * 0.4)} từ)")
    if checkpoint_path:
        _save_checkpoint(checkpoint_path, {
            "version": 1, "fingerprint": fingerprint,
            "title": fallback_title,
            "parts": [{"title": "Article", "summary": ""}],
            "done": [text],
            "total_in": total_in, "total_out": total_out})
    return fallback_title, text, (total_in, total_out), None


# ---------------- Ảnh: thumbnail -> 4:5 + chèn ảnh trong bài ----------------

FB_PHOTO_WIDTH = 1080   # kích thước ảnh 4:5 chuẩn cho Facebook feed
FB_PHOTO_HEIGHT = 1350
INLINE_IMG_PARAS = 30    # bài WP: khoảng 30 đoạn thì thêm 1 ảnh chèn
INLINE_IMG_MAX = 5       # tối đa số ảnh chèn trong 1 bài
INLINE_IMG_JITTER = 0.2  # xê dịch ngẫu nhiên quanh điểm chia đều


def to_4_5_image(img_data: bytes):
    """Đưa ảnh bất kỳ về đúng 4:5 (1080x1350): ảnh rộng hơn thì cắt 2 bên,
    ảnh hẹp hơn thì cắt trên/dưới, rồi resize. Dùng cho thumbnail YouTube
    (16:9) và để chuẩn hóa ảnh AI trả về. Trả về (bytes JPEG | None, error)."""
    if not _PIL_AVAILABLE:
        return None, "chưa cài Pillow (chạy: pip install Pillow)"
    try:
        img = Image.open(io.BytesIO(img_data)).convert("RGB")
        w, h = img.size
        target_w = int(h * 4 / 5)
        if target_w < w:  # ảnh rộng hơn 4:5: cắt 2 bên, giữ phần giữa
            left = (w - target_w) // 2
            img = img.crop((left, 0, left + target_w, h))
        elif target_w > w:  # ảnh hẹp hơn 4:5: cắt trên/dưới
            target_h = int(w * 5 / 4)
            top = (h - target_h) // 2
            img = img.crop((0, top, w, top + target_h))
        img = img.resize((FB_PHOTO_WIDTH, FB_PHOTO_HEIGHT), Image.LANCZOS)
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=90)
        return buf.getvalue(), None
    except Exception as e:
        return None, f"không xử lý được ảnh: {e}"


def ai_outpaint_4_5(img_data: bytes, prompt=None):
    """Mở rộng thumbnail thành ảnh 4:5 bằng AI (Gemini): giữ nguyên cảnh
    gốc ở giữa, vẽ thêm nền trên/dưới, xóa chữ/logo. Cần GEMINI_API_KEY
    (key Gemini trực tiếp, không qua Sub2API). prompt: prompt làm ảnh
    riêng của Page (None = dùng prompt chung OUTPAINT_PROMPT). Trả về
    (bytes JPEG | None, error). Ảnh AI trả về được chuẩn hóa về
    1080x1350 bằng Pillow (nếu chưa cài Pillow thì trả nguyên ảnh AI)."""
    prompt = (prompt or "").strip() or OUTPAINT_PROMPT
    key = _clean_key(GEMINI_API_KEY)
    if not key:
        return None, "chưa điền GEMINI_API_KEY (lấy miễn phí ở aistudio.google.com)"
    payload = {
        "contents": [{"parts": [
            {"text": prompt},
            {"inlineData": {"mimeType": "image/jpeg",
                            "data": base64.b64encode(img_data).decode()}},
        ]}],
        "generationConfig": {"responseModalities": ["TEXT", "IMAGE"]},
    }
    headers = {"x-goog-api-key": key, "Content-Type": "application/json"}
    url = (f"{GEMINI_API_BASE}/models/"
           f"{GEMINI_IMAGE_MODEL}:generateContent")
    try:
        resp = _post_with_retry(url, headers, payload, timeout=300, max_retries=2)
    except requests.RequestException as e:
        return None, f"network error: {e}"
    if resp.status_code != 200:
        return None, f"Gemini image HTTP {resp.status_code} - {resp.text[:300]}"
    try:
        data = resp.json()
        parts = data["candidates"][0]["content"]["parts"]
    except (KeyError, IndexError, TypeError):
        return None, f"Gemini image không trả về nội dung: {resp.text[:300]}"
    raw = None
    for part in parts:
        inline = part.get("inlineData") or part.get("inline_data")
        if inline and inline.get("data"):
            try:
                raw = base64.b64decode(inline["data"])
            except Exception:
                continue
            break
    if not raw:
        return None, "Gemini image không trả về ảnh (chỉ trả text)"
    print(f"  Outpaint AI xong ({len(raw) // 1024} KB).")
    if not _PIL_AVAILABLE:
        return raw, None
    return to_4_5_image(raw)


def _image_paid():
    try:
        import image_paid       # cần dữ liệu của web app (key, ví, sổ tiền)
    except ImportError:
        return None
    return image_paid


def aigiare_outpaint_4_5(img_data: bytes, prompt=None):
    """Mở rộng ảnh sang 4:5 bằng aigiare (trả tiền từng ảnh, chung key với
    phần làm video). Trả về (bytes JPEG | None, error)."""
    paid = _image_paid()
    if paid is None:
        return None, "aigiare chỉ dùng được khi chạy web app"
    raw, err = paid.make((prompt or "").strip() or OUTPAINT_PROMPT, img_data)
    return (None, err) if err is not None else to_4_5_image(raw)


def muse_api_outpaint_4_5(img_data: bytes, prompt=None):
    """Mở rộng thumbnail thành ảnh 4:5 bằng Muse Image API chính thức
    của Meta (Model API, model muse-image-1.0): giữ nguyên cảnh gốc ở
    giữa, vẽ thêm nền trên/dưới, xóa chữ/logo (dùng chung
    OUTPAINT_PROMPT với đường Gemini). Cần MUSE_API_KEY (tạo
    ở dev.meta.ai, mục API keys; phải thêm thẻ thanh toán ở Billing
    trước). prompt: prompt làm ảnh riêng của Page (None = dùng prompt
    chung). Trả về (bytes JPEG | None, error). Ảnh Muse API trả về
    được chuẩn hóa về 1080x1350 bằng Pillow (nếu chưa cài Pillow thì
    trả nguyên ảnh Muse API)."""
    prompt = (prompt or "").strip() or OUTPAINT_PROMPT
    key = _clean_key(MUSE_API_KEY)
    if not key:
        return None, ("chưa điền MUSE_API_KEY (tạo ở dev.meta.ai, "
                      "mục API keys, rồi thêm thẻ thanh toán ở Billing)")
    data_url = ("data:image/jpeg;base64,"
                + base64.b64encode(img_data).decode())
    payload = {
        "model": MUSE_API_MODEL,
        "prompt": prompt,
        "images": [{"image_url": data_url}],
        "n": 1,
        "size": "1024x1280",  # tỉ lệ 4:5 (API tự chọn độ phân giải)
        "output_format": "jpeg",
        "response_format": "b64_json",
    }
    headers = {"Authorization": "Bearer " + key,
               "Content-Type": "application/json"}
    try:
        resp = _post_with_retry(MUSE_API_URL, headers, payload,
                                timeout=300, max_retries=2)
    except requests.RequestException as e:
        return None, f"network error: {e}"
    if resp.status_code != 200:
        return None, f"Muse API HTTP {resp.status_code} - {resp.text[:300]}"
    try:
        entries = resp.json()["data"]
        b64 = entries[0].get("b64_json") or entries[0].get("url")
    except (KeyError, IndexError, TypeError, ValueError):
        return None, f"Muse API không trả về ảnh: {resp.text[:300]}"
    if not b64:
        return None, "Muse API trả về xong nhưng không có ảnh"
    if b64.startswith("http"):
        try:
            img_resp = requests.get(b64, timeout=120)
        except requests.RequestException as e:
            return None, f"không tải được ảnh Muse API: {e}"
        if img_resp.status_code != 200 or not img_resp.content:
            return None, (f"tải ảnh Muse API lỗi "
                          f"HTTP {img_resp.status_code}")
        raw = img_resp.content
    else:
        try:
            raw = base64.b64decode(b64)
        except Exception:
            return None, "Muse API trả về ảnh không đọc được"
    print(f"  Outpaint Muse API xong ({len(raw) // 1024} KB).")
    if not _PIL_AVAILABLE:
        return raw, None
    return to_4_5_image(raw)


def muse2api_outpaint_4_5(img_data: bytes, prompt=None):
    """Vẽ ảnh 4:5 bằng acc Muse qua muse2api chạy trên máy này. Trả về
    (bytes JPEG | None, error)."""
    link = _muse2api()
    if link is None:
        return None, "chưa có file muse2api_link.py trong thư mục tool"
    raw, err = link.outpaint(img_data, (prompt or "").strip() or OUTPAINT_PROMPT)
    if err is not None:
        return None, err
    print(f"  Outpaint muse2api xong ({len(raw) // 1024} KB).")
    if not _PIL_AVAILABLE:
        return raw, None
    try:
        w, h = Image.open(io.BytesIO(raw)).size
    except Exception:
        return None, "muse2api trả về ảnh không đọc được"
    if w > h * 0.95:    # không phải ảnh dọc -> cắt 1080x1350 sẽ mất nội dung
        return None, f"Muse trả về ảnh {w}x{h}, không phải ảnh dọc 4:5"
    return to_4_5_image(raw)


def make_4_5_image(img_data: bytes, prompt=None):
    """Làm ảnh 4:5 từ thumbnail, thử lần lượt theo IMAGE_MODE:
    'muse2api' -> acc Muse qua muse2api -> cắt Pillow;
    'muse_api' -> Muse Image API (Meta) -> cắt Pillow;
    'aigiare' -> aigiare (trả tiền) -> acc Muse -> cắt Pillow;
    'ai' -> Gemini -> cắt Pillow; 'crop' -> cắt luôn.
    prompt: prompt làm ảnh riêng của Page (None = dùng prompt chung
    OUTPAINT_PROMPT); dùng cho mọi đường AI.
    Trả về (bytes JPEG | None, error)."""
    prompt = (prompt or "").strip() or OUTPAINT_PROMPT
    order = {"muse2api": ("muse2api", "crop"),
             "muse_api": ("muse_api", "crop"),
             "aigiare": ("aigiare", "muse2api", "crop"),
             "ai": ("ai", "crop"),
             "crop": ("crop",)}.get(IMAGE_MODE, ("ai", "crop"))
    for mode in order:
        if mode == "muse2api":
            out, err = muse2api_outpaint_4_5(img_data, prompt)
        elif mode == "muse_api":
            out, err = muse_api_outpaint_4_5(img_data, prompt)
        elif mode == "aigiare":
            out, err = aigiare_outpaint_4_5(img_data, prompt)
        elif mode == "ai":
            out, err = ai_outpaint_4_5(img_data, prompt)
        else:
            return to_4_5_image(img_data)
        if err is None:
            return out, None
        print(f"  Cảnh báo outpaint {mode}: {err} — thử cách khác.")
    return to_4_5_image(img_data)


def inline_image_positions(n_paras: int, image_url: str) -> list[int]:
    """Chèn ảnh sau những đoạn nào (rỗng nếu bài chỉ có 1 đoạn). Số ảnh
    1-5 theo độ dài, rải đều và xê dịch ngẫu nhiên một chút, nhưng cùng
    một ảnh thì luôn ra cùng vị trí để cập nhật bài ảnh không nhảy chỗ."""
    if n_paras < 2:
        return []
    count = max(1, min(INLINE_IMG_MAX, int(n_paras / INLINE_IMG_PARAS + 0.5)))
    step = n_paras / (count + 1)
    rnd = random.Random(image_url)
    return [max(1, min(n_paras - 1, round(
        step * (i + rnd.uniform(-INLINE_IMG_JITTER, INLINE_IMG_JITTER)))))
        for i in range(1, count + 1)]


def story_to_html(title: str, story: str,
                  inline_image_url: str | None = None) -> str:
    """Đổi story thành HTML cho WordPress: tiêu đề lặp lại 1 lần dạng
    <h1> ở đầu bài (như bài mẫu trên site), rồi dòng disclaimer nếu
    ADD_DISCLAIMER bật, rồi các đoạn <p>. Nếu có inline_image_url thì
    chèn 1-5 ảnh (tuỳ độ dài) rải trong thân bài để bài đỡ khô."""
    paras = [p.strip() for p in re.split(r"\n\s*\n", story or "") if p.strip()]
    parts = [f"<h1>{html.escape(title)}</h1>"]
    if ADD_DISCLAIMER and DISCLAIMER:
        parts.append(f"<p>{html.escape(DISCLAIMER)}</p>")
    at = set(inline_image_positions(len(paras), inline_image_url)
             if inline_image_url else [])
    for i, p in enumerate(paras, 1):
        parts.append(f"<p>{html.escape(p)}</p>")
        if i in at:
            parts.append(
                f'<p><img src="{html.escape(inline_image_url)}" '
                f'alt="{html.escape(title)}" loading="lazy"></p>')
    return "\n".join(parts)


# ---------------- Proxy (dùng chung cho WordPress + fb_story_poster) ----------------

BROWSER_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")


def build_proxies(proxy: str, protocol: str):
    """Chuỗi proxy -> dict proxies cho requests/curl_cffi, hoặc None.
    Chấp nhận các dạng:
      host:port
      host:port:user:pass   (dạng phổ biến của shop bán proxy)
      user:pass@host:port
      socks5://user:pass@host:port  (đã có scheme thì giữ nguyên)
    protocol mặc định http."""
    proxy = (proxy or "").strip()
    if not proxy:
        return None
    protocol = (protocol or "http").strip().lower()
    if protocol not in ("http", "https", "socks5", "socks5h"):
        print(f"  Cảnh báo: giao thức proxy '{protocol}' lạ, dùng mặc định http.")
        protocol = "http"
    if "://" in proxy:
        url = proxy
    elif proxy.count(":") == 3:
        # dạng host:port:user:pass (phổ biến của shop bán proxy).
        # Kiểm tra dạng này TRƯỚC dạng có "@" để mật khẩu chứa "@"
        # (vd host:port:user:p@ss) không bị hiểu nhầm thành dạng
        # user:pass@host:port.
        host, port, user, pw = proxy.split(":")
        url = (f"{protocol}://{quote(user, safe='')}:{quote(pw, safe='')}"
               f"@{host}:{port}")
    elif "@" in proxy:
        # dạng user:pass@host:port
        url = f"{protocol}://{proxy}"
    else:
        parts = proxy.split(":")
        if len(parts) == 2:
            url = f"{protocol}://{proxy}"
        else:
            print("  Cảnh báo: định dạng proxy không nhận ra, thử dùng nguyên dạng.")
            url = f"{protocol}://{proxy}"
    return {"http": url, "https": url}


def proxy_display(proxy: str, protocol: str) -> str:
    """Chuỗi proxy để in log: chỉ hiện host:port, giấu user/pass."""
    proxy = (proxy or "").strip()
    if not proxy:
        return "không"
    p = proxy.split("://", 1)[1] if "://" in proxy else proxy
    if "@" in p:
        p = p.rsplit("@", 1)[1]
    parts = p.split(":")
    hostport = ":".join(parts[:2]) if len(parts) >= 2 else p
    has_auth = "@" in proxy or len(proxy.split(":")) == 4
    return f"{hostport} ({(protocol or 'http').strip().lower()}" \
           f"{', có auth' if has_auth else ''})"


def _socks5h_variant(proxies):
    """Đổi socks5:// -> socks5h:// trong dict proxies, hoặc None nếu
    proxy không dùng socks5."""
    if not proxies:
        return None
    url = proxies.get("https") or proxies.get("http") or ""
    if not url.startswith("socks5://"):
        return None
    return {k: v.replace("socks5://", "socks5h://", 1) for k, v in proxies.items()}


# ---------------- WordPress ----------------

def wp_base(site: str) -> str:
    site = (site or "").strip().rstrip("/")
    if not site.startswith("http"):
        site = "https://" + site
    return site


def _wp_cfg(cfg):
    """Cấu hình WordPress hiệu dụng: dict cfg (domain riêng của Page)
    ghi đè lên cấu hình toàn cục; key nào thiếu thì lấy toàn cục.
    cfg=None -> toàn bộ cấu hình toàn cục (hành vi cũ)."""
    base = {"site": WP_SITE, "user": WP_USER, "app_password": WP_APP_PASSWORD,
            "proxy": WP_PROXY, "protocol": WP_PROXY_PROTOCOL}
    if cfg:
        for k in base:
            if k in cfg:
                base[k] = cfg[k]
    return base


def wp_auth(wp_cfg=None):
    """Basic Auth cho WordPress REST API (username + Application Password).
    wp_cfg: dict cấu hình domain riêng của Page (None = cấu hình chung)."""
    from requests.auth import HTTPBasicAuth
    c = _wp_cfg(wp_cfg)
    return HTTPBasicAuth(c["user"], c["app_password"])


def wp_proxies(wp_cfg=None):
    """Proxies cho WordPress (WP_PROXY/WP_PROXY_PROTOCOL, hoặc proxy
    riêng trong wp_cfg), hoặc None."""
    c = _wp_cfg(wp_cfg)
    return build_proxies(c["proxy"], c["protocol"])


# Thử lại khi WordPress trả lỗi phía server (vd Cloudflare 520): đợi
# 5 giây rồi thử lại, tối đa 3 lần. Chỉ thử lại khi server TRẢ VỀ lỗi
# 429/5xx (server đã từ chối rõ ràng nên thử lại an toàn); lỗi 4xx
# (sai auth/quyền/không thấy) thì trả ngay vì thử nữa cũng lỗi như cũ.
# Lỗi mạng (không có phản hồi) không thử lại ở đây — thử lại POST sau
# lỗi mạng có thể tạo 2 bài trùng (server có thể đã nhận request đầu).
WP_RETRY_DELAY = 5
WP_RETRY_COUNT = 3


def _is_retryable_wp_status(status):
    return status == 429 or 500 <= status <= 599


def _wp_request_once(fn, url, timeout, proxies, kwargs):
    """1 lần gọi HTTP tới WordPress. Nếu proxy socks5 lỗi mạng thì tự
    thử lại 1 lần bằng socks5h (proxy tự phân giải DNS)."""
    call_kwargs = dict(kwargs)
    if proxies:
        call_kwargs["proxies"] = proxies
    try:
        return fn(url, timeout=timeout, **call_kwargs)
    except requests.RequestException:
        alt = _socks5h_variant(proxies)
        if alt is None:
            raise
        print("  Proxy WP socks5 lỗi, thử lại bằng socks5h...")
        call_kwargs["proxies"] = alt
        return fn(url, timeout=timeout, **call_kwargs)


def wp_request(method, url, timeout=30, wp_cfg=None, **kwargs):
    """GET/POST tới WordPress: qua WP proxy (nếu có) + User-Agent trình
    duyệt. Site chặn IP VN nên mọi request WordPress đều phải qua
    proxy US (WP_PROXY). Nếu proxy socks5 lỗi thì tự thử lại 1 lần
    bằng socks5h (proxy tự phân giải DNS).
    Nếu server trả lỗi 429/5xx (vd Cloudflare 520) thì đợi 5 giây rồi
    thử lại, tối đa 3 lần; quá 3 lần thì trả về phản hồi lỗi cuối để
    hàm gọi báo lỗi như bình thường (bài đó dừng lại).
    wp_cfg: dict cấu hình domain riêng của Page (None = cấu hình chung)."""
    headers = {"User-Agent": BROWSER_UA}
    headers.update(kwargs.pop("headers", {}) or {})
    kwargs["headers"] = headers
    proxies = wp_proxies(wp_cfg)
    fn = requests.get if method == "GET" else requests.post
    for attempt in range(WP_RETRY_COUNT + 1):
        resp = _wp_request_once(fn, url, timeout, proxies, kwargs)
        if (not _is_retryable_wp_status(resp.status_code)
                or attempt == WP_RETRY_COUNT):
            return resp
        print(f"  WordPress lỗi HTTP {resp.status_code}, đợi {WP_RETRY_DELAY}s"
              f" rồi thử lại (lần {attempt + 1}/{WP_RETRY_COUNT})...")
        time.sleep(WP_RETRY_DELAY)


def wp_check_auth(wp_cfg=None):
    """Kiểm tra username + Application Password có đăng nhập được không.
    Trả về (ok, user_display_name | error).
    wp_cfg: dict cấu hình domain riêng của Page (None = cấu hình chung)."""
    c = _wp_cfg(wp_cfg)
    if not c["user"] or not c["app_password"]:
        return False, "chưa điền username / Application Password WordPress."
    try:
        resp = wp_request("GET", f"{wp_base(c['site'])}/wp-json/wp/v2/users/me",
                          auth=wp_auth(wp_cfg), timeout=30, wp_cfg=wp_cfg)
    except requests.RequestException as e:
        return False, f"network error: {e}"
    if resp.status_code == 200:
        return True, resp.json().get("name") or c["user"]
    if resp.status_code == 403 and ("cloudflare" in resp.text.lower()
                                   or "<html" in resp.text[:500].lower()):
        return False, ("Cloudflare chặn request (403) — site chặn IP VN. "
                       "Điền proxy US trong cấu hình rồi chạy lại.")
    if resp.status_code in (401, 403):
        return False, ("WordPress từ chối đăng nhập (401/403). Kiểm tra lại username "
                       "và Application Password (mật khẩu 16 ký tự tạo trong Users -> "
                       "Profile -> Application Passwords, KHÔNG phải mật khẩu đăng nhập).")
    return False, f"HTTP {resp.status_code} - {resp.text[:300]}"


def wp_resolve_category(slug: str, wp_cfg=None):
    """Slug chuyên mục -> id. Trả về (id | None, error).
    wp_cfg: dict cấu hình domain riêng của Page (None = cấu hình chung)."""
    c = _wp_cfg(wp_cfg)
    try:
        resp = wp_request("GET", f"{wp_base(c['site'])}/wp-json/wp/v2/categories",
                          params={"slug": slug}, timeout=30, wp_cfg=wp_cfg)
    except requests.RequestException as e:
        return None, f"network error: {e}"
    if resp.status_code != 200:
        return None, f"HTTP {resp.status_code}"
    cats = resp.json()
    if not cats:
        return None, f"không có chuyên mục nào slug là '{slug}'"
    return cats[0]["id"], None


def wp_upload_image(filename: str, data: bytes, mime: str, wp_cfg=None):
    """Upload ảnh lên thư viện WordPress. Trả về
    (media_id | None, source_url | None, error).
    wp_cfg: dict cấu hình domain riêng của Page (None = cấu hình chung)."""
    c = _wp_cfg(wp_cfg)
    if image_meta is not None:
        data, filename, mime = image_meta.maybe_sanitize(data, filename, mime)
    try:
        resp = wp_request(
            "POST", f"{wp_base(c['site'])}/wp-json/wp/v2/media",
            auth=wp_auth(wp_cfg), data=data,
            headers={"Content-Type": mime,
                     "Content-Disposition": f'attachment; filename="{filename}"'},
            timeout=120, wp_cfg=wp_cfg)
    except requests.RequestException as e:
        return None, None, f"network error: {e}"
    if resp.status_code not in (200, 201):
        return None, None, f"HTTP {resp.status_code} - {resp.text[:300]}"
    resp_json = resp.json()
    return resp_json.get("id"), resp_json.get("source_url"), None


def wp_create_post(title: str, content_html: str, status: str,
                   featured_media_id: int | None, category_id: int | None,
                   wp_cfg=None):
    """Tạo bài viết WordPress. Trả về (post_dict | None, error).
    wp_cfg: dict cấu hình domain riêng của Page (None = cấu hình chung)."""
    c = _wp_cfg(wp_cfg)
    payload = {"title": title, "content": content_html, "status": status}
    if featured_media_id:
        payload["featured_media"] = featured_media_id
    if category_id:
        payload["categories"] = [category_id]
    try:
        resp = wp_request("POST", f"{wp_base(c['site'])}/wp-json/wp/v2/posts",
                          auth=wp_auth(wp_cfg), json=payload, timeout=60,
                          wp_cfg=wp_cfg)
    except requests.RequestException as e:
        return None, f"network error: {e}"
    if resp.status_code not in (200, 201):
        return None, f"HTTP {resp.status_code} - {resp.text[:500]}"
    return resp.json(), None


def wp_set_status(post_id, status, wp_cfg=None):
    """Đổi trạng thái bài WP (vd nháp -> đăng). Trả về (post | None, error);
    post["link"] là link thật sau khi đổi."""
    c = _wp_cfg(wp_cfg)
    try:
        resp = wp_request("POST", f"{wp_base(c['site'])}/wp-json/wp/v2/posts/{post_id}",
                          auth=wp_auth(wp_cfg), json={"status": status},
                          timeout=60, wp_cfg=wp_cfg)
    except requests.RequestException as e:
        return None, f"network error: {e}"
    if resp.status_code not in (200, 201):
        return None, f"HTTP {resp.status_code} - {resp.text[:300]}"
    return resp.json(), None


def wp_trash_post(post_id, wp_cfg=None):
    """Bỏ bài WP vào thùng rác (khôi phục được trong wp-admin). (ok, error)"""
    c = _wp_cfg(wp_cfg)
    try:
        resp = wp_request("POST", f"{wp_base(c['site'])}/wp-json/wp/v2/posts/{post_id}",
                          params={"_method": "DELETE"}, auth=wp_auth(wp_cfg),
                          timeout=60, wp_cfg=wp_cfg)
    except requests.RequestException as e:
        return False, f"network error: {e}"
    if resp.status_code not in (200, 404, 410):
        return False, f"HTTP {resp.status_code} - {resp.text[:300]}"
    return True, None


def wp_update_post(post_id, title: str, content_html: str, wp_cfg=None):
    """Sửa tiêu đề + nội dung bài WP đã đăng. Trả về (ok, error)."""
    c = _wp_cfg(wp_cfg)
    try:
        resp = wp_request("POST", f"{wp_base(c['site'])}/wp-json/wp/v2/posts/{post_id}",
                          auth=wp_auth(wp_cfg),
                          json={"title": title, "content": content_html},
                          timeout=60, wp_cfg=wp_cfg)
    except requests.RequestException as e:
        return False, f"network error: {e}"
    if resp.status_code not in (200, 201):
        return False, f"HTTP {resp.status_code} - {resp.text[:300]}"
    return True, None


def download_thumbnail(video_id: str):
    """Tải thumbnail video YouTube (thử maxres rồi hq). Trả về
    (bytes | None, url | None, error). Thumbnail YouTube luôn là JPEG.
    URL trả về để chèn ảnh trực tiếp vào bài WP.
    Lỗi mạng ở maxres thì thử tiếp hqdefault thay vì bỏ luôn — lỗi
    thoáng qua ở 1 URL không có nghĩa URL kia cũng lỗi."""
    last_err = None
    saw_http = False
    for name in ("maxresdefault", "hqdefault"):
        url = f"https://i.ytimg.com/vi/{video_id}/{name}.jpg"
        try:
            resp = requests.get(url, timeout=30)
        except requests.RequestException as e:
            last_err = f"network error: {e}"
            continue
        saw_http = True
        if resp.status_code == 200 and resp.content:
            return resp.content, url, None
    if saw_http:
        return None, None, "không tải được thumbnail YouTube"
    return None, None, last_err or "không tải được thumbnail YouTube"


# ---------------- State ----------------

def load_state(path: str):
    """processed.json: {"video_id": {"wp_post_id": ..., "title": ..., ...}}."""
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


# ---------------- Main ----------------

def collect_video_urls(args):
    """Gộp video từ mọi nguồn: link thủ công + playlist + kênh.
    Trả về (urls, errors) — urls đã khử trùng lặp, giữ thứ tự."""
    urls = [u.strip() for u in list(VIDEO_URLS) + args.url if u and u.strip()]
    errors = []
    sources = ([("playlist", u) for u in list(PLAYLIST_URLS) + args.playlist]
               + [("kênh", u) for u in list(CHANNEL_URLS) + args.channel])
    for kind, src in sources:
        src = (src or "").strip()
        if not src:
            continue
        print(f"Đang liệt kê video từ {kind}: {src}")
        ids, err = expand_source(src)
        if err:
            print(f"  LỖI: {err}")
            errors.append(err)
            continue
        if len(ids) > MAX_VIDEOS_PER_SOURCE:
            print(f"  ({kind} có {len(ids)} video, chỉ lấy {MAX_VIDEOS_PER_SOURCE} video đầu tiên.)")
            ids = ids[:MAX_VIDEOS_PER_SOURCE]
        print(f"  Tìm thấy {len(ids)} video.")
        urls.extend(f"https://www.youtube.com/watch?v={vid}" for vid in ids)
    seen = set()
    deduped = []
    for u in urls:
        if u not in seen:
            seen.add(u)
            deduped.append(u)
    return deduped, errors


def main():
    parser = argparse.ArgumentParser(description="Làm bài WordPress từ transcript YouTube bằng AI")
    parser.add_argument("--dry-run", action="store_true",
                        help="Chỉ lấy transcript + AI viết bài rồi in ra xem, không đăng WordPress")
    parser.add_argument("--force", action="store_true",
                        help="Làm lại cả video đã làm rồi")
    parser.add_argument("--status", choices=["draft", "publish"], default=None,
                        help="Ghi đè WP_STATUS cho lần chạy này")
    parser.add_argument("--url", action="append", default=[],
                        help="Thêm 1 link video YouTube (dùng nhiều lần cho nhiều link)")
    parser.add_argument("--playlist", action="append", default=[],
                        help="Thêm 1 link playlist YouTube (cần yt-dlp)")
    parser.add_argument("--channel", action="append", default=[],
                        help="Thêm 1 link kênh YouTube (cần yt-dlp)")
    args = parser.parse_args()

    urls, _src_errors = collect_video_urls(args)
    if not urls:
        print("Chưa có video nào. Dán link YouTube vào VIDEO_URLS ở đầu file,")
        print("hoặc chạy kèm --url 'https://www.youtube.com/watch?v=...'")
        print("hoặc --playlist / --channel để lấy video từ playlist/kênh.")
        sys.exit(1)
    status = args.status or WP_STATUS
    if status not in ("draft", "publish"):
        print(f"WP_STATUS '{status}' không hợp lệ (chỉ 'draft' hoặc 'publish').")
        sys.exit(1)

    print(f"AI provider: {AI_PROVIDER} | WordPress: {WP_SITE} | Trạng thái bài: {status}")
    print(f"Số video: {len(urls)} | Độ dài story: {MIN_STORY_WORDS:,}–{MAX_STORY_WORDS:,} từ "
          f"(theo độ dài transcript, tối đa {MAX_STORY_WORDS:,} từ).")
    if args.dry_run:
        print("Chế độ --dry-run: chỉ xem trước, không đăng WordPress.\n")

    # Kiểm tra đăng nhập WordPress trước (trừ dry-run) để khỏi tốn
    # lượt gọi AI rồi mới biết sai mật khẩu.
    category_id = None
    if not args.dry_run:
        ok, info = wp_check_auth()
        if not ok:
            print(f"Không đăng nhập được WordPress: {info}")
            sys.exit(1)
        print(f"Đăng nhập WordPress OK (user: {info}).")
        if WP_CATEGORY:
            category_id, err = wp_resolve_category(WP_CATEGORY)
            if err:
                print(f"Cảnh báo chuyên mục: {err} — bài sẽ đăng không có chuyên mục.")
                category_id = None
        print()

    state = load_state(STATE_FILE)
    total_in = total_out = 0
    done = failed = skipped = 0
    for idx, url in enumerate(urls):
        video_id = extract_video_id(url)
        print(f"\n===== [{idx + 1}/{len(urls)}] {url} =====")
        if not video_id:
            print("  LỖI: không lấy được video id từ link này.")
            failed += 1
            continue
        if video_id in state and not args.force:
            print(f"  Bỏ qua: video này đã làm rồi (WP post id={state[video_id].get('wp_post_id')}).")
            skipped += 1
            continue
        video_title = fetch_video_title(video_id) or f"Video {video_id}"
        print(f"  Video: {video_title}")

        transcript, err = fetch_transcript(video_id)
        if err:
            print(f"  LỖI transcript: {err}")
            failed += 1
            continue
        words = len(transcript.split())
        print(f"  Transcript: ~{words} từ.")
        if len(transcript) > TRANSCRIPT_MAX_CHARS:
            transcript = transcript[:TRANSCRIPT_MAX_CHARS]
            print(f"  (Transcript quá dài, đã cắt còn {TRANSCRIPT_MAX_CHARS} ký tự.)")

        ckpt_path = f"story_checkpoint_{video_id}.json"
        title, story, usage, err = generate_story(
            AI_PROVIDER, transcript, video_title, checkpoint_path=ckpt_path)
        if err:
            print(f"  LỖI AI: {err}")
            if "429" in err:
                print("  (429 = hết quota free tier. Đợi qua ngày rồi chạy tiếp, hoặc đổi provider.)")
            failed += 1
            continue
        if usage and usage[0] is not None:
            total_in += usage[0] or 0
            total_out += usage[1] or 0
            print(f"  Token: {usage[0]} in / {usage[1]} out.")
        story_words = len(story.split())
        print(f"  Story hoàn chỉnh: ~{story_words} từ.")
        print(f"  Đoạn mở đầu: {story[:300].replace(chr(10), ' ')}...")
        if args.dry_run:
            continue

        # Ảnh đại diện: thumbnail YouTube, làm thành 4:5 (outpaint AI).
        featured_id = None
        img_data, thumb_url, img_err = download_thumbnail(video_id)
        if img_err:
            print(f"  Cảnh báo ảnh: {img_err} — đăng bài không có ảnh đại diện.")
        else:
            img_45, conv_err = make_4_5_image(img_data)
            if conv_err:
                print(f"  Cảnh báo ảnh 4:5: {conv_err} — dùng ảnh gốc làm ảnh đại diện.")
                img_45 = img_data
            featured_id, img_url, up_err = wp_upload_image(f"{video_id}.jpg", img_45, "image/jpeg")
            if up_err:
                print(f"  Cảnh báo upload ảnh: {up_err} — đăng bài không có ảnh đại diện.")
                featured_id = None
            else:
                print(f"  Ảnh đại diện 4:5 đã upload (media id={featured_id}).")
                if img_url:
                    print(f"  Link ảnh WP: {img_url}")

        post, err = wp_create_post(title, story_to_html(title, story, thumb_url), status,
                                   featured_id, category_id)
        if err:
            print(f"  LỖI đăng WordPress: {err}")
            failed += 1
            continue
        print(f"  Đã tạo bài WP id={post.get('id')} ({status}): {post.get('link')}")
        state[video_id] = {"wp_post_id": post.get("id"), "title": title,
                           "link": post.get("link"), "status": status}
        save_state(STATE_FILE, state)
        delete_story_checkpoint(ckpt_path)
        done += 1
        if idx < len(urls) - 1 and AI_DELAY > 0:
            print(f"  Nghỉ {AI_DELAY}s trước video tiếp theo (tránh chạm giới hạn free tier)...")
            time.sleep(AI_DELAY)

    print(f"\n===== XONG: {done} bài đã tạo, {failed} lỗi, {skipped} bỏ qua. =====")
    if total_in or total_out:
        print(f"Tổng token AI: {total_in} in / {total_out} out.")
    if args.dry_run:
        print("(Chế độ --dry-run: chưa đăng gì lên WordPress.)")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nĐã dừng (Ctrl+C).")
        sys.exit(130)
