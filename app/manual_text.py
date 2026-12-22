"""Xử lý văn bản cho "Thêm bài tuỳ chỉnh" (không dùng AI).

Chuyển từ tool HTML mẫu (HTT Boo tool): ngắt dòng sau mỗi dấu kết câu
(. ? !), xử lý lời thoại trong ngoặc kép, viết hoa đầu câu, ghép câu quá
ngắn (dưới N từ) với câu kế, và bảo vệ các từ ngoại lệ / tên riêng
(TP.HCM, Mr. Bean...) khỏi bị ngắt dòng."""

import re

DEFAULT_MIN_WORDS = 15
TITLE_MAX_CHARS = 140


def parse_exceptions(raw):
    """Chuỗi (mỗi dòng hoặc cách nhau dấu phẩy/chấm phẩy) -> list từ
    ngoại lệ, dài trước (để 'Mr. Bean' thắng 'Mr.')."""
    if isinstance(raw, (list, tuple)):
        items = raw
    else:
        items = re.split(r"[\n,;]+", raw or "")
    out = []
    for x in items:
        x = str(x).strip()
        if x and x not in out:
            out.append(x)
    out.sort(key=len, reverse=True)
    return out


def process_article(text, min_words=DEFAULT_MIN_WORDS, exceptions=None):
    """Văn bản dán vào -> các đoạn cách nhau 1 dòng trống (mỗi đoạn
    kết thúc ở dấu kết câu, tối thiểu min_words từ nếu ghép được)."""
    exceptions = exceptions or []
    try:
        min_words = int(min_words)
    except (TypeError, ValueError):
        min_words = DEFAULT_MIN_WORDS
    if min_words < 1:
        min_words = DEFAULT_MIN_WORDS
    processed = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    # 1. Bảo vệ ngoại lệ.
    for i, exc in enumerate(exceptions):
        processed = re.sub(re.escape(exc), f"__EXC_{i}__", processed,
                           flags=re.IGNORECASE)
    # 2. Ngắt dòng sau . ? ! (không phải ngay trước ngoặc kép đóng).
    processed = re.sub(r"([.?!])(?![”\"])\s+", r"\1\n", processed)
    # 3. Sau .\" ?\" !\"
    processed = re.sub(r"([.?!][\"”])\s*", r"\1\n", processed)
    # 4. Hai câu thoại sát nhau "" hoặc ”“
    processed = re.sub(r"([\"”])\s*([\"“])", r"\1\n\2", processed)
    # 5. Viết hoa đầu câu + ghép câu ngắn.
    lines = [l.strip() for l in processed.split("\n") if l.strip()]
    final, cur = [], ""
    for i, l in enumerate(lines):
        if l[0] in "\"“":
            l = l[0] + (l[1].upper() + l[2:] if len(l) > 1 else "")
        else:
            l = l[0].upper() + l[1:]
        cur = l if not cur else cur + " " + l
        if len(cur.split()) >= min_words or i == len(lines) - 1:
            final.append(cur)
            cur = ""
    out = "\n\n".join(final)
    # 6. Giải mã ngoại lệ.
    for i, exc in enumerate(exceptions):
        out = out.replace(f"__EXC_{i}__", exc)
    return out.strip()


def derive_title(text):
    """(title, bỏ_dòng_đầu) từ văn bản gốc: dòng đầu tiên nếu ngắn; dài
    quá thì lấy từ đầu dòng tới dấu kết câu đầu tiên (rồi cắt theo từ nếu
    vẫn dài). bỏ_dòng_đầu = True khi cả dòng đầu đã làm tiêu đề (không
    lặp lại trong thân bài)."""
    first = ""
    for line in (text or "").replace("\r", "").split("\n"):
        if line.strip():
            first = line.strip()
            break
    if not first:
        return "", False
    if len(first) <= TITLE_MAX_CHARS:
        return first, True
    m = re.search(r"[.?!][\"”]?(?=\s|$)", first)
    title = first[:m.end()].strip() if m else first
    if len(title) > TITLE_MAX_CHARS:
        cut = title[:TITLE_MAX_CHARS].rsplit(" ", 1)[0].rstrip(",;:- ")
        title = cut + "…"
    return title, False


def split_title_body(text):
    """Văn bản gốc -> (title, body_gốc). Cả dòng đầu là tiêu đề thì bỏ
    dòng đó khỏi thân bài."""
    title, drop = derive_title(text)
    if not title:
        return "", (text or "")
    if not drop:
        return title, text
    lines = (text or "").replace("\r", "").split("\n")
    for i, line in enumerate(lines):
        if line.strip():
            return title, "\n".join(lines[i + 1:])
    return title, ""
