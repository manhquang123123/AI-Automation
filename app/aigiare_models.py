"""Danh sách mô hình của aigiare và cách gọi từng mô hình.

Mỗi mô hình tự khai báo nhận ô nào, giá trị nào, giá bao nhiêu (danh sách công
khai, không cần key). File này đọc khai báo đó rồi suy ra:
  - làm được việc gì: "reel" (làm lại Reel), "youtube" (từ link YouTube, có ảnh
    bìa làm ảnh tham chiếu nếu mô hình nhận ảnh) và "words" (từ lời mô tả);
  - chọn được số giây, độ nét, khung hình nào, giá bao nhiêu;
  - nội dung đơn gửi đi.
Nhờ vậy mô hình mới trên web tự dùng được, không phải sửa code. Mô hình cần thứ
tool không có (file âm thanh, đủ 2 ảnh đầu và cuối...) thì không liệt kê."""

import math
import re
import threading
import time

import aigiare

LIST_TTL = 600
DEFAULT_VIDEO = "grok-imagine-video-1.5"
DEFAULT_IMAGE = "gpt-image-2-3"
KINDS = {"reel": "reel", "youtube": "youtube", "text": "words", "words": "words"}
WHAT = {"reel": "làm lại Reel", "youtube": "làm video từ link YouTube", "words": "làm video từ lời mô tả"}
MAX_CLIP = 15               # video mẫu gửi kèm dài tối đa, nếu mô hình không ghi giới hạn
_GOC = "gốc"                # mô hình không cho biết độ nét

_BRANCH = ("mode", "server", "image_mode", "input_mode")
_SECONDS, _ASPECT, _RES = ("duration", "seconds"), ("aspect_ratio", "ratio", "size"), ("resolution", "quality")
_NEED = re.compile(r"i2v|ref|v2v|start|end|first|last|frame|extend|image|multimodal|ingredient|motion|edit", re.I)
# Chế độ hợp với thứ gửi kèm, hợp nhất đứng trước.
_FIT = {"video": (r"v2v", r"multimodal", r"ref", r"i2v", r"auto"),
        "images": (r"ref", r"multimodal", r"ingredient", r"i2v", r"free_create", r"auto"),
        "first": (r"first_frame", r"i2v", r"image-to-video", r"free_create", r"auto")}
_EXTRA_FEE = re.compile(r"cộng thêm|nhân hệ số|được cộng vào", re.I)


class Cannot(ValueError):
    """Mô hình không làm được yêu cầu. short: lý do ngắn, không kèm tên."""

    def __init__(self, m, what, short):
        super().__init__(f"{name(m)} {what} {short}".replace("  ", " "))
        self.short = short


# ---------------- Tải danh sách ----------------

_lists, _lock = {}, threading.Lock()


def load(kind):
    """(danh sách mô hình kind = video | image, lỗi). Nhớ 10 phút; mất mạng thì
    dùng danh sách cũ."""
    with _lock:
        at, rows, error = _lists.get(kind, (0, [], ""))
        if time.time() - at < (20 if error else LIST_TTL):
            return rows, error
        try:
            data = aigiare._api("GET", f"/v1/models?type={kind}", timeout=25, auth=False).get("data")
            if not isinstance(data, list):
                raise aigiare.Unsure("aigiare.top trả danh sách không đọc được")
            rows, error = [m for m in data if m.get("type") == kind and isinstance(m.get("params"), list)], ""
        except (aigiare.Wait, aigiare.Refused, aigiare.Unsure) as e:
            error = str(e)
        _lists[kind] = (time.time(), rows, error)
        return rows, error


def get(mid):
    """1 mô hình theo mã, kể cả mã tự nhập. ValueError: không có mô hình này.
    aigiare.Wait/Unsure: web chưa trả lời."""
    mid = str(mid or "").strip()
    if not re.fullmatch(r"[\w.:/-]{2,100}", mid) or ".." in mid:
        raise ValueError("mã mô hình không hợp lệ")
    try:
        m = aigiare.model(mid)
    except aigiare.Refused:
        m = next((x for kind in ("video", "image") for x in load(kind)[0] if x["id"] == mid), None)
        if m is None:
            raise ValueError(f"aigiare không có mô hình {mid}")
    if not isinstance(m.get("params"), list) or m.get("type") not in ("video", "image"):
        raise ValueError(f"mô hình {mid} không làm video hay ảnh")
    return m


