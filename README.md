# DeskFence

**A free, open-source desktop organizer for Windows. No ads, no telemetry, no account, no paid tier.**

DeskFence groups your desktop icons into movable, semi-transparent "fences", an open alternative to paid tools like Stardock Fences.

- **No ads, ever.** No pop-ups, no "upgrade to Pro", no nag screens.
- **Fully offline.** Uses only the Python standard library and contains no networking code. Nothing you have on your desktop ever leaves your computer.
- **No account, no tracking.** Settings live in a local JSON file.
- **MIT licensed.** Read it, fork it, change it.

<!-- Demo GIFs go here, e.g. docs/drag.gif and docs/organize.gif -->

## Features

- **Fences:** drag files from the desktop or File Explorer into a fence; drag them out to put them back.
- **One-click sort:** sorts every desktop icon (yours and the Public desktop) into fences by file type. Anything that matches no rule goes into an "Other" fence. One click undoes the last sort.
- **Folder portals:** show any folder (e.g. Downloads) live on the desktop without moving files.
- **Double-click the desktop** to hide or show all icons and fences.
- **Modern window feel:** resize from the left, right and bottom edges; snap to screen edges and other fences; collapse with the small arrow.
- **Multi-select** with Ctrl/Shift, plus keyboard shortcuts: Delete, Ctrl+A, F2 (rename), Enter (open), Esc.
- **Double-click a fence's name** to rename it.
- **Recycle Bin** can live inside a fence.
- **Tray icon** with settings: opacity, start with Windows, double-click-to-hide.
- Dark, terminal-style theme with rounded corners.

## Your files are safe

- Files in a fence are real files in `%USERPROFILE%\DeskFences\<fence name>\`. Open that folder any time.
- Name conflicts get `(2)` appended. **Nothing is ever overwritten.**
- Deleting always goes to the **Recycle Bin**.
- Removing a fence moves its contents back to the desktop first.
- "Put everything back on the desktop" is always one right-click away.

## Install

**Easiest:** download `DeskFence.exe` from [Releases](https://github.com/ZeppelinTsai/deskfence/releases) and run it.

**From source** (Python 3.9+, no packages needed):

```
run.bat           :: start DeskFence
run-debug.bat     :: start with a console window showing errors
build-exe.bat     :: build dist\DeskFence.exe with PyInstaller
```

## Sorting rules

Rules live in `%APPDATA%\DeskFence\config.json` (right-click → Edit config) and are matched top to bottom:

```json
{"fence": "Blender projects", "ext": [".blend", ".blend1"]}
```

Set `"fallback_fence": ""` to leave unmatched icons on the desktop instead of sorting them into "Other".

## Known limitations

- Fences are windows layered just above the desktop, not part of Explorer. After Win+D they come back within about a second.
- You can't yet drag a file from a fence straight into another app. Double-click it, or right-click → Open file location.
- If your desktop is synced by OneDrive, files moved into fences leave OneDrive. Point `storage_root` at a folder inside OneDrive to keep syncing them.

## License

[MIT](LICENSE)

---

# DeskFence 桌面柵欄（中文說明）

**免費、開源的 Windows 桌面整理工具。沒有廣告、不追蹤、不用帳號、沒有付費版。**

- **完全無廣告**：不跳視窗、不推銷升級。
- **完全離線**：只用 Python 標準函式庫，程式裡沒有任何連網的程式碼。
- **不用帳號、不收集資料**：設定只存在你電腦上的 JSON 檔。
- **MIT 授權**：可以自由使用、修改、散布。

## 功能
- **柵欄**：從桌面或檔案總管把檔案拖進柵欄；拖到柵欄外面就放回桌面。
- **一鍵整理**：把桌面（自己的＋公用桌面）所有圖示依副檔名分進柵欄，不符合規則的放進「其他」。可以一鍵「復原上次整理」。
- **資料夾入口（Portal）**：在桌面上直接顯示任何資料夾（例如「下載」），不會搬動檔案。
- **雙擊桌面**：一次隱藏／顯示所有圖示和柵欄。
- **現代視窗操作**：從左、右、下邊緣拉大小；拖標題列移動（會吸附螢幕邊緣和其他柵欄）；點小箭頭收合。
- **複選**：按住 Ctrl／Shift；鍵盤：Delete 刪除、Ctrl+A 全選、F2 改名、Enter 開啟、Esc 取消選取。
- **雙擊柵欄名稱**直接改名。
- **資源回收筒**可以放進柵欄。
- **系統匣圖示**：左鍵開設定（透明度、開機自動啟動、雙擊桌面隱藏）。
- 黑底終端機風格、圓角。

## 檔案安全
- 柵欄裡的檔案實際放在 `%USERPROFILE%\DeskFences\<柵欄名稱>\`，隨時能用檔案總管打開。
- 名稱衝突自動加 (2)，**絕不覆蓋**。
- 刪除一律送**資源回收筒**。
- 刪除柵欄時，會先把裡面的東西放回桌面。
- 右鍵 →「全部放回桌面」隨時把檔案拿回來。

## 安裝
- 最簡單：到 [Releases](https://github.com/ZeppelinTsai/deskfence/releases) 下載 `DeskFence.exe` 直接執行。
- 從原始碼：有 Python 3.9 以上就好，雙擊 `run.bat`；有問題用 `run-debug.bat`；`build-exe.bat` 可以自己打包 exe。

## 整理規則
規則在 `%APPDATA%\DeskFence\config.json`（右鍵 →「編輯設定檔」）的 `rules`，由上往下比對。
把 `fallback_fence` 設成 `""`，不符合規則的圖示就會留在桌面上，不放進「其他」。

## 已知限制
- 柵欄是疊在桌面上方的視窗，不是 Explorer 內建功能：按 Win+D 之後，大約 1 秒內會自己回來。
- 還不能把柵欄裡的檔案直接拖進其他程式。替代做法：雙擊開啟，或右鍵 →「開啟檔案位置」。
- 桌面有被 OneDrive 同步的話，搬進柵欄的檔案就不在 OneDrive 裡了。想繼續同步，把 `storage_root` 改到 OneDrive 資料夾底下。

## 授權
[MIT License](LICENSE)
