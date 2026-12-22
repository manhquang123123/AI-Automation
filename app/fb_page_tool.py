#!/usr/bin/env python3
"""
Tool Facebook Page tất cả trong một: liệt kê Page, lấy token Page vĩnh viễn,
xóa bài. Gộp 3 script: liet_ke_pages.py + get_permanent_page_token.py +
delete_facebook_page_posts.py.

Cách dùng:
  1. pip install requests            (không bắt buộc: pip install curl_cffi)
  2. Điền FB_TOKEN ở phần CẤU HÌNH bên dưới (token user từ Graph API Explorer,
     hoặc token Page, hoặc token session EAAB kèm FB_COOKIES).
     Điền APP_ID + APP_SECRET nếu muốn đổi sang long-lived / lấy token Page
     vĩnh viễn / xem hạn token (lấy ở developers.facebook.com/apps -> app
     của bạn -> Settings -> Basic).
  3. Chạy không tham số để mở menu:
       python fb_page_tool.py
     Hoặc chạy thẳng 1 chế độ:
       python fb_page_tool.py list        # kiểm tra token + liệt kê Page
       python fb_page_tool.py token       # lấy token Page VĨNH VIỄN
       python fb_page_tool.py delete      # xóa toàn bộ bài của 1 Page
       python fb_page_tool.py delete --dry-run   # chỉ liệt kê bài, không xóa

Chế độ 1 — list: kiểm tra token là của ai, có quyền gì, via quản lý Page nào,
  quyền (tasks) trên từng Page, Page nào đăng/xóa được, hạn token. Chỉ đọc,
  không thay đổi gì.
Chế độ 2 — token: đổi token user ngắn hạn -> dài hạn (60 ngày) -> lấy token
  Page VĨNH VIỄN (không hết hạn) của từng Page, kiểm tra hạn rồi in ra để copy.
  Cần APP_ID + APP_SECRET của ĐÚNG app đã cấp token.
Chế độ 3 — delete: liệt kê Page cho chọn (hoặc điền sẵn PAGE_ID), lấy toàn bộ
  bài, lưu backup posts_backup_<PAGE_ID>_<giờ>.json, hỏi gõ DELETE rồi xóa
  song song (mặc định 10 luồng). Dừng giữa chừng (Ctrl+C) rồi chạy lại thì
  xóa tiếp phần còn lại.

Yêu cầu quyền (tick ở Graph API Explorer):
  pages_show_list, pages_read_engagement, pages_manage_posts,
  pages_manage_engagement + business_management nếu Page nằm trong BM
  (không có business_management thì /me/accounts không thấy Page BM).

CẢNH BÁO: File này chứa token, đừng gửi cho ai khác hay đẩy lên GitHub.
Chế độ token in ra token ĐẦY ĐỦ để copy — đừng paste kết quả lên chat.
"""

import argparse
import json
import os
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from concurrent.futures import TimeoutError as FuturesTimeoutError
from datetime import datetime, timezone

import requests

# Thử dùng curl_cffi (giả TLS fingerprint của Chrome) nếu đã cài:
#     pip install curl_cffi
# Chưa cài thì script vẫn chạy bằng requests như cũ.
try:
    from curl_cffi import requests as cffi_requests
    _CFFI_AVAILABLE = True
except ImportError:
    cffi_requests = None
    _CFFI_AVAILABLE = False

# ================= CẤU HÌNH - ĐIỀN VÀO ĐÂY =================
FB_TOKEN = "EAAAA..."  # <-- dán token của bạn vào đây
PAGE_ID = ""  # <-- chế độ delete: để trống thì liệt kê Page cho bạn chọn,
              #     điền sẵn Page ID thì chạy thẳng vào Page đó
# Cookies session của facebook.com (KHÔNG BẮT BUỘC, chỉ điền khi dùng token
# session EAAB và token lỗi dù extension kiểm tra vẫn sống). Lấy bằng nút
# "Copy cookies FB" trong extension (hoặc copy header Cookie trong F12 >
# Network) rồi dán vào đây. Dùng ngoặc đơn vì cookie alsfid chứa dấu "
# (dạng JSON) làm vỡ chuỗi ngoặc kép. Cookies nhạy cảm như token.
FB_COOKIES = ''
# Đổi sang long-lived token / lấy token Page vĩnh viễn / xem hạn token.
# Lấy ở developers.facebook.com/apps -> App của bạn -> Settings -> Basic.
# Phải là của ĐÚNG app đã cấp token, sai app thì bước đổi sẽ lỗi.
APP_ID = ""  # <-- ví dụ "123456789012345"
APP_SECRET = ""  # <-- app secret, giữ kín như token
# ============================================================

GRAPH_VERSION = "v27.0"
BASE_URL = f"https://graph.facebook.com/{GRAPH_VERSION}"
# Token của app cũ đôi khi bị version mặc định từ chối với code 1
# "Invalid request" trong khi version khác lại chạy, nên script sẽ thử
# lần lượt các version này ("" = gọi không version) cho tới khi /me chạy.
API_VERSION_CANDIDATES = ["v27.0", "v26.0", "v25.0", "v24.0", "v23.0", "v22.0", "v21.0", "v20.0", "v19.0", ""]

# 4 quyền quyết định token dùng được cho việc gì (chế độ list đánh dấu CÓ/THIẾU).
KEY_PERMISSIONS = {
    "pages_show_list": "xem danh sách Page (/me/accounts)",
    "pages_read_engagement": "đọc bài viết của Page (cần để liệt kê bài xóa)",
    "pages_manage_posts": "đăng bài, lên lịch, xóa bài",
    "pages_manage_engagement": "đăng comment (bình luận mồi + link)",
}


