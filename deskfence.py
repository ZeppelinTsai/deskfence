# -*- coding: utf-8 -*-
"""
DeskFence 桌面柵欄（Windows）

桌面上浮著幾個半透明的「柵欄」框，每個柵欄對應一個真實資料夾：
  - 一般柵欄：檔案實際存放在  %USERPROFILE%\\DeskFences\\<柵欄名稱>\\
  - 資料夾入口（Portal）：直接顯示任何現有資料夾（例如「下載」），不搬動檔案

功能：
  - 從桌面／檔案總管把檔案拖進柵欄 → 移進該柵欄
  - 柵欄之間拖曳項目；拖到柵欄外面 → 放回桌面
  - 一鍵整理桌面：自己的桌面＋公用桌面的圖示依副檔名規則分類（公用桌面要 UAC 一次），
    不符合規則的放「其他」，可以「復原上次整理」
  - 雙擊標題列收合／展開、拖標題列移動（會吸附螢幕邊緣與其他柵欄）、從左右下邊緣拉大小
  - 隱藏／顯示原本的桌面圖示、開機自動啟動
  - 刪除一律送資源回收筒；名稱衝突自動加 (2)，永不覆蓋

只用 Python 標準函式庫（tkinter + ctypes），不用另外安裝套件。
設定與紀錄：%APPDATA%\\DeskFence\\config.json、history.json
"""
import collections
import ctypes
import json
import os
import shutil
import subprocess
import sys
import time
import uuid

IS_WIN = sys.platform == "win32"
APP = "DeskFence"

# ───────────────────────── 路徑與設定 ─────────────────────────

DATA_DIR = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), APP)
CONFIG_PATH = os.path.join(DATA_DIR, "config.json")
HISTORY_PATH = os.path.join(DATA_DIR, "history.json")

# 終端機風格：底色一律近黑，「顏色」是標題提示字元與底線的強調色（Windows Terminal 配色）
TERM_BG = "#0c0c0c"
TERM_TITLE_BG = "#141414"
TERM_FG = "#cccccc"
TERM_DIM = "#767676"
PALETTE = [("灰", "#8a8a8a"), ("淺灰", "#b4b4b4"), ("白", "#e6e6e6"), ("深灰", "#5c5c5c")]
THEME_VERSION = 2          # 設定檔版本：升級時把舊配色換成現在的灰階

DEFAULT_RULES = [
    {"fence": "捷徑", "ext": [".lnk", ".url"]},
    {"fence": "資料夾", "folders": True},
    {"fence": "文件", "ext": [".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".txt",
                            ".md", ".csv", ".odt", ".ods", ".rtf", ".epub"]},
    {"fence": "圖片", "ext": [".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".svg", ".tif",
                            ".tiff", ".heic", ".psd", ".kra", ".clip", ".ai"]},
    {"fence": "影音", "ext": [".mp4", ".mov", ".mkv", ".avi", ".webm", ".mp3", ".wav", ".flac",
                            ".m4a", ".ogg"]},
    {"fence": "3D 與專案", "ext": [".blend", ".fbx", ".obj", ".glb", ".gltf", ".stl", ".max",
                               ".ma", ".mb", ".unitypackage", ".spp"]},
    {"fence": "壓縮檔", "ext": [".zip", ".rar", ".7z", ".tar", ".gz"]},
    {"fence": "安裝程式", "ext": [".exe", ".msi"]},
]

DEFAULTS = {
    "storage_root": os.path.join(os.path.expanduser("~"), "DeskFences"),
    "opacity": 0.70,
    "corner_radius": 5,
    "explorer_watchdog": True,  # 檔案總管消失超過 10 秒自動重新啟動
    "font": "",            # 空白 = 自動（思源黑體 → 微軟正黑體）；也可以填任何已安裝字型名稱
    "dblclick_hide": True, # 在桌面空白處雙擊 → 隱藏／顯示所有柵欄與桌面圖示    # 柵欄圓角（像素，乘上縮放）；0 = 直角
    "icon_size": 48,
    "scale": 0,            # 0 = 依 DPI 自動
    "snap": 12,            # 吸附距離（像素，乘上縮放）
    "rules": DEFAULT_RULES,
    "fallback_fence": "其他",   # 不符合任何規則的圖示放這裡；設成 "" 就保留在桌面
    "fences": [],
}

SKIP_NAMES = {"desktop.ini", "thumbs.db", ".ds_store"}
LINK_EXTS = {".lnk", ".url"}
INVALID_CHARS = '<>:"/\\|?*'


def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def sanitize_name(name):
    name = "".join("_" if c in INVALID_CHARS or ord(c) < 32 else c for c in name).strip(" .")
    return name or "柵欄"


def display_name(name):
    base, ext = os.path.splitext(name)
    return base if ext.lower() in LINK_EXTS and base else name


def unique_dest(folder, name):
    cand = os.path.join(folder, name)
    if not os.path.lexists(cand):
        return cand
    base, ext = os.path.splitext(name)
    if os.path.isdir(cand) or not base:
        base, ext = name, ""
    i = 2
    while True:
        cand = os.path.join(folder, "%s (%d)%s" % (base, i, ext))
        if not os.path.lexists(cand):
            return cand
        i += 1


def is_inside(path, folder):
    """path 是否等於 folder 或在它底下。"""
    p = os.path.normcase(os.path.abspath(path))
    f = os.path.normcase(os.path.abspath(folder))
    return p == f or p.startswith(f.rstrip("\\/") + os.sep)


def move_into(src, folder, protected=()):
    """把 src 移進 folder，名稱衝突自動改名。回傳新路徑。"""
    src = os.path.abspath(src)
    if os.path.normcase(os.path.dirname(src)) == os.path.normcase(os.path.abspath(folder)):
        return src                                           # 已經在裡面
    if os.path.isdir(src) and is_inside(folder, src):
        raise OSError("不能把資料夾移進它自己裡面")
    for p in protected:
        if is_inside(p, src):
            raise OSError("這是柵欄本身的存放資料夾，不能移動")
    os.makedirs(folder, exist_ok=True)
    dst = unique_dest(folder, os.path.basename(src))
    move_file(src, dst)
    return dst


def move_file(src, dst):
    """搬移；只有跨磁碟時才用「複製＋刪除」。
    （shutil.move 遇到「拒絕存取」也會改成複製＋刪除，結果會多出一份複本，所以不直接用。）"""
    try:
        os.rename(src, dst)
    except OSError as e:
        if getattr(e, "winerror", None) == 17 or e.errno == 18:   # 不同磁碟
            shutil.move(src, dst)
        else:
            raise


def elevated_move(pairs):
    """用系統管理員權限搬移（公用桌面的捷徑需要）。會跳出一次 UAC。
    pairs = [(src, dst), ...]；回傳 True 表示有執行（使用者沒按取消）。"""
    if not IS_WIN or not pairs:
        return False
    import base64

    def q(s):
        return "'" + s.replace("'", "''") + "'"
    lines = ["$ErrorActionPreference = 'Continue'"]
    for src, dst in pairs:
        lines.append("Move-Item -LiteralPath %s -Destination %s" % (q(src), q(dst)))
    enc = base64.b64encode("\r\n".join(lines).encode("utf-16-le")).decode("ascii")
    outer = ("try { Start-Process powershell -Verb RunAs -Wait -WindowStyle Hidden "
             "-ArgumentList '-NoProfile','-NonInteractive','-EncodedCommand','%s'; exit 0 }"
             " catch { exit 1 }" % enc)
    r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", outer],
                       creationflags=0x08000000)                     # CREATE_NO_WINDOW
    return r.returncode == 0


RECYCLE_LNK = "資源回收筒.lnk"
RECYCLE_CLSID = "{645FF040-5081-101B-9F08-00AA002F954E}"


def make_recycle_shortcut(folder):
    """在 folder 建一個打開資源回收筒的捷徑（圖示用系統的回收筒圖示）。"""
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, RECYCLE_LNK)
    win = os.environ.get("SystemRoot", r"C:\Windows")
    ps = ("$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:DF_LNK); "
          "$s.TargetPath = $env:DF_EXPLORER; $s.Arguments = 'shell:RecycleBinFolder'; "
          "$s.IconLocation = $env:DF_ICON; $s.Description = '資源回收筒'; $s.Save()")
    env = dict(os.environ, DF_LNK=path, DF_EXPLORER=os.path.join(win, "explorer.exe"),
               DF_ICON=os.path.join(win, "System32", "imageres.dll") + ",-55")
    subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], env=env,
                   creationflags=0x08000000, check=True)
    if not os.path.exists(path):
        raise OSError("建立捷徑失敗")
    return path


def set_desktop_recycle_bin_visible(visible):
    """顯示／隱藏桌面上原本的資源回收筒圖示（跟「桌面圖示設定」裡的勾選是同一個設定）。"""
    if not IS_WIN:
        return
    import winreg
    base = r"Software\Microsoft\Windows\CurrentVersion\Explorer\HideDesktopIcons"
    for sub in ("NewStartPanel", "ClassicStartMenu"):
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, base + "\\" + sub) as k:
            winreg.SetValueEx(k, RECYCLE_CLSID, 0, winreg.REG_DWORD, 0 if visible else 1)
    shell32.SHChangeNotify(0x08000000, 0x1000, None, None)  # SHCNE_ASSOCCHANGED + FLUSH
    _, dv = desktop_host()
    if dv:
        user32.SendMessageW(dv, 0x0111, 41504, 0)           # 桌面「重新整理」


def desktop_item_count():
    lv = desktop_listview()
    return user32.SendMessageW(lv, 0x1004, 0, 0) if lv else None   # LVM_GETITEMCOUNT


def explorer_running():
    return bool(user32.FindWindowW("Shell_TrayWnd", None))


def start_explorer():
    """獨立啟動 explorer.exe，讓它跟 DeskFence 完全沒有父子關係：
    透過一個馬上結束的 cmd /c start 啟動（父行程消失），並脫離工作物件。
    這樣 DeskFence 或啟動它的程式被「結束處理程序樹狀結構」時，檔案總管不會被一起關掉。"""
    win = os.environ.get("SystemRoot", r"C:\Windows")
    exe = os.path.join(win, "explorer.exe")
    cmd = [os.path.join(win, "System32", "cmd.exe"), "/c", "start", "", exe]
    flags = 0x08000000 | 0x00000200                # CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP
    try:
        subprocess.Popen(cmd, creationflags=flags | 0x01000000,         # CREATE_BREAKAWAY_FROM_JOB
                         close_fds=True, cwd=win)
    except OSError:                                # 工作物件不允許脫離時，退回一般方式
        subprocess.Popen(cmd, creationflags=flags, close_fds=True, cwd=win)


def restart_explorer():
    """重新啟動檔案總管（桌面、工作列）。柵欄與系統匣圖示會自己接回去。
    一定確認檔案總管有回來；沒回來就再啟動一次，避免畫面一片黑。"""
    subprocess.run(["taskkill", "/f", "/im", "explorer.exe"], creationflags=0x08000000)
    time.sleep(0.8)
    for _ in range(3):
        start_explorer()
        for _ in range(20):                        # 最多等 5 秒
            time.sleep(0.25)
            if explorer_running():
                return True
    return explorer_running()


def public_desktop_folder():
    if IS_WIN:
        try:
            p = ctypes.c_wchar_p()
            fid = guid("C4AA340D-F20F-4863-AFEF-F87EF2E6BA25")    # FOLDERID_PublicDesktop
            if shell32.SHGetKnownFolderPath(ctypes.byref(fid), 0, None, ctypes.byref(p)) == 0:
                path = p.value
                ole32.CoTaskMemFree(p)
                return path
        except Exception:
            pass
        return os.path.join(os.environ.get("PUBLIC", r"C:\Users\Public"), "Desktop")
    return None