def name(m):
    return f"{m.get('name') or m['id']} ({m.get('server_name') or m['server_id']})"[:110]


# ---------------- Đọc khai báo ----------------

def _bare(p):
    return re.sub(r"^p_", "", p["name"])


def _raw(o):
    return o.get("value") if isinstance(o, dict) else o


def _label(o):
    return str(o.get("label") or o.get("value")) if isinstance(o, dict) else str(o)


def _on(p, chosen):
    rule = p.get("only_if")
    return not rule or str(chosen.get(rule["param"])) in map(str, rule["in"])


def _options(p, chosen):
    by = p.get("options_by")
    return (by["map"].get(str(chosen.get(by["param"]))) if by else None) or p.get("options") or []


def canon_res(text):
    """'720', '720p HD', '2k-upscale' -> '720p', '2K'. '' nếu không phải độ nét."""
    m = re.match(r"\s*(?:(\d{3,4})p?|([248])k)\b", str(text), re.I)
    return "" if not m else f"{m[1]}p" if m[1] else f"{m[2]}K"


def canon_aspect(text):
    """'9:16', '1080x1920', '9:16 (Dọc)' -> '9:16'. '' nếu không phải khung hình."""
    m = re.search(r"(\d+(?:\.\d+)?)\s*[:x×]\s*(\d+(?:\.\d+)?)", str(text), re.I)
    if not m:
        return ""
    w, h = float(m[1]), float(m[2])
    if w > 100:
        return min(("1:1", "16:9", "9:16", "4:3", "3:4", "3:2", "2:3", "4:5", "5:4", "21:9"),
                   key=lambda a: abs(math.log(w / h / _ratio(a))))
    return f"{m[1]}:{m[2]}"


def _ratio(aspect):
    w, h = aspect.split(":")
    return float(w) / float(h)


def _secs(text):
    m = re.search(r"(?<![\d–-])(\d{1,3})\s*(?:s\b|giây)", str(text), re.I)
    return int(m[1]) if m else 0


def _res_rank(res):
    return {"2K": 1440, "4K": 2160, "8K": 4320, _GOC: 1000}.get(res) or int(re.sub(r"\D", "", res) or 0)


def _is_res(p, chosen):
    opts = _options(p, chosen)
    return _bare(p) in _RES and bool(opts) and all(canon_res(_raw(o)) for o in opts)


def _first(p, chosen):
    """Giá trị mặc định hợp lệ của 1 ô chọn."""
    values = [_raw(o) for o in _options(p, chosen)]
    return p["default"] if p.get("default") in values else values[0]


def _branches(params, source):
    """Mọi tổ hợp chế độ/máy chủ hợp với thứ gửi kèm: [(điểm, {tên: giá trị})]."""
    rows = [(0, {})]
    for p in params:
        if p["type"] != "enum" or _bare(p) not in _BRANCH:
            continue
        new = []
        for score, chosen in rows:
            if not _on(p, chosen):
                new.append((score, chosen))
                continue
            for n, o in enumerate(_options(p, chosen)):
                value, extra = _raw(o), 0
                if _bare(p) == "server":
                    extra = n / 100
                elif source:
                    extra = next((i for i, pat in enumerate(_FIT[source]) if re.search(pat, value, re.I)), None)
                    if extra is None or re.search(r"start|last|frames|extend|t2v", value):
                        continue
                elif _bare(p) != "image_mode" and _NEED.search(value):
                    continue
                elif _bare(p) == "image_mode":
                    if value != _first(p, chosen):
                        continue
                new.append((score + extra, {**chosen, p["name"]: value}))
        rows = new
    return rows


def _media(params, chosen, source):
    """Ô để gửi video mẫu / ảnh, None nếu không có."""
    fields = [p for p in params if p["type"] == "file_url" and _on(p, chosen)]
    if source == "video":
        return next((p for p in fields if p.get("file_type") == "video"), None)
    images = [p for p in fields if p.get("file_type") == "image" and not re.search(r"end|last", p["name"])]
    many = [p for p in images if p.get("multiple")]
    single = [p for p in images if not p.get("multiple")]
    return next(iter(many if source == "images" else single), None)


