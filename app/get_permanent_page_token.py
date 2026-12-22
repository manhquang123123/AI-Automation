"""Đổi token user ngắn hạn -> token Page VĨNH VIỄN (không hết hạn).

Vì sao cần: token EAAB lấy từ trình duyệt gắn với session web của via —
via đổi mật khẩu, đổi mạng/đổi IP là Facebook có thể vô hiệu hóa session
(lỗi code 190 subcode 452), tool đứng luôn. Token Page lấy từ token user
DÀI HẠN (60 ngày) thì Meta cấp KHÔNG có ngày hết hạn (debug_token báo
Expires: Never), không gắn với session nên đổi mạng không sao. Nó chỉ
chết khi: via đổi mật khẩu, via gỡ app, via mất quyền quản lý Page, hoặc
90 ngày không dùng (tool dùng hàng ngày nên không lo).

Chuỗi lấy token:
  1. Tạo app riêng ở developers.facebook.com > My Apps > Create App
     (loại "Other" cũng được). Vào Settings > Basic lấy APP_ID +
     APP_SECRET điền dưới đây. Vào App Roles > Roles, thêm via quản
     lý Page làm Tester (via phải chấp nhận lời mời). Nhờ có role
     trong app nên các quyền pages_* dùng được mà KHÔNG cần App Review.
  2. Mở Graph API Explorer (developers.facebook.com/tools/explorer),
     chọn đúng APP CỦA BẠN (dropdown góc phải, đừng để mặc định),
     bấm Generate Access Token, tích các quyền:
       pages_show_list, pages_read_engagement, pages_manage_posts,
       pages_manage_engagement
     + business_management nếu Page nằm trong Business Manager (không có
     quyền này thì /me/accounts không thấy Page BM).
     rồi copy token ngắn hạn đó điền vào USER_TOKEN dưới đây.
     Lưu ý: APP_ID/APP_SECRET phải là của ĐÚNG app đã cấp token này.
  3. Chạy:  py get_permanent_page_token.py
     Script đổi token ngắn hạn -> token dài hạn (60 ngày) -> gọi
     /me/accounts lấy token Page của từng Page via quản lý, kiểm tra
     hạn bằng /debug_token rồi in ra.
  4. Copy token Page của đúng Page, dán vào ô Token của Page trong
     web app (thanh cấu hình trên tab Page). Token Page không cần
     cookie (để trống ô Cookie cũng được). Chạy lại worker.

CẢNH BÁO: script in ra token ĐẦY ĐỦ để bạn copy. Đừng paste kết quả
chạy lên chat hay gửi cho ai khác.
"""

import time

import requests

APP_ID = ""
APP_SECRET = ""
USER_TOKEN = ""  # token user ngắn hạn từ Graph API Explorer (app của bạn)

API_VERSION = "v27.0"
GRAPH = "https://graph.facebook.com"
TIMEOUT = 60


def _clean(s):
    """Xóa khoảng trắng/ngoặc kép lỡ copy thừa khi paste token."""
    return (s or "").strip().strip('"').strip("'").strip()


def _fmt_error(payload):
    err = payload.get("error", {}) if isinstance(payload, dict) else {}
    return (f"code={err.get('code')} subcode={err.get('error_subcode')} "
            f"type={err.get('type')} | {err.get('message')}")


def exchange_long_lived(user_token):
    """Đổi token ngắn hạn -> token dài hạn (~60 ngày)."""
    r = requests.get(f"{GRAPH}/oauth/access_token", params={
        "grant_type": "fb_exchange_token",
        "client_id": APP_ID,
        "client_secret": APP_SECRET,
        "fb_exchange_token": user_token,
    }, timeout=TIMEOUT)
    data = r.json()
    if r.status_code != 200 or "access_token" not in data:
        return None, _fmt_error(data)
    return data["access_token"], None


def get_page_tokens(long_token):
    """Lấy token Page của các Page via quản lý (qua /me/accounts)."""
    r = requests.get(f"{GRAPH}/{API_VERSION}/me/accounts", params={
        "fields": "id,name,access_token",
        "limit": 100,
        "access_token": long_token,
    }, timeout=TIMEOUT)
    data = r.json()
    if r.status_code != 200 or "data" not in data:
        return None, _fmt_error(data)
    return data["data"], None


def debug_token(token):
    """Kiểm tra 1 token bằng /debug_token (cần app access token).
    Trả về (info | None, error). info có is_valid, expires_at
    (0 = không bao giờ hết hạn), scopes."""
    app_token = f"{APP_ID}|{APP_SECRET}"
    r = requests.get(f"{GRAPH}/debug_token", params={
        "input_token": token,
        "access_token": app_token,
    }, timeout=TIMEOUT)
    data = r.json()
    if r.status_code != 200 or "data" not in data:
        return None, _fmt_error(data)
    return data["data"], None


def main():
    app_id, app_secret = _clean(APP_ID), _clean(APP_SECRET)
    user_token = _clean(USER_TOKEN)
    if not app_id or not app_secret:
        print("Chưa điền APP_ID / APP_SECRET (Settings > Basic của app).")
        return 1
    if not user_token:
        print("Chưa điền USER_TOKEN (token ngắn hạn từ Graph API Explorer,")
        print("nhớ chọn đúng app của bạn ở dropdown góc phải).")
        return 1

    print("Bước 1: đổi token ngắn hạn -> token dài hạn (60 ngày)...")
    long_token, err = exchange_long_lived(user_token)
    if err:
        print("LỖI đổi token:", err)
        print("Thường gặp: token ngắn hạn đã hết hạn (chỉ sống 1-2 giờ),")
        print("hoặc token không phải của app này (APP_ID/APP_SECRET và")
        print("token phải cùng 1 app). Lấy token mới ở Explorer rồi thử lại.")
        return 1
    info, _ = debug_token(long_token)
    exp = (info or {}).get("expires_at", 0)
    days = max(0, (exp - int(time.time())) // 86400) if exp else "?"
    print(f"OK — token dài hạn còn hạn khoảng {days} ngày.")
    print()
    print("Bước 2: lấy token Page qua /me/accounts...")
    pages, err = get_page_tokens(long_token)
    if err:
        print("LỖI /me/accounts:", err)
        return 1
    if not pages:
        print("Via này không quản lý Page nào (hoặc thiếu quyền")
        print("pages_show_list — tích đủ 4 quyền ở Explorer rồi lấy lại).")
        return 1
    print(f"Tìm thấy {len(pages)} Page:")
    print()
    for p in pages:
        info, derr = debug_token(p["access_token"])
        if derr:
            print(f"- {p['name']} (id {p['id']}): không kiểm tra được hạn: {derr}")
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
    print("Copy token Page của đúng Page, dán vào ô B2 trong Sheet.")
    print("Ô C2 (Cookie) để trống cũng được. Chạy lại watch.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