def is_hidden(entry):
    if entry.name.lower() in SKIP_NAMES or entry.name.startswith("~$"):
        return True
    attrs = getattr(entry.stat(follow_symlinks=False), "st_file_attributes", 0)
    return bool(attrs & 0x2 or attrs & 0x4)                  # HIDDEN / SYSTEM


def classify(entry_name, is_dir, rules):
    ext = os.path.splitext(entry_name)[1].lower()
    for r in rules:
        if is_dir and r.get("folders"):
            return r["fence"]
        if not is_dir and ext in [e.lower() for e in r.get("ext", [])]:
            return r["fence"]
    return None


def lerp_color(a, b, t):
    ca = [int(a[i:i + 2], 16) for i in (1, 3, 5)]
    cb = [int(b[i:i + 2], 16) for i in (1, 3, 5)]
    return "#%02x%02x%02x" % tuple(round(x + (y - x) * t) for x, y in zip(ca, cb))


def wrap_lines(measure, text, width, max_lines=2):
    """逐字換行（中文沒有空白也能斷），超過行數最後一行用 … 截斷。"""
    lines, cur = [], ""
    for i, ch in enumerate(text):
        if measure(cur + ch) <= width or not cur:
            cur += ch
            continue
        lines.append(cur)
        cur = ch
        if len(lines) == max_lines:
            last = lines[-1]
            while last and measure(last + "…") > width:
                last = last[:-1]
            lines[-1] = last + "…"
            return lines
    if cur:
        lines.append(cur)
    return lines


# ───────────────────────── Win32 ─────────────────────────

if IS_WIN:
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    gdi32 = ctypes.windll.gdi32
    shell32 = ctypes.windll.shell32
    comctl32 = ctypes.windll.comctl32
    ole32 = ctypes.windll.ole32
    kernel32 = ctypes.windll.kernel32
    H = ctypes.c_void_p
    LRESULT = ctypes.c_ssize_t

    def _sig(fn, res, *args):
        fn.restype = res
        fn.argtypes = list(args)

    _sig(user32.GetParent, H, H)
    _sig(user32.FindWindowW, H, wintypes.LPCWSTR, wintypes.LPCWSTR)
    _sig(user32.FindWindowExW, H, H, H, wintypes.LPCWSTR, wintypes.LPCWSTR)
    _sig(user32.GetWindow, H, H, wintypes.UINT)
    _sig(user32.SetWindowPos, wintypes.BOOL, H, H, ctypes.c_int, ctypes.c_int, ctypes.c_int,
         ctypes.c_int, wintypes.UINT)
    _sig(user32.GetForegroundWindow, H)
    _sig(user32.GetClassNameW, ctypes.c_int, H, wintypes.LPWSTR, ctypes.c_int)
    _sig(user32.IsWindowVisible, wintypes.BOOL, H)
    _sig(user32.IsIconic, wintypes.BOOL, H)
    _sig(user32.ShowWindow, wintypes.BOOL, H, ctypes.c_int)
    _sig(user32.SendMessageW, LRESULT, H, wintypes.UINT, ctypes.c_size_t, ctypes.c_ssize_t)
    _sig(user32.GetWindowLongW, ctypes.c_long, H, ctypes.c_int)
    _sig(user32.SetWindowLongW, ctypes.c_long, H, ctypes.c_int, ctypes.c_long)
    _sig(user32.SetWindowLongPtrW, H, H, ctypes.c_int, H)
    _sig(user32.CallWindowProcW, LRESULT, H, H, wintypes.UINT, ctypes.c_size_t, ctypes.c_ssize_t)
    _sig(user32.GetDC, H, H)
    _sig(user32.ReleaseDC, ctypes.c_int, H, H)
    _sig(user32.FillRect, ctypes.c_int, H, ctypes.c_void_p, H)
    _sig(user32.DrawIconEx, wintypes.BOOL, H, ctypes.c_int, ctypes.c_int, H, ctypes.c_int,
         ctypes.c_int, wintypes.UINT, H, wintypes.UINT)
    _sig(user32.DestroyIcon, wintypes.BOOL, H)
    _sig(user32.SystemParametersInfoW, wintypes.BOOL, wintypes.UINT, wintypes.UINT,
         ctypes.c_void_p, wintypes.UINT)
    _sig(gdi32.CreateCompatibleDC, H, H)
    _sig(gdi32.CreateDIBSection, H, H, ctypes.c_void_p, wintypes.UINT,
         ctypes.POINTER(ctypes.c_void_p), H, wintypes.DWORD)
    _sig(gdi32.SelectObject, H, H, H)
    _sig(gdi32.DeleteObject, wintypes.BOOL, H)
    _sig(gdi32.DeleteDC, wintypes.BOOL, H)
    _sig(gdi32.CreateSolidBrush, H, wintypes.DWORD)
    _sig(gdi32.CreateRoundRectRgn, H, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
         ctypes.c_int, ctypes.c_int)
    _sig(user32.SetWindowRgn, ctypes.c_int, H, H, wintypes.BOOL)
    _sig(shell32.DragAcceptFiles, None, H, wintypes.BOOL)
    _sig(shell32.DragQueryFileW, wintypes.UINT, H, wintypes.UINT, wintypes.LPWSTR, wintypes.UINT)
    _sig(shell32.DragFinish, None, H)
    _sig(comctl32.ImageList_GetIcon, H, H, ctypes.c_int, wintypes.UINT)
    _sig(kernel32.CreateMutexW, H, ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR)

    class GUID(ctypes.Structure):
        _fields_ = [("d1", wintypes.DWORD), ("d2", wintypes.WORD), ("d3", wintypes.WORD),
                    ("d4", ctypes.c_ubyte * 8)]

    def guid(s):
        return GUID.from_buffer_copy(uuid.UUID(s).bytes_le)

    class SHFILEINFOW(ctypes.Structure):
        _fields_ = [("hIcon", H), ("iIcon", ctypes.c_int), ("dwAttributes", wintypes.DWORD),
                    ("szDisplayName", wintypes.WCHAR * 260), ("szTypeName", wintypes.WCHAR * 80)]

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [("biSize", wintypes.DWORD), ("biWidth", ctypes.c_long),
                    ("biHeight", ctypes.c_long), ("biPlanes", wintypes.WORD),
                    ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                    ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", ctypes.c_long),
                    ("biYPelsPerMeter", ctypes.c_long), ("biClrUsed", wintypes.DWORD),
                    ("biClrImportant", wintypes.DWORD)]

    class BITMAPINFO(ctypes.Structure):
        _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 1)]

    class SHFILEOPSTRUCTW(ctypes.Structure):
        _fields_ = [("hwnd", H), ("wFunc", wintypes.UINT), ("pFrom", ctypes.c_void_p),
                    ("pTo", ctypes.c_void_p), ("fFlags", wintypes.WORD),
                    ("fAnyOperationsAborted", wintypes.BOOL), ("hNameMappings", ctypes.c_void_p),
                    ("lpszProgressTitle", wintypes.LPCWSTR)]

    class RECT(ctypes.Structure):
        _fields_ = [("l", ctypes.c_long), ("t", ctypes.c_long),
                    ("r", ctypes.c_long), ("b", ctypes.c_long)]

    WNDPROC = ctypes.WINFUNCTYPE(LRESULT, H, wintypes.UINT, ctypes.c_size_t, ctypes.c_ssize_t)


def desktop_folder():
    if IS_WIN:
        try:
            p = ctypes.c_wchar_p()
            fid = guid("B4BFCC3A-DB2C-424C-B029-7FE99A87C641")    # FOLDERID_Desktop
            if shell32.SHGetKnownFolderPath(ctypes.byref(fid), 0, None, ctypes.byref(p)) == 0:
                path = p.value
                ole32.CoTaskMemFree(p)
                return path
        except Exception:
            pass
    return os.path.join(os.path.expanduser("~"), "Desktop")


def recycle(paths):
    """送資源回收筒（可從回收筒還原）。"""
    if not IS_WIN:
        raise OSError("只支援 Windows")
    buf = ctypes.create_unicode_buffer("\0".join(paths) + "\0\0")
    op = SHFILEOPSTRUCTW()
    op.wFunc = 3                                   # FO_DELETE
    op.pFrom = ctypes.addressof(buf)
    op.fFlags = 0x40 | 0x10 | 0x4 | 0x400          # ALLOWUNDO | NOCONFIRMATION | SILENT | NOERRORUI
    rc = shell32.SHFileOperationW(ctypes.byref(op))
    if rc:
        raise OSError("刪除失敗（代碼 %d）" % rc)


def toplevel_hwnd(win):
    win.update_idletasks()
    if not IS_WIN:
        return None
    return user32.GetParent(win.winfo_id()) or win.winfo_id()


def make_toolwindow(hwnd):
    if not IS_WIN or not hwnd:
        return
    GWL_EXSTYLE = -20
    style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
    style = (style | 0x80) & ~0x40000              # TOOLWINDOW，去掉 APPWINDOW
    user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style)


def desktop_host():
    """回傳裝著桌面圖示（SHELLDLL_DefView）的頂層視窗與 DefView 本身。"""
    progman = user32.FindWindowW("Progman", None)
    dv = user32.FindWindowExW(progman, None, "SHELLDLL_DefView", None)
    if dv:
        return progman, dv
    w = user32.FindWindowExW(None, None, "WorkerW", None)
    while w:
        dv = user32.FindWindowExW(w, None, "SHELLDLL_DefView", None)
        if dv:
            return w, dv
        w = user32.FindWindowExW(None, w, "WorkerW", None)
    return progman, None


def place_above_desktop(hwnd, ours=()):
    """把視窗放在「桌面正上方」：在所有一般視窗後面，但不會被桌面蓋住。
    ours = 其他柵欄的 hwnd；已經疊在桌面上的柵欄群就不再互相調換，避免閃爍。"""
    if not IS_WIN or not hwnd:
        return
    host, _ = desktop_host()
    if not host:
        return
    ours = set(ours) | {hwnd}
    prev = user32.GetWindow(host, 3)               # GW_HWNDPREV：桌面上面那一個
    while prev and prev in ours:
        if prev == hwnd:
            return                                 # 已經在桌面上方的柵欄群裡
        prev = user32.GetWindow(prev, 3)
    flags = 0x0001 | 0x0002 | 0x0010               # NOSIZE | NOMOVE | NOACTIVATE
    if prev:
        user32.SetWindowPos(hwnd, prev, 0, 0, 0, 0, flags)
    else:                                          # 桌面在最上層（例如 Win+D 之後）
        user32.SetWindowPos(hwnd, H(0), 0, 0, 0, 0, flags)


def foreground_is_desktop():
    if not IS_WIN:
        return False
    fg = user32.GetForegroundWindow()
    if not fg:
        return False
    buf = ctypes.create_unicode_buffer(64)
    user32.GetClassNameW(fg, buf, 64)
    return buf.value in ("Progman", "WorkerW")


def toggle_desktop_icons():
    if not IS_WIN:
        return
    _, dv = desktop_host()
    if dv:
        user32.SendMessageW(dv, 0x0111, 0x7402, 0)  # WM_COMMAND「顯示桌面圖示」


def desktop_listview():
    _, dv = desktop_host()
    return user32.FindWindowExW(dv, None, "SysListView32", None) if dv else None


