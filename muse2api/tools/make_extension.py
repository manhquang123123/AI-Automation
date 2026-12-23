"""Tạo thư mục tiện ích Chrome có sẵn địa chỉ + API key (chỉ trên máy này).

Chép thư mục extension/ ra <đích> rồi ghi config.js với key lấy từ .env.
Không đụng vào extension/ trong repo, nên key không bao giờ bị commit/push.

Dùng: python tools/make_extension.py [thư_mục_đích]
Mặc định đích: thư mục muse2api-extension nằm cạnh thư mục tool.
"""
import json
import os
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "extension")
sys.path.insert(0, ROOT)
import layout  # noqa: E402


def read_env(key: str) -> str:
    try:
        with open(layout.env_path(ROOT), encoding="utf-8-sig") as f:
            for line in f:
                line = line.strip()
                if line.startswith(key + "="):
                    return line.split("=", 1)[1].strip()
    except OSError:
        pass
    return ""


def main() -> int:
    try:  # console Windows mặc định không in được tiếng Việt
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    dst = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.path.join(
        os.path.dirname(ROOT), "muse2api-extension")
    key = read_env("MUSE2API_KEY")
    if not key.startswith("m2a_"):
        print("[!] Không tìm thấy MUSE2API_KEY trong .env — hãy chạy tool một lần trước.")
        return 1
    port = layout._env_port(ROOT)
    base = f"http://127.0.0.1:{port}"

    os.makedirs(dst, exist_ok=True)
    # Ghi đè từng file (không xoá thư mục) để Chrome vẫn nhận đúng tiện ích đã cài
    shutil.copytree(SRC, dst, dirs_exist_ok=True)
    cfg = {"base": base, "key": key}
    with open(os.path.join(dst, "config.js"), "w", encoding="utf-8") as f:
        f.write("/* Tạo tự động bởi Tao_Tien_Ich.bat — CHỨA KEY, đừng chia sẻ thư mục này. */\n")
        f.write(f"window.M2A_DEFAULTS = {json.dumps(cfg)};\n")
    print(f"[OK] Đã tạo tiện ích có điền sẵn địa chỉ {base} và API key tại:\n     {dst}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