def _clip_limit(text):
    """(ngắn nhất, dài nhất) của video mẫu theo lời ghi của mô hình."""
    top = [float(x.replace(",", ".")) for x in
           re.findall(r"(?:tối đa|≤|\d\s*[–-])\s*(\d+(?:[.,]\d+)?)\s*(?:giây|s\b)", text)]
    low = re.search(r"(\d+)\s*[–-]\s*\d+\s*giây", text)
    return (int(low[1]) if low else 0), (min(top) if top else 0)


# ---------------- Các cách gọi 1 mô hình video ----------------

def _plan(m, params, chosen, source, field):
    """1 cách gọi: chọn được giây/nét/khung nào và ghi vào ô nào."""
    active = [p for p in params if _on(p, chosen)]
    plan = {"source": source, "field": field and field["name"], "many": bool(field and field.get("multiple")),
            "max_files": (field or {}).get("max_files") or 0, "chosen": chosen, "labels": [],
            "seconds": {}, "res": {}, "aspects": {}, "pairs": {}, "rules": [], "shape": {}, "up": {}, "lift": set(), "clip": (0, 0), "fee": False}
    about = " ".join([m.get("name") or "", re.sub(r"[-_/]", " ", m["id"])])
    for p in active:
        if p["name"] in chosen:
            plan["labels"] += [_label(o) for o in _options(p, chosen) if _raw(o) == chosen[p["name"]]]
    if field:
        plan["clip"] = _clip_limit(field["description"]) if source == "video" else (0, 0)
        plan["fee"] = bool(_EXTRA_FEE.search(field["description"]))
    fill = {}
    for p in active:
        kind, what = p["type"], _bare(p)
        if p.get("options_by") and p["options_by"]["param"] not in chosen:
            plan["rules"].append(p)             # vd khung hình được chọn còn tuỳ độ nét
        if p["name"] in chosen or p["name"] == "prompt" or p is field:
            continue
        if kind == "file_url":
            if p["required"]:
                return None                     # cần thêm thứ tool không có
        elif what in _SECONDS:
            if kind == "integer":
                plan["seconds"] = {n: n for n in range(int(p.get("min") or 1), int(p.get("max") or 15) + 1)}
            else:
                plan["seconds"] = {int(re.sub(r"\D", "", str(_raw(o)))): _raw(o) for o in _options(p, chosen)}
            plan["seconds_field"] = p["name"]
        elif what == "option":                  # 1 ô gộp cả giây và nét: "8|1080p"
            for o in _options(p, chosen):
                sec, _, res = str(_raw(o)).partition("|")
                plan["pairs"][int(sec), canon_res(res)] = _raw(o)
            plan["pair_field"] = p["name"]
            plan["seconds"] = {s: s for s, _r in plan["pairs"]}
            plan["res"] = {r: r for _s, r in plan["pairs"]}
        elif what in _ASPECT and any(canon_aspect(_raw(o)) for o in _options(p, chosen)):
            shapes = {}
            for o in _options(p, chosen):
                if canon_aspect(_raw(o)):
                    shapes.setdefault(canon_aspect(_raw(o)), _raw(o))
            plan["aspects"] = {a: v for a, v in shapes.items() if not plan["shape"] or a in plan["aspects"]}
            plan["shape"][p["name"]] = shapes
        elif _is_res(p, chosen):
            plan["res"] = {canon_res(_raw(o)): _raw(o) for o in _options(p, chosen)}
            plan["res_field"] = p["name"]
        elif what == "upscale4k":
            plan["up"][p["name"]] = {canon_res(_raw(o)): _raw(o) for o in _options(p, chosen)}
            plan["lift"] |= set(plan["up"][p["name"]]) - {""}
        elif p["required"]:
            if kind == "enum" and _options(p, chosen):
                fill[p["name"]] = _first(p, chosen)
            elif p.get("default") is not None:
                fill[p["name"]] = p["default"]
            else:
                return None
    plan["fill"] = fill
    if not plan["seconds"]:                     # độ dài cố định, chỉ ghi ở tên hoặc bảng giá
        items = {_secs(i.get("label")) for i in (m.get("pricing") or {}).get("items") or []}
        low, high = plan["clip"]
        fixed = next((_secs(t) for t in plan["labels"] if _secs(t)), 0) or (
            items.pop() if len(items) == 1 else 0) or _secs(about)
        if fixed:
            plan["seconds"] = {fixed: None}
        elif source == "video" and field["required"] and low and high:   # dài bằng video gửi lên
            plan["seconds"] = {n: None for n in range(low, int(high) + 1)}
    if not plan["res"]:
        labels = {canon_res(i.get("label")) for i in (m.get("pricing") or {}).get("items") or []} - {"", "2K", "4K"}
        found = re.findall(r"\b(\d{3,4}p)\b", about) or list(set(re.findall(r"\b(\d{3,4}p)\b", m.get("description") or "")))
        by_id = re.search(r"\b([24]k)\b", about, re.I)
        plan["res"] = {(labels.pop() if len(labels) == 1 else found[0] if len(set(found)) == 1
                        else by_id[1].upper() if by_id and plan["up"] and by_id[1].upper() not in plan["lift"] else _GOC): None}
    plan["base"] = max(plan["res"], key=_res_rank)
    plan["lift"] -= set(plan["res"])            # các mức do web làm nét thêm, tính thêm tiền
    plan["res"].update(dict.fromkeys(plan["lift"]))
    return plan