def desktop_icons_visible():
    lv = desktop_listview()
    return bool(lv and user32.IsWindowVisible(lv))


class DesktopDoubleClick:
    """在自己的執行緒裝低階滑鼠掛鉤，偵測「在桌面空白處雙擊」。
    回呼裡只做 ctypes 判斷，結果用 app.later 丟回 tk 主執行緒（不能直接碰 tkinter）。"""

    def __init__(self, on_double):
        self.on_double = on_double
        self.thread_id = None
        self.last = (0, 0, 0)                          # (time, x, y)
        if IS_WIN:
            import threading
            threading.Thread(target=self._run, daemon=True).start()

    @staticmethod
    def _is_desktop(hwnd):
        if not hwnd:
            return False
        buf = ctypes.create_unicode_buffer(64)
        user32.GetClassNameW(hwnd, buf, 64)
        if buf.value not in ("SysListView32", "SHELLDLL_DefView", "Progman", "WorkerW"):
            return False
        root = user32.GetAncestor(hwnd, 2)             # GA_ROOT
        user32.GetClassNameW(root, buf, 64)
        return buf.value in ("Progman", "WorkerW")

    def _run(self):
        class MSLL(ctypes.Structure):
            _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long), ("data", wintypes.DWORD),
                        ("flags", wintypes.DWORD), ("time", wintypes.DWORD), ("extra", ctypes.c_size_t)]
        HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, ctypes.c_size_t, ctypes.c_ssize_t)
        _sig(user32.SetWindowsHookExW, H, ctypes.c_int, HOOKPROC, H, wintypes.DWORD)
        _sig(user32.CallNextHookEx, LRESULT, H, ctypes.c_int, ctypes.c_size_t, ctypes.c_ssize_t)
        _sig(user32.WindowFromPoint, H, wintypes.POINT)
        _sig(user32.GetAncestor, H, H, wintypes.UINT)
        _sig(user32.GetMessageW, wintypes.BOOL, ctypes.c_void_p, H, wintypes.UINT, wintypes.UINT)
        dbl_ms = user32.GetDoubleClickTime()
        dx, dy = user32.GetSystemMetrics(36), user32.GetSystemMetrics(37)

        def proc(code, wp, lp):
            try:
                if code == 0 and wp == 0x0201:                       # WM_LBUTTONDOWN
                    m = MSLL.from_address(lp)
                    if self._is_desktop(user32.WindowFromPoint(wintypes.POINT(m.x, m.y))):
                        t0, x0, y0 = self.last
                        if m.time - t0 <= dbl_ms and abs(m.x - x0) <= dx and abs(m.y - y0) <= dy:
                            self.last = (0, 0, 0)
                            self.on_double()
                        else:
                            self.last = (m.time, m.x, m.y)
                    else:
                        self.last = (0, 0, 0)
            except Exception:
                pass
            return user32.CallNextHookEx(None, code, wp, lp)

        self._proc = HOOKPROC(proc)                                  # 要留參考
        self.thread_id = kernel32.GetCurrentThreadId()
        if not user32.SetWindowsHookExW(14, self._proc, kernel32.GetModuleHandleW(None), 0):
            print("滑鼠掛鉤安裝失敗")
            return
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            pass


def work_area():
    if IS_WIN:
        r = RECT()
        if user32.SystemParametersInfoW(0x30, 0, ctypes.byref(r), 0):
            return r.l, r.t, r.r, r.b
    return 0, 0, 1920, 1040


# ───────────────────────── 圖示 ─────────────────────────

class IconCache:
    """用 Windows 殼層取得真正的檔案圖示，畫在柵欄底色上轉成 tk 圖片。"""
    PER_FILE = {".exe", ".lnk", ".url", ".ico", ".cpl", ".msc", ".appref-ms"}

    def __init__(self, tk, size):
        self.tk = tk
        self.size = size
        self.cache = {}
        self.imagelist = None
        if IS_WIN:
            try:
                ole32.CoInitialize(None)
                ppv = ctypes.c_void_p()
                iid = guid("46EB5926-582E-4017-9FDF-E8998DAA0950")   # IID_IImageList
                shil = 4 if size >= 96 else 2                         # 48px（放大畫）或 256px
                if shell32.SHGetImageList(shil, ctypes.byref(iid), ctypes.byref(ppv)) == 0:
                    self.imagelist = ppv
                    self.shil = shil
            except Exception:
                self.imagelist = None

    def key(self, path, is_dir, bg):
        ext = os.path.splitext(path)[1].lower()
        if is_dir:
            return ("<dir>", bg)
        return (path, bg) if ext in self.PER_FILE else (ext or "<none>", bg)

    def get(self, path, is_dir, bg):
        k = self.key(path, is_dir, bg)
        img = self.cache.get(k)
        if img is None:
            img = self._load(path, bg)
            self.cache[k] = img
        return img

    def _load(self, path, bg):
        if not IS_WIN:
            return None
        try:
            sfi = SHFILEINFOW()
            hicon = None
            if self.imagelist:
                shell32.SHGetFileInfoW(path, 0, ctypes.byref(sfi), ctypes.sizeof(sfi), 0x4000)
                hicon = comctl32.ImageList_GetIcon(self.imagelist, sfi.iIcon, 0)
            if not hicon:
                shell32.SHGetFileInfoW(path, 0, ctypes.byref(sfi), ctypes.sizeof(sfi), 0x100)
                hicon = sfi.hIcon
            if not hicon:
                return None
            try:
                return self._render(hicon, bg)
            finally:
                user32.DestroyIcon(hicon)
        except Exception:
            return None

    def _render(self, hicon, bg):
        n = self.size
        screen = user32.GetDC(None)
        dc = gdi32.CreateCompatibleDC(screen)
        bmi = BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = n
        bmi.bmiHeader.biHeight = -n                # 由上往下
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bits = ctypes.c_void_p()
        bmp = gdi32.CreateDIBSection(dc, ctypes.byref(bmi), 0, ctypes.byref(bits), None, 0)
        old = gdi32.SelectObject(dc, bmp)
        r, g, b = (int(bg[i:i + 2], 16) for i in (1, 3, 5))
        brush = gdi32.CreateSolidBrush(r | (g << 8) | (b << 16))
        rect = RECT(0, 0, n, n)
        user32.FillRect(dc, ctypes.byref(rect), brush)
        user32.DrawIconEx(dc, 0, 0, hicon, n, n, 0, None, 3)       # DI_NORMAL
        raw = ctypes.string_at(bits, n * n * 4)
        gdi32.SelectObject(dc, old)
        gdi32.DeleteObject(brush)
        gdi32.DeleteObject(bmp)
        gdi32.DeleteDC(dc)
        user32.ReleaseDC(None, screen)
        rgb = bytearray(n * n * 3)
        rgb[0::3] = raw[2::4]
        rgb[1::3] = raw[1::4]
        rgb[2::3] = raw[0::4]
        return self.tk.PhotoImage(data=b"P6 %d %d 255\n" % (n, n) + bytes(rgb), format="PPM")


# ───────────────────────── 柵欄視窗 ─────────────────────────

