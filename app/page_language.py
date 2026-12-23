"""Ngôn ngữ của Page: story, tin, caption, bình luận và lời nói trong video đều
theo ô "Ngôn ngữ bài viết" ở Cấu hình Page. Tiếng Anh thì giữ nguyên prompt gốc.

Các câu bình luận có sẵn là tiếng Anh. AI viết bài dịch 1 lần cho mỗi thứ tiếng
rồi cất ở data/comment_languages.json (sửa tay được). Page tự sửa bình luận thì
dùng bản của Page.
"""

import json
import re
import threading
import time

import paths
import webapp_db as db

FILE = paths.data_path("comment_languages.json")
TEXTS = ("outline", "part", "news_article", "news_caption_ai", "news_caption_rewrite")
COMMENTS = ("bait", "link", "news_link", "part2", "part2_reply")
RETRY_SECONDS = 600         # AI dịch lỗi thì chừng này giây sau mới thử lại

_lock = threading.Lock()
_retry_at = {}


def is_english(lang):
    lang = (lang or "").strip().lower()
    return not lang or bool(re.search(r"\benglish\b|\banh\b|^en([-_]\w+)?$", lang))


def speech(page_id):
    """Câu dặn thêm cho mô hình video; "" nếu không cần."""
    lang = ((db.get_page(int(page_id)) or {}) if page_id else {}).get("language")
    return "" if is_english(lang) else f"Any spoken words or voice-over must be in {lang.strip()}."


def _read():
    try:
        with open(FILE, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _good(data, source):
    """Bản dịch đủ câu, giữ đúng chỗ {link}."""
    if not isinstance(data, dict):
        return False
    for key in COMMENTS:
        new, old = data.get(key), source[key]
        if isinstance(old, str):
            new, old = [new], [old]
        if not isinstance(new, list) or len(new) != len(old):
            return False
        for a, b in zip(new, old):
            if not isinstance(a, str) or not a.strip() or a.count("{link}") != b.count("{link}") \
                    or re.search(r"[{}]", a.replace("{link}", "")):
                return False
    return True


def _comments(lang, source, call):
    """Bộ câu bình luận bằng tiếng lang, hoặc {} nếu chưa có. call = None: chỉ
    lấy bản đã dịch, không gọi AI."""
    key = " ".join(lang.lower().split())
    have = _read().get(key)
    if _good(have, source):
        return have
    if call is None:
        return {}
    with _lock:
        have = _read()
        if _good(have.get(key), source):
            return have[key]
        if time.time() < _retry_at.get(key, 0):
            return {}
        out, err, _usage = call(
            f"Translate the values of this JSON into {lang}, worded the way native Facebook users of that language "
            "write. They are comments a Facebook Page leaves under its own story posts; \"part2\" is the label in "
            "front of the second part of a story. Keep every emoji, every **, every line break and the placeholder "
            "{link} exactly as they are. Keep the keys and the number of items. Return only the JSON.\n\n"
            + json.dumps({k: source[k] for k in COMMENTS}, ensure_ascii=False))
        try:
            new = json.loads(re.sub(r"^```\w*\s*|\s*```$", "", (out or "").strip()))
        except ValueError:
            new = None
        if err or not _good(new, source):
            _retry_at[key] = time.time() + RETRY_SECONDS
            db.add_log("warn", f"Chưa dịch được câu bình luận sang {lang}, tạm dùng tiếng Anh: "
                               f"{err or 'AI trả về bản dịch thiếu câu'}")
            return {}
        have[key] = {k: new[k] for k in COMMENTS}
        with open(FILE, "w", encoding="utf-8") as f:
            json.dump(have, f, ensure_ascii=False, indent=1)
        return have[key]


def apply(prompts, overrides, lang, call=None):
    """Bộ prompt của Page theo ngôn ngữ của Page."""
    if is_english(lang):
        return prompts
    lang = lang.strip()
    safe = lang.replace("{", "{{").replace("}", "}}")
    note = (f"\n\nLANGUAGE (overrides every other language instruction above): write everything readers will see, "
            f"headlines included, in {safe}, the way a native writer of that market would. Keep the names of people "
            "and places. Keep the requested output format and any JSON keys unchanged.")
    out = {**prompts, **{k: prompts[k] + note for k in TEXTS if prompts.get(k)}}
    out.update({k: v for k, v in _comments(lang, _source(prompts, overrides), call).items()
                if k not in overrides})
    return out


def _source(prompts, overrides):
    """Câu gốc tiếng Anh để dịch: bản có sẵn, không phải bản Page tự sửa."""
    import page_prompts
    base = page_prompts.get_defaults()
    return {k: base.get(k, prompts[k]) for k in COMMENTS}


def headline(title, lang, call):
    """Tiêu đề video sang tiếng của Page; AI lỗi thì giữ nguyên."""
    if is_english(lang) or not (title or "").strip():
        return title
    out, err, _usage = call(f"Rewrite this headline in {lang.strip()} for a news site of that market. Keep the facts "
                            f"and names. If it already is in that language, return it unchanged. Return only the "
                            f"headline.\n\n{title}")
    line = " ".join((out or "").split()).strip('"“”«» ')
    return title if err or not line or len(line) > 300 else line
