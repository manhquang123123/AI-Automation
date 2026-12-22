# -*- coding: utf-8 -*-
"""Prompt riêng theo Page.

Mỗi Page có thể dùng bộ prompt khác nhau (ví dụ Page thị trường Mỹ
viết tiếng Anh, Page thị trường Mexico viết tiếng Tây Ban Nha). Có 2
chế độ (cột prompt_mode của Page), mỗi chế độ 1 bộ prompt:

  Chế độ Story (mặc định):
  - outline: prompt lập dàn ý (yt_to_wp_story.OUTLINE_PROMPT_TEMPLATE)
  - part:    prompt viết từng phần (yt_to_wp_story.PART_PROMPT_TEMPLATE)
  - cut:     prompt AI chọn điểm cắt teaser (fb_story_poster.CUT_PROMPT_TEMPLATE)
  - bait:    danh sách mẫu comment câu tương tác (BAIT_COMMENTS)
  - link:    danh sách mẫu comment link full story (LINK_COMMENTS)

  Chế độ Tin tức:
  - news_article:        prompt viết bài báo 1 lượt từ transcript
                         (yt_to_wp_story.NEWS_ARTICLE_TEMPLATE)
  - news_caption_ai:     prompt AI làm title dài + mở đầu cho caption
                         FB (fb_story_poster.NEWS_CAPTION_AI_TEMPLATE)
  - news_caption_rewrite: prompt xào lại title YouTube gốc
                         (fb_story_poster.NEWS_CAPTION_REWRITE_TEMPLATE)
  - news_link:           danh sách mẫu comment link bài báo
                         (NEWS_LINK_COMMENTS)

Mặc định = hằng số trong code pipeline. Chỉ những key nào Page sửa
khác mặc định mới được lưu vào cột prompts của Page (JSON); mở lần
đầu chưa sửa gì thì thấy đúng mặc định. Sửa về đúng mặc định thì
ghi đè tự mất (lần sau mở lại vẫn thấy mặc định).

Các template dùng str.format() với các ô {ten} — UI giữ nguyên các ô
đó khi sửa câu chữ; validate_effective() kiểm tra: đủ ô bắt buộc,
.format() thử chạy được (phát hiện ngoặc { } lẻ hoặc ô lạ).
"""
import copy
import json

STORY_KEYS = ("outline", "part", "cut", "bait", "link")
NEWS_KEYS = ("news_article", "news_caption_ai", "news_caption_rewrite",
             "news_link")
KEYS = STORY_KEYS + NEWS_KEYS
TEXT_KEYS = ("outline", "part", "cut", "news_article", "news_caption_ai",
             "news_caption_rewrite")
LIST_KEYS = ("bait", "link", "news_link")
# Prompt làm ảnh (outpaint) riêng của Page — KHÔNG nằm trong KEYS
# (không có ô {..} bắt buộc, cho để trống = dùng prompt chung trong
# Cài đặt). Lưu cùng cột prompts, key "outpaint", chỉ khác mặc định
# chung mới được lưu.
OUTPAINT_KEY = "outpaint"

# Tên hiển thị trên giao diện.
LABELS = {
    "outline": "Prompt lập dàn ý",
    "part": "Prompt viết từng phần",
    "cut": "Prompt cắt teaser",
    "bait": "Comment câu tương tác",
    "link": "Comment link full story",
    "news_article": "Prompt viết bài báo (1 lượt)",
    "news_caption_ai": "Caption FB: AI làm title dài + mở đầu",
    "news_caption_rewrite": "Caption FB: xào lại title YouTube",
    "news_link": "Comment link bài báo",
    "outpaint": "Prompt làm ảnh (outpaint)",
}

# Ô {ten} bắt buộc phải có trong mỗi template (code .format() với đúng
# các ô này — thiếu ô nào là AI mất dữ kiện đó). news_caption_rewrite
# chỉ bắt buộc {title}: code vẫn truyền thêm {article} để prompt sửa
# riêng dùng nếu muốn, nhưng bỏ ô đó vẫn chạy được.
REQUIRED_PLACEHOLDERS = {
    "outline": ["words", "n_parts", "part_words", "transcript"],
    "part": ["part_no", "n_parts", "part_words", "outline", "part_title",
             "part_summary", "previous_section", "final_instruction",
             "transcript"],
    "cut": ["min_words", "max_words", "first_part"],
    "link": ["link"],
    "news_article": ["words", "title", "transcript"],
    "news_caption_ai": ["title", "article"],
    "news_caption_rewrite": ["title"],
    "news_link": ["link"],
}

# Giá trị giả để thử .format() (chỉ để phát hiện lỗi cú pháp).
_DUMMY = {"words": 1000, "n_parts": 2, "part_words": 500,
          "transcript": "x", "part_no": 1, "outline": "x",
          "part_title": "x", "part_summary": "x",
          "previous_section": "x", "final_instruction": "x",
          "min_words": 800, "max_words": 1200, "first_part": "x",
          "link": "http://example.com", "title": "x", "article": "x"}

_defaults_cache = None


def get_defaults():
    """Bộ prompt mặc định = hằng số trong code pipeline."""
    global _defaults_cache
    if _defaults_cache is None:
        import yt_to_wp_story as ytw
        import fb_story_poster as poster
        _defaults_cache = {
            "outline": ytw.OUTLINE_PROMPT_TEMPLATE,
            "part": ytw.PART_PROMPT_TEMPLATE,
            "cut": poster.CUT_PROMPT_TEMPLATE,
            "bait": list(poster.BAIT_COMMENTS),
            "link": list(poster.LINK_COMMENTS),
            "news_article": ytw.NEWS_ARTICLE_TEMPLATE,
            "news_caption_ai": poster.NEWS_CAPTION_AI_TEMPLATE,
            "news_caption_rewrite": poster.NEWS_CAPTION_REWRITE_TEMPLATE,
            "news_link": list(poster.NEWS_LINK_COMMENTS),
        }
    return copy.deepcopy(_defaults_cache)