class Fence:
    def __init__(self, app, data):
        self.app = app
        self.d = data
        tk = app.tk
        S = app.S
        self.win = tk.Toplevel(app.root)
        self.win.overrideredirect(True)
        self.win.attributes("-alpha", app.cfg["opacity"])
        self.canvas = tk.Canvas(self.win, highlightthickness=0, bd=0)
        self.canvas.pack(fill="both", expand=True)
        self.TH = int(32 * S)
        self.items = []
        self.sig = None
        self.scroll = 0
        self.hover = None
        self.selected = set()        # 選取中的路徑（可以 Ctrl／Shift 複選）
        self.anchor = None           # Shift 範圍選取的起點
        self.hits = []
        self.press = None
        self.ghost = None
        self.wrap_cache = {}
        self.apply_geometry()
        self.hwnd = toplevel_hwnd(self.win)
        make_toolwindow(self.hwnd)
        self.enable_drop()
        self._rgn_size = None
        self.apply_corners(self.d["w"], self.TH if self.d.get("rolled") else self.d["h"])
        c = self.canvas
        c.bind("<ButtonPress-1>", self.on_press)
        c.bind("<B1-Motion>", self.on_drag)
        c.bind("<ButtonRelease-1>", self.on_release)
        c.bind("<Double-Button-1>", self.on_double)
        c.bind("<Button-3>", self.on_menu)
        c.bind("<Motion>", self.on_motion)
        c.bind("<Leave>", lambda e: self.set_hover(None))
        # 鍵盤：點一下柵欄就拿到焦點，跟檔案總管一樣的快捷鍵
        c.bind("<Delete>", lambda e: self.key_delete())
        c.bind("<Control-a>", lambda e: self.select_all())
        c.bind("<Control-A>", lambda e: self.select_all())
        c.bind("<F2>", lambda e: self.key_rename())
        c.bind("<Return>", lambda e: self.key_open())
        c.bind("<Escape>", lambda e: self.clear_selection())
        c.bind("<Configure>", self.on_configure)
        self._rgn_size = None
        self.refresh(force=True)
        place_above_desktop(self.hwnd, app.fence_hwnds())

    # ── 基本屬性 ──
    @property
    def name(self):
        return self.d["name"]

    @property
    def is_portal(self):
        return self.d.get("type") == "portal"

    @property
    def folder(self):
        if self.is_portal:
            return self.d["path"]
        return os.path.join(self.app.cfg["storage_root"], sanitize_name(self.d["name"]))

    @property
    def bg(self):
        return self.app.cfg.get("bg") or TERM_BG

    @property
    def accent(self):
        return self.d.get("color") or PALETTE[0][1]

    def apply_geometry(self):
        d = self.d
        h = self.TH if d.get("rolled") else d["h"]
        self.win.geometry("%dx%d+%d+%d" % (d["w"], h, d["x"], d["y"]))
        # 圓角交給 <Configure> 處理：在這裡立刻 SetWindowRgn 會讓 Windows 把「舊位置」
        # 回報給 tk，蓋掉還沒套用的新位置（同時改位置和大小時，例如從左邊拉）。

    def on_configure(self, e):
        self.apply_corners(e.width, e.height)
        self.redraw()

    def apply_corners(self, w, h, force=False):
        """圓角：用視窗區域裁切（Windows 11 內建圓角在半透明視窗上幾乎看不出來）。"""
        if not IS_WIN or not getattr(self, "hwnd", None):
            return
        if not force and self._rgn_size == (w, h):
            return
        self._rgn_size = (w, h)
        r = max(0, int(round(self.app.cfg.get("corner_radius", 5) * self.app.S)))
        if r:
            rgn = gdi32.CreateRoundRectRgn(0, 0, w + 1, h + 1, r * 2, r * 2)
        else:
            rgn = None
        user32.SetWindowRgn(self.hwnd, rgn, True)       # 系統接手 rgn，不用自己刪

    # ── 拖放進來（WM_DROPFILES） ──
    def enable_drop(self):
        if not IS_WIN or not self.hwnd:
            return
        # 滑鼠底下真正的視窗是 tk 的子視窗（Canvas 與它的外框），
        # Windows 只看那個視窗有沒有 WS_EX_ACCEPTFILES，所以每一層都要登記。
        self.win.update_idletasks()
        targets = []
        for h in (self.hwnd, self.win.winfo_id(), self.canvas.winfo_id()):
            h = h and int(h)
            if h and h not in targets:
                targets.append(h)
        self._oldprocs = {}
        self._procs = []                                            # 要留參考，不然會被回收

        def handle_drop(wp):
            hdrop = H(wp)
            n = shell32.DragQueryFileW(hdrop, 0xFFFFFFFF, None, 0)
            paths = []
            for i in range(n):
                ln = shell32.DragQueryFileW(hdrop, i, None, 0) + 1
                buf = ctypes.create_unicode_buffer(ln)
                shell32.DragQueryFileW(hdrop, i, buf, ln)
                paths.append(buf.value)
            shell32.DragFinish(hdrop)
            if paths:
                self.app.later(lambda: self.app.move_paths(paths, self))  # 不能在這裡直接呼叫 tk

        for h in targets:
            try:
                shell32.DragAcceptFiles(H(h), True)

                def proc(hwnd, msg, wp, lp, h=h):
                    if msg == 0x0233:                              # WM_DROPFILES
                        handle_drop(wp)
                        return 0
                    return user32.CallWindowProcW(self._oldprocs[h], hwnd, msg, wp, lp)

                p = WNDPROC(proc)
                self._procs.append(p)
                self._oldprocs[h] = user32.SetWindowLongPtrW(H(h), -4,   # GWLP_WNDPROC
                                                             ctypes.cast(p, H))
            except Exception as e:
                print("拖放初始化失敗：", e)

    # ── 內容 ──
    def scan(self):
        out = []
        try:
            with os.scandir(self.folder) as it:
                for e in it:
                    try:
                        if is_hidden(e):
                            continue
                        st = e.stat()
                        out.append({"name": e.name, "path": e.path, "is_dir": e.is_dir(),
                                    "mtime": st.st_mtime})
                    except OSError:
                        continue
        except OSError:
            pass
        mode = self.d.get("sort", "name")
        if mode == "type":
            out.sort(key=lambda i: (not i["is_dir"], os.path.splitext(i["name"])[1].lower(),
                                    i["name"].lower()))
        elif mode == "mtime":
            out.sort(key=lambda i: -i["mtime"])
        else:
            out.sort(key=lambda i: (not i["is_dir"], i["name"].lower()))
        return out

    def refresh(self, force=False):
        items = self.scan()
        sig = tuple((i["name"], i["mtime"]) for i in items)
        if force or sig != self.sig:
            self.sig = sig
            self.items = items
            names = {i["path"] for i in items}
            self.selected &= names
            if self.anchor not in names:
                self.anchor = None
            self.redraw()

    # ── 繪圖 ──
    def layout(self):
        S = self.app.S
        ic = self.app.icon_px
        cw = ic + int(44 * S)
        ch = ic + int(50 * S)
        w = self.canvas.winfo_width()
        w = w if w > 1 else self.d["w"]
        pad = int(8 * S)
        cols = max(1, (w - 2 * pad) // cw)
        x0 = (w - cols * cw) // 2
        return cw, ch, cols, x0, pad

    def content_height(self):
        cw, ch, cols, x0, pad = self.layout()
        rows = (len(self.items) + cols - 1) // cols
        return rows * ch + 2 * pad

    def wrap(self, text, width):
        k = (text, width)
        if k not in self.wrap_cache:
            self.wrap_cache[k] = wrap_lines(self.app.fm_item.measure, text, width)
        return self.wrap_cache[k]

    def draw_header(self, w, h):
        """標題列：▾ 名稱（▾ 展開中、▸ 已收合，點一下切換），底下一條細線。"""
        app, c, S = self.app, self.canvas, self.app.S
        c.create_rectangle(0, 0, w, self.TH, fill=TERM_TITLE_BG, outline="")
        x = 10 * S
        arrow = "▸" if self.d.get("rolled") else "▾"
        c.create_text(x, self.TH / 2, text=arrow, anchor="w", font=app.fm_small, fill=TERM_DIM)
        aw = app.fm_small.measure(arrow)
        self._arrow_span = (0, x + aw + 6 * S)
        x += aw + 8 * S
        right = w - 10 * S
        name = self.name
        while name and app.fm_title.measure(name) > right - x:
            name = name[:-1]
        if name != self.name:
            name = name[:-1] + "…"
        c.create_text(x, self.TH / 2, text=name, anchor="w", font=app.fm_title, fill=TERM_FG)
        self._name_span = (x, x + app.fm_title.measure(name), right)
        c.create_line(0, self.TH - 1, w, self.TH - 1, fill=lerp_color(TERM_BG, self.accent, 0.45))

    def redraw(self):
        app, c, S = self.app, self.canvas, self.app.S
        c.delete("all")
        w, h = c.winfo_width(), c.winfo_height()
        if w <= 1 or h <= 1:
            w, h = self.d["w"], self.TH if self.d.get("rolled") else self.d["h"]
        bg = self.bg
        c.configure(bg=bg)
        if self.d.get("rolled"):
            self.draw_header(w, h)
            return
        self.hits = []
        view_h = h - self.TH
        max_scroll = max(0, self.content_height() - view_h)
        self.scroll = max(0, min(self.scroll, max_scroll))
        if not self.items:
            hint = ("資料夾是空的" if self.is_portal else
                    "把檔案拖進來\n或按右鍵 →「一鍵整理桌面」")
            c.create_text(w / 2, self.TH + view_h / 2, text=hint, font=app.fm_item,
                          fill=TERM_DIM, justify="center")
        cw, ch, cols, x0, pad = self.layout()
        ic = app.icon_px
        sel_col = lerp_color(bg, self.accent, 0.32)
        hov_col = lerp_color(bg, "#ffffff", 0.09)
        for idx, it in enumerate(self.items):
            r, col = divmod(idx, cols)
            x = x0 + col * cw
            y = self.TH + pad + r * ch - self.scroll
            if y + ch < self.TH or y > h:
                continue
            self.hits.append(((x, y, x + cw, y + ch), it))
            is_sel = it["path"] in self.selected
            if is_sel or it["path"] == self.hover:
                c.create_rectangle(x + 3 * S, y + 2 * S, x + cw - 3 * S, y + ch - 2 * S,
                                   fill=sel_col if is_sel else hov_col,
                                   outline=lerp_color(bg, self.accent, 0.75) if is_sel else "")
            img = app.icons.get(it["path"], it["is_dir"], sel_col if is_sel
                                else (hov_col if it["path"] == self.hover else bg))
            cx = x + cw / 2
            if img is not None:
                c.create_image(cx, y + 6 * S, image=img, anchor="n")
            else:
                ext = "📁" if it["is_dir"] else (os.path.splitext(it["name"])[1][1:5].upper() or "?")
                c.create_rectangle(cx - ic / 2.6, y + 6 * S, cx + ic / 2.6, y + 6 * S + ic,
                                   fill="#1e1e1e", outline="#3a3a3a")
                c.create_text(cx, y + 6 * S + ic / 2, text=ext, font=app.fm_small, fill=TERM_FG)
            lines = self.wrap(display_name(it["name"]), cw - int(8 * S))
            ty = y + 10 * S + ic
            for i, line in enumerate(lines):
                c.create_text(cx, ty + i * app.line_h, text=line, font=app.fm_item, fill=TERM_FG,
                              anchor="n")
        # 標題列最後畫（捲動時內容不要壓到標題）
        self.draw_header(w, h)
        if max_scroll:
            bar_h = max(20 * S, view_h * view_h / (view_h + max_scroll))
            by = self.TH + (view_h - bar_h) * self.scroll / max_scroll
            c.create_rectangle(w - 5 * S, by, w - 2 * S, by + bar_h, fill="#3a3a3a", outline="")

    # ── 命中判斷 ──
    def region(self, x, y):
        w = self.canvas.winfo_width()
        h = self.canvas.winfo_height()
        edge = self.edge_at(x, y, w, h)
        if edge:
            self._edge = edge
            return "resize", None
        if y < self.TH:
            return "title", None
        for (x1, y1, x2, y2), it in self.hits:
            if x1 <= x < x2 and max(y1, self.TH) <= y < y2:
                return "item", it
        return "empty", None

    def edge_at(self, x, y, w, h):
        """像一般視窗一樣：滑鼠靠近左／右／下邊框（或兩個下角）就能拉大小。"""
        S = self.app.S
        band = 6 * S                       # 邊框感應寬度
        corner = 14 * S                    # 角落感應範圍
        rolled = self.d.get("rolled")
        bottom = not rolled and y >= h - band
        left, right = x < band, x >= w - band
        if not rolled and y >= h - corner:
            if x < corner:
                return "bl"
            if x >= w - corner:
                return "br"
        if bottom:
            return "b"
        if left:
            return "l"
        if right:
            return "r"
        return None

    def set_hover(self, path):
        if path != self.hover:
            self.hover = path
            self.redraw()

    def on_motion(self, e):
        reg, it = self.region(e.x, e.y)
        self.set_hover(it["path"] if it else None)
        if reg == "resize":
            cur = {"l": "sb_h_double_arrow", "r": "sb_h_double_arrow", "b": "sb_v_double_arrow",
                   "bl": "size_ne_sw", "br": "size_nw_se"}[self._edge]
        else:
            cur = "fleur" if reg == "title" else ""
        self.canvas.configure(cursor=cur)

    # ── 滑鼠 ──
    def on_press(self, e):
        try:
            self.canvas.focus_force()                       # 讓 Delete／Ctrl+A 等按鍵送到這個柵欄
        except Exception:
            pass
        reg, it = self.region(e.x, e.y)
        self.press = {"reg": reg, "it": it, "x": e.x_root, "y": e.y_root,
                      "wx": self.d["x"], "wy": self.d["y"], "w": self.d["w"], "h": self.d["h"],
                      "dragging": False, "edge": getattr(self, "_edge", None)}
        ctrl, shift = bool(e.state & 0x4), bool(e.state & 0x1)
        if reg == "item":
            path = it["path"]
            if shift and self.anchor:
                rng = self.range_paths(self.anchor, path)
                self.selected = (self.selected | rng) if ctrl else rng
            elif ctrl:
                self.selected ^= {path}                     # 切換這一個
                self.anchor = path
            elif path in self.selected and len(self.selected) > 1:
                self.press["collapse_to"] = path            # 可能要拖整組；放開時沒拖才只留這個
            else:
                self.selected = {path}
                self.anchor = path
            self.redraw()
        elif reg == "empty" and self.selected and not ctrl:
            self.selected = set()
            self.anchor = None
            self.redraw()

    def range_paths(self, a, b):
        order = [i["path"] for i in self.items]
        if a not in order or b not in order:
            return {b}
        i, j = sorted((order.index(a), order.index(b)))
        return set(order[i:j + 1])

    def selected_paths(self):
        """依畫面順序回傳選取的路徑。"""
        return [i["path"] for i in self.items if i["path"] in self.selected]

    def select_all(self):
        self.selected = {i["path"] for i in self.items}
        self.redraw()

    def clear_selection(self):
        if self.selected:
            self.selected = set()
            self.redraw()

    def key_delete(self):
        paths = self.selected_paths()
        if paths:
            self.app.delete_items(self, paths, confirm=False)   # 跟檔案總管一樣：直接送回收筒

    def key_rename(self):
        paths = self.selected_paths()
        if len(paths) == 1:
            self.app.rename_item(self, paths[0])

    def key_open(self):
        paths = self.selected_paths()
        if 0 < len(paths) <= 15:
            for q in paths:
                self.app.open_path(q)

    def on_drag(self, e):
        p = self.press
        if not p:
            return
        dx, dy = e.x_root - p["x"], e.y_root - p["y"]
        S = self.app.S
        if p["reg"] == "title":
            x, y = self.app.snap(self, p["wx"] + dx, p["wy"] + dy)
            self.d["x"], self.d["y"] = x, y
            self.win.geometry("+%d+%d" % (x, y))
        elif p["reg"] == "resize":
            edge, min_w, min_h = p["edge"], int(160 * S), int(110 * S)
            if "r" in edge:
                self.d["w"] = max(min_w, p["w"] + dx)
            if "l" in edge:
                new_w = max(min_w, p["w"] - dx)
                self.d["x"] = p["wx"] + (p["w"] - new_w)        # 右邊不動，往左長
                self.d["w"] = new_w
            if "b" in edge:
                self.d["h"] = max(min_h, p["h"] + dy)
            self.apply_geometry()
        elif p["reg"] == "item":
            if not p["dragging"] and abs(dx) + abs(dy) > 6 * S:
                p["dragging"] = True
                n = len(self.selected) if p["it"]["path"] in self.selected else 1
                self.ghost = self.app.make_ghost(p["it"], self.bg, n)
            if self.ghost:
                self.ghost.geometry("+%d+%d" % (e.x_root + 12, e.y_root + 8))

    def on_release(self, e):
        p, self.press = self.press, None
        if self.ghost:
            self.ghost.destroy()
            self.ghost = None
        if p and p["reg"] == "item" and p["dragging"]:
            paths = self.selected_paths() if p["it"]["path"] in self.selected else [p["it"]["path"]]
            self.app.drop_internal(paths, self, e.x_root, e.y_root)
        elif p and p.get("collapse_to"):
            self.selected = {p["collapse_to"]}             # 點一下（沒拖）→ 只選這一個
            self.anchor = p["collapse_to"]
            self.redraw()
        if p and p["reg"] == "title" and abs(e.x_root - p["x"]) < 4 and abs(e.y_root - p["y"]) < 4 \
                and e.x <= getattr(self, "_arrow_span", (0, 0))[1]:
            self.toggle_roll()                                    # 點小箭頭：收合／展開
        elif p and p["reg"] in ("title", "resize"):
            self.app.save_soon()
        place_above_desktop(self.hwnd, self.app.fence_hwnds())

    def toggle_roll(self):
        self.d["rolled"] = not self.d.get("rolled")
        self.apply_geometry()
        self.app.save_soon()

    def on_double(self, e):
        reg, it = self.region(e.x, e.y)
        if reg == "title":
            x1, x2, _ = getattr(self, "_name_span", (0, 0, 0))
            if e.x <= getattr(self, "_arrow_span", (0, 0))[1]:
                pass                                              # 箭頭已經在單擊時處理
            elif x1 - 4 * self.app.S <= e.x <= x2 + 4 * self.app.S:
                self.start_rename()
            else:
                self.toggle_roll()
        elif reg == "item":
            self.app.open_path(it["path"])

    def start_rename(self):
        """在標題列上直接改名：Enter 確定、Esc 取消、點別的地方也會確定。"""
        if getattr(self, "_editor", None):
            return
        app, S, tk = self.app, self.app.S, self.app.tk
        x1, _, right = self._name_span
        var = tk.StringVar(master=self.win, value=self.name)
        ent = tk.Entry(self.canvas, textvariable=var, font=app.fm_title, relief="flat", bd=0,
                       bg=lerp_color(TERM_BG, "#ffffff", 0.12), fg=TERM_FG,
                       insertbackground=self.accent, selectbackground=self.accent,
                       selectforeground=TERM_BG, highlightthickness=1,
                       highlightcolor=self.accent, highlightbackground=self.accent)
        wid = self.canvas.create_window(x1 - 3 * S, self.TH / 2, window=ent, anchor="w",
                                        width=max(80 * S, right - x1 + 3 * S),
                                        height=self.TH - 8 * S)
        self._editor = (ent, wid)
        done = {"v": False}

        def finish(commit):
            if done["v"]:
                return
            done["v"] = True
            new = var.get().strip()
            self._editor = None
            ent.destroy()
            self.canvas.delete(wid)
            if commit and new and new != self.name:
                app.rename_fence(self, new)
            else:
                self.redraw()

        ent.bind("<Return>", lambda e: finish(True))
        ent.bind("<KP_Enter>", lambda e: finish(True))
        ent.bind("<Escape>", lambda e: finish(False))
        ent.bind("<FocusOut>", lambda e: finish(True))
        self.win.focus_force()
        ent.focus_force()
        ent.select_range(0, "end")
        ent.icursor("end")

    def on_wheel(self, delta):
        if self.d.get("rolled"):
            return
        self.scroll -= int(delta / 120 * self.layout()[1] * 0.6)
        self.redraw()

    # ── 右鍵選單 ──
    def on_menu(self, e):
        reg, it = self.region(e.x, e.y)
        app, tk = self.app, self.app.tk
        m = tk.Menu(self.win, tearoff=0)
        if reg == "item":
            if it["path"] not in self.selected:
                self.selected = {it["path"]}
                self.anchor = it["path"]
                self.redraw()
            paths = self.selected_paths()
            path = paths[0] if len(paths) == 1 else it["path"]
            n = len(paths)
            many = "（%d 個）" % n if n > 1 else ""
            m.add_command(label="開啟" + many, command=lambda: [app.open_path(q) for q in paths],
                          state="normal" if n <= 15 else "disabled")
            if n == 1:
                m.add_command(label="開啟檔案位置", command=lambda: app.reveal(path))
            m.add_separator()
            m.add_command(label="放回桌面" + many, command=lambda: app.move_paths(paths, None))
            sub = tk.Menu(m, tearoff=0)
            for f in app.fences:
                if f is not self:
                    sub.add_command(label=f.name, command=lambda f=f: app.move_paths(paths, f))
            m.add_cascade(label="移到柵欄" + many, menu=sub,
                          state="normal" if len(app.fences) > 1 else "disabled")
            if n == 1:
                m.add_command(label="重新命名…", command=lambda: app.rename_item(self, path))
            m.add_command(label="刪除（送資源回收筒）" + many,
                          command=lambda: app.delete_items(self, paths))
            m.add_separator()
            m.add_command(label="全選", command=self.select_all)
        else:
            if self.items and not self.d.get("rolled"):
                m.add_command(label="全選", command=self.select_all)
            m.add_command(label="收合" if not self.d.get("rolled") else "展開",
                          command=self.toggle_roll)
            m.add_command(label="重新命名柵欄（或雙擊名稱）", command=self.start_rename)
            colors = tk.Menu(m, tearoff=0)
            for label, col in PALETTE:
                colors.add_command(label=label, command=lambda col=col: app.set_color(self, col))
            m.add_cascade(label="強調色", menu=colors)
            op = tk.Menu(m, tearoff=0)
            cur = int(round(app.cfg["opacity"] * 100))
            for v in (100, 95, 90, 85, 80, 70, 60, 50):
                op.add_command(label=("● " if abs(cur - v) < 3 else "　") + "%d%%" % v,
                               command=lambda v=v: app.set_opacity(v / 100.0))
            op.add_separator()
            op.add_command(label="更多設定…", command=app.open_settings)
            m.add_cascade(label="透明度", menu=op)
            sort = tk.Menu(m, tearoff=0)
            for key, label in (("name", "名稱"), ("type", "類型"), ("mtime", "修改時間（新→舊）")):
                sort.add_command(label=("● " if self.d.get("sort", "name") == key else "　") + label,
                                 command=lambda key=key: app.set_sort(self, key))
            m.add_cascade(label="排序方式", menu=sort)
            m.add_command(label="在檔案總管開啟", command=lambda: app.open_path(self.folder))
            if not self.is_portal and not app.recycle_bin_fence():
                m.add_command(label="把資源回收筒放進這裡",
                              command=lambda: app.put_recycle_bin(self))
            if not self.is_portal:
                m.add_command(label="全部放回桌面", command=lambda: app.empty_fence(self))
            m.add_command(label="刪除這個柵欄…", command=lambda: app.delete_fence(self))
            m.add_separator()
            m.add_command(label="新增柵欄…", command=app.new_fence)
            m.add_command(label="新增資料夾入口（Portal）…", command=app.new_portal)
            m.add_separator()
            m.add_command(label="一鍵整理桌面", command=app.organize)
            m.add_command(label="復原上次整理", command=app.undo_last,
                          state="normal" if app.history else "disabled")
            m.add_command(label="隱藏／顯示桌面圖示", command=toggle_desktop_icons)
            m.add_separator()
            m.add_command(label="設定…", command=app.open_settings)
            m.add_command(label=("✓ " if app.autostart_enabled() else "　") + "開機自動啟動",
                          command=app.toggle_autostart)
            m.add_command(label="編輯設定檔（分類規則）", command=app.edit_config)
            m.add_command(label="結束 DeskFence", command=app.quit)
        try:
            m.tk_popup(e.x_root, e.y_root)
        finally:
            m.grab_release()


# ───────────────────────── 系統匣（Tray） ─────────────────────────

if IS_WIN:
    class NOTIFYICONDATAW(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("hWnd", H), ("uID", wintypes.UINT),
                    ("uFlags", wintypes.UINT), ("uCallbackMessage", wintypes.UINT),
                    ("hIcon", H), ("szTip", wintypes.WCHAR * 128), ("dwState", wintypes.DWORD),
                    ("dwStateMask", wintypes.DWORD), ("szInfo", wintypes.WCHAR * 256),
                    ("uVersion", wintypes.UINT), ("szInfoTitle", wintypes.WCHAR * 64),
                    ("dwInfoFlags", wintypes.DWORD), ("guidItem", GUID), ("hBalloonIcon", H)]

    class WNDCLASSW(ctypes.Structure):
        _fields_ = [("style", wintypes.UINT), ("lpfnWndProc", WNDPROC),
                    ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
                    ("hInstance", H), ("hIcon", H), ("hCursor", H), ("hbrBackground", H),
                    ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR)]

    _sig(shell32.Shell_NotifyIconW, wintypes.BOOL, wintypes.DWORD, ctypes.c_void_p)
    _sig(shell32.ExtractIconExW, wintypes.UINT, wintypes.LPCWSTR, ctypes.c_int,
         ctypes.POINTER(H), ctypes.POINTER(H), wintypes.UINT)
    _sig(user32.RegisterClassW, wintypes.WORD, ctypes.c_void_p)
    _sig(user32.CreateWindowExW, H, wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR,
         wintypes.DWORD, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, H, H, H,
         ctypes.c_void_p)
    _sig(user32.DestroyWindow, wintypes.BOOL, H)
    _sig(user32.DefWindowProcW, LRESULT, H, wintypes.UINT, ctypes.c_size_t, ctypes.c_ssize_t)
    _sig(user32.RegisterWindowMessageW, wintypes.UINT, wintypes.LPCWSTR)
    _sig(user32.LoadIconW, H, H, ctypes.c_void_p)
    _sig(user32.LoadImageW, H, H, wintypes.LPCWSTR, wintypes.UINT, ctypes.c_int, ctypes.c_int,
         wintypes.UINT)
    _sig(user32.SetForegroundWindow, wintypes.BOOL, H)
    _sig(user32.GetCursorPos, wintypes.BOOL, ctypes.c_void_p)
    _sig(kernel32.GetModuleHandleW, H, wintypes.LPCWSTR)