def plans(m, kind):
    """Các cách gọi mô hình này cho 1 loại việc, hợp nhất đứng trước. Tính 1
    lần rồi ghi luôn vào m (m do load() giữ, tải lại danh sách là tính lại)."""
    memo = m.setdefault("_plans", {})
    if KINDS[kind] not in memo:
        memo[KINDS[kind]] = _plans(m, kind)
    return memo[KINDS[kind]]


def _plans(m, kind):
    if KINDS[kind] == "youtube":                # có ảnh tham chiếu thì dùng, không thì chỉ lời
        return [p for p in plans(m, "reel") if p["source"] == "images"] + plans(m, "words")
    params, rows = m["params"], []
    if re.search(r"extend", m["id"]):           # chỉ nối thêm vào sau video có sẵn
        return []
    for order, source in enumerate(("video", "images", "first") if KINDS[kind] == "reel" else ("",)):
        if source == "first" and rows:          # chỉ gửi 1 khung hình đầu khi không còn cách khác
            break
        for score, chosen in _branches(params, source):
            field = _media(params, chosen, source) if source else None
            if source and field is None:
                continue
            plan = _plan(m, params, chosen, source, field)
            if plan:
                # gửi video mẫu mà bị tính thêm tiền thì ưu tiên gửi ảnh
                rank = 1.5 if source == "video" and plan["fee"] else order
                rows.append(((not plan["seconds"], rank, score), len(rows), plan))
    return [r[2] for r in sorted(rows, key=lambda r: r[:2])]


def _can(plan, seconds, res, aspect):
    return ((not plan["seconds"] or seconds in plan["seconds"]) and res in plan["res"]
            and (not plan["aspects"] or aspect in plan["aspects"])
            and (not plan["pairs"] or (seconds, res) in plan["pairs"]) and _rules_ok(plan, seconds, res, aspect))


def _values(p, seconds, res, aspect):
    """Các ô giây, nét, khung của đơn."""
    out = {}
    if p.get("seconds_field"):
        out[p["seconds_field"]] = p["seconds"][seconds]
    if p.get("pair_field"):
        out[p["pair_field"]] = p["pairs"][seconds, res]
    elif p.get("res_field"):
        out[p["res_field"]] = p["res"][p["base"] if res in p["lift"] else res]
    for field, levels in p["up"].items():
        out[field] = levels.get(res if res in p["lift"] else "") or next(iter(levels.values()))
    for field, shapes in p["shape"].items():
        out[field] = shapes[aspect]
    return out


def _rules_ok(plan, seconds, res, aspect):
    if not plan["rules"]:
        return True
    body = {**plan["chosen"], **plan["fill"], **_values(plan, seconds, res, aspect)}
    return all(body.get(r["name"]) in (None, *(_raw(o) for o in _options(r, body))) for r in plan["rules"])


def choices(m, kind=None):
    """{kinds, seconds, resolutions, aspects} chọn được. Danh sách rỗng nghĩa
    là mô hình tự quyết, không có gì để chọn."""
    by = {k: plans(m, k) for k in WHAT}
    kinds = [k for k in by if by[k]]
    rows = by[KINDS[kind]] if kind else by["reel"] + by["words"]
    seconds, res, aspects = set(), set(), {}
    for p in rows:
        seconds |= set(p["seconds"])
        res |= set(p["res"])
        aspects.update(dict.fromkeys(p["aspects"]))
    main = [a for a in ("9:16", "16:9", "1:1") if a in aspects]
    aspects = main + [a for a in aspects if a not in main]
    if {"9:16", "16:9"} <= set(aspects) and "reel" in kinds:
        aspects.append("auto")
    return {"kinds": kinds, "seconds": sorted(seconds), "resolutions": sorted(res, key=_res_rank), "aspects": aspects}