def _clean(s):
    """Xóa khoảng trắng/ngoặc kép lỡ copy thừa khi paste token."""
    return (s or "").strip().strip('"').strip("'").strip()


def _headers(url=""):
    """Header cho mọi request: kèm Cookie session nếu có.
    Cookie CHỈ gửi tới graph.facebook.com, không bao giờ gửi đi host khác."""
    h = {}
    if FB_COOKIES and "graph.facebook.com" in url:
        h["Cookie"] = FB_COOKIES.strip()
    return h


def http_get(url, params=None, timeout=30):
    """GET qua curl_cffi (giả Chrome) nếu có, không thì requests.
    Lỗi mạng được chuẩn hóa thành requests.RequestException để code
    gọi chỉ cần bắt 1 loại exception."""
    try:
        if _CFFI_AVAILABLE:
            return cffi_requests.get(url, params=params, headers=_headers(url), impersonate="chrome", timeout=timeout)
        return requests.get(url, params=params, headers=_headers(url), timeout=timeout)
    except requests.RequestException:
        raise
    except Exception as e:
        raise requests.RequestException(str(e)) from e


def fb_error_text(resp) -> str:
    """Trích message + code thật của Facebook từ response, để dễ đoán bệnh."""
    try:
        data = resp.json()
        err = data.get("error", {})
        return f"code={err.get('code')} subcode={err.get('error_subcode')} type={err.get('type')} | {err.get('message')}"
    except Exception:
        return resp.text[:500]


def set_api_version(ver: str) -> None:
    """Đặt BASE_URL theo Graph API version ("" = gọi không version)."""
    global BASE_URL
    BASE_URL = f"https://graph.facebook.com/{ver}" if ver else "https://graph.facebook.com"


def probe_api_version(token: str):
    """Thử /me?fields=id,name qua các Graph API version khác nhau.
    Version đầu tiên chạy được sẽ thành BASE_URL cho cả script.
    Version mặc định chạy được thì im lặng, không in gì thêm.
    Trả về (ok, error_text_của_version_đầu_tiên)."""
    first_err = None
    for i, ver in enumerate(API_VERSION_CANDIDATES):
        url = f"https://graph.facebook.com/{ver}/me" if ver else "https://graph.facebook.com/me"
        try:
            resp = http_get(url, params={"fields": "id,name", "access_token": token}, timeout=30)
        except requests.RequestException as e:
            err = f"network error: {e}"
            if first_err is None:
                first_err = err
            continue
        if resp.status_code == 200:
            set_api_version(ver)
            if i > 0:
                print(f"{GRAPH_VERSION} không chạy với token này, đã chuyển sang Graph API {ver or '(không version)'}.\n")
            return True, None
        err = f"HTTP {resp.status_code} - {fb_error_text(resp)}"
        if first_err is None:
            first_err = err
        if i == 0:
            print(f"{GRAPH_VERSION} lỗi, đang thử các Graph API version khác...")
        print(f"  Thử {ver or '(không version)'}: {err}")
    return False, first_err


def check_me(token: str):
    """Gọi /me để biết token này là của User hay đã là Page Token.
    Trả về (id, name, error_text)."""
    resp = http_get(f"{BASE_URL}/me", params={"fields": "id,name", "access_token": token}, timeout=30)
    if resp.status_code == 200:
        data = resp.json()
        return data.get("id"), data.get("name"), None
    return None, None, f"HTTP {resp.status_code} - {fb_error_text(resp)}"


def get_me(token: str):
    """Gọi /me, kèm category để phân biệt token user với token Page.
    Trả về (data_dict, error_text). data có id, name và category nếu
    token đã là Page token.
    Lưu ý: field category chỉ có trên Page — gọi kèm category với token
    user sẽ lỗi (#100) "nonexisting field (category)". Gặp lỗi đó thì
    gọi lại chỉ với id,name và kết luận đây là token user."""
    resp = http_get(f"{BASE_URL}/me", params={"fields": "id,name,category", "access_token": token}, timeout=30)
    if resp.status_code == 200:
        return resp.json(), None
    err_text = fb_error_text(resp)
    if "category" in err_text and "nonexisting field" in err_text:
        resp2 = http_get(f"{BASE_URL}/me", params={"fields": "id,name", "access_token": token}, timeout=30)
        if resp2.status_code == 200:
            return resp2.json(), None
        return None, f"HTTP {resp2.status_code} - {fb_error_text(resp2)}"
    return None, f"HTTP {resp.status_code} - {err_text}"


def get_permissions(token: str):
    """Lấy quyền đã cấp cho token qua /me/permissions.
    Trả về (set_quyền_granted, error_text)."""
    resp = http_get(f"{BASE_URL}/me/permissions", params={"access_token": token}, timeout=30)
    if resp.status_code != 200:
        return None, f"HTTP {resp.status_code} - {fb_error_text(resp)}"
    granted = {p["permission"] for p in resp.json().get("data", []) if p.get("status") == "granted"}
    return granted, None


def fetch_my_pages(user_token: str):
    """Lấy toàn bộ Page mà acc này quản lý qua /me/accounts (có phân trang).
    Mỗi Page gồm id, name, category, tasks và access_token riêng của Page đó."""
    pages = []
    url = f"{BASE_URL}/me/accounts"
    params = {"fields": "id,name,category,tasks,access_token", "limit": 100, "access_token": user_token}
    while url:
        resp = http_get(url, params=params, timeout=30)
        if resp.status_code != 200:
            raise RuntimeError(f"/me/accounts lỗi: HTTP {resp.status_code} - {fb_error_text(resp)}")
        data = resp.json()
        pages.extend(data.get("data", []))
        url = data.get("paging", {}).get("next")
        params = None
    return pages