def resource_path(name):
    base = getattr(sys, "_MEIPASS", None) or os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base, name)


class Tray:
    """右下角通知區域的圖示：右鍵選單、雙擊顯示柵欄。純 ctypes，不需要額外套件。"""
    WM_TRAY = 0x8000 + 1                       # WM_APP + 1
    NIM_ADD, NIM_DELETE = 0, 2
    NIF_MESSAGE, NIF_ICON, NIF_TIP = 1, 2, 4

    def __init__(self, app):
        self.app = app
        self.hwnd = None
        if not IS_WIN:
            return
        try:
            self._create()
        except Exception as e:
            print("系統匣初始化失敗：", e)
            self.hwnd = None

    def _load_icon(self):
        ico = resource_path("deskfence.ico")
        if os.path.exists(ico):
            h = user32.LoadImageW(None, ico, 1, 0, 0, 0x10 | 0x40)   # IMAGE_ICON, LOADFROMFILE|DEFAULTSIZE
            if h:
                return h
        if getattr(sys, "frozen", False):
            small = H()
            if shell32.ExtractIconExW(sys.executable, 0, None, ctypes.byref(small), 1) and small:
                return small
        return user32.LoadIconW(None, ctypes.c_void_p(32512))       # IDI_APPLICATION

    def _create(self):
        self.taskbar_created = user32.RegisterWindowMessageW("TaskbarCreated")

        def proc(hwnd, msg, wp, lp):
            if msg == self.WM_TRAY:
                ev = lp & 0xFFFF
                # 注意：這裡是 Windows 回呼，不能直接呼叫 tkinter（會讓 Python 當掉），
                # 一律丟進佇列，由 tk 主迴圈去執行。
                if ev == 0x0205:                                     # WM_RBUTTONUP
                    self.app.later(self.show_menu)
                elif ev == 0x0202:                                   # WM_LBUTTONUP
                    self.app.later(self.app.open_settings)
                return 0
            if msg and msg == self.taskbar_created:                  # explorer 重開，要重新加圖示
                self.app.later(self.add)
                return 0
            return user32.DefWindowProcW(hwnd, msg, wp, lp)

        self._proc = WNDPROC(proc)                                   # 要留參考，不然會被回收
        hinst = kernel32.GetModuleHandleW(None)
        wc = WNDCLASSW()
        wc.lpfnWndProc = self._proc
        wc.hInstance = hinst
        wc.lpszClassName = "DeskFenceTray"
        user32.RegisterClassW(ctypes.byref(wc))
        # 一般的隱藏視窗（不是 message-only），才收得到 TaskbarCreated 廣播
        self.hwnd = user32.CreateWindowExW(0, "DeskFenceTray", APP, 0, 0, 0, 0, 0,
                                           None, None, hinst, None)
        if not self.hwnd:
            raise OSError("CreateWindowEx 失敗")
        self.hicon = self._load_icon()
        self.add()

    def _nid(self):
        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = self.hwnd
        nid.uID = 1
        nid.uFlags = self.NIF_MESSAGE | self.NIF_ICON | self.NIF_TIP
        nid.uCallbackMessage = self.WM_TRAY
        nid.hIcon = self.hicon
        nid.szTip = "DeskFence 桌面柵欄"
        return nid

    def add(self):
        if self.hwnd:
            shell32.Shell_NotifyIconW(self.NIM_ADD, ctypes.byref(self._nid()))

    def remove(self):
        if self.hwnd:
            shell32.Shell_NotifyIconW(self.NIM_DELETE, ctypes.byref(self._nid()))
            user32.DestroyWindow(self.hwnd)
            self.hwnd = None

    def show_menu(self):
        app, tk = self.app, self.app.tk
        m = tk.Menu(app.root, tearoff=0)
        m.add_command(label="設定…", command=app.open_settings)
        m.add_command(label="顯示所有柵欄", command=app.show_all)
        m.add_command(label="新增柵欄…", command=app.new_fence)
        m.add_command(label="新增資料夾入口（Portal）…", command=app.new_portal)
        m.add_separator()
        m.add_command(label="一鍵整理桌面", command=app.organize)
        m.add_command(label="復原上次整理", command=app.undo_last,
                      state="normal" if app.history else "disabled")
        m.add_command(label="隱藏／顯示桌面圖示", command=toggle_desktop_icons)
        m.add_separator()
        self._auto = tk.BooleanVar(master=app.root, value=app.autostart_enabled())
        m.add_checkbutton(label="開機自動啟動", variable=self._auto,
                          command=lambda: app.set_autostart(self._auto.get()))
        m.add_command(label="編輯設定檔（分類規則）", command=app.edit_config)
        m.add_command(label="開啟柵欄存放資料夾",
                      command=lambda: app.open_path(app.cfg["storage_root"]))
        m.add_separator()
        m.add_command(label="結束 DeskFence", command=app.quit)
        pt = wintypes.POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        user32.SetForegroundWindow(self.hwnd)   # 不然點選單外面時選單不會消失
        try:
            m.tk_popup(pt.x, pt.y)
        finally:
            m.grab_release()


