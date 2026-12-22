"""AI xào lại văn bản cho "Thêm bài tuỳ chỉnh" (prompt do người dùng tự
nhập, vd "Por favor, reescríbalo en español.").

Khó nhất là bắt AI chỉ in ĐÚNG nội dung, không kèm câu dẫn kiểu "Dưới
đây là bản xào lại:". Cách làm: (1) luật cứng ghi trong prompt, (2) bắt
AI bọc kết quả giữa 2 dấu <<<BEGIN>>> / <<<END>>> rồi chỉ lấy phần ở
giữa, (3) nếu AI quên dấu thì dọn câu dẫn / ngoặc kép / code fence."""

import re

BEGIN, END = "<<<BEGIN>>>", "<<<END>>>"
CHUNK_WORDS = 3500          # bài dài hơn mới chia khúc (chia khúc làm yêu cầu "viết tiếp/dài hơn" bị lặp mỗi khúc)
MIN_RATIO = 0.3             # kết quả ngắn hơn 30% bản gốc -> coi là lỗi

_RULES = (
    "OUTPUT FORMAT RULES (they only concern the format of your reply, never "
    "the content):\n"
    "- The instructions above have absolute priority for everything about "
    "the content: language, style, length, whether to rewrite, expand or "
    "continue the text. Do exactly what they ask, and if they ask for a "
    "minimum length, actually reach it. Never copy the original text "
    "unchanged unless the instructions say so, and never shorten it unless "
    "asked.\n"
    "- Output ONLY the final text itself. No introduction, no "
    "explanation, no notes, no comments, no sentences like \"Here is...\" "
    "or \"Sure!\", no closing remarks, no placeholders such as \"...\".\n"
    "- Do NOT wrap the text in quotation marks, code fences or markdown "
    "(no #, **, bullet points).\n"
    "- Separate paragraphs with exactly one blank line.\n"
    f"- Put the result between the markers {BEGIN} and {END}, and write "
    "nothing outside the markers.\n")

_INTRO_RE = re.compile(
    r"^(here('s| is| are)|sure|certainly|of course|below is|this is|"
    r"aqu[ií] (est[aá]|tienes)|claro|por supuesto|a continuaci[oó]n|"
    r"voici|bien s[uû]r|hier ist|ecco|dưới đây|đây là)\b", re.IGNORECASE)


def build_prompt(user_prompt, text, part=None, kind=None):
    note = ""
    if kind == "title":
        note = ("The text below is only a TITLE. Output a single short line. "
                "Apply only the language/style parts of the instructions; "
                "ignore anything about length, expanding or continuing.\n")
    if part:
        note = (f"This text is part {part[0]} of {part[1]} of a longer text. "
                "Apply the instructions to this part only, keeping it "
                "consistent with the rest; do not add an introduction or "
                "conclusion of your own.\n")
    return (f"INSTRUCTIONS:\n{user_prompt.strip()}\n\n{_RULES}{note}\n"
            f"TEXT TO REWRITE:\n{text}\n")


def clean_output(raw):
    """Lấy phần giữa BEGIN/END; không có dấu thì dọn câu dẫn + bao bì."""
    t = (raw or "").strip()
    if BEGIN in t:
        t = t.split(BEGIN, 1)[1]
        t = t.split(END, 1)[0]
        return t.strip()
    t = re.sub(r"^```[a-zA-Z]*\s*|\s*```$", "", t).strip()
    lines = t.split("\n")
    # Dòng đầu là câu dẫn ngắn (kết thúc bằng ":" hoặc mở đầu kiểu "Here is")
    if len(lines) > 1:
        first = lines[0].strip()
        if (len(first.split()) <= 25 and
                (first.endswith(":") or _INTRO_RE.match(first))):
            lines = lines[1:]
            while lines and not lines[0].strip():
                lines = lines[1:]
    t = "\n".join(lines).strip()
    if len(t) > 2 and t[0] in "\"“" and t[-1] in "\"”" and t.count('"') == 2:
        t = t[1:-1].strip()
    return t


def rewrite_text(provider, user_prompt, text, call_ai, part=None, kind=None):
    """Xào lại 1 đoạn text. Trả về (text | None, error)."""
    src = (text or "").strip()
    if not src:
        return "", None
    out, err, _usage = call_ai(provider, build_prompt(user_prompt, src, part, kind),
                               json_mode=False)
    if err:
        return None, err
    res = clean_output(out)
    if not res:
        return None, "AI trả về nội dung rỗng"
    if len(res.split()) < max(3, int(len(src.split()) * MIN_RATIO)) \
            and len(src.split()) > 12:
        return None, ("AI trả về quá ngắn so với bản gốc "
                      f"({len(res.split())}/{len(src.split())} từ)")
    return res, None


def chunk_paragraphs(article, max_words=CHUNK_WORDS):
    paras = [p for p in re.split(r"\n\s*\n", article or "") if p.strip()]
    chunks, cur, n = [], [], 0
    for p in paras:
        w = len(p.split())
        if cur and n + w > max_words:
            chunks.append("\n\n".join(cur))
            cur, n = [], 0
        cur.append(p)
        n += w
    if cur:
        chunks.append("\n\n".join(cur))
    return chunks


def rewrite_article(provider, user_prompt, article, call_ai, on_progress=None):
    """Xào lại cả bài theo từng khúc ~1200 từ. Trả về (text | None, error)."""
    chunks = chunk_paragraphs(article)
    out = []
    for i, ch in enumerate(chunks, 1):
        if on_progress:
            on_progress(f"AI xào lại bài WP: khúc {i}/{len(chunks)}")
        res, err = rewrite_text(provider, user_prompt, ch, call_ai,
                                part=(i, len(chunks)) if len(chunks) > 1 else None)
        if err:
            return None, f"khúc {i}/{len(chunks)}: {err}"
        out.append(res)
    return "\n\n".join(out), None