def fit(m, seconds, res, aspect, kind=None):
    """Đổi lựa chọn về mức gần nhất mà mô hình có."""
    c = choices(m, kind)
    if c["seconds"] and seconds not in c["seconds"]:
        seconds = min(c["seconds"], key=lambda s: (abs(s - seconds), s))
    if c["resolutions"] and res not in c["resolutions"]:
        res = min(c["resolutions"], key=lambda r: (abs(_res_rank(r) - _res_rank(res)), _res_rank(r)))
    if c["aspects"] and aspect not in c["aspects"]:
        aspect = c["aspects"][0]
    return seconds, res, aspect


def plan(m, kind, seconds, res, aspect):
    """Cách gọi làm được đúng yêu cầu. Không có thì ValueError nói rõ đổi gì."""
    rows, what = plans(m, kind), WHAT[KINDS[kind]]
    if not rows:
        raise Cannot(m, f"không {what} được,", "hãy chọn mô hình khác")
    for p in rows:
        if _can(p, seconds, res, aspect):
            return p
    c = choices(m, kind)
    for value, allowed, text, unit in ((seconds, c["seconds"], f"{seconds} giây", " giây"),
                                       (res, c["resolutions"], res, ""), (aspect, c["aspects"], f"khung {aspect}", "")):
        allowed = [a for a in allowed if a != "auto"]
        if allowed and value not in allowed:
            raise Cannot(m, what, f"không có {text}, chọn " + ", ".join(map(str, allowed)) + unit)
    raise Cannot(m, what, f"không có cùng lúc {seconds} giây, {res}, {aspect}")


def clip_seconds(p, seconds):
    """Độ dài đoạn video mẫu cần cắt để gửi kèm."""
    low, high = p["clip"]
    return max(low, min(seconds, high or MAX_CLIP))


def build(m, p, seconds, res, aspect, prompt, urls=()):
    """Nội dung đơn. Giây, nét, khung luôn ghi rõ vì bỏ trống là web tự chọn."""
    limit = next((q.get("max") for q in m["params"] if q["name"] == "prompt"), None) or 8000
    body = {"model": m["id"], "server_id": m["server_id"], "strict": True,
            "prompt": prompt[:min(8000, limit)], **p["chosen"], **p["fill"], **_values(p, seconds, res, aspect)}
    if p["field"]:
        body[p["field"]] = list(urls)[:p["max_files"] or None] if p["many"] else urls[0]
    return body


# ---------------- Giá ----------------

def _hit(text, want):
    """1 nhãn của bảng giá có đúng với lựa chọn không. None: nhãn không nói gì."""
    text = str(text).strip()
    low = text.lower()
    if low in want["labels"]:
        return True
    if canon_aspect(text) and not re.match(r"\d+\s*(s|giây)", low):
        return canon_aspect(text) == want["aspect"]
    if canon_res(text):
        return canon_res(text) == want["res"]
    if re.fullmatch(r"\d+\s*(s|giây)", low):
        return _secs(text) == want["seconds"]
    return None


def _at_least(labels, seconds):
    """Số giây trong bảng dùng để tính: đúng mức, không có thì mức liền trên."""
    have = sorted({_secs(x) for x in labels if re.fullmatch(r"\s*\d+\s*(s|giây)\s*", str(x), re.I)})
    return next((s for s in have if s >= seconds), None) if have else seconds


