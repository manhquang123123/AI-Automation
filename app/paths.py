"""Đường dẫn của tool. Thư mục gốc chỉ còn file chạy và các thư mục:
app/ (code, giao diện ở app/web/), data/ (mọi thứ của người dùng),
muse2api/, tools/ (script lẻ, script thử).

data/
  webapp.db                  Pages, hàng đợi, cài đặt, log, prompt riêng
  s3_config.json             cấu hình S3 (riêng từng máy)
  machine_id.json            ID máy này
  fb_poster_state.json       state cũ của tool Sheet (nếu có)
  checkpoints/               checkpoint viết story/bài báo dở
  wp_images/                 ảnh WP thay thế theo Page
  backups/                   file sao lưu của công cụ FB
  muse2api/                  tài khoản Muse, video đã tạo, .env, profile
                             trình duyệt (xem muse2api/layout.py)
  docs/                      tài liệu riêng (không đưa lên GitHub)
  update_state.json          số bản đã cập nhật từ GitHub

Lần chạy đầu sau khi nâng cấp, migrate_legacy() tự chuyển file cũ ở thư
mục gốc vào data/ (chỉ chuyển khi chưa có bản trong data/)."""

import glob
import os
import shutil

APP_DIR = os.path.dirname(os.path.abspath(__file__))
BASE_DIR = os.path.dirname(APP_DIR)        # thư mục gốc của tool
DATA_DIR = os.path.join(BASE_DIR, "data")
CHECKPOINT_DIR = os.path.join(DATA_DIR, "checkpoints")
WP_IMAGE_DIR = os.path.join(DATA_DIR, "wp_images")
BACKUP_DIR = os.path.join(DATA_DIR, "backups")

_LEGACY_FILES = ("webapp.db", "webapp.db-wal", "webapp.db-shm",
                 "s3_config.json", "machine_id.json",
                 "fb_poster_state.json")


def data_path(name):
    return os.path.join(DATA_DIR, name)


PASTED_DIR = os.path.join(DATA_DIR, "pasted")   # ảnh dán Ctrl+V (thumb)
PASTE_KEEP_DAYS = 7


def prune_pasted(days=PASTE_KEEP_DAYS, in_use=None):
    """Xoá ảnh dán trong data/pasted/ cũ hơn `days` ngày (ảnh lưu 7 ngày
    thôi cho khỏi đầy ổ). in_use(path) -> True thì giữ lại (bài chưa
    đăng xong còn dùng làm thumb). Trả về số file đã xoá."""
    if not os.path.isdir(PASTED_DIR):
        return 0
    import time
    cutoff = time.time() - days * 86400
    n = 0
    for name in os.listdir(PASTED_DIR):
        fp = os.path.join(PASTED_DIR, name)
        try:
            if (os.path.isfile(fp) and os.path.getmtime(fp) < cutoff
                    and not (in_use and in_use(fp))):
                os.remove(fp)
                n += 1
        except OSError:
            pass
    return n


def ensure_dirs():
    for d in (DATA_DIR, CHECKPOINT_DIR, WP_IMAGE_DIR, BACKUP_DIR):
        os.makedirs(d, exist_ok=True)


def migrate_legacy(base_dir=None):
    """Chuyển file dữ liệu cũ ở thư mục gốc vào data/. Trả về danh sách
    tên đã chuyển. Lỗi chuyển webapp.db (đang bị mở bởi tool khác)
    thì RuntimeError — để không tạo DB trống mới trong data/."""
    base = base_dir or BASE_DIR
    data = os.path.join(base, "data")
    os.makedirs(os.path.join(data, "checkpoints"), exist_ok=True)
    os.makedirs(os.path.join(data, "wp_images"), exist_ok=True)
    os.makedirs(os.path.join(data, "backups"), exist_ok=True)
    moved = []
    for name in _LEGACY_FILES:
        src = os.path.join(base, name)
        dst = os.path.join(data, name)
        if os.path.isfile(src) and not os.path.exists(dst):
            try:
                shutil.move(src, dst)
                moved.append(name)
            except OSError as e:
                if name == "webapp.db":
                    raise RuntimeError(
                        "Không chuyển được webapp.db vào thư mục data/ "
                        f"({e}). Tắt hết cửa sổ tool đang chạy rồi chạy lại.")
    # Checkpoint cũ: thư mục checkpoints/ và file story/news_checkpoint_* ở gốc.
    old_ck = os.path.join(base, "checkpoints")
    srcs = glob.glob(os.path.join(old_ck, "*"))
    srcs += glob.glob(os.path.join(base, "story_checkpoint_*.json*"))
    srcs += glob.glob(os.path.join(base, "news_checkpoint_*.json*"))
    for src in srcs:
        dst = os.path.join(data, "checkpoints", os.path.basename(src))
        if os.path.isfile(src) and not os.path.exists(dst):
            try:
                shutil.move(src, dst)
                moved.append("checkpoints/" + os.path.basename(src))
            except OSError:
                pass
    try:
        os.rmdir(old_ck)
    except OSError:
        pass
    # File sao lưu của công cụ FB.
    for src in (glob.glob(os.path.join(base, "posts_backup_*.json")) +
                glob.glob(os.path.join(base, "posts_failed_*.json"))):
        dst = os.path.join(data, "backups", os.path.basename(src))
        if not os.path.exists(dst):
            try:
                shutil.move(src, dst)
                moved.append("backups/" + os.path.basename(src))
            except OSError:
                pass
    return moved


migrate_legacy()
