"""Mở hộp thoại chọn file của hệ điều hành và in ra đường dẫn đã chọn
(rỗng nếu bấm Huỷ). Dùng: python pick_file.py video|image

Web app gọi script này ở process riêng (tkinter cần luồng chính) để nút
"Duyệt video / Duyệt thumb" lấy ĐƯỜNG DẪN file gốc trên máy — tool không
copy file vào thư mục của nó."""

import subprocess
import sys

KINDS = {
    "video": ("Chọn video", [("Video", "*.mp4 *.mov *.m4v *.mkv *.avi *.webm")],
              ["mp4", "mov", "m4v", "mkv", "avi", "webm"]),
    "image": ("Chọn ảnh thumb", [("Ảnh", "*.jpg *.jpeg *.png *.webp")],
              ["jpg", "jpeg", "png", "webp"]),
}


def main():
    kind = sys.argv[1] if len(sys.argv) > 1 else "video"
    title, ftypes, exts = KINDS.get(kind, KINDS["video"])
    if sys.platform == "darwin":
        types = "{" + ", ".join('"%s"' % e for e in exts) + "}"
        script = ('POSIX path of (choose file with prompt "%s" of type %s)'
                  % (title, types))
        r = subprocess.run(["osascript", "-e", script],
                           capture_output=True, text=True)
        print(r.stdout.strip() if r.returncode == 0 else "")
        return
    import tkinter
    from tkinter import filedialog
    root = tkinter.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    path = filedialog.askopenfilename(title=title, filetypes=ftypes,
                                      parent=root)
    root.destroy()
    print(path or "")


if __name__ == "__main__":
    main()