# ───────────────────────── 主程式 ─────────────────────────

class App:
    def __init__(self):
        import tkinter as tk
        import tkinter.font as tkfont
        from tkinter import messagebox, simpledialog, filedialog
        self.tk, self.mb, self.sd, self.fd = tk, messagebox, simpledialog, filedialog

        self.cfg = dict(DEFAULTS)
        self.cfg.update(load_json(CONFIG_PATH, {}))
        self.history = load_json(HISTORY_PATH, [])
        self.desktop = desktop_folder()
        self.public_desktop = public_desktop_folder()

        root = self.root = tk.Tk()
        root.withdraw()
        root.title(APP)
        self.S = float(self.cfg["scale"] or max(1.0, root.winfo_fpixels("1i") / 96.0))
        fams = set(tkfont.families(root))
        # 字型：優先用思源黑體（Google 版叫 Noto Sans TC）；等寬英文字型沒有中文字，
        # 中文會被 tk 退回新細明體，所以柵欄也直接用思源黑體。設定檔的 "font" 可以指定別的。
        prefer = ([self.cfg["font"]] if self.cfg.get("font") else []) + [
            "Noto Sans TC", "Source Han Sans TC", "思源黑體", "Source Han Sans",
            "Noto Sans CJK TC", "Microsoft JhengHei UI", "Microsoft JhengHei", "Segoe UI", "Arial"]
        fam = next((f for f in prefer if f in fams), "TkDefaultFont")
        self.font_family = fam
        S = self.S
        self.f_title = tkfont.Font(root=root, family=fam, size=-int(15 * S), weight="bold")
        self.f_item = tkfont.Font(root=root, family=fam, size=-int(14 * S))
        self.f_small = tkfont.Font(root=root, family=fam, size=-int(13 * S))
        root.option_add("*Menu.font", (fam, -int(15 * S)))
        root.option_add("*Font", (fam, -int(14 * S)))           # 對話框、按鈕也一起換
        self.fm_title = tkfont.Font(root=root, family=fam, size=-int(14 * S), weight="bold")
        self.fm_item = tkfont.Font(root=root, family=fam, size=-int(13 * S))
        self.fm_small = tkfont.Font(root=root, family=fam, size=-int(12 * S))
        self.line_h = self.fm_item.metrics("linespace")
        # 舊版配色（彩色底／彩色強調色）→ 灰階，透明度 70%
        if self.cfg.get("theme_version", 0) < THEME_VERSION:
            for d in self.cfg["fences"]:
                d["color"] = PALETTE[0][1]
            self.cfg["opacity"] = DEFAULTS["opacity"]
            self.cfg["theme_version"] = THEME_VERSION
            self._migrated = True
        self.icon_px = int(self.cfg["icon_size"] * S)
        self.icons = IconCache(tk, self.icon_px)

        self.fences = []
        if not self.cfg["fences"]:
            self.cfg["fences"].append(self.new_fence_data("我的柵欄", 0))
        for d in self.cfg["fences"]:
            self.fences.append(Fence(self, d))

        root.bind_all("<MouseWheel>", self.on_wheel)
        self._pending = collections.deque()
        self.settings_win = None
        root.after(50, self.pump)
        self.tray = Tray(self)
        self.fix_autostart_path()
        self.all_hidden = False
        self._we_hid_icons = False
        self.dbl = DesktopDoubleClick(lambda: self.later(self.on_desktop_double))
        self._save_job = None
        if getattr(self, "_migrated", False):
            self.save_soon()
        root.after(1500, self.poll)
        root.after(800, self.keep_on_desktop)

    # ── 設定 ──
    def save_soon(self):
        if self._save_job:
            self.root.after_cancel(self._save_job)
        self._save_job = self.root.after(400, self.save_now)

    def save_now(self):
        self._save_job = None
        self.cfg["fences"] = [f.d for f in self.fences]
        try:
            save_json(CONFIG_PATH, self.cfg)
        except OSError as e:
            print("儲存設定失敗：", e)

    def new_fence_data(self, name, index, ftype="folder", path=None):
        S = self.S
        w, h = int(340 * S), int(250 * S)
        l, t, r, b = work_area()
        cols = max(1, (r - l - 40) // (w + 20))
        col, row = index % cols, index // cols
        d = {"id": uuid.uuid4().hex[:8], "name": name, "type": ftype,
             "x": l + 24 + col * (w + 20), "y": t + 24 + row * (h + 20), "w": w, "h": h,
             "color": PALETTE[0][1], "sort": "name"}
        if path:
            d["path"] = path
        return d

    def add_fence(self, name, ftype="folder", path=None):
        d = self.new_fence_data(name, len(self.fences), ftype, path)
        f = Fence(self, d)
        self.fences.append(f)
        self.save_soon()
        return f

    def find_fence(self, name):
        for f in self.fences:
            if not f.is_portal and sanitize_name(f.name).lower() == sanitize_name(name).lower():
                return f
        return None

    def fence_hwnds(self):
        return [f.hwnd for f in getattr(self, "fences", []) if f.hwnd]

    # ── 定時工作 ──
    def poll(self):
        for f in self.fences:
            f.refresh()
        self.check_recycle_bin()
        self.root.after(1500, self.poll)

    def keep_on_desktop(self):
        """Win+D、點桌面之後，確保柵欄還在、而且在桌面上面。"""
        if IS_WIN and not self.all_hidden:
            desk = foreground_is_desktop()
            for f in self.fences:
                if not f.hwnd:
                    continue
                if user32.IsIconic(f.hwnd) or not user32.IsWindowVisible(f.hwnd):
                    user32.ShowWindow(f.hwnd, 4)                 # SW_SHOWNOACTIVATE
                    desk = True
                if desk:
                    place_above_desktop(f.hwnd, self.fence_hwnds())
        self.watch_explorer()
        self.root.after(800, self.keep_on_desktop)

    def watch_explorer(self):
        """檔案總管（桌面＋工作列）消失超過 10 秒就幫忙重新啟動，免得畫面一片黑。"""
        if not IS_WIN or not self.cfg.get("explorer_watchdog", True):
            return
        now = time.time()
        if explorer_running():
            self._explorer_gone = None
            return
        if not getattr(self, "_explorer_gone", None):
            self._explorer_gone = now
            self._explorer_kick = 0
        elif now - self._explorer_gone > 10 and now - self._explorer_kick > 20:
            self._explorer_kick = now
            try:
                start_explorer()
            except OSError:
                pass

    def on_wheel(self, e):
        w = self.root.winfo_containing(e.x_root, e.y_root)
        for f in self.fences:
            if w is f.canvas:
                f.on_wheel(e.delta)

    # ── 吸附 ──
    def snap(self, fence, x, y):
        s = self.cfg["snap"] * self.S
        w = fence.d["w"]
        h = fence.TH if fence.d.get("rolled") else fence.d["h"]
        l, t, r, b = work_area()
        xs = [(l, 0), (r, w)]
        ys = [(t, 0), (b, h)]
        for f in self.fences:
            if f is fence:
                continue
            fx, fy, fw = f.d["x"], f.d["y"], f.d["w"]
            fh = f.TH if f.d.get("rolled") else f.d["h"]
            xs += [(fx + fw + 8, 0), (fx - 8, w), (fx, 0), (fx + fw, w)]
            ys += [(fy + fh + 8, 0), (fy - 8, h), (fy, 0), (fy + fh, h)]
        for edge, off in xs:
            if abs(x + off - edge) < s:
                x = edge - off
                break
        for edge, off in ys:
            if abs(y + off - edge) < s:
                y = edge - off
                break
        return int(x), int(y)

    # ── 檔案操作 ──
    def protected(self):
        return [self.cfg["storage_root"]] + [f.folder for f in self.fences]

    def move_paths(self, paths, target):
        """target 為 None 時放回桌面。"""
        dest = self.desktop if target is None else target.folder
        errors, need_admin, reserved = [], [], set()
        if target is None:
            for p in [p for p in paths if os.path.basename(p) == RECYCLE_LNK]:
                paths = [q for q in paths if q != p]
                try:
                    os.remove(p)
                except OSError as e:
                    errors.append("%s：%s" % (RECYCLE_LNK, e))
            self.check_recycle_bin()
        for p in paths:
            try:
                move_into(p, dest, self.protected())
            except PermissionError:                       # 例如公用桌面的捷徑
                need_admin.append((p, self.reserve_dest(dest, os.path.basename(p), reserved)))
            except (OSError, shutil.Error) as e:
                errors.append("%s：%s" % (os.path.basename(p), e))
        if need_admin:
            errors += self.move_many(need_admin)[1]
        for f in self.fences:
            f.refresh()
        if errors:
            self.mb.showwarning(APP, "有些項目沒有移動：\n\n" + "\n".join(errors[:15]))

    def drop_internal(self, paths, source, x, y):
        target = None
        for f in self.fences:
            fx, fy = f.win.winfo_rootx(), f.win.winfo_rooty()
            if fx <= x < fx + f.win.winfo_width() and fy <= y < fy + f.win.winfo_height():
                target = f
                break
        if target is source:
            return
        self.move_paths(paths, target)

    def make_ghost(self, item, bg, count=1):
        g = self.tk.Toplevel(self.root)
        g.overrideredirect(True)
        g.attributes("-topmost", True)
        g.attributes("-alpha", 0.85)
        text = display_name(item["name"]) if count <= 1 else "%d 個項目" % count
        lbl = self.tk.Label(g, text="  " + text + "  ", bg=bg,
                            fg=TERM_FG, font=self.fm_item, padx=6, pady=4)
        img = self.icons.get(item["path"], item["is_dir"], bg)
        if img is not None:
            lbl.configure(image=img, compound="left")
        lbl.pack()
        return g

    def open_path(self, path):
        try:
            os.startfile(path)
        except (OSError, AttributeError) as e:
            self.mb.showwarning(APP, "打不開：%s" % e)

    def reveal(self, path):
        subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])

    def rename_item(self, fence, path):
        old = os.path.basename(path)
        new = self.sd.askstring(APP, "新名稱：", initialvalue=old, parent=fence.win)
        if not new or new == old:
            return
        if any(c in INVALID_CHARS for c in new):
            self.mb.showwarning(APP, "名稱不能包含 %s" % INVALID_CHARS)
            return
        dst = os.path.join(os.path.dirname(path), new)
        if os.path.lexists(dst):
            self.mb.showwarning(APP, "已經有同名的項目了")
            return
        try:
            os.rename(path, dst)
        except OSError as e:
            self.mb.showwarning(APP, "重新命名失敗：%s" % e)
        fence.refresh()

    # ── 資源回收筒 ──
    def recycle_bin_fence(self):
        for f in self.fences:
            if os.path.exists(os.path.join(f.folder, RECYCLE_LNK)):
                return f
        return None

    def put_recycle_bin(self, fence, quiet=False):
        if self.recycle_bin_fence():
            if not quiet:
                self.mb.showinfo(APP, "資源回收筒已經在「%s」裡了" % self.recycle_bin_fence().name)
            return
        try:
            make_recycle_shortcut(fence.folder)
            before = desktop_item_count()
            set_desktop_recycle_bin_visible(False)
            self.cfg["recycle_bin_in_fence"] = True
            self.save_soon()
            self.root.after(1200, lambda: self.ensure_desktop_updated(before, -1))
        except (OSError, subprocess.SubprocessError) as e:
            if not quiet:
                self.mb.showwarning(APP, "沒辦法放進柵欄：%s" % e)
        fence.refresh(force=True)

    def ensure_desktop_updated(self, before, delta):
        """有些 Windows 版本改了桌面圖示設定後，要重新啟動檔案總管才會生效。"""
        if before is None or desktop_item_count() != before:
            return
        if self.mb.askyesno(APP, "桌面上的資源回收筒要重新啟動「檔案總管」才會%s。\n\n"
                                 "要現在重新啟動嗎？（工作列會閃一下，開著的資料夾視窗會關掉）"
                            % ("消失" if delta < 0 else "出現")):
            restart_explorer()

    def check_recycle_bin(self):
        """回收筒捷徑被拿掉（刪除、放回桌面）時，把桌面上原本的回收筒顯示回來。"""
        if self.cfg.get("recycle_bin_in_fence") and not self.recycle_bin_fence():
            self.cfg["recycle_bin_in_fence"] = False
            try:
                before = desktop_item_count()
                set_desktop_recycle_bin_visible(True)
                self.root.after(1200, lambda: self.ensure_desktop_updated(before, +1))
            except OSError:
                pass
            self.save_soon()

    def delete_item(self, fence, path):
        self.delete_items(fence, [path])

    def delete_items(self, fence, paths, confirm=True):
        if not paths:
            return
        what = ("「%s」" % os.path.basename(paths[0])) if len(paths) == 1 else "這 %d 個項目" % len(paths)
        if confirm and not self.mb.askyesno(APP, "把%s送到資源回收筒？" % what):
            return
        try:
            recycle(paths)
        except OSError as e:
            self.mb.showwarning(APP, str(e))
        fence.refresh()

    # ── 柵欄管理 ──
    def ask_name(self, title, initial=""):
        name = self.sd.askstring(APP, title, initialvalue=initial, parent=self.fences[0].win
                                 if self.fences else self.root)
        return name.strip() if name and name.strip() else None

    def new_fence(self):
        name = self.ask_name("新柵欄的名稱：", "新柵欄")
        if not name:
            return
        if self.find_fence(name):
            self.mb.showwarning(APP, "已經有叫「%s」的柵欄了" % name)
            return
        f = self.add_fence(name)
        os.makedirs(f.folder, exist_ok=True)

    def new_portal(self):
        path = self.fd.askdirectory(title="選一個要顯示的資料夾")
        if not path:
            return
        path = os.path.normpath(path)
        self.add_fence(os.path.basename(path) or path, "portal", path)

    def rename_fence(self, fence, name=None):
        if name is None:
            name = self.ask_name("柵欄的新名稱：", fence.name)
        if not name or name == fence.name:
            return
        if not fence.is_portal:
            other = self.find_fence(name)
            if other and other is not fence:
                self.mb.showwarning(APP, "已經有叫「%s」的柵欄了" % name)
                return
            old_dir = fence.folder
            new_dir = os.path.join(self.cfg["storage_root"], sanitize_name(name))
            if os.path.normcase(old_dir) != os.path.normcase(new_dir):
                if os.path.exists(new_dir) and os.listdir(new_dir):
                    self.mb.showwarning(APP, "存放資料夾「%s」已經有東西，換個名字吧" % new_dir)
                    return
                try:
                    if os.path.exists(new_dir):
                        os.rmdir(new_dir)
                    if os.path.exists(old_dir):
                        os.rename(old_dir, new_dir)
                except OSError as e:
                    self.mb.showwarning(APP, "改名失敗（可能有檔案正在使用）：%s" % e)
                    return
        fence.d["name"] = name
        fence.refresh(force=True)
        self.save_soon()

    def set_color(self, fence, col):
        fence.d["color"] = col
        fence.redraw()
        self.save_soon()

    def set_sort(self, fence, key):
        fence.d["sort"] = key
        fence.refresh(force=True)
        self.save_soon()

    def empty_fence(self, fence):
        items = fence.scan()
        if not items:
            return
        if self.mb.askyesno(APP, "把「%s」裡的 %d 個項目全部放回桌面？" % (fence.name, len(items))):
            self.move_paths([i["path"] for i in items], None)

    def delete_fence(self, fence):
        if len(self.fences) <= 1:
            self.mb.showinfo(APP, "至少要留一個柵欄（右鍵選單要靠它叫出來）。")
            return
        if fence.is_portal:
            if not self.mb.askyesno(APP, "移除這個入口？（資料夾本身不會動）"):
                return
        else:
            items = fence.scan()
            msg = "刪除柵欄「%s」？" % fence.name
            if items:
                msg += "\n裡面的 %d 個項目會先放回桌面。" % len(items)
            if not self.mb.askyesno(APP, msg):
                return
            if items:
                self.move_paths([i["path"] for i in items], None)
                if fence.scan():
                    self.mb.showwarning(APP, "還有項目沒搬走，柵欄先保留。")
                    return
            try:
                os.rmdir(fence.folder)                     # 只刪空資料夾
            except OSError:
                pass
        self.fences.remove(fence)
        fence.win.destroy()
        self.save_soon()

    # ── 搬移（含公用桌面需要管理員權限的情況） ──
    @staticmethod
    def reserve_dest(folder, name, reserved):
        """跟 unique_dest 一樣，但也避開這一批裡已經預定的名稱。"""
        cand = unique_dest(folder, name)
        base, ext = os.path.splitext(name)
        if os.path.isdir(os.path.join(folder, name)) or not base:
            base, ext = name, ""
        i = 2
        while os.path.normcase(cand) in reserved or os.path.lexists(cand):
            cand = os.path.join(folder, "%s (%d)%s" % (base, i, ext))
            i += 1
        reserved.add(os.path.normcase(cand))
        return cand

    def move_many(self, pairs):
        """pairs = [(src, dst)]。一般權限搬不動的（公用桌面），整批用一次 UAC 搬。
        回傳 (成功的 [[src, dst]], 錯誤訊息)。"""
        done, errors, need_admin = [], [], []
        for src, dst in pairs:
            try:
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                move_file(src, dst)
                done.append([src, dst])
            except PermissionError:
                need_admin.append((src, dst))
            except (OSError, shutil.Error) as e:
                errors.append("%s：%s" % (os.path.basename(src), e))
        if need_admin:
            ran = elevated_move(need_admin)
            for src, dst in need_admin:
                if not os.path.lexists(src) and os.path.lexists(dst):
                    done.append([src, dst])
                else:
                    errors.append("%s：%s" % (os.path.basename(src),
                                             "需要系統管理員權限（已取消）" if not ran
                                             else "沒有權限或檔案正在使用中"))
        return done, errors

    def desktops(self):
        out = [self.desktop]
        if self.public_desktop and os.path.isdir(self.public_desktop) and \
                os.path.normcase(self.public_desktop) != os.path.normcase(self.desktop):
            out.append(self.public_desktop)
        return out

    # ── 一鍵整理 ──
    def organize(self):
        """一鍵把桌面（自己的＋公用的）所有圖示依規則分進柵欄，不符合規則的放「其他」。"""
        plan = []
        prot = self.protected()
        fallback = self.cfg.get("fallback_fence") or ""
        for folder in self.desktops():
            try:
                entries = list(os.scandir(folder))
            except OSError:
                continue
            for e in entries:
                try:
                    if is_hidden(e) or any(is_inside(p, e.path) for p in prot):
                        continue
                    fence = classify(e.name, e.is_dir(), self.cfg["rules"]) or fallback
                except OSError:
                    continue
                if fence:
                    plan.append((e.path, fence))
        rb_target = None
        if IS_WIN and not self.recycle_bin_fence():
            name = next((r["fence"] for r in self.cfg["rules"]
                         if ".lnk" in [e.lower() for e in r.get("ext", [])]), None)
            if name:
                rb_target = self.find_fence(name) or self.add_fence(name)
        if not plan and not rb_target:
            self.mb.showinfo(APP, "桌面上已經沒有要整理的圖示了 👍")
            return
        if plan:
            self.run_plan(plan)
        if rb_target:
            self.put_recycle_bin(rb_target, quiet=True)

    def run_plan(self, plan):
        pairs, reserved = [], set()
        for path, fence_name in plan:
            f = self.find_fence(fence_name) or self.add_fence(fence_name)
            pairs.append((path, self.reserve_dest(f.folder, os.path.basename(path), reserved)))
        batch, errors = self.move_many(pairs)
        if batch:
            self.history.append({"time": time.strftime("%Y-%m-%d %H:%M"), "moves": batch})
            self.history = self.history[-20:]
            save_json(HISTORY_PATH, self.history)
        for f in self.fences:
            f.refresh()
        if errors:
            self.mb.showwarning(APP, "整理好 %d 個，有些項目沒有移動：\n\n" % len(batch)
                                + "\n".join(errors[:15]))

    def undo_last(self):
        if not self.history:
            return
        batch = self.history[-1]
        if not self.mb.askyesno(APP, "復原 %s 的整理（%d 個項目搬回原位）？"
                                % (batch["time"], len(batch["moves"]))):
            return
        pairs, reserved = [], set()
        for src, dst in reversed(batch["moves"]):
            if not os.path.lexists(dst):
                continue                                  # 已經被搬走或刪掉，跳過
            target = src if not os.path.lexists(src) and os.path.normcase(src) not in reserved \
                else self.reserve_dest(os.path.dirname(src), os.path.basename(src), reserved)
            reserved.add(os.path.normcase(target))
            pairs.append((dst, target))
        _, errors = self.move_many(pairs)
        self.history.pop()
        save_json(HISTORY_PATH, self.history)
        for f in self.fences:
            f.refresh()
        if errors:
            self.mb.showwarning(APP, "有些項目沒有搬回去：\n\n" + "\n".join(errors[:15]))

    # ── 其他 ──
    def startup_command(self):
        if getattr(sys, "frozen", False):
            return '"%s"' % sys.executable
        exe = sys.executable
        pyw = os.path.join(os.path.dirname(exe), "pythonw.exe")
        return '"%s" "%s"' % (pyw if os.path.exists(pyw) else exe, os.path.abspath(__file__))

    def autostart_enabled(self):
        if not IS_WIN:
            return False
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                r"Software\Microsoft\Windows\CurrentVersion\Run") as k:
                winreg.QueryValueEx(k, APP)
                return True
        except OSError:
            return False

    RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"

    def set_autostart(self, on):
        if not IS_WIN:
            return
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, self.RUN_KEY, 0,
                                winreg.KEY_SET_VALUE) as k:
                if on:
                    winreg.SetValueEx(k, APP, 0, winreg.REG_SZ, self.startup_command())
                elif self.autostart_enabled():
                    winreg.DeleteValue(k, APP)
        except OSError as e:
            self.mb.showwarning(APP, "設定開機自動啟動失敗：%s" % e)

    def toggle_autostart(self):
        self.set_autostart(not self.autostart_enabled())

    def fix_autostart_path(self):
        """exe 被搬到別的地方後，開機啟動的路徑跟著更新。"""
        if not IS_WIN or not self.autostart_enabled():
            return
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, self.RUN_KEY) as k:
                cur = winreg.QueryValueEx(k, APP)[0]
            if cur != self.startup_command():
                self.set_autostart(True)
        except OSError:
            pass

    # ── 從 Windows 回呼排進來的工作 ──
    def later(self, fn):
        """可以在 WNDPROC 裡安全呼叫：只放進佇列，不碰 tkinter。"""
        self._pending.append(fn)

    def pump(self):
        while self._pending:
            fn = self._pending.popleft()
            try:
                fn()
            except Exception as e:
                print("執行失敗：", e)
        self.root.after(50, self.pump)

    def set_opacity(self, v):
        v = max(0.3, min(1.0, float(v)))
        self.cfg["opacity"] = v
        for f in self.fences:
            try:
                f.win.attributes("-alpha", v)
            except Exception:
                pass
        if self.settings_win is not None and self.settings_win.winfo_exists():
            var = getattr(self, "_op_var", None)
            if var is not None and var.get() != int(round(v * 100)):
                var.set(int(round(v * 100)))
        self.save_soon()

    # ── 設定視窗 ──
    def open_settings(self):
        tk = self.tk
        if self.settings_win is not None and self.settings_win.winfo_exists():
            self.settings_win.deiconify()
            self.settings_win.lift()
            self.settings_win.focus_force()
            return
        S = self.S
        w = self.settings_win = tk.Toplevel(self.root)
        w.title("DeskFence 設定")
        w.resizable(False, False)
        w.attributes("-topmost", True)
        ico = resource_path("deskfence.ico")
        if os.path.exists(ico):
            try:
                w.iconbitmap(ico)
            except Exception:
                pass
        pad = int(14 * S)
        body = tk.Frame(w, padx=pad, pady=pad)
        body.pack(fill="both", expand=True)

        def section(text):
            tk.Label(body, text=text, font=self.f_title, anchor="w").pack(
                fill="x", pady=(int(8 * S), int(4 * S)))

        section("一般")
        auto = tk.BooleanVar(master=w, value=self.autostart_enabled())

        def on_auto():
            self.set_autostart(auto.get())
            auto.set(self.autostart_enabled())                       # 寫入失敗就跳回原狀
        tk.Checkbutton(body, text="開機時自動啟動 DeskFence", variable=auto, command=on_auto,
                       font=self.f_item, anchor="w").pack(fill="x")
        dbl = tk.BooleanVar(master=w, value=self.cfg.get("dblclick_hide", True))

        def on_dbl():
            self.cfg["dblclick_hide"] = dbl.get()
            self.save_soon()
        tk.Checkbutton(body, text="在桌面空白處點兩下：隱藏／顯示所有圖示", variable=dbl,
                       command=on_dbl, font=self.f_item, anchor="w").pack(fill="x")

        section("外觀")
        row = tk.Frame(body)
        row.pack(fill="x")
        tk.Label(row, text="柵欄不透明度", font=self.f_item).pack(side="left")
        op = tk.IntVar(master=w, value=int(round(self.cfg["opacity"] * 100)))
        self._op_var = op

        def on_op(_=None):
            self.set_opacity(op.get() / 100.0)
        tk.Scale(row, from_=30, to=100, orient="horizontal", variable=op, command=on_op,
                 length=int(220 * S), font=self.f_small, showvalue=True).pack(side="left",
                                                                             padx=int(8 * S))
        row2 = tk.Frame(body)
        row2.pack(fill="x", pady=(int(6 * S), 0))
        tk.Button(row2, text="一鍵整理桌面", font=self.f_item,
                  command=self.organize).pack(side="left")
        tk.Button(row2, text="隱藏／顯示桌面圖示", font=self.f_item,
                  command=toggle_desktop_icons).pack(side="left", padx=int(8 * S))

        section("檔案")
        tk.Label(body, text="柵欄存放位置：", font=self.f_small, anchor="w").pack(fill="x")
        tk.Label(body, text=self.cfg["storage_root"], font=self.f_small, anchor="w",
                 fg="#555").pack(fill="x")
        btns = tk.Frame(body)
        btns.pack(fill="x", pady=(int(6 * S), 0))
        tk.Button(btns, text="開啟存放資料夾", font=self.f_item,
                  command=lambda: self.open_path(self.cfg["storage_root"])).pack(side="left")
        tk.Button(btns, text="編輯分類規則…", font=self.f_item,
                  command=self.edit_config).pack(side="left", padx=int(8 * S))

        bottom = tk.Frame(w, padx=pad, pady=int(10 * S))
        bottom.pack(fill="x")
        tk.Button(bottom, text="結束 DeskFence", font=self.f_item,
                  command=self.quit).pack(side="left")
        tk.Button(bottom, text="關閉", font=self.f_item, width=8,
                  command=w.destroy).pack(side="right")

        w.update_idletasks()
        l, t, r, b = work_area()                                     # 放在右下角（靠近系統匣）
        x = r - w.winfo_reqwidth() - int(16 * S)
        y = b - w.winfo_reqheight() - int(48 * S)
        w.geometry("+%d+%d" % (max(l, x), max(t, y)))
        w.focus_force()

    def on_desktop_double(self):
        if not self.cfg.get("dblclick_hide", True):
            return
        lv = desktop_listview()
        if lv and user32.IsWindowVisible(lv) and user32.SendMessageW(lv, 0x1032, 0, 0):
            return                                   # LVM_GETSELECTEDCOUNT：雙擊的是桌面圖示，不處理
        self.set_all_hidden(not self.all_hidden)

    def set_all_hidden(self, hide):
        if hide == self.all_hidden:
            return
        self.all_hidden = hide
        if hide:
            for f in self.fences:
                f.win.withdraw()
            if desktop_icons_visible():
                toggle_desktop_icons()
                self._we_hid_icons = True
        else:
            if self._we_hid_icons and not desktop_icons_visible():
                toggle_desktop_icons()
            self._we_hid_icons = False
            for f in self.fences:
                f.win.deiconify()
                make_toolwindow(f.hwnd)
                place_above_desktop(f.hwnd, self.fence_hwnds())

    def show_all(self):
        self.set_all_hidden(False)
        for f in self.fences:
            if IS_WIN and f.hwnd:
                user32.ShowWindow(f.hwnd, 4)                         # SW_SHOWNOACTIVATE
            try:
                f.win.lift()
            except Exception:
                pass

    def edit_config(self):
        if not self.mb.askyesno(APP, "會用記事本打開 config.json，DeskFence 先結束。\n"
                                     "改完存檔後再重新開啟就會生效。要繼續嗎？"):
            return
        self.save_now()
        subprocess.Popen(["notepad", CONFIG_PATH])
        self.tray.remove()
        self.root.destroy()

    def quit(self):
        self.set_all_hidden(False)
        self.save_now()
        self.tray.remove()
        self.root.destroy()

    def run(self):
        try:
            self.root.mainloop()
        finally:
            self.tray.remove()
            if self._we_hid_icons and not desktop_icons_visible():
                toggle_desktop_icons()               # 不管怎麼結束，都把桌面圖示還回來


def main():
    if IS_WIN:
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            try:
                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:
                pass
        kernel32.CreateMutexW(None, False, "DeskFence_single_instance")
        if kernel32.GetLastError() == 183:            # ERROR_ALREADY_EXISTS
            ctypes.windll.user32.MessageBoxW(None, "DeskFence 已經在執行了。", APP, 0x40)
            return
    App().run()


if __name__ == "__main__":
    main()