def print_pages(pages) -> None:
    """In danh sách Page dạng bảng số thứ tự."""
    print(f"\nTìm thấy {len(pages)} Page:")
    for i, page in enumerate(pages, 1):
        print(f"  {i}. {page.get('name')} (id={page.get('id')}) - {page.get('category', '')}")


def choose_page(pages):
    """Cho user chọn 1 Page trong danh sách. Trả về dict của Page đã chọn."""
    print_pages(pages)
    while True:
        choice = input("\nChọn số thứ tự Page muốn xóa bài (gõ 0 để hủy): ").strip()
        if choice == "0":
            return None
        if not choice.isdigit():
            print("Nhập số thôi, ví dụ 1, 2...")
            continue
        idx = int(choice)
        if 1 <= idx <= len(pages):
            return pages[idx - 1]
        print(f"Chỉ có {len(pages)} Page, nhập số từ 1 đến {len(pages)}.")


def get_page_token(user_token: str, page_id: str) -> str:
    """Lấy Page Access Token từ User Token.
    1. Kiểm tra /me trước: nếu token đã là Page Token thì dùng luôn.
    2. Thử /me/accounts (cần quyền pages_show_list).
    3. Thử /{page-id}?fields=access_token.
    """
    me_id, me_name, me_err = check_me(user_token)
    if me_err:
        raise RuntimeError(f"Token không gọi được /me: {me_err}")
    print(f"Token hiện tại là của: {me_name} (id={me_id})")

    if str(me_id) == str(page_id):
        print("Token này đã là Page Token, dùng luôn, không cần đổi.")
        return user_token

    # Cách 1: /me/accounts
    resp = http_get(f"{BASE_URL}/me/accounts", params={"access_token": user_token, "limit": 100}, timeout=30)
    if resp.status_code == 200:
        for page in resp.json().get("data", []):
            if str(page.get("id")) == str(page_id):
                print(f"Tìm thấy Page trong /me/accounts: {page.get('name')}")
                return page["access_token"]
        print(f"Không thấy Page {page_id} trong danh sách /me/accounts của acc này.")
        print("Có thể acc này không phải admin/editor của Page, hoặc Page ID sai.")
        return user_token

    print(f"/me/accounts lỗi: HTTP {resp.status_code} - {fb_error_text(resp)}")

    # Cách 2: /{page-id}?fields=access_token
    print("Thử cách 2: lấy access_token qua /{page-id}...")
    resp2 = http_get(f"{BASE_URL}/{page_id}", params={"fields": "id,name,access_token", "access_token": user_token}, timeout=30)
    if resp2.status_code == 200 and resp2.json().get("access_token"):
        print("Lấy được Page Token qua cách 2.")
        return resp2.json()["access_token"]

    print(f"Cách 2 cũng lỗi: HTTP {resp2.status_code} - {fb_error_text(resp2)}")
    print("Sẽ thử dùng token gốc để lấy bài, nhưng khả năng cao sẽ lỗi quyền.")
    return user_token


def exchange_long_lived(short_token: str):
    """Đổi token ngắn hạn -> token dài hạn (~60 ngày).
    Cần APP_ID + APP_SECRET. Trả về (token_mới, error_text).
    Đổi token dài hạn rồi thì vẫn đổi tiếp được (gia hạn thêm 60 ngày)."""
    resp = http_get(
        f"{BASE_URL}/oauth/access_token",
        params={
            "grant_type": "fb_exchange_token",
            "client_id": APP_ID,
            "client_secret": APP_SECRET,
            "fb_exchange_token": short_token,
        },
        timeout=60,
    )
    data = resp.json()
    if resp.status_code != 200 or "access_token" not in data:
        return None, fb_error_text(resp)
    return data["access_token"], None


def debug_token_info(token: str):
    """Kiểm tra 1 token bằng /debug_token (cần APP_ID + APP_SECRET).
    Trả về (info_dict, error_text). info có is_valid, expires_at
    (0 = không bao giờ hết hạn), scopes, application."""
    app_token = f"{APP_ID}|{APP_SECRET}"
    resp = http_get(f"{BASE_URL}/debug_token",
                    params={"input_token": token, "access_token": app_token}, timeout=30)
    if resp.status_code != 200:
        return None, f"HTTP {resp.status_code} - {fb_error_text(resp)}"
    return resp.json().get("data", {}), None


def fmt_expiry(expires_at) -> str:
    """Đổi expires_at (unix timestamp, 0 = không hết hạn) thành chuỗi đọc được."""
    if not expires_at:
        return "không hết hạn (vĩnh viễn)"
    dt = datetime.fromtimestamp(expires_at, tz=timezone.utc)
    left = dt - datetime.now(timezone.utc)
    days = left.total_seconds() / 86400
    return f"{dt.strftime('%d/%m/%Y %H:%M')} UTC (còn khoảng {days:.1f} ngày)"


def page_verdict(tasks) -> str:
    """Kết luận 1 Page dùng được cho việc gì, dựa vào tasks của via trên Page đó."""
    tasks = tasks or []
    if "CREATE_CONTENT" in tasks:
        return "đăng bài + lên lịch + xóa bài được"
    if "MANAGE" in tasks:
        return "quản lý được Page (không rõ có đăng bài không — thiếu CREATE_CONTENT)"
    if tasks:
        return f"chỉ làm được: {', '.join(tasks)} — KHÔNG đăng/xóa bài được (thiếu CREATE_CONTENT)"
    return "không có quyền tác vụ nào — KHÔNG đăng/xóa bài được"