def parse_overrides(raw):
    """Chuỗi JSON trong cột prompts -> dict ghi đè (rỗng/lỗi -> {})."""
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except (ValueError, TypeError):
        return {}
    return data if isinstance(data, dict) else {}


def effective_prompts(overrides):
    """Mặc định + ghi đè của Page -> bộ prompt đầy đủ để chạy."""
    eff = get_defaults()
    for key in KEYS:
        if key in overrides:
            eff[key] = overrides[key]
    return eff


def diff_overrides(effective):
    """Chỉ giữ lại key khác mặc định (để lưu). Key nào giống mặc
    định thì không lưu — lần sau mở lại vẫn thấy mặc định."""
    defaults = get_defaults()
    out = {}
    for key in KEYS:
        if key in effective and effective[key] != defaults[key]:
            out[key] = effective[key]
    return out


def get_outpaint_override(overrides):
    """Prompt làm ảnh riêng của Page (đã strip, "" = chưa sửa)."""
    val = (overrides or {}).get(OUTPAINT_KEY)
    return val.strip() if isinstance(val, str) else ""


def global_outpaint_default(global_prompt=""):
    """Prompt làm ảnh mặc định chung: Cài đặt (nếu có) -> code."""
    g = (global_prompt or "").strip()
    if g:
        return g
    import yt_to_wp_story as ytw
    return ytw.DEFAULT_OUTPAINT_PROMPT


def effective_outpaint_prompt(overrides, global_prompt=""):
    """Prompt làm ảnh hiệu dụng cho 1 Page: ghi đè riêng của Page
    (nếu có) -> prompt chung trong Cài đặt -> mặc định trong code."""
    return get_outpaint_override(overrides) or \
        global_outpaint_default(global_prompt)


def diff_outpaint(incoming_prompts, global_prompt=""):
    """Chỉ giữ ghi đè làm ảnh khi khác mặc định chung (để lưu).
    Trống hoặc giống mặc định chung thì không lưu (dùng chung)."""
    val = get_outpaint_override(incoming_prompts)
    if not val or val == global_outpaint_default(global_prompt):
        return {}
    return {OUTPAINT_KEY: val}


def _check_placeholders(key, text):
    """Kiểm tra template có đủ ô bắt buộc + .format() chạy được.
    Trả về lỗi (str) hoặc None."""
    missing = [p for p in REQUIRED_PLACEHOLDERS.get(key, [])
               if "{%s}" % p not in text]
    if missing:
        return (f"{LABELS[key]}: thiếu ô "
                f"{', '.join('{%s}' % p for p in missing)} — AI sẽ "
                f"mất dữ kiện đó")
    try:
        text.format(**_DUMMY)
    except (KeyError, IndexError, ValueError) as e:
        return (LABELS[key] + ": lỗi dấu ngoặc { } trong prompt "
                f"({e}) — muốn viết dấu ngoặc nhọn thật thì ghi đôi "
                "lên: {{ và }}")
    return None


def validate_effective(eff):
    """Kiểm tra bộ prompt đầy đủ (từ UI). Trả về (cleaned, error).
    cleaned: dict đủ 9 key (5 Story + 4 Tin tức), text đã strip, danh
    sách đã lọc dòng rỗng. Key thiếu thì lấy mặc định. error là None
    khi hợp lệ."""
    if not isinstance(eff, dict):
        return None, "dữ liệu prompt không hợp lệ"
    defaults = get_defaults()
    cleaned = {}
    for key in TEXT_KEYS:
        text = eff.get(key, defaults[key])
        if not isinstance(text, str):
            return None, f"{LABELS[key]}: phải là đoạn văn bản"
        text = text.strip()
        if not text:
            return None, f"{LABELS[key]}: không được để trống"
        err = _check_placeholders(key, text)
        if err:
            return None, err
        # Chỉ khác khoảng trắng đầu/cuối so với mặc định thì coi như
        # chưa sửa (dùng đúng mặc định) — để lưu lại bộ chưa sửa không
        # bị đánh dấu "đã sửa" oan (template mặc định kết thúc bằng \n).
        cleaned[key] = (defaults[key] if text == defaults[key].strip()
                        else text)
    for key in LIST_KEYS:
        items = eff.get(key, defaults[key])
        if not isinstance(items, list):
            return None, f"{LABELS[key]}: phải là danh sách"
        cleaned_items = []
        for it in items:
            if not isinstance(it, str):
                return None, f"{LABELS[key]}: mỗi mẫu phải là văn bản"
            it = it.strip()
            if it:
                cleaned_items.append(it)
        if not cleaned_items:
            return None, (f"{LABELS[key]}: phải có ít nhất 1 mẫu "
                          f"(không được xóa hết)")
        for it in cleaned_items:
            err = _check_placeholders(key, it)
            if err:
                return None, err + f" — mẫu: “{it[:60]}…”"
        # Danh sách giống hệt mặc định (chỉ khác khoảng trắng) thì
        # dùng đúng mặc định — không đánh dấu "đã sửa" oan.
        if cleaned_items == [x.strip() for x in defaults[key]]:
            cleaned[key] = defaults[key]
        else:
            cleaned[key] = cleaned_items
    return cleaned, None