def price(m, p, seconds, res, aspect):
    """Giá 1 video theo bảng giá công khai. None: web chỉ báo lúc gửi đơn."""
    pricing = m.get("pricing") or {}
    want = {"seconds": seconds, "res": res, "aspect": aspect, "labels": {x.lower() for x in p["labels"]}}
    upscaled = res in p["lift"]
    tables = pricing.get("tables") or []
    if tables:
        titled = [t for t in tables if any(x.lower() in str(t.get("title") or "").lower() for x in p["labels"])]
        table = titled[0] if titled else None if any(t.get("title") for t in tables) and len(tables) > 1 else tables[0]
        if table is None:
            return None
        cols = table.get("columns") or []
        want["seconds"] = _at_least(cols, seconds)
        col = next((i for i, c in enumerate(cols) if _hit(c, want)), None)
        for row in table.get("rows") or []:
            seen = _hit(row.get("label") or "", want)
            if col is not None and (seen or (seen is None and len(table["rows"]) == 1)):
                if upscaled and canon_res(row.get("label") or "") != res:
                    return None
                return aigiare._money(row["prices"][col])
        return None
    items = [([t for t in re.split(r"\s+·\s+", str(i.get("label") or ""))], i) for i in pricing.get("items") or []]
    want["seconds"] = _at_least([t for tokens, _i in items for t in tokens], seconds)
    for tokens, item in items:
        hits = [_hit(t, want) for t in tokens]
        if False in hits or (None in hits and len(items) > 1):
            continue
        says_res = any(canon_res(t) and not canon_aspect(t) for t in tokens)
        says_sec = any(re.fullmatch(r"\d+\s*(s|giây)", t.lower()) for t in tokens)
        if (upscaled and not says_res) or (pricing.get("unit") == "giây" and not says_sec):
            return None
        return aigiare._money(item.get("price"))
    return None


def quote(mid, kind, seconds, res, aspect):
    """Mô hình sẽ làm và giá: {m, plan, name, price, eta, down}. ValueError nếu
    mô hình không làm được yêu cầu này."""
    m = get(mid)
    aspect = "9:16" if aspect == "auto" else aspect
    p = plan(m, kind, seconds, res, aspect)
    eta = next((s.get("eta_seconds") for s in m.get("available_servers") or [] if s.get("model_id") == m["id"]), None)
    return {"m": m, "plan": p, "name": name(m), "eta": eta, "down": aigiare.down(m),
            "price": price(m, p, seconds, res, aspect)}


def video_card(m, seconds, res, aspect, kind=None):
    """1 dòng trong bảng chọn mô hình video, giá tính ở mức gần yêu cầu nhất.
    None nếu tool không dùng được mô hình này."""
    c = choices(m, kind)
    if not c["kinds"] or (kind and KINDS[kind] not in c["kinds"]):
        return None
    seconds, res, aspect = fit(m, seconds, res, aspect, kind)
    prices = {}
    for k in [KINDS[kind]] if kind else c["kinds"]:
        try:
            shape = "9:16" if aspect == "auto" else aspect
            prices[k] = price(m, plan(m, k, seconds, res, shape), seconds, res, shape)
        except ValueError:
            prices[k] = None
    known = [x for x in prices.values() if x is not None]
    return {"id": m["id"], "name": name(m), "group": m.get("group_name") or "", "down": aigiare.down(m),
            "at": {"seconds": seconds if c["seconds"] else None, "resolution": res}, "prices": prices,
            "price": min(known) if known else None, **c}


# ---------------- Ảnh ----------------

_IMAGE_SKIP = re.compile(r"^(product_|mk_)")


def _image_plan(m, edit):
    """Cách gọi để vẽ mới (edit=False) hoặc sửa 1 ảnh có sẵn. None nếu không được."""
    params = m["params"]
    if any(_IMAGE_SKIP.match(p["name"]) for p in params):
        return None
    chosen = {}
    for p in params:
        if p["type"] == "enum" and _bare(p) in ("mode", "server") and _on(p, chosen):
            values = [_raw(o) for o in _options(p, chosen)]
            if set(values) >= {"t2i", "ref"}:
                chosen[p["name"]] = "ref" if edit else "t2i"
            else:
                chosen[p["name"]] = _first(p, chosen)
    active = [p for p in params if _on(p, chosen)]
    files = [p for p in active if p["type"] == "file_url" and p.get("file_type") in (None, "image")]
    field = next(iter([p for p in files if p["required"]] or files), None)
    if (edit and field is None) or any(p["required"] and not (edit and p is field) for p in files):
        return None
    out = {"chosen": chosen, "field": field if edit else None, "aspect": None, "levels": [], "fill": {}}
    for p in active:
        if p["type"] != "enum" or p["name"] in chosen:
            continue
        opts = _options(p, chosen)
        if _bare(p) in _ASPECT and any(canon_aspect(_raw(o)) for o in opts):
            # khung dọc gần 4:5 nhất, sau đó tool cắt về đúng 4:5
            tall = [_raw(o) for o in opts if canon_aspect(_raw(o)) and _ratio(canon_aspect(_raw(o))) <= 1]
            if not tall:
                return None
            out["aspect"] = (p["name"], min(tall, key=lambda v: (_ratio(canon_aspect(v)) > .81,
                                                                abs(math.log(_ratio(canon_aspect(v)) / .8)))))
        elif _bare(p) in ("resolution", "quality"):
            out["levels"].append(p)
        elif p["required"]:
            out["fill"][p["name"]] = _first(p, chosen)
    return out if out["aspect"] else None