def print_no_pages_diagnosis():
    """In nguyên nhân thường gặp khi /me/accounts trả về 0 Page."""
    print("    Nguyên nhân thường gặp:")
    print("      1. App chưa được cấp quyền truy cập Page của via này — làm lại bước")
    print("         Graph API Explorer bằng đúng via này, chọn Page ở bước 'Choose the Pages'.")
    print("      2. Via chỉ có quyền 1 phần trên Page (không full control) nên Page không")
    print("         hiện ra để chọn — nhờ admin Page cấp full control rồi làm lại,")
    print("         hoặc tạo app loại Consumer (flow cũ, không có bước chọn Page).")
    print("      3. Token thiếu quyền pages_show_list — tick thêm rồi lấy token mới.")
    print("      4. Page nằm trong BM mà token thiếu quyền business_management —")
    print("         tick thêm quyền này rồi lấy token mới.")


# ================= CHẾ ĐỘ 1: LIỆT KÊ =================

def mode_list(token: str):
    """Kiểm tra token + liệt kê Page. Chỉ đọc, không thay đổi gì."""
    # [1] /me — token của ai
    print("[1] Token này là của:")
    me, err = get_me(token)
    if err:
        print(f"    Không gọi được /me: {err}")
        return 1
    if me.get("category"):
        print(f"    Page: {me.get('name')} (id={me.get('id')}) — token này ĐÃ LÀ Page token.")
        print("    Page token không liệt kê được Page khác. Token này dùng thẳng cho")
        print(f"    Page {me.get('name')} để đăng/xóa bài (nếu có quyền pages_manage_posts).")
        return 0
    print(f"    User: {me.get('name')} (id={me.get('id')})")

    # [2] /me/permissions — token có quyền gì
    print("\n[2] Quyền đã cấp cho token:")
    granted, err = get_permissions(token)
    if err:
        print(f"    Không đọc được /me/permissions: {err}")
        granted = set()
    else:
        for perm, desc in KEY_PERMISSIONS.items():
            mark = "CÓ " if perm in granted else "THIẾU"
            print(f"    [{mark}] {perm} — {desc}")
        print(f"    [{'CÓ ' if 'business_management' in granted else 'THIẾU'}] business_management — xem Page nằm trong BM")
        others = sorted(granted - set(KEY_PERMISSIONS) - {"business_management"})
        print(f"    (Ngoài ra còn {len(others)} quyền khác được cấp.)")

    # [3] /me/accounts — danh sách Page + tasks
    print("\n[3] Danh sách Page:")
    try:
        pages = fetch_my_pages(token)
    except RuntimeError as e:
        print(f"    {e}")
        print("    Gợi ý: token thiếu quyền pages_show_list? Tick thêm rồi lấy token mới.")
        return 1

    if not pages:
        print("    Không thấy Page nào.")
        print_no_pages_diagnosis()
        print("\nKết luận: token này CHƯA dùng được để đăng/xóa bài.")
        return 0

    usable = 0
    for i, page in enumerate(pages, 1):
        tasks = page.get("tasks") or []
        print(f"    {i}. {page.get('name')} (id={page.get('id')}) - {page.get('category', '')}")
        print(f"       Tasks: {', '.join(tasks) if tasks else '(không có)'}")
        print(f"       => {page_verdict(tasks)}")
        if "CREATE_CONTENT" in tasks:
            usable += 1

    print(f"\nKết luận: {usable}/{len(pages)} Page đăng/xóa bài được.")
    if usable:
        print("Muốn token Page VĨNH VIỄN cho các Page này thì chạy chế độ token:")
        print("  python fb_page_tool.py token")

    # [4] /debug_token — hạn token, app nào (chỉ khi có APP_ID/APP_SECRET)
    if APP_ID and APP_SECRET:
        print("\n[4] Thông tin token (/debug_token):")
        info, err = debug_token_info(token)
        if err:
            print(f"    Không kiểm tra được: {err}")
            print("    Kiểm tra lại APP_ID / APP_SECRET có đúng app đã tạo token không.")
        else:
            print(f"    Hợp lệ: {'có' if info.get('is_valid') else 'KHÔNG'}")
            app = info.get("application") or {}
            if isinstance(app, dict):
                print(f"    App: {app.get('name')} (id={app.get('id')})")
            else:
                # Một số trường hợp API trả application dạng chuỗi, không phải object.
                print(f"    App: {app}")
            print(f"    Hết hạn: {fmt_expiry(info.get('expires_at'))}")
            scopes = info.get("scopes") or []
            print(f"    Scopes ({len(scopes)}): {', '.join(sorted(scopes)) if scopes else '(không có)'}")
    return 0


# ================= CHẾ ĐỘ 2: TOKEN VĨNH VIỄN =================