def image_can(m):
    return {"draw": _image_plan(m, False) is not None, "edit": _image_plan(m, True) is not None}


def _image_price(m, plan_, picked):
    """Giá 1 ảnh với mức đã chọn. picked: [(giá trị, nhãn)]"""
    items = (m.get("pricing") or {}).get("items") or []
    words = {str(x).lower() for pair in picked for x in pair}
    words |= {_label(o).lower() for p in m["params"] if p["name"] in plan_["chosen"]
              for o in _options(p, plan_["chosen"]) if _raw(o) == plan_["chosen"][p["name"]]}
    sizes = {canon_res(w) for w in words} - {""}
    aspect = canon_aspect(plan_["aspect"][1])
    fuzzy = []
    for i in items:
        good = 0
        for t in re.split(r"\s+·\s+", str(i.get("label") or "")):
            low = t.strip().lower()
            if low in words or (canon_res(t) and canon_res(t) in sizes):
                good += 1
            elif canon_aspect(t):
                good += canon_aspect(t) == aspect or -99
            elif len(items) > 1:
                good -= 99
        if good >= 0:
            fuzzy.append((good, i))
    if fuzzy:
        return aigiare._money(max(fuzzy, key=lambda x: x[0])[1].get("price"))
    prices = {i.get("price") for i in items}
    return aigiare._money(prices.pop()) if len(prices) == 1 else None


def image_levels(m, edit=False):
    """Các mức nét/chất lượng: [{id, label, price}], rẻ nhất đứng đầu. Mô hình
    không có gì để chọn thì chỉ 1 mức, nhãn rỗng."""
    p = _image_plan(m, edit)
    if p is None:
        return []
    rows = [[]]
    for q in p["levels"]:
        rows = [r + [(q, o)] for r in rows for o in _options(q, p["chosen"])]
    out = []
    for n, r in enumerate(rows):
        usual = sum(_raw(o) != q.get("default") for q, o in r)
        out.append((n, usual, {"id": ";".join(f"{q['name']}={_raw(o)}" for q, o in r),
                               "label": ", ".join(_label(o) for _q, o in r),
                               "price": _image_price(m, p, [(_raw(o), _label(o)) for _q, o in r])}))
    out.sort(key=lambda x: (x[2]["price"] is None, x[2]["price"] or 0, x[1], x[0]))
    return [x[2] for x in out]


def image_body(m, edit, level, prompt, urls=()):
    """Nội dung đơn làm ảnh. level lạ hoặc rỗng thì lấy mức rẻ nhất."""
    p, levels = _image_plan(m, edit), image_levels(m, edit)
    if p is None:
        raise ValueError(f"{name(m)} không {'sửa ảnh có sẵn' if edit else 'vẽ ảnh mới'} được")
    level = level if level in [x["id"] for x in levels] else levels[0]["id"]
    limit = next((q.get("max") for q in m["params"] if q["name"] == "prompt"), None) or 4000
    body = {"model": m["id"], "server_id": m["server_id"], "strict": True, "prompt": prompt[:min(4000, limit)],
            **p["chosen"], **p["fill"], p["aspect"][0]: p["aspect"][1]}
    for part in filter(None, level.split(";")):
        key, _, value = part.partition("=")
        body[key] = value
    if p["field"] is not None:
        body[p["field"]["name"]] = list(urls)[:1] if p["field"].get("multiple") else urls[0]
    return body


def image_card(m):
    """1 dòng trong bảng chọn mô hình ảnh. None nếu tool không dùng được."""
    can = image_can(m)
    if not any(can.values()):
        return None
    levels = image_levels(m, can["edit"])
    return {"id": m["id"], "name": name(m), "group": m.get("group_name") or "", "down": aigiare.down(m),
            "price": levels[0]["price"], "levels": levels if len(levels) > 1 else [], **can}