def mode_token(token: str):
    """Đổi token user ngắn hạn -> token Page VĨNH VIỄN (không hết hạn).
    In token ĐẦY ĐỦ ra để copy — đừng paste kết quả lên chat."""
    if not APP_ID or not APP_SECRET:
        print("Chế độ token cần APP_ID + APP_SECRET (Settings > Basic của app).")
        print("Điền vào phần CẤU HÌNH ở đầu file rồi chạy lại.")
        return 1

    print("Bước 1: đổi token ngắn hạn -> token dài hạn (60 ngày)...")
    long_token, err = exchange_long_lived(token)
    if err:
        print("LỖI đổi token:", err)
        print("Thường gặp: token ngắn hạn đã hết hạn (chỉ sống 1-2 giờ),")
        print("hoặc token không phải của app này (APP_ID/APP_SECRET và")
        print("token phải cùng 1 app). Lấy token mới ở Explorer rồi thử lại.")
        return 1
    info, _ = debug_token_info(long_token)
    exp = (info or {}).get("expires_at", 0)
    days = max(0, (exp - int(time.time())) // 86400) if exp else "?"
    print(f"OK — token dài hạn còn hạn khoảng {days} ngày.")
    print()
    print("Bước 2: lấy token Page qua /me/accounts...")
    try:
        pages = fetch_my_pages(long_token)
    except RuntimeError as e:
        print("LỖI /me/accounts:", e)
        return 1
    if not pages:
        print("Via này không quản lý Page nào (hoặc thiếu quyền).")
        print_no_pages_diagnosis()
        return 1
    print(f"Tìm thấy {len(pages)} Page:")
    print()
    for p in pages:
        info, derr = debug_token_info(p["access_token"])
        if derr:
            print(f"- {p['name']} (id {p['id']}): không kiểm tra được hạn: {derr}")
            print(f"  Token Page: {p['access_token']}")
            print()
            continue
        expires = info.get("expires_at", 0)
        if expires == 0:
            han = "KHÔNG BAO GIỜ HẾT HẠN"
        else:
            left = max(0, (expires - int(time.time())) // 86400)
            han = f"hết hạn sau ~{left} ngày (token này KHÔNG vĩnh viễn — kiểm tra lại bước đổi token)"
        print(f"- {p['name']} (id {p['id']}): {han}, "
              f"hợp lệ: {info.get('is_valid')}")
        print(f"  Token Page: {p['access_token']}")
        print()
    print("Copy token Page của đúng Page, dán vào ô Token của Page trong web app")
    print("(thanh cấu hình trên tab Page). Token Page không cần cookie.")
    print("Đừng paste kết quả chạy lên chat hay gửi cho ai khác.")
    return 0


# ================= CHẾ ĐỘ 3: XÓA BÀI =================

def fetch_all_posts(page_id: str, token: str, limit: int | None = None):
    """Lấy toàn bộ post do Page đăng, có phân trang."""
    posts = []
    url = f"{BASE_URL}/{page_id}/posts"
    params = {
        "fields": "id,created_time,message",
        "limit": 100,
        "access_token": token,
    }

    while url:
        resp = http_get(url, params=params, timeout=30)
        if resp.status_code != 200:
            print(f"Lỗi khi lấy posts: HTTP {resp.status_code} - {fb_error_text(resp)}")
            break

        data = resp.json()
        batch = data.get("data", [])
        posts.extend(batch)
        print(f"Đã lấy {len(posts)} bài...")

        if limit and len(posts) >= limit:
            posts = posts[:limit]
            break

        # Trang tiếp theo đã có sẵn access_token trong URL
        url = data.get("paging", {}).get("next")
        params = None

    return posts


# Mỗi luồng dùng 1 Session riêng (requests.Session không an toàn khi
# nhiều luồng dùng chung 1 object). Session còn giữ kết nối sống (keep-alive)
# nên nhanh hơn requests.delete() tạo kết nối mới mỗi lần.
_thread_local = threading.local()


def _get_session() -> requests.Session:
    session = getattr(_thread_local, "session", None)
    if session is None:
        # Session này chỉ gọi graph.facebook.com nên được kèm Cookie.
        headers = _headers("https://graph.facebook.com")
        if _CFFI_AVAILABLE:
            session = cffi_requests.Session(impersonate="chrome", headers=headers)
        else:
            session = requests.Session()
            session.headers.update(headers)
        _thread_local.session = session
    return session


def _is_rate_limit(msg: str) -> bool:
    """Nhận biết lỗi giới hạn tốc độ của Facebook để retry sau.
    code=4/17/613/80004 phải là code CHÍNH của lỗi, không phải subcode:
    "subcode=452" (hết phiên EAAB) chứa chuỗi "code=4" nhưng retry
    cũng vô ích, nên chỉ khớp khi "code=" không nằm trong từ khác
    và số code không phải đầu của số dài hơn."""
    m = (msg or "").lower()
    if ("429" in m or "rate" in m or "throttl" in m or "too many" in m):
        return True
    return re.search(r"(?<![a-z])code=(4|17|613|80004)(?![0-9])",
                     m) is not None


def delete_post(post_id: str, token: str) -> tuple[bool, str]:
    """Xóa 1 post. Trả về (thành công, thông báo)."""
    try:
        resp = _get_session().delete(
            f"{BASE_URL}/{post_id}", params={"access_token": token}, timeout=30
        )
    except Exception as e:
        # Bắt Exception vì session có thể là curl_cffi (exception riêng,
        # không phải requests.RequestException). Trong try chỉ có 1 câu
        # gọi HTTP nên mọi exception đều là lỗi mạng.
        return False, f"network error: {e}"
    if resp.status_code == 200:
        return True, resp.text
    return False, f"HTTP {resp.status_code} - {fb_error_text(resp)}"


def delete_post_with_retry(post_id: str, token: str, max_retries: int = 3) -> tuple[bool, str]:
    """Xóa 1 post, tự retry khi bị rate limit hoặc lỗi mạng.
    Backoff: 5s -> 15s -> 30s. Lỗi khác (vd: không có quyền, post đã mất)
    thì trả về ngay, không retry vô ích."""
    backoffs = [5, 15, 30]
    ok, msg = delete_post(post_id, token)
    attempt = 0
    while not ok and attempt < max_retries and _is_rate_limit(msg):
        wait = backoffs[min(attempt, len(backoffs) - 1)]
        print(f"  [retry] {post_id} bị giới hạn tốc độ, thử lại sau {wait}s...")
        time.sleep(wait)
        attempt += 1
        ok, msg = delete_post(post_id, token)
    return ok, msg


def delete_all_posts(posts, token: str, workers: int = 10, delay: float = 0.5,
                     max_retries: int = 3, on_progress=None,
                     stop_event=None) -> tuple[int, list]:
    """Xóa toàn bộ post. workers=1 thì chạy tuần tự như cũ (có delay),
    workers>1 thì xóa song song bằng ThreadPoolExecutor.
    Trả về (số thành công, danh sách lỗi). Ctrl+C thì dừng và trả về
    kết quả tới lúc đó — chạy lại script sẽ xóa tiếp phần còn lại.
    on_progress(done, total, success, failed): callback sau mỗi bài
    (web app dùng để hiện tiến độ). stop_event: threading.Event —
    set nó thì dừng sớm, trả về kết quả tới lúc đó (như Ctrl+C
    nhưng không raise)."""
    total = len(posts)
    success = 0
    failed_ids = []
    print_lock = threading.Lock()
    start = time.time()

    def _report(done):
        if on_progress:
            try:
                on_progress(done, total, success, len(failed_ids))
            except Exception:
                pass

    if workers <= 1:
        done = 0
        for i, post in enumerate(posts, 1):
            if stop_event is not None and stop_event.is_set():
                print("\nĐã yêu cầu dừng, giữ lại kết quả tới lúc này.")
                break
            ok, msg = delete_post_with_retry(post["id"], token, max_retries)
            done = i
            if ok:
                success += 1
                print(f"[{i}/{total}] Đã xóa {post['id']}")
            else:
                failed_ids.append({"id": post["id"], "error": msg})
                print(f"[{i}/{total}] Lỗi {post['id']}: {msg}")
            _report(i)
            time.sleep(delay)
        elapsed = time.time() - start
        print(f"\nTốc độ trung bình: {done / elapsed:.1f} bài/giây ({elapsed:.0f}s cho {done} bài)")
        return success, failed_ids

    print(f"Xóa song song với {workers} luồng...")
    done = 0
    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures = {
            executor.submit(delete_post_with_retry, post["id"], token, max_retries): post["id"]
            for post in posts
        }
        pending = set(futures)
        try:
            while pending:
                if stop_event is not None and stop_event.is_set():
                    print("\nĐã yêu cầu dừng, hủy các bài chưa chạy...")
                    for f in pending:
                        f.cancel()
                    break
                try:
                    # timeout 2s để vòng lặp kiểm tra stop_event thường
                    # xuyên thay vì kẹt chờ future tiếp theo hoàn thành.
                    for future in as_completed(pending, timeout=2):
                        post_id = futures[future]
                        pending.discard(future)
                        try:
                            ok, msg = future.result()
                        except Exception as e:
                            ok, msg = False, f"exception: {e}"
                        with print_lock:
                            done += 1
                            if ok:
                                success += 1
                                print(f"[{done}/{total}] Đã xóa {post_id}")
                            else:
                                failed_ids.append({"id": post_id, "error": msg})
                                print(f"[{done}/{total}] Lỗi {post_id}: {msg}")
                            _report(done)
                        # Kiểm tra stop sau mỗi bài (không chỉ ở đầu vòng
                        # lặp ngoài) — không thì as_completed cứ nhả
                        # future hoàn thành liên tục và lệnh dừng bị treo
                        # tới khi hết 2s không có bài nào xong.
                        if stop_event is not None and stop_event.is_set():
                            break
                except FuturesTimeoutError:
                    continue
        except KeyboardInterrupt:
            print("\nĐã bấm Ctrl+C, đang dừng các luồng còn lại...")
            executor.shutdown(wait=False, cancel_futures=True)
            raise

    elapsed = time.time() - start
    print(f"\nTốc độ trung bình: {done / elapsed:.1f} bài/giây ({elapsed:.0f}s cho {done} bài)")
    return success, failed_ids


def mode_delete(token: str, page_id: str, args) -> int:
    """Xóa toàn bộ bài của 1 Page. Trả về exit code (0 = xong)."""
    # Đổi sang long-lived trước khi lấy Page Token (chỉ khi đã điền APP_ID/APP_SECRET).
    # Lỗi thì dùng tiếp token gốc, không dừng — token ngắn hạn vẫn xóa được nếu còn sống.
    if not args.no_long_lived and APP_ID and APP_SECRET:
        print("Đang đổi sang long-lived token (60 ngày)...")
        new_token, err = exchange_long_lived(token)
        if err:
            print(f"Đổi long-lived thất bại, dùng tiếp token gốc: {err}")
            print("Kiểm tra lại APP_ID / APP_SECRET có đúng app đã tạo token không.")
        elif new_token:
            token = new_token
            print(f"Đã đổi sang long-lived token, dài {len(token)} ký tự.")
            print("NHỚ: dán token mới này vào FB_TOKEN trong file để lần sau dùng lại.")

    # --- PAGE_ID trống: liệt kê Page cho bạn chọn ---
    if not page_id:
        me_id, me_name, me_err = check_me(token)
        if me_err:
            print(f"\nKhông lấy được Page Token: Token không gọi được /me: {me_err}")
            print("Gợi ý kiểm tra:")
            print("  1. Token hết hạn / bị checkpoint? Thử lấy token mới từ via đó.")
            print("  2. Token thiếu quyền pages_show_list, pages_manage_posts?")
            print("Script sẽ dừng ở đây để bạn kiểm tra.")
            return 1
        print(f"Token hiện tại là của: {me_name} (id={me_id})")

        try:
            pages = fetch_my_pages(token)
        except Exception as e:
            # Token đã là Page Token thì /me/accounts sẽ lỗi, nhưng lúc đó
            # /me chính là Page rồi nên dùng thẳng luôn.
            print(f"\n{e}")
            print(f"Token này có thể đã là Page Token của chính Page {me_id} ({me_name}).")
            print("Dùng thẳng Page này luôn.")
            page_id = me_id
            pages = []

        if pages:
            if len(pages) == 1:
                chosen = pages[0]
                print(f"\nChỉ có 1 Page: {chosen.get('name')} (id={chosen.get('id')}) - chọn luôn Page này.")
            else:
                chosen = choose_page(pages)
                if chosen is None:
                    print("Đã hủy.")
                    return 0
            page_id = str(chosen["id"])
            token = chosen["access_token"]  # /me/accounts trả sẵn Page Token
            print(f"\nĐã chọn Page: {chosen.get('name')} (id={page_id})")
        elif not page_id:
            # /me/accounts chạy được nhưng trả về 0 Page: dừng lại và nói rõ
            # nguyên nhân thay vì chạy tiếp với page_id rỗng rồi gọi nhầm
            # /posts, gây lỗi khó hiểu "Object with ID 'posts' does not exist".
            print("\n/me/accounts không trả về Page nào cho token này.")
            print_no_pages_diagnosis()
            print("Script dừng ở đây để bạn kiểm tra.")
            return 1
    else:
        # --- PAGE_ID có sẵn: chạy thẳng ---
        print("Đang kiểm tra token và lấy Page Access Token...")
        try:
            token = get_page_token(token, page_id)
        except Exception as e:
            print(f"\nKhông lấy được Page Token: {e}")
            print("Gợi ý kiểm tra:")
            print("  1. Token hết hạn / bị checkpoint? Thử lấy token mới từ via đó.")
            print("  2. Token thiếu quyền pages_show_list, pages_manage_posts?")
            print("  3. Via này có phải admin/editor của Page không? Page ID có đúng không?")
            print("Script sẽ dừng ở đây để bạn kiểm tra, tránh xóa nhầm / chạy vô ích.")
            return 1

    print(f"Đang lấy danh sách bài của Page {page_id}...")
    posts = fetch_all_posts(page_id, token, limit=args.limit)
    print(f"\nTìm thấy {len(posts)} bài.")

    if not posts:
        print("Không có bài nào để xóa.")
        return 0

    # Backup trước khi xóa. Tên file có timestamp để chạy lại không ghi đè
    # lên backup của lần chạy trước (quan trọng khi dừng giữa chừng).
    run_stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_file = f"posts_backup_{page_id}_{run_stamp}.json"
    with open(backup_file, "w", encoding="utf-8") as f:
        json.dump(posts, f, ensure_ascii=False, indent=2)
    print(f"Đã lưu backup danh sách post vào {backup_file}")

    if args.dry_run:
        print("\n--- DRY RUN: 10 bài đầu tiên ---")
        for p in posts[:10]:
            msg = (p.get("message") or "")[:80].replace("\n", " ")
            print(f"- {p['id']} | {p.get('created_time')} | {msg}")
        print("\nĐây là chế độ thử, chưa xóa gì cả.")
        return 0

    if not args.yes:
        confirm = input(f"\nBạn chắc chắn muốn XÓA {len(posts)} bài? Hành động này KHÔNG khôi phục được. Gõ DELETE để xác nhận: ")
        if confirm.strip() != "DELETE":
            print("Đã hủy.")
            return 0

    if args.workers < 1:
        print("--workers phải >= 1.")
        return 1
    if args.workers > 20:
        print("Cảnh báo: --workers trên 20 rất dễ bị Facebook giới hạn tốc độ, nên để 10-20.")

    try:
        success, failed_ids = delete_all_posts(
            posts, token,
            workers=args.workers, delay=args.delay, max_retries=args.retries,
        )
    except KeyboardInterrupt:
        print("\nĐã dừng giữa chừng. Chạy lại script để xóa tiếp phần còn lại.")
        return 0

    failed = len(failed_ids)
    print(f"\nXong: thành công {success}, lỗi {failed} / tổng {len(posts)}")
    if failed_ids:
        failed_file = f"posts_failed_{page_id}_{run_stamp}.json"
        with open(failed_file, "w", encoding="utf-8") as f:
            json.dump(failed_ids, f, ensure_ascii=False, indent=2)
        print(f"Xem chi tiết lỗi trong {failed_file}")
    return 0


# ================= MENU + MAIN =================

def show_menu() -> str:
    """Menu chọn chế độ khi chạy không tham số. Trả về 'list'/'token'/'delete'/'quit'."""
    print("=" * 52)
    print("  TOOL FACEBOOK PAGE — chọn việc cần làm:")
    print("=" * 52)
    print("  1. Liệt kê Page (kiểm tra token, quyền, Page nào dùng được)")
    print("  2. Lấy token Page VĨNH VIỄN (không hết hạn)")
    print("  3. Xóa bài của Page (có backup + hỏi xác nhận DELETE)")
    print("  0. Thoát")
    print("=" * 52)
    while True:
        choice = input("Chọn số (0-3): ").strip()
        if choice == "1":
            return "list"
        if choice == "2":
            return "token"
        if choice == "3":
            return "delete"
        if choice == "0":
            return "quit"
        print("Chỉ nhập 0, 1, 2 hoặc 3.")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Tool Facebook Page: liệt kê Page, lấy token Page vĩnh viễn, xóa bài.",
        epilog="Chạy không tham số để mở menu. Ví dụ: fb_page_tool.py list | token | delete --dry-run")
    parser.add_argument("mode", nargs="?", choices=["list", "token", "delete"],
                        help="Chế độ: list (liệt kê), token (token vĩnh viễn), delete (xóa bài). Bỏ trống = mở menu.")
    parser.add_argument("--token", default=None, help="Token (mặc định lấy từ FB_TOKEN trong code)")
    parser.add_argument("--page-id", default=None, help="ID của Page cho chế độ delete (mặc định lấy từ PAGE_ID trong code, để trống thì chọn từ danh sách)")
    parser.add_argument("--dry-run", action="store_true", help="Chế độ delete: chỉ liệt kê bài, không xóa thật")
    parser.add_argument("--limit", type=int, default=None, help="Chế độ delete: giới hạn số bài (để test)")
    parser.add_argument("--yes", action="store_true", help="Chế độ delete: bỏ qua xác nhận tay")
    parser.add_argument("--delay", type=float, default=0.5, help="Nghỉ giữa các lần xóa (giây), chỉ dùng khi --workers 1")
    parser.add_argument("--workers", type=int, default=10, help="Số luồng xóa song song (mặc định 10, tối đa nên 20, 1 = tuần tự)")
    parser.add_argument("--retries", type=int, default=3, help="Số lần thử lại khi bị giới hạn tốc độ (mặc định 3)")
    parser.add_argument("--no-long-lived", action="store_true", help="Chế độ delete: không đổi sang long-lived token dù đã điền APP_ID/APP_SECRET")
    parser.add_argument("--list-pages", action="store_true", help="Giống chế độ list (giữ lại cho quen tay từ script xóa cũ)")
    parser.add_argument("--api-version", default=None, help="Ép dùng 1 Graph API version, vd v26.0 (mặc định tự thử các version)")
    args = parser.parse_args()

    if args.list_pages and not args.mode:
        args.mode = "list"
    if not args.mode:
        args.mode = show_menu()
        if args.mode == "quit":
            print("Đã thoát.")
            return 0

    token = _clean(args.token or FB_TOKEN or os.environ.get("FB_TOKEN") or "")
    if not token or token in ("EAAAA...", "EAA...") or not token.startswith("EAA"):
        print("Thiếu token hoặc token chưa điền đúng. Mở file và dán token vào biến FB_TOKEN ở đầu file.")
        print("Token thường bắt đầu bằng EAA (EAAAA, EAAB, EAAC, EAAG, EAAI...), dài vài trăm ký tự.")
        return 1
    print(f"Token dài {len(token)} ký tự: {token[:14]}…{token[-8:]}")
    print("Cookies: " + ("có (đang gửi kèm request)" if FB_COOKIES else "không"))
    # Token Facebook chuẩn chỉ gồm chữ và số ASCII. Phải kiểm tra isascii()
    # riêng vì isalnum() còn chấp nhận chữ Unicode (vd: chữ Cyrillic
    # "а" U+0430 nhìn giống hệt "a" Latin) — copy dính ký tự giả mạo
    # kiểu đó thì token nhìn vẫn đúng mà Facebook không nhận ra.
    # Chỉ in vị trí + mã Unicode của ký tự lạ, không in token.
    bad_idx = [i for i, ch in enumerate(token) if not (ch.isascii() and ch.isalnum())]
    if bad_idx:
        bad_chars = sorted(set(f"U+{ord(token[i]):04X}" for i in bad_idx))
        print(f"CẢNH BÁO: token có {len(bad_idx)} ký tự lạ ở vị trí {bad_idx[:10]} (mã {bad_chars}).")
        print("Token Facebook chuẩn chỉ có chữ và số ASCII — có thể bạn copy dính")
        print("ký tự giả mạo (nhìn giống chữ thường nhưng khác mã Unicode).")
        print("Hãy copy lại token bằng nút Copy của extension, đừng copy từ chỗ khác.")
    print()

    # Chọn Graph API version chạy được với token này (token của app cũ
    # đôi khi bị version mặc định từ chối với code 1 'Invalid request').
    if args.api_version is not None:
        ver = args.api_version.strip()
        set_api_version(ver)
        print(f"Dùng Graph API {ver or '(không version)'} theo --api-version.\n")
    else:
        ok, probe_err = probe_api_version(token)
        if not ok:
            print(f"\nKhông gọi được /me với version nào: {probe_err}")
            print("Gợi ý kiểm tra:")
            print("  1. Token copy thiếu/thừa ký tự? Copy lại token đầy đủ, sạch sẽ.")
            print("  2. Paste token vào Access Token Debugger để xem nó còn valid")
            print("     không, thuộc app nào: developers.facebook.com/tools/debug/accesstoken/")
            print("Script sẽ dừng ở đây để bạn kiểm tra.")
            return 1

    if args.mode == "list":
        return mode_list(token)
    if args.mode == "token":
        return mode_token(token)
    # delete
    page_id = (args.page_id or PAGE_ID or "").strip()
    if page_id == "YOUR_PAGE_ID":
        page_id = ""
    return mode_delete(token, page_id, args)


if __name__ == "__main__":
    raise SystemExit(main())
