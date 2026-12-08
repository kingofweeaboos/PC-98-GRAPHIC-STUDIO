import sys
import os
import re
import json
import math
import ctypes

# Windows taskbar grouping ID so the pinned/taskbar icon persists
try:
    myappid = 'retro.pc98studio.graphics.1.0'
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(myappid)
except Exception:
    pass

def resource_path(relative_path: str) -> str:
    """Resolves absolute path to resource, working for dev and PyInstaller single-file."""
    base_path = getattr(sys, '_MEIPASS', os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base_path, relative_path)

def pause_before_exit():
    """Waits for Enter when a console exists; a windowed (--noconsole) build has no stdin."""
    try:
        input("\nPress Enter to exit...")
    except (EOFError, RuntimeError):
        pass


print("=" * 55)
print("[PC-98 STUDIO] [1/4] Starting Python runtime...")
print(f"[PC-98 STUDIO] Executable: {sys.executable}")

try:
    import numpy as np
    from PIL import Image, ImageEnhance, ImageFilter, ImageOps
    print("[PC-98 STUDIO] [2/4] NumPy and Pillow loaded.")
except ImportError as e:
    print(f"\n[ERROR] Missing core library: {e}")
    print("Please run: venv\\Scripts\\pip install numpy pillow PyQt6")
    pause_before_exit()
    sys.exit(1)

try:
    from PyQt6.QtCore import (
        Qt, QSize, QTimer, pyqtSignal, QPoint, QPointF, QRect, QRectF, QEvent,
        QSettings, QTranslator, QLibraryInfo, QCoreApplication, QItemSelectionModel
    )
    QItemSelectionModelFlag = QItemSelectionModel.SelectionFlag
    from PyQt6.QtGui import (
        QImage, QPixmap, QColor, QIcon, QPainter, QCursor,
        QPen, QBrush, QFont, QKeySequence, QShortcut,
        QConicalGradient, QPainterPath
    )
    from PyQt6.QtWidgets import (
        QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
        QLabel, QPushButton, QAbstractButton, QSlider, QComboBox, QCheckBox, QFileDialog,
        QGroupBox, QScrollArea, QColorDialog, QSplitter, QMessageBox, QSpinBox, QDoubleSpinBox,
        QStyle, QStyleOptionSlider, QListWidget, QListWidgetItem, QListView, QAbstractItemView,
        QDialog, QDialogButtonBox, QProgressDialog, QMenu, QLineEdit, QFrame
    )
    print("[PC-98 STUDIO] [3/4] PyQt6 GUI engine loaded.")
except ImportError as e:
    print(f"\n[ERROR] PyQt6 failed to load: {e}")
    print("Please run: venv\\Scripts\\pip install PyQt6")
    pause_before_exit()
    sys.exit(1)


# --- Bayer Matrices for Dithering ---
def get_bayer_matrix(n: int) -> np.ndarray:
    if n == 2:
        return np.array([[0, 2], [3, 1]], dtype=np.float32)
    sub = get_bayer_matrix(n // 2)
    top = np.hstack([4 * sub, 4 * sub + 2])
    bot = np.hstack([4 * sub + 3, 4 * sub + 1])
    return np.vstack([top, bot])

BAYER_2X2 = get_bayer_matrix(2) / 4.0 - 0.5
BAYER_4X4 = get_bayer_matrix(4) / 16.0 - 0.5
BAYER_8X8 = get_bayer_matrix(8) / 64.0 - 0.5

# Authentic PC-98 Hardware Palettes
YUNO_PALETTE = np.array([
    [0, 0, 0], [153, 170, 187], [255, 255, 255], [119, 51, 51],
    [187, 119, 102], [238, 170, 153], [255, 221, 204], [85, 102, 204],
    [187, 204, 255], [34, 34, 34], [68, 68, 68], [85, 102, 102],
    [51, 153, 136], [255, 187, 102], [221, 68, 85], [255, 153, 170]
], dtype=np.uint8)

POSSESSIONER_PALETTE = np.array([
    [0, 0, 0], [187, 187, 187], [255, 255, 255], [136, 68, 34],
    [204, 102, 85], [238, 153, 136], [255, 187, 170], [0, 51, 102],
    [34, 119, 136], [34, 170, 187], [68, 119, 68], [34, 153, 68],
    [153, 187, 136], [255, 204, 0], [119, 0, 51], [238, 0, 0]
], dtype=np.uint8)

ACCENT_RAMPS = {
    'purple': np.array([[85, 34, 119], [136, 51, 170], [187, 85, 221], [238, 170, 255]], dtype=np.uint8),
    'green': np.array([[17, 68, 34], [34, 136, 68], [68, 204, 102], [170, 255, 187]], dtype=np.uint8),
    'red': np.array([[102, 17, 34], [170, 34, 51], [238, 51, 68], [255, 153, 170]], dtype=np.uint8),
    'blue': np.array([[17, 34, 85], [34, 85, 170], [51, 153, 238], [170, 221, 255]], dtype=np.uint8),
}

MASTER_SKIN_RAMP = np.array([
    [85,  34,  34],   # Deep terracotta contour shadow
    [136, 51,  51],   # Deep reddish shadow
    [170, 85,  68],   # Rich warm terracotta
    [204, 119, 85],   # Deep warm orange flesh
    [221, 153, 119],  # Core healthy natural orange midtone
    [238, 187, 153],  # Soft peach
    [255, 204, 170],  # Pale warm blush highlight
    [255, 238, 187],  # Bright warm creamy yellow highlight
], dtype=np.float32)


def snap_to_rgb444(palette: np.ndarray) -> np.ndarray:
    return np.clip(np.round(palette.astype(np.float32) / 17.0) * 17, 0, 255).astype(np.uint8)


def adjust_palette_accents(base_pal: np.ndarray, mode: str) -> np.ndarray:
    out = base_pal.astype(np.float32).copy()
    for i in range(len(out)):
        r, g, b = out[i]
        lum = 0.299 * r + 0.587 * g + 0.114 * b
        sat = max(r, g, b) - min(r, g, b)

        if sat > 18.0 and 22.0 < lum < 238.0:
            if mode == "vibrant":
                out[i] = np.clip(lum + (out[i] - lum) * 1.45, 0, 255)
            elif mode == "warm":
                out[i, 0] = np.clip(out[i, 0] * 1.18 + 10, 0, 255)
                out[i, 1] = np.clip(out[i, 1] * 1.05, 0, 255)
                out[i, 2] = np.clip(out[i, 2] * 0.82 - 8, 0, 255)
            elif mode == "cool":
                out[i, 0] = np.clip(out[i, 0] * 0.82 - 8, 0, 255)
                out[i, 1] = np.clip(out[i, 1] * 1.08, 0, 255)
                out[i, 2] = np.clip(out[i, 2] * 1.22 + 12, 0, 255)

    return np.clip(out, 0, 255).astype(np.uint8)


# --- Interface Language ---
# English is the source language: every string in the code is written in English,
# and tr() swaps it for the Japanese below while Japanese mode is on. Wording follows
# Japanese Photoshop where Photoshop has the same control (色相・彩度・明度, マスター,
# レッド系, ディザ, 誤差拡散, スポイト, 書き出し, 初期設定, インデックスカラー ...).
UI_LANGUAGE = "en"

UI_FONT_FAMILIES = ["Segoe UI", "Yu Gothic UI", "Meiryo UI", "Hiragino Sans", "Arial"]

JA_TEXT = {
    # top bar
    "Compare with Original": "元画像と比較",
    "Above / Below (Original on Top)": "上下（元画像が上）",
    "Side by Side (Original on Left)": "左右（元画像が左）",
    "View Split:": "分割位置:",
    "Tall Pixels (CRT 1:1.2)": "縦長ピクセル（CRT 1:1.2）",
    "Builds the picture from pixels 1.2x taller than wide, like a real PC-98 screen.\n"
    "The picture keeps the same shape and proportions - it simply uses fewer,\n"
    "taller rows (for example a 640x400 frame becomes 640x333 tall pixels).":
        "実機の PC-98 画面のように、ピクセル縦横比 1:1.2 の縦長ピクセルで画像を作ります。\n"
        "画像の形と比率はそのままで、行数が少なくなるだけです\n"
        "（例: 640x400 のフレームは 640x333 の縦長ピクセルになります）。",
    "Zoom:": "ズーム:",
    "↺ Fit": "↺ 画面サイズ",
    "Reset Zoom to 100% (Fit) and center view": "ズームを 100%（画面サイズ）に戻して中央に表示",
    "Switch the interface to Japanese": "表示言語を日本語に切り替え",
    "Switch the interface to English": "表示言語を英語に切り替え",
    # preview
    "ORIGINAL SOURCE": "元画像",
    "Load Image": "画像を読み込み",
    "Ready": "準備完了",
    # 1. framing
    "1. Resolution && Framing": "1. 解像度と切り抜き",
    "Open Images…": "画像を開く…",
    "Open Project…": "プロジェクトを開く…",
    "Open a saved PC-98 Studio project (Ctrl+O)": "保存した PC-98 Studio プロジェクトを開く（Ctrl+O）",
    "Save Project": "プロジェクトを保存",
    "Save the images and all their settings as a project (Ctrl+S)": "画像とすべての設定をプロジェクトとして保存（Ctrl+S）",
    "Save Project As…": "別名でプロジェクトを保存…",
    "Save Project As": "別名でプロジェクトを保存",
    "Save the project under a new name (Ctrl+Shift+S)": "プロジェクトを新しい名前で保存（Ctrl+Shift+S）",
    "Open Project": "プロジェクトを開く",
    "PC-98 Studio Project (*.pc98proj)": "PC-98 Studio プロジェクト (*.pc98proj)",
    "Open some images first.": "先に画像を開いてください。",
    "Unsaved Changes": "保存されていない変更",
    "Save the changes to this project first?": "このプロジェクトの変更を保存しますか？",
    "Save": "保存",
    "Don't Save": "保存しない",
    "Could not save the project: {err}": "プロジェクトを保存できませんでした: {err}",
    "Saved project {name}": "プロジェクト {name} を保存しました",
    "This is not a PC-98 Studio project.": "PC-98 Studio のプロジェクトではありません。",
    "Could not open the project: {err}": "プロジェクトを開けませんでした: {err}",
    "Image Not Found": "画像が見つかりません",
    "Could not find {name}. Was it moved or renamed?": "{name} が見つかりません。移動または名前の変更がされていませんか？",
    "Locate…": "場所を指定…",
    "Skip": "スキップ",
    "Skip All Missing": "見つからない画像をすべてスキップ",
    "Locate {name}": "{name} の場所を指定",
    "Opening project": "プロジェクトを開いています",
    "These images could not be opened and were left out:\n{files}": "次の画像は開けなかったため除外されました:\n{files}",
    "Opened project {name}": "プロジェクト {name} を開きました",
    "＋ Add Images": "＋ 画像を追加",
    "Copy Settings…": "設定をコピー…",
    "Copy settings of the image shown (Ctrl+Shift+C)": "表示中の画像の設定をコピー（Ctrl+Shift+C）",
    "Paste Settings": "設定をペースト",
    "Apply the copied settings to every selected image (Ctrl+Shift+V)": "コピーした設定を選択中のすべての画像に適用（Ctrl+Shift+V）",
    "Sync Settings…": "設定を同期…",
    "Sync Settings": "設定を同期",
    "Copy settings from the image shown to the other selected images": "表示中の画像の設定を、選択中のほかの画像にコピー",
    "Shared Palette": "共通パレット",
    "Fits ONE palette to all selected images together and locks it on each,\n"
    "so they all use exactly the same colors.":
        "選択中のすべての画像にまとめて 1 つのパレットを作り、各画像でロックします。\n"
        "すべての画像がまったく同じ色を使います。",
    "Export Selected…": "選択した画像を書き出し…",
    "Export All…": "すべて書き出し…",
    "Remove": "ギャラリーから削除",
    "Remove the selected images from the gallery (the files are not touched)":
        "選択した画像をギャラリーから外します（ファイル自体は変更されません）",
    "{sel} of {n} selected": "{n} 枚中 {sel} 枚を選択",
    "Open Images": "画像を開く",
    "Some files could not be opened:\n{files}": "開けなかったファイルがあります:\n{files}",
    "Some images could not be saved:\n{files}": "保存できなかった画像があります:\n{files}",
    "Copy Settings": "設定をコピー",
    "Choose which settings to copy:": "コピーする設定を選択:",
    "Copy these settings from {name} to {n} selected images:": "{name} の次の設定を、選択中の {n} 枚の画像にコピー:",
    "Output size & aspect (incl. Tall Pixels)": "出力サイズと縦横比（縦長ピクセルを含む）",
    "Crop (zoom & pan)": "切り抜き（拡大・位置）",
    "Pre-adjustments (sharpness, HSL)": "減色前の補正（シャープ・HSL）",
    "Post-color editing": "減色後の補正",
    "Dithering": "ディザ",
    "Palette style & options": "パレットのスタイルとオプション",
    "Exact palette colors (locks them)": "パレットの色そのもの（ロックされます）",
    "Check All": "すべてチェック",
    "Check None": "すべて外す",
    "Copied settings of {name}": "{name} の設定をコピーしました",
    "Copy settings first (Copy Settings…).": "先に設定をコピーしてください（設定をコピー…）。",
    "Select the other images to sync in the gallery first (Ctrl+click or Shift+click).":
        "先にギャラリーで同期するほかの画像を選択してください（Ctrl+クリックまたは Shift+クリック）。",
    "Select at least two images in the gallery to share a palette.":
        "パレットを共通にするには、ギャラリーで 2 枚以上の画像を選択してください。",
    "Pasting settings": "設定をペースト中",
    "Syncing settings": "設定を同期中",
    "Measuring colors": "色を測定中",
    "Applying shared palette": "共通パレットを適用中",
    "Exporting": "書き出し中",
    "Pasted settings to {n} images": "{n} 枚の画像に設定をペーストしました",
    "Synced settings to {n} images": "{n} 枚の画像に設定を同期しました",
    "Shared palette applied to {n} images": "{n} 枚の画像に共通パレットを適用しました",
    "Remove Images": "画像を削除",
    "Remove {n} images from the gallery? Their edits will be lost.":
        "{n} 枚の画像をギャラリーから外しますか？ 編集内容は失われます。",
    "Export Images": "画像を書き出し",
    "Export {n} images.": "{n} 枚の画像を書き出します。",
    "Folder:": "フォルダー:",
    "Browse…": "参照…",
    "Format:": "形式:",
    "Indexed PNG": "インデックスカラー PNG",
    "Windows BMP": "Windows BMP",
    "File name ending:": "ファイル名の末尾:",
    "Size follows the Export Upscale setting: {setting}": "サイズは「書き出し倍率」の設定に従います: {setting}",
    "Choose an existing folder.": "既存のフォルダーを選択してください。",
    "Exported {n} images to {folder}": "{n} 枚の画像を {folder} に書き出しました",
    " [no transparency in BMP]": "［BMP は透明に非対応］",
    "Cancel": "キャンセル",
    "Aspect Ratio Frame:": "縦横比:",
    "PC-98 Standard (16:10 / 640x400)": "PC-98 標準（16:10 / 640x400）",
    "Original": "元の縦横比",
    "Custom Dimensions": "カスタム（幅・高さを指定）",
    "Width:": "幅:",
    "Height:": "高さ:",
    "Resolution Scale:": "解像度の倍率:",
    "x1 Base": "x1 標準",
    "x0.5 Half": "x0.5（1/2）",
    "x2 Double": "x2（2 倍）",
    "x4 Ultra": "x4（4 倍）",
    "Custom multiplier": "カスタム倍率",
    "Multiplies the frame size above (0.10 - 8.00)": "上のフレームサイズに掛ける倍率（0.10〜8.00）",
    "Crop Zoom": "切り抜きの拡大",
    "Crop Pan X": "切り抜き位置 X",
    "Crop Pan Y": "切り抜き位置 Y",
    "↺ Reset Crop && Framing": "↺ 切り抜きをリセット",
    "{bw}×{bh} frame  ×{mult}  =  {tw}×{th}": "フレーム {bw}×{bh}  ×{mult}  =  {tw}×{th}",
    "   (drawn as {gw}×{gh} tall pixels)": "   （{gw}×{gh} の縦長ピクセルで描画）",
    # 2. pre-adjustments
    "2. Pre-Adjustments (Image Source)": "2. 減色前の補正（元画像）",
    "Sharpness": "シャープ",
    "HSL Spectrum & Range:": "HSL のスペクトルと範囲:",
    "Overall Shifts:": "マスターの補正:",
    "{name} Shifts:": "{name}の補正:",
    "Red": "レッド系", "Orange": "オレンジ系", "Yellow": "イエロー系", "Green": "グリーン系",
    "Cyan": "シアン系", "Blue": "ブルー系", "Magenta": "マゼンタ系",
    "ALL": "全体",
    "Hue Shift": "色相",
    "Saturation Shift": "彩度",
    "Lightness Shift": "明度",
    "Reset Hue Shift to 0° and restore original range parameters": "色相を 0° に戻し、範囲を初期設定に戻す",
    "↺ Reset Selected Color": "↺ 選択したカラーをリセット",
    "Resets Hue/Sat/Light and range limits for the currently selected color":
        "選択中のカラーの色相・彩度・明度と範囲をリセット",
    "↺ Reset All Pre-Adjustments": "↺ 減色前の補正をすべてリセット",
    # 3. post-color editing
    "3. Post-Color Editing (Current Palette)": "3. 減色後の補正（現在のパレット）",
    "Biases colors brighter & more saturated using the current palette:":
        "現在のパレットの中で、色を明るく・鮮やかな方へ寄せます:",
    "Post Brightness": "明るさ",
    "Post Saturation": "彩度",
    "↺ Reset Post-Color Editing": "↺ 減色後の補正をリセット",
    # 4. dithering
    "4. Shading && Dithering": "4. 陰影とディザ",
    "Algorithm:": "ディザ方式:",
    "Bayer 4x4 (Classic PC-98 Crosshatch)": "Bayer 4x4（PC-98 標準の網目パターン）",
    "Bayer 2x2 (Coarse)": "Bayer 2x2（粗い）",
    "Bayer 8x8 (Fine)": "Bayer 8x8（細かい）",
    "Floyd-Steinberg (Error Diffusion)": "Floyd-Steinberg（誤差拡散）",
    "None (Posterized)": "なし（ポスタリゼーション）",
    "Dither Strength": "ディザの量",
    "Perceptually Weighted Color Distance": "知覚的な色差で色を選ぶ",
    # 5. palette
    "5. Palette Studio": "5. パレットスタジオ",
    "Default (Original Palette)": "初期設定（元画像のパレット）",
    "Vibrant": "鮮やか",
    "Warm": "暖色系",
    "Cool": "寒色系",
    "Purple Accent": "パープルのアクセント",
    "Green Accent": "グリーンのアクセント",
    "Red Accent": "レッドのアクセント",
    "Blue Accent": "ブルーのアクセント",
    "Snap 12-Bit (RGB444)": "12 ビットにスナップ",
    "8 Colors (PC-88 Mode)": "8 色（PC-88）",
    "Skin Tone Focus": "スキントーン重視",
    "Dedicates half of the palette to the skin tones measured in this image,\n"
    "reaching slightly past its darkest shadow and brightest highlight.\n"
    "Skin is drawn ONLY with those tones, and washed-out highlights are given\n"
    "their color back, so a face never turns grey.\n"
    "The skin is guessed automatically - use 'Pick Skin From Image' if the guess is wrong.":
        "パレットの半分を、この画像で測定したスキントーンに割り当てます。\n"
        "最も暗いシャドウと最も明るいハイライトを少し超える範囲まで含みます。\n"
        "肌はこのトーンだけで描画され、色の抜けたハイライトには色が戻されるため、\n"
        "顔がグレーになることはありません。\n"
        "肌は自動で推定されます。推定が違う場合は「画像から肌色を選択」を使ってください。",
    "🎯 Pick Skin From Image": "🎯 画像から肌色を選択",
    "Click this, then click on the skin in the preview (a mid-tone area works best).\n"
    "Skin Tone Focus will then build its tones around exactly that skin. Esc cancels.":
        "このボタンを押してから、プレビューの肌をクリックします（中間調の部分が最適です）。\n"
        "スキントーン重視は、その肌を基準にトーンを作ります。Esc でキャンセルします。",
    "Click on skin in the preview…  (Esc cancels)": "プレビューの肌をクリック…（Esc でキャンセル）",
    "Auto": "自動",
    "Picked": "選択済み",
    "↺ Auto": "↺ 自動",
    "Forget the picked skin and guess it from the image again": "選択した肌を破棄して、画像から自動で推定し直します",
    "🔒 Lock All": "🔒 すべてロック",
    "🔓 Unlock All": "🔓 すべてのロックを解除",
    "↺ Reset Palette to Default": "↺ パレットを初期設定に戻す",
    "Import Palette": "パレットを読み込み",
    "Export Palette": "パレットを書き出し",
    # 6. export
    "6. Export Pipeline": "6. 書き出し",
    "Export Upscale:": "書き出し倍率:",
    "1x (Native Resolution)": "1x（元の解像度）",
    "2x (Crisp Integer - Default)": "2x（整数倍・初期設定）",
    "4x (Crisp Integer)": "4x（整数倍）",
    "8x (Crisp Integer)": "8x（整数倍）",
    "5x6 Exact Tall Pixels (needs Tall Pixels on)": "5x6 正確な縦長ピクセル（縦長ピクセルがオンのとき）",
    "Every pixel is saved as a block exactly 5 wide and 6 high (1:1.2), so all rows\n"
    "are identical. The other sizes have to round, which makes some rows one\n"
    "output pixel taller than their neighbours.":
        "すべてのピクセルを幅 5・高さ 6（1:1.2）のブロックとして保存するため、\n"
        "すべての行が同じ高さになります。他のサイズでは端数が出るため、\n"
        "一部の行が隣の行より 1 ピクセル高くなります。",
    "Save Image (Indexed PNG / BMP)": "画像を保存（インデックスカラー PNG / BMP）",
    # sliders
    "Tip: Double-click slider to reset": "ヒント: スライダーをダブルクリックするとリセットされます",
    # status bar
    "Canvas: {w}x{h} | Square pixels": "カンバス: {w}x{h} | 正方形ピクセル",
    "Picture: {tw}x{th} | Drawn as {w}x{h} tall pixels (1:{ratio})":
        "画像: {tw}x{th} | {w}x{h} の縦長ピクセルで描画（1:{ratio}）",
    " | Active Colors: {n}": " | 色数: {n}",
    " | Skin Tone Focus: no skin found - use Pick Skin From Image":
        " | スキントーン重視: 肌が見つかりません。「画像から肌色を選択」を使ってください",
    "Nothing to undo": "取り消す操作はありません",
    "Nothing to redo": "やり直す操作はありません",
    "Undo successful": "取り消しました",
    "Redo successful": "やり直しました",
    "Exported palette: {name}": "パレットを書き出しました: {name}",
    "Exported: {name} ({w}x{h}){note}": "書き出しました: {name}（{w}x{h}）{note}",
    " [tall pixels]": "［縦長ピクセル］",
    # dialogs and messages
    "Open Image": "画像を開く",
    "Images (*.png *.jpg *.jpeg *.bmp *.webp)": "画像 (*.png *.jpg *.jpeg *.bmp *.webp)",
    "Palettes (*.hex *.gpl *.txt *.png *.bmp)": "パレット (*.hex *.gpl *.txt *.png *.bmp)",
    "Hex Palette (*.hex);;GIMP/Aseprite (*.gpl)": "Hex パレット (*.hex);;GIMP/Aseprite (*.gpl)",
    "Export Image": "画像を書き出し",
    "Indexed PNG (*.png);;Windows BMP (*.bmp)": "インデックスカラー PNG (*.png);;Windows BMP (*.bmp)",
    "Error": "エラー",
    "Warning": "警告",
    "Failed to open image: {err}": "画像を開けませんでした: {err}",
    "Image Too Small": "画像が小さすぎます",
    "The image must be at least 2x2 pixels.": "画像は 2x2 ピクセル以上である必要があります。",
    "Import Failed": "読み込みに失敗しました",
    "No valid colors found in file.": "ファイルに有効なカラーが見つかりません。",
    "Failed to import palette: {err}": "パレットを読み込めませんでした: {err}",
    "Failed to export palette: {err}": "パレットを書き出せませんでした: {err}",
    "No processed image to export.": "書き出す画像がありません。",
    "Failed to save image: {err}": "画像を保存できませんでした: {err}",
    "PC-98 STUDIO - Unexpected Error": "PC-98 STUDIO - 予期しないエラー",
    "Something went wrong:\n\n{err}": "問題が発生しました:\n\n{err}",
    # color picker and eyedropper
    "Set Color #{n}": "カラーピッカー（カラー #{n}）",
    "🔍 Pick Screen Color (Magnifier)": "🔍 スポイトで画面から取得（拡大表示）",
    "🔍 EYEDROPPER: Click anywhere to sample color | Right-click or ESC to cancel":
        "🔍 スポイト: クリックで色を取得 | 右クリックまたは Esc でキャンセル",
    "Eyedropper": "スポイト",
    "Could not capture the screen on this system, so the eyedropper is unavailable.":
        "このシステムでは画面をキャプチャできないため、スポイトは使用できません。",
}

# Strings built from a fixed pattern (e.g. "Lock Color #3"). Each English regex is
# paired with a Japanese template; captured parts are translated too where possible.
JA_PATTERNS = [
    (re.compile(r"^Lock Color #(\d+)$"), "カラー #{0} をロック"),
    (re.compile(r"^Reset (.+?) to (.+)$"), "{0}を {1} にリセット"),
]


def tr(text: str, **values) -> str:
    """`text` in the current interface language, with {placeholders} filled in."""
    out = JA_TEXT.get(text, text) if UI_LANGUAGE == "ja" else text
    return out.format(**values) if values else out


def translate_fixed_text(text: str):
    """Japanese for a fixed English UI string, or None if there is none."""
    if text in JA_TEXT:
        return JA_TEXT[text]
    for pattern, template in JA_PATTERNS:
        m = pattern.match(text)
        if m:
            return template.format(*(JA_TEXT.get(g, g) for g in m.groups()))
    return None


def ui_font(point_size: int, weight=None) -> QFont:
    """A QFont with fallbacks that cover Japanese on Windows and macOS."""
    font = QFont()
    font.setFamilies(UI_FONT_FAMILIES)
    font.setPointSize(point_size)
    if weight is not None:
        font.setWeight(weight)
    return font


# --- Image Palette Engine ---
LUMA = np.array([0.299, 0.587, 0.114], dtype=np.float32)
LUMA_SQRT = np.sqrt(LUMA)

# Two palette colors closer than this are "the same color" and one slot is reused.
SIMILAR_BASE = 5.0
# Near-blacks and near-whites are merged much more aggressively: the eye cannot
# tell them apart in the final image, so they should not eat palette slots.
SIMILAR_DARK_MULT = 4.0
SIMILAR_BRIGHT_MULT = 3.0
SIMILAR_DARK = (32.0, 64.0)      # full effect below 32 luma (0-255), none above 64
SIMILAR_BRIGHT = (232.0, 208.0)  # full effect above 232 luma, none below 208
# Share of the image (darkest / brightest pixels) the end colors must reach
RANGE_ANCHOR_SHARE = 0.02
# Dither strength the palette is judged at (27 = this app's default 50% Bayer)
PALETTE_DITHER_AMOUNT = 27.0
PALETTE_DITHER_SAMPLES = 700
# 0 = judge palettes purely as flat color, 1 = purely as they look once dithered
PALETTE_DITHER_FOCUS = 0.7
# Range anchoring is skipped if it would cost more than this much accuracy (4%)
ANCHOR_TOLERANCE = 0.04
# Skin focus: how far past the image's own skin range the ramp ends are pushed
SKIN_RANGE_EXTEND = 0.35
SKIN_MIN_SHARE = 0.01            # below 1% of the image we treat it as "no skin found"
# How far (in chromaticity) a color may sit from the main skin group and still count
SKIN_GROUP_RADIUS = 0.06
# How far toward grey a skin highlight may wash out and still count (0 = not at all)
SKIN_HIGHLIGHT_REACH = 0.6
# ...and how far the other way: shadowed skin is more saturated than lit skin
SKIN_SHADOW_REACH = 0.45
# Highlights are found by growing outward from sure skin: at most this share of the
# image's longest side, and never into anything brighter than this (blown-out white)
SKIN_GROW_REACH = 0.08
# ...and only across smooth shading: the most two neighbouring pixels may differ
SKIN_GROW_SMOOTHNESS = 14.0
# How much of the skin's own color a completely grey highlight is given back (0..1)
SKIN_COLOR_RESTORE = 0.55
# A separate skin-colored patch counts as the same skin only if its average
# chromaticity is this close to the main patch (keeps hands, drops wood and lamps)
SKIN_MATCH_RADIUS = 0.035
SKIN_HIGHLIGHT_MAX_LUMA = 235.0

# Accent presets: how strongly the accent hue is washed into the palette (0..1)
ACCENT_NEUTRAL_AMOUNT = 0.75     # greys, off-whites and dull colors
ACCENT_SHADOW_AMOUNT = 0.60      # dark colors, even fairly colorful ones
ACCENT_SKIN_AMOUNT = 0.35        # skin-hued colors receive only this share of the tint
ACCENT_NEUTRAL_SAT = (0.12, 0.50)    # fully "neutral" below 0.12 saturation, not at all above 0.50
ACCENT_SHADOW_LUMA = (40.0, 130.0)   # fully "shadow" below 40 luma, not at all above 130


def build_color_histogram(pil_img: Image.Image, bits: int = 5, return_index: bool = False,
                          mask=None) -> tuple:
    """Collapses an image into (colors, weights, center_weights): one averaged color
    per coarse RGB bin, how many pixels fell in it, and the same count with pixels
    near the middle of the frame counted more than those at the edges (used only to
    guess where the subject's skin is). Palette fitting runs on this, not on pixels.

    mask: optional (h, w) bool array; only pixels where it is True are counted (used to
    leave transparent pixels out). With return_index, left-out pixels get index -1."""
    rgb = np.asarray(pil_img.convert("RGB"))
    h, w, _ = rgb.shape
    arr = rgb.reshape(-1, 3)
    valid = np.ones(h * w, dtype=bool) if mask is None else np.asarray(mask, dtype=bool).reshape(-1)
    q = (arr[valid] >> (8 - bits)).astype(np.int32)
    keys = (q[:, 0] << (2 * bits)) | (q[:, 1] << bits) | q[:, 2]
    uniq, inv = np.unique(keys, return_inverse=True)
    inv = inv.reshape(-1)
    counts = np.bincount(inv, minlength=len(uniq)).astype(np.float32)
    colors = np.stack(
        [np.bincount(inv, weights=arr[valid][:, c], minlength=len(uniq)) for c in range(3)], axis=1
    ).astype(np.float32) / np.maximum(counts[:, None], 1.0)
    yy = (np.arange(h, dtype=np.float32) + 0.5) / h - 0.5
    xx = (np.arange(w, dtype=np.float32) + 0.5) / w - 0.5
    center = np.exp(-(yy[:, None] ** 2 + xx[None, :] ** 2) / (2.0 * 0.28 ** 2)).reshape(-1)[valid]
    center_counts = np.bincount(inv, weights=center, minlength=len(uniq)).astype(np.float32)
    if return_index:
        index = np.full(h * w, -1, dtype=np.int64)
        index[valid] = inv
        return colors, counts, center_counts, index.reshape(h, w)
    return colors, counts, center_counts


def merge_histograms(hists: list, equal_weight: bool = True, bits: int = 5) -> tuple:
    """Combines several (colors, weights) histograms into one, re-binned so similar
    colors from different images share a bin. With equal_weight, every image counts
    the same however many pixels it has."""
    colors = np.concatenate([np.asarray(h[0], dtype=np.float32) for h in hists])
    weights = np.concatenate([
        np.asarray(h[1], dtype=np.float64) / max(1e-9, float(np.sum(h[1]))) if equal_weight
        else np.asarray(h[1], dtype=np.float64) for h in hists])
    q = (colors.astype(np.int32) >> (8 - bits))
    keys = (q[:, 0] << (2 * bits)) | (q[:, 1] << bits) | q[:, 2]
    uniq, inv = np.unique(keys, return_inverse=True)
    inv = inv.reshape(-1)
    wsum = np.bincount(inv, weights=weights, minlength=len(uniq))
    merged = np.stack([np.bincount(inv, weights=weights * colors[:, c], minlength=len(uniq))
                       for c in range(3)], axis=1) / np.maximum(wsum[:, None], 1e-12)
    scale = 1000.0 if equal_weight else 1.0    # keep weights in a comfortable range
    return merged.astype(np.float32), (wsum * scale).astype(np.float32)


def similarity_threshold(lum: np.ndarray) -> np.ndarray:
    """Minimum allowed distance between two palette colors of the given average luma."""
    dark = np.clip((SIMILAR_DARK[1] - lum) / (SIMILAR_DARK[1] - SIMILAR_DARK[0]), 0.0, 1.0)
    bright = np.clip((lum - SIMILAR_BRIGHT[1]) / (SIMILAR_BRIGHT[0] - SIMILAR_BRIGHT[1]), 0.0, 1.0)
    return SIMILAR_BASE * (1.0 + np.maximum((SIMILAR_DARK_MULT - 1.0) * dark,
                                            (SIMILAR_BRIGHT_MULT - 1.0) * bright))


def rgb_to_lab(rgb: np.ndarray) -> np.ndarray:
    """sRGB 0-255 (N,3) -> CIELAB (L 0-100). Distances in this space approximate how
    different two colors look, which plain RGB distances do not."""
    c = np.asarray(rgb, dtype=np.float32) / 255.0
    lin = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    xyz = lin @ np.array([[0.4124564, 0.2126729, 0.0193339],
                          [0.3575761, 0.7151522, 0.1191920],
                          [0.1804375, 0.0721750, 0.9503041]], dtype=np.float32)
    xyz = xyz / np.array([0.95047, 1.0, 1.08883], dtype=np.float32)
    f = np.where(xyz > 0.008856, np.cbrt(np.maximum(xyz, 1e-9)), 7.787 * xyz + 16.0 / 116.0)
    return np.stack([116.0 * f[:, 1] - 16.0,
                     500.0 * (f[:, 0] - f[:, 1]),
                     200.0 * (f[:, 1] - f[:, 2])], axis=1).astype(np.float32)


def _metric_dist_sq(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Squared color distance between every row of a (N,3) and b (K,3) -> (N,K).
    Uses the same luma-weighted measure the renderer uses to pick a palette color
    for each pixel, so a color the fit decides is useful is one the renderer uses."""
    a_s = a * LUMA_SQRT
    b_s = b * LUMA_SQRT
    d = np.sum(a_s ** 2, axis=1)[:, None] + np.sum(b_s ** 2, axis=1)[None, :] - 2.0 * a_s @ b_s.T
    return np.maximum(d, 0.0)


def fit_palette(colors: np.ndarray, weights: np.ndarray, k_free: int, fixed=None,
                snap: bool = True, limit_similar: bool = True, anchor_range: bool = True) -> np.ndarray:
    """Chooses k_free colors that reproduce the histogram with the least error.

    `fixed` colors (skin ramp, accent ramp...) are already in the palette: they take
    their share of the image and the free colors are spent on whatever is left.
    Returns (k_free, 3) uint8, sorted dark to bright.
    """
    if k_free <= 0:
        return np.zeros((0, 3), dtype=np.uint8)
    fixed = np.zeros((0, 3), dtype=np.float32) if fixed is None or len(fixed) == 0 \
        else np.asarray(fixed, dtype=np.float32).reshape(-1, 3)
    n_fixed = len(fixed)
    colors = colors.astype(np.float32)
    weights = weights.astype(np.float32)
    total_w = float(weights.sum())
    col_s = colors * LUMA_SQRT
    col_sq = np.sum(col_s ** 2, axis=1)
    col_lum = colors @ LUMA

    def dist_to(cents):
        """Squared distance from every histogram color to each of cents -> (N, K)."""
        c_s = cents * LUMA_SQRT
        return np.maximum(col_sq[:, None] + np.sum(c_s ** 2, axis=1)[None, :] - 2.0 * col_s @ c_s.T, 0.0)

    def finalize(c):
        return snap_to_rgb444(c).astype(np.float32) if snap else c

    col_lab = rgb_to_lab(colors)
    # The dither check is the expensive part, so on images with thousands of distinct
    # colors it runs on a coarser grouping of them (same pixels, bigger bins)
    d_colors, d_weights = colors, weights
    for bits in (4, 3):
        if len(d_colors) <= PALETTE_DITHER_SAMPLES:
            break
        q = colors.astype(np.int32) >> (8 - bits)
        _, inv = np.unique((q[:, 0] << (2 * bits)) | (q[:, 1] << bits) | q[:, 2], return_inverse=True)
        inv = inv.reshape(-1)
        d_weights = np.bincount(inv, weights=weights).astype(np.float32)
        d_colors = (np.stack([np.bincount(inv, weights=weights * colors[:, c]) for c in range(3)], axis=1)
                    / d_weights[:, None]).astype(np.float32)
    d_lab = rgb_to_lab(d_colors)
    dith = np.clip(d_colors[:, None, :] + (BAYER_4X4.reshape(1, 16, 1) * PALETTE_DITHER_AMOUNT), 0, 255)
    dith_s = (dith * LUMA_SQRT).reshape(-1, 3).astype(np.float32)
    dith_sq = np.sum(dith_s ** 2, axis=1)

    def perceived_error(free):
        """How wrong the image would LOOK with this palette, measured in CIELAB (a color
        space where equal distances look roughly equally different). Blends two cases:
        flat color (each color goes to its nearest palette entry) and dithered (each
        color becomes the blend of the entries the dither pattern alternates between)."""
        allc = finalize(np.vstack([fixed, free]))
        all_lab = rgb_to_lab(allc)
        all_s = allc * LUMA_SQRT
        all_sq = np.sum(all_s ** 2, axis=1)
        assign = np.argmin(col_sq[:, None] + all_sq[None, :] - 2.0 * col_s @ all_s.T, axis=1)
        flat = np.sqrt(np.sum((col_lab - all_lab[assign]) ** 2, axis=1))
        d_assign = np.argmin(dith_sq[:, None] + all_sq[None, :] - 2.0 * dith_s @ all_s.T, axis=1)
        blend = allc[d_assign].reshape(-1, 16, 3).mean(axis=1)
        mixed = np.sqrt(np.sum((d_lab - rgb_to_lab(blend)) ** 2, axis=1))
        return (1.0 - PALETTE_DITHER_FOCUS) * float(np.sum(flat * weights)) \
            + PALETTE_DITHER_FOCUS * float(np.sum(mixed * d_weights))

    def lloyd(free, rounds):
        """Standard k-means refinement of the free colors (fixed ones never move)."""
        k_all = n_fixed + len(free)
        for _ in range(rounds):
            assign = np.argmin(dist_to(np.vstack([fixed, free])), axis=1)
            wsum = np.bincount(assign, weights=weights, minlength=k_all)[n_fixed:]
            sums = np.stack([
                np.bincount(assign, weights=weights * colors[:, c], minlength=k_all)[n_fixed:]
                for c in range(3)
            ], axis=1)
            used = wsum > 0
            free[used] = (sums[used] / wsum[used, None]).astype(np.float32)
        return free

    def grow(free, score_fn):
        """Adds colors one at a time, each time the histogram color score_fn rates highest."""
        if len(free) == 0 and n_fixed == 0:
            free = (np.sum(colors * weights[:, None], axis=0, keepdims=True) / total_w).astype(np.float32)
        dmin = dist_to(np.vstack([fixed, free])).min(axis=1)
        while len(free) < k_free:
            score = score_fn(dmin)
            idx = int(np.argmax(score))
            if score[idx] <= 0:
                break  # every color in the image is already matched exactly
            free = np.vstack([free, colors[idx][None, :]])
            dmin = np.minimum(dmin, dist_to(colors[idx][None, :])[:, 0])
        return free

    # --- several different starting guesses; k-means then polishes each one and
    #     the best result wins (k-means alone can settle on a mediocre arrangement)
    empty = np.zeros((0, 3), dtype=np.float32)
    common = weights >= 0.0005 * total_w   # ignore stray specks when hunting for variety
    starts = [
        grow(empty, lambda dmin: dmin * weights),                    # biggest error first
        grow(empty, lambda dmin: np.where(common, dmin, 0.0)),       # most different first
        grow(empty, lambda dmin: dmin * np.sqrt(weights)),           # in between
    ]
    mean_color = np.sum(colors * weights[:, None], axis=0) / total_w
    # 4th guess: boil the image down to 48 representative colors, then pick the most
    # varied set of them (darkest, brightest, then whatever is furthest from the rest,
    # leaning toward saturated colors). Good at keeping small but distinct hues.
    if n_fixed == 0 and len(colors) > 48:
        k_keep, k_free = k_free, 48
        reps = lloyd(grow(empty, lambda dmin: dmin * weights), 4)
        k_free = k_keep
        if len(reps) > k_free:
            rep_lum = reps @ LUMA
            chosen = [int(np.argmin(rep_lum)), int(np.argmax(rep_lum))][:k_free]
            sat = reps.max(axis=1) - reps.min(axis=1)
            while len(chosen) < k_free:
                gap = np.linalg.norm(reps[:, None, :] - reps[chosen][None, :, :], axis=2).min(axis=1)
                gap[chosen] = -np.inf
                chosen.append(int(np.argmax(gap + 0.15 * sat)))
            starts.append(reps[chosen].copy())

    trials = []
    for start in starts:
        if len(start) == 0:
            continue
        for rounds in (0, 3, 10):
            cand = lloyd(start.copy(), rounds) if rounds else start.copy()
            # also try each result pushed slightly outward: dithering can only blend
            # BETWEEN palette colors, so a little extra reach often reproduces more
            for spread in (0.0, 0.12):
                trial = cand if spread == 0 else np.clip(
                    mean_color + (1.0 + spread) * (cand - mean_color), 0, 255).astype(np.float32)
                trials.append((perceived_error(trial), trial))
    trials.sort(key=lambda item: item[0])

    def limit_similar_colors(free):
        """Stops near-identical colors (especially blacks / whites) wasting slots."""
        for _ in range(2 * k_free):
            if len(free) == 0:
                break
            allc = finalize(np.vstack([fixed, free]))
            d = np.sqrt(_metric_dist_sq(allc, allc))
            lum = allc @ LUMA
            thr = similarity_threshold(0.5 * (lum[:, None] + lum[None, :]))
            too_close = (d < thr) & ~np.eye(len(allc), dtype=bool)
            too_close[:n_fixed, :n_fixed] = False
            if not too_close.any():
                break
            ratio = np.where(too_close, d / thr, np.inf)
            i, j = np.unravel_index(np.argmin(ratio), ratio.shape)
            # drop a free color of the pair: the one covering fewer pixels
            assign = np.argmin(dist_to(np.vstack([fixed, free])), axis=1)
            pop = np.bincount(assign, weights=weights, minlength=len(allc))
            cand = [x for x in (i, j) if x >= n_fixed]
            drop = min(cand, key=lambda x: pop[x]) - n_fixed
            rest = np.delete(free, drop, axis=0)
            # ...and spend the freed slot where the image is now reproduced worst,
            # but only on a color that is itself clearly distinct from the palette
            rest_all = finalize(np.vstack([fixed, rest]))
            dd = dist_to(rest_all)
            near = np.argmin(dd, axis=1)
            dmin = dd[np.arange(len(colors)), near]
            sep = 1.5 * similarity_threshold(0.5 * (col_lum + (rest_all @ LUMA)[near]))
            score = np.where(np.sqrt(dmin) >= sep, dmin * weights, 0.0)
            idx = int(np.argmax(score))
            if score[idx] <= 0:
                free = rest       # nothing distinct left in the image to spend it on
                continue
            free = lloyd(np.vstack([rest, colors[idx][None, :]]), 3)
        return free

    def anchor_to_range(free):
        """Makes sure the palette can reach the image's deepest shadow / brightest light."""
        if len(free) == 0:
            return free
        free = free.copy()
        order = np.argsort(col_lum)
        cum = np.cumsum(weights[order]) / total_w
        lo = order[: max(1, int(np.searchsorted(cum, RANGE_ANCHOR_SHARE)) + 1)]
        hi = order[min(len(order) - 1, int(np.searchsorted(cum, 1.0 - RANGE_ANCHOR_SHARE))):]
        dark = np.sum(colors[lo] * weights[lo, None], axis=0) / weights[lo].sum()
        bright = np.sum(colors[hi] * weights[hi, None], axis=0) / weights[hi].sum()
        all_lum = np.vstack([fixed, free]) @ LUMA
        i_dark, i_bright = int(np.argmin(all_lum)), int(np.argmax(all_lum))
        if i_dark >= n_fixed and dark @ LUMA < all_lum[i_dark]:
            free[i_dark - n_fixed] = dark
        if i_bright >= n_fixed and i_bright != i_dark and bright @ LUMA > all_lum[i_bright]:
            free[i_bright - n_fixed] = bright
        return free

    # --- finish the three most promising guesses and keep whichever looks best.
    #     The similar-color limit is a rule and always applies. Range anchoring is
    #     only kept when it does not cost this particular image visible accuracy.
    free, best_err = empty, np.inf
    for _, trial in trials[:3]:
        cand = limit_similar_colors(trial.copy()) if limit_similar else trial
        if len(cand) == 0:
            continue
        err = perceived_error(cand)
        if anchor_range:
            anchored = anchor_to_range(cand)
            anchored_err = perceived_error(anchored)
            if anchored_err <= err * (1.0 + ANCHOR_TOLERANCE):
                cand, err = anchored, anchored_err
        if err < best_err:
            free, best_err = cand, err

    out = finalize(free)

    # --- never return the same color twice (or one that repeats a fixed color)
    seen = {tuple(c) for c in np.round(finalize(fixed)).astype(int).tolist()}
    unique_rows = []
    for c in out:
        key = tuple(np.round(c).astype(int).tolist())
        if key not in seen:
            seen.add(key)
            unique_rows.append(c)
    out = np.array(unique_rows, dtype=np.float32).reshape(-1, 3)

    # --- image had fewer distinct colors than slots: pad with neutral greys
    if len(out) < k_free:
        have = np.vstack([finalize(fixed), out])
        for v in (0, 255, 136, 68, 204, 34, 170, 102, 238, 51, 119, 187, 221, 85, 153, 17):
            if len(out) >= k_free:
                break
            g = np.full((1, 3), v, dtype=np.float32)
            if len(have) == 0 or np.sqrt(_metric_dist_sq(g, have)).min() > 8.0:
                out = np.vstack([out, g])
                have = np.vstack([have, g])
        while len(out) < k_free:
            out = np.vstack([out, np.full((1, 3), 128, dtype=np.float32)])

    out = out[np.argsort(out @ LUMA, kind="stable")]
    return np.clip(np.round(out), 0, 255).astype(np.uint8)


def skin_candidate_mask(colors: np.ndarray) -> np.ndarray:
    """True for every (N,3) color whose HUE could be skin, from very dark to very
    light. Brightness is deliberately not part of the test: it uses the Cb/Cr
    chroma plane, where human skin of every shade falls in one compact region."""
    r, g, b = colors[:, 0], colors[:, 1], colors[:, 2]
    cb = 128.0 - 0.168736 * r - 0.331264 * g + 0.5 * b
    cr = 128.0 + 0.5 * r - 0.418688 * g - 0.081312 * b
    mx = np.maximum(1.0, colors.max(axis=1))
    sat = (mx - colors.min(axis=1)) / mx
    return ((cb >= 77) & (cb <= 127) & (cr >= 135) & (cr <= 175)
            & (r > g) & (g >= b * 0.9) & (sat >= 0.15) & (mx >= 28))


def find_skin_colors(colors: np.ndarray, weights: np.ndarray, center_weights=None, ref=None) -> np.ndarray:
    """Boolean mask of the histogram colors that belong to the picture's skin.

    Colors are compared by chromaticity - the color with brightness divided out - so
    the shadowed and the lit side of the same skin land close together. A color
    counts as skin if it sits near the skin's chromaticity, or near a slightly
    washed-out version of it (highlights lose saturation).

    ref: an (r, g, b) the user picked from the image. This is the reliable route.
    Without it the skin has to be GUESSED: plenty of things share skin's hue (wood,
    beige walls, orange cloth), so the guess takes the skin-hued group that
    scores best on area, closeness to typical skin chroma, richness of color and
    nearness to the middle of the frame.
    """
    total = np.maximum(1.0, colors.sum(axis=1))
    cx, cy = colors[:, 0] / total, colors[:, 1] / total

    def near(center):
        # distance to a segment through `center`: part-way toward neutral grey (1/3, 1/3)
        # for highlights, and a little the other way because shadows are richer in color
        mx_, my_ = center
        ax, ay = mx_ - SKIN_SHADOW_REACH * (1 / 3 - mx_), my_ - SKIN_SHADOW_REACH * (1 / 3 - my_)
        bx, by = mx_ + SKIN_HIGHLIGHT_REACH * (1 / 3 - mx_), my_ + SKIN_HIGHLIGHT_REACH * (1 / 3 - my_)
        seg = (bx - ax) ** 2 + (by - ay) ** 2
        t = np.clip(((cx - ax) * (bx - ax) + (cy - ay) * (by - ay)) / max(seg, 1e-9), 0.0, 1.0)
        on_line = np.hypot(cx - (ax + t * (bx - ax)), cy - (ay + t * (by - ay))) <= SKIN_GROUP_RADIUS
        # ...but never all the way to grey: pale skin sits close to neutral, and
        # without this a grey wall would count as its highlight
        colorful = np.hypot(cx - 1 / 3, cy - 1 / 3) >= 0.4 * np.hypot(mx_ - 1 / 3, my_ - 1 / 3)
        return on_line & colorful

    if ref is not None:
        r, g, b = (float(v) for v in ref)
        tot = max(1.0, r + g + b)
        return near((r / tot, g / tot)) & (colors.max(axis=1) >= 20)

    cand = skin_candidate_mask(colors)
    if not cand.any():
        return cand
    r, g, b = colors[:, 0], colors[:, 1], colors[:, 2]
    cb = 128.0 - 0.168736 * r - 0.331264 * g + 0.5 * b
    cr = 128.0 + 0.5 * r - 0.418688 * g - 0.081312 * b
    typical = np.exp(-0.5 * (((cb - 110.0) / 10.0) ** 2 + ((cr - 153.0) / 9.0) ** 2))
    area = weights if center_weights is None else center_weights
    mx = np.maximum(1.0, colors.max(axis=1))
    sat = (mx - colors.min(axis=1)) / mx
    # richer colors count for more: a big pale wall should not outvote a smaller face
    score = np.where(cand, area * typical * sat ** 1.5, 0.0)

    cell = SKIN_GROUP_RADIUS / 3.0
    n = int(1.0 / cell) + 2
    ix = np.floor(cx / cell).astype(np.int32)
    iy = np.floor(cy / cell).astype(np.int32)
    grid = np.bincount(ix * n + iy, weights=score, minlength=n * n).reshape(n, n)
    # sum each cell with its neighbours so the peak is a region, not a single bin
    pad = np.pad(grid, 1)
    smooth = sum(pad[1 + dx:1 + dx + n, 1 + dy:1 + dy + n] for dx in (-1, 0, 1) for dy in (-1, 0, 1))
    px, py = np.unravel_index(int(np.argmax(smooth)), smooth.shape)
    center = ((px + 0.5) * cell, (py + 0.5) * cell)
    for _ in range(3):  # settle the centre on the group's own weighted middle
        close = cand & (np.hypot(cx - center[0], cy - center[1]) <= SKIN_GROUP_RADIUS)
        if not close.any() or score[close].sum() <= 0:
            break
        center = (float(np.sum(cx[close] * score[close]) / score[close].sum()),
                  float(np.sum(cy[close] * score[close]) / score[close].sum()))
    return cand & near(center)


def restore_skin_color(rgb: np.ndarray, chroma: tuple, strength: float = None) -> np.ndarray:
    """Gives washed-out skin its color back.

    Where light glances off skin, a camera records something close to grey. In the
    full photo the eye still reads it as skin, but drawn with a handful of flat
    colors it simply looks grey. Each (N,3) color is moved toward the skin's own
    chromaticity in proportion to how washed-out it is: properly colored skin is not
    touched, a fully grey highlight receives `strength` of the skin's color.
    Brightness is kept exactly, so the shading of the face does not change.
    """
    strength = SKIN_COLOR_RESTORE if strength is None else strength
    rgb = np.asarray(rgb, dtype=np.float32)
    total = np.maximum(1.0, rgb.sum(axis=1, keepdims=True))
    c = rgb / total
    a = np.array([chroma[0], chroma[1], 1.0 - chroma[0] - chroma[1]], dtype=np.float32)
    grey = np.float32(1.0 / 3.0)
    a_far = max(1e-6, float(np.hypot(a[0] - grey, a[1] - grey)))
    c_far = np.hypot(c[:, 0] - grey, c[:, 1] - grey)
    washed = np.clip(1.0 - c_far / a_far, 0.0, 1.0)[:, None]
    c_new = c + (a[None, :] - c) * (strength * washed)
    lum = rgb @ LUMA
    out = c_new * (lum / np.maximum(1e-6, c_new @ LUMA))[:, None]
    # a very bright highlight cannot hold that much color without exceeding 255:
    # give back whatever does not fit instead of changing its brightness
    over = np.maximum(1.0, out.max(axis=1) / 255.0)[:, None]
    out = out / over + (lum[:, None] - (out / over) @ LUMA[:, None]) * 1.0
    return np.clip(out, 0.0, 255.0)


def label_regions(mask: np.ndarray) -> tuple:
    """Numbers the separate connected patches of a boolean (h, w) mask.
    Returns (labels, count): labels is -1 outside the mask, 0..count-1 inside."""
    h, w = mask.shape
    labels = np.full((h, w), -1, dtype=np.int32)
    inside = mask.tolist()
    lab = labels.tolist()
    count = 0
    for y0, x0 in zip(*np.nonzero(mask)):
        y0, x0 = int(y0), int(x0)
        if lab[y0][x0] != -1:
            continue
        lab[y0][x0] = count
        stack = [(y0, x0)]
        while stack:
            y, x = stack.pop()
            for ny, nx in ((y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)):
                if 0 <= ny < h and 0 <= nx < w and inside[ny][nx] and lab[ny][nx] == -1:
                    lab[ny][nx] = count
                    stack.append((ny, nx))
        count += 1
    return np.array(lab, dtype=np.int32), count


def extract_skin_region(pixels: np.ndarray, ref=None, seed=None, mask=None):
    """Finds the skin in an (h, w, 3) uint8 image.

    Returns None if there is none, else (mask, chroma, colors, weights):
    mask   - (h, w) bool, True on skin
    chroma - the skin's chromaticity (x, y), for restore_skin_color()
    colors, weights - histogram of the skin AFTER color restoration, i.e. the
                      colors the skin tones of the palette have to reproduce

    Step 1 - core skin: pixels whose color clearly belongs to the skin (see
    find_skin_colors; `ref` is the color the user picked, if any).

    `seed` is where the user clicked, as (x, y) fractions of this image.

    Step 2 - the rest of the face: highlights. Where light glances off skin it
    washes out toward grey or beige, colors a wall or a table can have too, so
    they cannot be recognised by color alone. They CAN be recognised by position:
    the core is grown outward into touching pixels that are lighter, paler versions
    of the same hue - but only across smooth shading, never across a hard edge, so
    it follows a cheek into its highlight without spilling from a hand onto the
    table underneath it.

    Step 3 - drop look-alikes. Wood, lamps and warm walls pass a color test too.
    The skin patches are separated; the main one is the patch nearest the click
    (or, when guessing, the richest and most central), and any other patch is
    kept only if its color closely matches that one - so both hands stay with
    the face, and a tan cupboard does not.

    A highlight is a closed patch, so its growth stops by itself; growth still
    spreading at the distance limit has leaked into a wall or sky and is undone.
    """
    h, w, _ = pixels.shape
    colors, weights, center_weights, index = build_color_histogram(Image.fromarray(pixels), return_index=True,
                                                                   mask=mask)
    if len(colors) == 0:
        return None
    inside = index >= 0                   # False only for left-out (transparent) pixels
    index = np.maximum(index, 0)
    core_bins = find_skin_colors(colors, weights, center_weights, ref)
    if weights[core_bins].sum() < SKIN_MIN_SHARE * weights.sum():
        return None
    core = core_bins[index] & inside

    # chromaticity of the core skin, and of every color
    total = np.maximum(1.0, colors.sum(axis=1))
    cx, cy = colors[:, 0] / total, colors[:, 1] / total
    cw = weights * core_bins
    ax, ay = float(np.sum(cx * cw) / cw.sum()), float(np.sum(cy * cw) / cw.sum())
    lum = colors @ LUMA
    core_lum = float(np.sum(lum * cw) / cw.sum())

    # candidate highlights: on the line from the skin's chromaticity to neutral grey
    # (any amount of wash-out), not much darker than typical skin, not blown-out white
    bx, by = 1.0 / 3.0, 1.0 / 3.0
    seg = (bx - ax) ** 2 + (by - ay) ** 2
    t = np.clip(((cx - ax) * (bx - ax) + (cy - ay) * (by - ay)) / max(seg, 1e-9), 0.0, 1.0)
    on_line = np.hypot(cx - (ax + t * (bx - ax)), cy - (ay + t * (by - ay))) <= SKIN_GROUP_RADIUS
    cand_bins = on_line & (lum >= core_lum * 0.8) & (lum <= SKIN_HIGHLIGHT_MAX_LUMA)
    cand = cand_bins[index] & ~core & inside

    # grow the core into touching candidates, one ring of pixels per step
    px = pixels.astype(np.float32) * LUMA_SQRT
    region = core.copy()
    shifts = ((1, 0), (-1, 0), (0, 1), (0, -1))
    smooth = []
    for dy, dx in shifts:
        nb = np.roll(px, (dy, dx), axis=(0, 1))
        ok = np.sqrt(np.sum((px - nb) ** 2, axis=2)) <= SKIN_GROW_SMOOTHNESS
        # np.roll wraps around: a pixel on the border has no neighbour on that side
        if dy == 1: ok[0, :] = False
        if dy == -1: ok[-1, :] = False
        if dx == 1: ok[:, 0] = False
        if dx == -1: ok[:, -1] = False
        smooth.append(ok)
    last_ring, still_growing = None, False
    for _ in range(max(3, int(round(SKIN_GROW_REACH * max(h, w))))):
        reach = np.zeros_like(region)
        for (dy, dx), ok in zip(shifts, smooth):
            reach |= np.roll(region, (dy, dx), axis=(0, 1)) & ok
        ring = reach & cand & ~region
        still_growing = bool(ring.any())
        if not still_growing:
            break
        last_ring = ring
        region = region | ring

    # A real highlight is a closed patch: the growth fills it and stops by itself.
    # Growth that was still spreading when it hit the distance limit has leaked into
    # something large and pale (a wall, a sky), so that whole patch is taken back.
    if still_growing and last_ring is not None:
        grown_labels, grown_count = label_regions(region & ~core)
        leaking = np.zeros(grown_count, dtype=bool)
        leaking[np.unique(grown_labels[last_ring])] = True
        region = region & ~(leaking[np.maximum(grown_labels, 0)] & (grown_labels >= 0))

    # ---- step 3: keep the main skin patch and the patches that match it
    labels, count = label_regions(region)
    if count > 1:
        flat = labels.reshape(-1)
        in_core = (core.reshape(-1)) & (flat >= 0)
        pcx, pcy = cx[index].reshape(-1), cy[index].reshape(-1)
        core_n = np.bincount(flat[in_core], minlength=count).astype(np.float64)
        mean_x = np.bincount(flat[in_core], weights=pcx[in_core], minlength=count) / np.maximum(1.0, core_n)
        mean_y = np.bincount(flat[in_core], weights=pcy[in_core], minlength=count) / np.maximum(1.0, core_n)

        yy, xx = np.mgrid[0:h, 0:w]
        if seed is not None:
            d2 = (xx - seed[0] * (w - 1)) ** 2 + (yy - seed[1] * (h - 1)) ** 2
            pixel_score = np.exp(-d2 / (2.0 * (0.12 * max(h, w)) ** 2))
        else:
            r_, g_, b_ = colors[:, 0], colors[:, 1], colors[:, 2]
            cb = 128.0 - 0.168736 * r_ - 0.331264 * g_ + 0.5 * b_
            cr = 128.0 + 0.5 * r_ - 0.418688 * g_ - 0.081312 * b_
            mxc = np.maximum(1.0, colors.max(axis=1))
            satc = (mxc - colors.min(axis=1)) / mxc
            typical = np.exp(-0.5 * (((cb - 110.0) / 10.0) ** 2 + ((cr - 153.0) / 9.0) ** 2))
            centered = np.exp(-(((yy + 0.5) / h - 0.5) ** 2 + ((xx + 0.5) / w - 0.5) ** 2) / (2.0 * 0.28 ** 2))
            pixel_score = (typical * satc ** 1.5)[index] * centered
        comp_score = np.bincount(flat[in_core], weights=pixel_score.reshape(-1)[in_core], minlength=count)
        main = int(np.argmax(comp_score))
        alike = (np.hypot(mean_x - mean_x[main], mean_y - mean_y[main]) <= SKIN_MATCH_RADIUS) & (core_n >= 6)
        alike[main] = True
        region = region & alike[np.maximum(labels, 0)]
        keep_core = core & region
        if keep_core.any():   # describe the skin by what was kept, not by the look-alikes
            kc = keep_core.reshape(-1)
            ax, ay = float(pcx[kc].mean()), float(pcy[kc].mean())

    if int(region.sum()) < 16:
        return None
    restored = restore_skin_color(pixels[region], (ax, ay))
    skin_colors, skin_weights, _ = build_color_histogram(
        Image.fromarray(np.round(restored).astype(np.uint8)[None, :, :]))
    return region, (ax, ay), skin_colors, skin_weights


def build_image_skin_ramp(sc: np.ndarray, sw: np.ndarray, n: int, snap: bool = True):
    """n skin tones fitted to the skin's own colors (from extract_skin_region),
    dark to bright.

    The inner tones are fitted to the skin pixels. The two end tones are pushed
    PAST the darkest / brightest skin actually present: dithering can only mix
    colors that lie between palette entries, so a ramp that stops exactly at the
    image's range cannot reproduce its deepest contour shadow or highlight.
    Returns None if the skin has too few distinct tones to build a ramp from.
    """
    if n < 3 or len(sc) < n:
        return None
    sc = sc.astype(np.float32)
    sw = sw.astype(np.float32)
    lum = sc @ LUMA
    order = np.argsort(lum)
    cum = np.cumsum(sw[order]) / sw.sum()
    lo = order[: max(1, int(np.searchsorted(cum, 0.03)) + 1)]
    hi = order[min(len(order) - 1, int(np.searchsorted(cum, 0.97))):]
    mean = np.sum(sc * sw[:, None], axis=0) / sw.sum()
    dark = np.sum(sc[lo] * sw[lo, None], axis=0) / sw[lo].sum()
    bright = np.sum(sc[hi] * sw[hi, None], axis=0) / sw[hi].sum()
    ends = np.clip(np.array([
        dark + SKIN_RANGE_EXTEND * (dark - mean),
        bright + SKIN_RANGE_EXTEND * (bright - mean),
    ], dtype=np.float32), 0, 255)
    if snap:
        ends = snap_to_rgb444(ends).astype(np.float32)
        if np.array_equal(ends[0], ends[1]):
            return None

    inner = fit_palette(sc, sw, n - 2, fixed=ends, snap=snap, limit_similar=True, anchor_range=False)
    ramp = np.vstack([ends, inner.astype(np.float32)])
    # fit_palette pads with greys if the skin area has too few distinct tones;
    # swap any such non-skin filler for the nearest unused generic skin tone
    ramp_u8 = np.clip(np.round(ramp), 0, 255).astype(np.uint8)
    spare = [g for g in (snap_to_rgb444(MASTER_SKIN_RAMP) if snap else MASTER_SKIN_RAMP.astype(np.uint8))]
    for i in range(2, len(ramp_u8)):
        c = ramp_u8[i].astype(np.float32)
        if np.sqrt(_metric_dist_sq(c[None, :], sc)).min() > 24.0:
            for g in spare:
                if not any(np.array_equal(g, r) for r in ramp_u8):
                    ramp_u8[i] = g
                    break
    return ramp_u8[np.argsort(ramp_u8.astype(np.float32) @ LUMA, kind="stable")]


def tint_palette_with_accent(palette: np.ndarray, ramp: np.ndarray, protected: int = 0) -> np.ndarray:
    """Washes an accent hue through a palette the way a PC-98 palette swap does.

    The image is drawn with whatever colors the palette holds, so re-coloring the
    palette re-colors the picture. Shadows and neutral colors (greys, off-whites,
    dull tones) are pulled toward the accent; vivid colors and skin tones are left
    alone so the subject still reads correctly. Every color keeps its brightness,
    so the picture's light and shade are unchanged - only its mood shifts.

    ramp: the accent from dark to light. A color is pulled toward the ramp shade
    of its OWN brightness. The first `protected` entries (skin ramp) never change.
    """
    pal = palette.astype(np.float32)
    lum = pal @ LUMA
    mx = np.maximum(1.0, pal.max(axis=1))
    sat = (mx - pal.min(axis=1)) / mx

    # accent shade for any brightness: black -> ramp steps -> white
    stops = np.vstack([[0, 0, 0], ramp.astype(np.float32), [255, 255, 255]]).astype(np.float32)
    stop_lum = stops @ LUMA
    order = np.argsort(stop_lum)
    stops, stop_lum = stops[order], stop_lum[order]
    target = np.stack([np.interp(lum, stop_lum, stops[:, c]) for c in range(3)], axis=1)

    def ease(x, lo, hi):
        t = np.clip((x - lo) / (hi - lo), 0.0, 1.0)
        return t * t * (3.0 - 2.0 * t)

    neutral = 1.0 - ease(sat, ACCENT_NEUTRAL_SAT[0], ACCENT_NEUTRAL_SAT[1])   # 1 = grey
    shadow = 1.0 - ease(lum, ACCENT_SHADOW_LUMA[0], ACCENT_SHADOW_LUMA[1])    # 1 = dark
    # a dark color that is clearly a hue of its own (deep green foliage, navy cloth)
    # takes less of the tint than a dark grey does, so it is not turned to mud
    amount = np.maximum(ACCENT_NEUTRAL_AMOUNT * neutral,
                        ACCENT_SHADOW_AMOUNT * shadow * (0.35 + 0.65 * neutral))
    amount = np.where(skin_candidate_mask(pal), amount * ACCENT_SKIN_AMOUNT, amount)
    amount[:protected] = 0.0

    out = pal + (target - pal) * amount[:, None]
    # hold each color's brightness exactly where it was
    out += (lum - out @ LUMA)[:, None]
    return np.clip(np.round(out), 0, 255).astype(np.uint8)


def build_preset_palettes(colors: np.ndarray, weights: np.ndarray, num_colors: int,
                          snap: bool, skin_hist=None) -> tuple:
    """Builds the eight image-driven presets. Everything starts from ONE fitted
    default palette; the other seven are adjustments of it. Each is (16, 3) uint8
    with unused rows left black. Also returns whether a skin ramp was built.

    skin_hist: (colors, weights) of the image's skin for Skin Tone Focus, else None."""
    n_skin = num_colors // 2 if skin_hist is not None else 0
    skin = build_image_skin_ramp(skin_hist[0], skin_hist[1], n_skin, snap) if n_skin else None
    if skin is None:
        n_skin = 0                             # no skin in this picture: nothing to focus on
        default = fit_palette(colors, weights, num_colors, snap=snap)
    else:
        # Fit the other half as if only the MEASURED skin tones existed. The two
        # stretched end tones are not colors from the picture, so nothing else (a
        # white mug, a pale wall) should be left to rely on them.
        rest = fit_palette(colors, weights, num_colors - n_skin, fixed=skin[1:-1], snap=snap)
        # ...unless the picture really does contain a color right next to one of them
        # (typically black beside the dark end): then that end tone is doing real
        # work, and fitting again with it in place frees the duplicate slot.
        ends = np.array([skin[0], skin[-1]], dtype=np.float32)
        gap = np.sqrt(_metric_dist_sq(ends, rest.astype(np.float32)))
        lum_pair = 0.5 * ((ends @ LUMA)[:, None] + (rest.astype(np.float32) @ LUMA)[None, :])
        clash = (gap < similarity_threshold(lum_pair)).any(axis=1)
        if clash.any():
            fixed = np.vstack([skin[1:-1], ends[clash].astype(np.uint8)])
            rest = fit_palette(colors, weights, num_colors - n_skin, fixed=fixed, snap=snap)
        default = np.vstack([skin, rest])

    def pad(p):
        out = np.zeros((16, 3), dtype=np.uint8)
        out[:num_colors] = p[:num_colors]
        return out

    def toned(mode):
        p = adjust_palette_accents(default, mode)
        p[:n_skin] = default[:n_skin]          # skin tones stay true to the image
        p = snap_to_rgb444(p) if snap else p
        # if the shift made a color land on one already in the palette, leave it as it was
        for i in range(n_skin, len(p)):
            if any(np.array_equal(p[i], p[j]) for j in range(i)):
                p[i] = default[i]
        return p

    def accented(hue):
        p = tint_palette_with_accent(default, ACCENT_RAMPS[hue], protected=n_skin)
        p = snap_to_rgb444(p) if snap else p
        # if tinting made two colors identical, leave the later one as it was
        for i in range(n_skin, len(p)):
            if any(np.array_equal(p[i], p[j]) for j in range(i)):
                p[i] = default[i]
        return p

    palettes = [pad(default), pad(toned("vibrant")), pad(toned("warm")), pad(toned("cool")),
                pad(accented("purple")), pad(accented("green")), pad(accented("red")), pad(accented("blue"))]
    return palettes, n_skin > 0


# --- Error-Diffusion Dithering ---
def floyd_steinberg_indices(arr: np.ndarray, palette: np.ndarray, weights: np.ndarray, strength: float,
                            skin_mask=None, skin_slots: int = 0, opaque_mask=None) -> np.ndarray:
    """Floyd-Steinberg dithering that honours the app's own controls.

    arr: (h, w, 3) float image, palette: (k, 3), weights: channel weights used to
    pick the nearest color, strength: 0..1 share of each pixel's error passed on to
    its neighbours (1 = classic Floyd-Steinberg, 0 = plain posterize).

    A pixel only depends on the one to its left and the three above it, so every
    pixel with the same value of (x + 2*y) can be processed together. That turns
    w*h slow Python steps into w + 2*h fast NumPy steps with identical output.
    """
    h, w, _ = arr.shape
    stride = w + 2                          # one spare column each side, one spare row below
    buf = np.zeros(((h + 1) * stride, 3), dtype=np.float32)
    buf.reshape(h + 1, stride, 3)[:h, 1:w + 1] = arr
    pal = palette.astype(np.float32)
    sqrt_w = np.sqrt(weights).astype(np.float32)
    pal_s = pal * sqrt_w
    pal_sq = np.sum(pal_s ** 2, axis=1)
    out = np.zeros((h + 1) * stride, dtype=np.uint8)   # same layout as buf
    # optional: transparent pixels (opaque_mask False) pass no error to their neighbours
    keep = None
    if opaque_mask is not None:
        keep = np.zeros((h + 1) * stride, dtype=np.float32)
        keep.reshape(h + 1, stride)[:h, 1:w + 1] = opaque_mask
    # optional: pixels marked in skin_mask may only use the first skin_slots colors
    restrict = None
    if skin_mask is not None and 0 < skin_slots < len(pal):
        restrict = np.zeros((h + 1) * stride, dtype=bool)
        restrict.reshape(h + 1, stride)[:h, 1:w + 1] = skin_mask
        barred = np.zeros(len(pal), dtype=np.float32)
        barred[skin_slots:] = 1e12
    pal_s2 = (-2.0 * pal_s.T).astype(np.float32)
    step = stride - 2                                  # moving down one row on a wavefront
    k7, k3, k5, k1 = (np.float32(strength * v / 16.0) for v in (7, 3, 5, 1))

    for t in range(w + 2 * (h - 1)):
        y0 = max(0, (t - w + 2) // 2)
        y1 = min(h - 1, t // 2)
        if y0 > y1:
            continue
        # buf index of pixel (x = t - 2y, y) is y*stride + x + 1 = (t + 1) + y*(stride - 2)
        pos = np.arange(t + 1 + y0 * step, t + 2 + y1 * step, step)
        vals = buf[pos]
        np.clip(vals, 0.0, 255.0, out=vals)
        dist = (vals * sqrt_w) @ pal_s2 + pal_sq
        if restrict is not None:
            dist += restrict[pos][:, None] * barred[None, :]
        idx = dist.argmin(axis=1)
        out[pos] = idx
        err = vals - pal[idx]
        if keep is not None:
            err *= keep[pos][:, None]
        buf[pos + 1] += err * k7                # right
        buf[pos + (stride - 1)] += err * k3     # below-left
        buf[pos + stride] += err * k5           # below
        buf[pos + (stride + 1)] += err * k1     # below-right
    return np.ascontiguousarray(out.reshape(h + 1, stride)[:h, 1:w + 1])



# --- Vectorized Fast HSL Color Engine ---
def fast_rgb_to_hsl(rgb: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Vectorized conversion of float32 RGB [0, 1] to HSL (H in [0, 360], S/L in [0, 1])."""
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    maxc = np.maximum(np.maximum(r, g), b)
    minc = np.minimum(np.minimum(r, g), b)
    l = (maxc + minc) * 0.5
    delta = maxc - minc

    mask = delta > 1e-5
    s = np.zeros_like(l)
    denom = np.where(l <= 0.5, maxc + minc, 2.0 - maxc - minc)
    denom = np.where(mask, denom, 1.0)
    s[mask] = delta[mask] / denom[mask]

    h = np.zeros_like(l)
    delta_safe = np.where(mask, delta, 1.0)
    r_mask = mask & (maxc == r)
    g_mask = mask & (maxc == g) & (~r_mask)
    b_mask = mask & (maxc == b) & (~r_mask) & (~g_mask)

    h[r_mask] = ((g[r_mask] - b[r_mask]) / delta_safe[r_mask]) % 6.0
    h[g_mask] = ((b[g_mask] - r[g_mask]) / delta_safe[g_mask]) + 2.0
    h[b_mask] = ((r[b_mask] - g[b_mask]) / delta_safe[b_mask]) + 4.0
    h = h * 60.0
    return h, s, l


def fast_hsl_to_rgb(h: np.ndarray, s: np.ndarray, l: np.ndarray) -> np.ndarray:
    """Vectorized conversion of HSL to float32 RGB [0, 1] using direct sector masks."""
    h = h % 360.0
    s = np.clip(s, 0.0, 1.0)
    l = np.clip(l, 0.0, 1.0)

    c = (1.0 - np.abs(2.0 * l - 1.0)) * s
    x = c * (1.0 - np.abs(((h / 60.0) % 2.0) - 1.0))
    m = l - c * 0.5

    h_idx = (h / 60.0).astype(np.int32) % 6

    r = np.zeros_like(h)
    g = np.zeros_like(h)
    b = np.zeros_like(h)

    m0 = (h_idx == 0)
    m1 = (h_idx == 1)
    m2 = (h_idx == 2)
    m3 = (h_idx == 3)
    m4 = (h_idx == 4)
    m5 = (h_idx == 5)

    r[m0] = c[m0]; g[m0] = x[m0]
    r[m1] = x[m1]; g[m1] = c[m1]
    g[m2] = c[m2]; b[m2] = x[m2]
    g[m3] = x[m3]; b[m3] = c[m3]
    r[m4] = x[m4]; b[m4] = c[m4]
    r[m5] = c[m5]; b[m5] = x[m5]

    rgb = np.stack([r + m, g + m, b + m], axis=-1)
    return np.clip(rgb, 0.0, 1.0)


def compute_hue_weight_vectorized(h_arr: np.ndarray, soft_min: float, hard_min: float, hard_max: float, soft_max: float) -> np.ndarray:
    """Computes a C1 continuous weight [0, 1] for each hue given 4 angular limits."""
    ref = soft_min % 360.0
    t_h = (h_arr - ref) % 360.0
    t_hard_min = (hard_min - ref) % 360.0
    t_hard_max = (hard_max - ref) % 360.0
    t_soft_max = (soft_max - ref) % 360.0

    w = np.zeros_like(t_h, dtype=np.float32)

    if t_hard_min > 1e-4:
        mask_up = (t_h >= 0.0) & (t_h < t_hard_min)
        u = t_h[mask_up] / t_hard_min
        w[mask_up] = u * u * (3.0 - 2.0 * u)

    mask_plat = (t_h >= t_hard_min) & (t_h <= t_hard_max)
    w[mask_plat] = 1.0

    if t_soft_max > t_hard_max + 1e-4:
        mask_down = (t_h > t_hard_max) & (t_h <= t_soft_max)
        v = (t_soft_max - t_h[mask_down]) / (t_soft_max - t_hard_max)
        w[mask_down] = v * v * (3.0 - 2.0 * v)

    return w


def apply_hsl_transform(rgb_arr: np.ndarray, master_hsl: list, color_hsl_data: dict) -> np.ndarray:
    """Applies master HSL and selective 4-point range color adjustments to an RGB array."""
    is_master_zero = (master_hsl[0] == 0 and master_hsl[1] == 0 and master_hsl[2] == 0)
    has_color_active = any(
        d['shifts'][0] != 0 or d['shifts'][1] != 0 or d['shifts'][2] != 0
        for d in color_hsl_data.values()
    )
    if is_master_zero and not has_color_active:
        return rgb_arr

    arr_norm = rgb_arr.astype(np.float32) / 255.0
    h, s, l = fast_rgb_to_hsl(arr_norm)

    if has_color_active:
        tot_h_shift = np.zeros_like(h)
        tot_s_mult = np.ones_like(s)
        tot_l_shift = np.zeros_like(l)

        for data in color_hsl_data.values():
            dh, ds, dl = data['shifts']
            if dh == 0 and ds == 0 and dl == 0:
                continue
            p0, p1, p2, p3 = data['range']
            weight = compute_hue_weight_vectorized(h, p0, p1, p2, p3) * (s > 0.04)

            if dh != 0:
                tot_h_shift += weight * dh
            if ds != 0:
                tot_s_mult += weight * (ds / 100.0)
            if dl != 0:
                tot_l_shift += weight * (dl / 200.0)

        h = (h + tot_h_shift) % 360.0
        s = np.clip(s * np.maximum(0.0, tot_s_mult), 0.0, 1.0)
        l = np.clip(l + tot_l_shift, 0.0, 1.0)

    mh, ms, ml = master_hsl
    if mh != 0:
        h = (h + mh) % 360.0
    if ms != 0:
        s = np.clip(s * max(0.0, 1.0 + ms / 100.0), 0.0, 1.0)
    if ml != 0:
        if ml > 0:
            l = l + (1.0 - l) * (ml / 100.0)
        else:
            l = l * (1.0 + ml / 100.0)

    rgb_transformed = fast_hsl_to_rgb(h, s, l)
    return rgb_transformed * 255.0


# --- Interactive Photoshop/Affinity HSL Wheel Widget ---
class HSLColorWheel(QWidget):
    range_changed = pyqtSignal(list)
    range_editing_finished = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(210, 210)
        self.setMouseTracking(True)

        self.color_key = 'master'
        self.color_range = [325.0, 342.5, 17.5, 35.0]

        self.r_outer = 84.0
        self.r_inner = 64.0
        self.handle_radius = 6.0

        self.active_handle = None
        self.hovered_handle = None
        self.last_drag_angle = 0.0

        self.wheel_pixmap = self.generate_wheel_pixmap(210, 210, self.r_outer, self.r_inner)

    def generate_wheel_pixmap(self, w: int, h: int, r_out: float, r_in: float) -> QPixmap:
        pix = QPixmap(w, h)
        pix.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pix)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        cx, cy = w / 2.0, h / 2.0
        grad = QConicalGradient(cx, cy, 0.0)
        for deg in range(0, 361, 15):
            grad.setColorAt(deg / 360.0, QColor.fromHsvF(((360 - deg) % 360) / 360.0, 1.0, 1.0))

        path = QPainterPath()
        path.setFillRule(Qt.FillRule.OddEvenFill)
        path.addEllipse(QPointF(cx, cy), r_out, r_out)
        path.addEllipse(QPointF(cx, cy), r_in, r_in)
        painter.fillPath(path, QBrush(grad))

        painter.setPen(QPen(QColor(40, 40, 50, 180), 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(QPointF(cx, cy), r_out, r_out)
        painter.drawEllipse(QPointF(cx, cy), r_in, r_in)
        painter.end()
        return pix

    def set_color_data(self, key: str, color_range: list):
        self.color_key = key
        self.color_range = list(color_range)
        self.active_handle = None
        self.update()

    def angle_to_point(self, r: float, deg: float) -> QPointF:
        cx, cy = self.width() / 2.0, self.height() / 2.0
        rad = math.radians(deg)
        return QPointF(cx + r * math.cos(rad), cy + r * math.sin(rad))

    def get_handle_positions(self) -> list:
        p0, p1, p2, p3 = self.color_range
        return [
            self.angle_to_point(self.r_outer, p0),
            self.angle_to_point(self.r_inner, p1),
            self.angle_to_point(self.r_inner, p2),
            self.angle_to_point(self.r_outer, p3),
        ]

    def hit_test_handle(self, pt: QPointF):
        if self.color_key == 'master':
            return None
        positions = self.get_handle_positions()
        for idx, h_pos in enumerate(positions):
            dist = math.hypot(pt.x() - h_pos.x(), pt.y() - h_pos.y())
            # Generous 16.5px hit radius (increased from 10px) for effortless clicking and dragging
            if dist <= self.handle_radius + 10.5:
                return idx
        return None

    def is_on_hard_arc(self, pt: QPointF) -> bool:
        if self.color_key == 'master':
            return False
        cx, cy = self.width() / 2.0, self.height() / 2.0
        dist = math.hypot(pt.x() - cx, pt.y() - cy)
        if not (self.r_inner - 10.0 <= dist <= self.r_outer + 10.0):
            return False

        angle = (math.degrees(math.atan2(pt.y() - cy, pt.x() - cx))) % 360.0
        p1, p2 = self.color_range[1], self.color_range[2]
        rel_angle = (angle - p1) % 360.0
        span = (p2 - p1) % 360.0
        return rel_angle <= span

    def update_handle_position(self, handle_idx: int, new_angle: float):
        p = list(self.color_range)
        d_hard = (p[2] - p[1]) % 360.0
        center = (p[1] + d_hard * 0.5) % 360.0
        anti_center = (center + 180.0) % 360.0

        q = [(x - anti_center) % 360.0 for x in p]
        q_new = (new_angle - anti_center) % 360.0
        min_gap = 2.0

        if handle_idx == 0:
            q[0] = min(q_new, q[1] - min_gap)
        elif handle_idx == 1:
            q[1] = max(q[0] + min_gap, min(q_new, q[2] - min_gap))
        elif handle_idx == 2:
            q[2] = max(q[1] + min_gap, min(q_new, q[3] - min_gap))
        elif handle_idx == 3:
            q[3] = max(q[2] + min_gap, q_new)

        self.color_range = [(val + anti_center) % 360.0 for val in q]
        self.range_changed.emit(self.color_range)

    def rotate_range(self, delta_deg: float):
        self.color_range = [(x + delta_deg) % 360.0 for x in self.color_range]
        self.range_changed.emit(self.color_range)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            pt = event.position()
            hit_idx = self.hit_test_handle(pt)
            if hit_idx is not None:
                self.active_handle = hit_idx
            elif self.is_on_hard_arc(pt):
                self.active_handle = 'arc'
                cx, cy = self.width() / 2.0, self.height() / 2.0
                self.last_drag_angle = (math.degrees(math.atan2(pt.y() - cy, pt.x() - cx))) % 360.0
            self.update()

    def mouseMoveEvent(self, event):
        pt = event.position()
        cx, cy = self.width() / 2.0, self.height() / 2.0
        cur_angle = (math.degrees(math.atan2(pt.y() - cy, pt.x() - cx))) % 360.0

        if self.active_handle is not None and self.color_key != 'master':
            if isinstance(self.active_handle, int):
                self.update_handle_position(self.active_handle, cur_angle)
            elif self.active_handle == 'arc':
                delta = (cur_angle - self.last_drag_angle)
                norm_delta = (delta + 180.0) % 360.0 - 180.0
                self.rotate_range(norm_delta)
                self.last_drag_angle = cur_angle
            self.update()
        else:
            old_hover = self.hovered_handle
            self.hovered_handle = self.hit_test_handle(pt)
            if self.hovered_handle is not None:
                self.setCursor(Qt.CursorShape.PointingHandCursor)
            elif self.is_on_hard_arc(pt):
                self.setCursor(Qt.CursorShape.SizeAllCursor)
            else:
                self.setCursor(Qt.CursorShape.ArrowCursor)
            if old_hover != self.hovered_handle:
                self.update()

    def mouseReleaseEvent(self, event):
        if self.active_handle is not None:
            self.active_handle = None
            self.range_editing_finished.emit()
            self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.drawPixmap(0, 0, self.wheel_pixmap)

        if self.color_key == 'master':
            painter.setPen(QColor(130, 140, 160))
            painter.setFont(ui_font(11, QFont.Weight.Bold))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, tr("ALL"))
            painter.end()
            return

        p0, p1, p2, p3 = self.color_range
        pts = self.get_handle_positions()

        span = (p2 - p1) % 360.0
        steps = max(2, int(span / 3.0))
        path = QPainterPath()
        path.moveTo(pts[0])
        path.lineTo(pts[1])
        for i in range(1, steps + 1):
            deg = (p1 + (span * i / steps)) % 360.0
            path.lineTo(self.angle_to_point(self.r_inner, deg))
        path.lineTo(pts[3])

        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(15, 15, 20, 220), 4.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawPath(path)
        painter.setPen(QPen(QColor(255, 255, 255, 240), 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawPath(path)

        for i, pos in enumerate(pts):
            is_active = (i == self.active_handle or i == self.hovered_handle)
            r = self.handle_radius + (1.5 if is_active else 0.0)

            painter.setPen(QPen(QColor(20, 20, 25), 1.5))
            fill_color = QColor(255, 255, 255) if is_active else QColor(215, 220, 230)
            painter.setBrush(QBrush(fill_color))
            painter.drawEllipse(pos, r, r)

        painter.end()


# --- Custom Interactive Swatch Button ---
class ColorOptionButton(QPushButton):
    def __init__(self, key: str, color_hex: str | None = None, is_master: bool = False, parent=None):
        super().__init__(parent)
        self.key = key
        self.color_hex = color_hex
        self.is_master = is_master
        self.is_selected = False
        self.current_qcolor = QColor(color_hex) if color_hex else None
        self.setFixedSize(28, 28)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def setSelected(self, selected: bool):
        self.is_selected = selected
        self.update()

    def set_color_from_hue(self, hue_deg: float):
        if not self.is_master:
            self.current_qcolor = QColor.fromHslF((hue_deg % 360.0) / 360.0, 1.0, 0.5)
            self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        cx, cy = self.width() / 2.0, self.height() / 2.0

        if self.is_master:
            grad = QConicalGradient(cx, cy, 0.0)
            for deg in range(0, 361, 30):
                grad.setColorAt(deg / 360.0, QColor.fromHsvF(((360 - deg) % 360) / 360.0, 1.0, 1.0))
            painter.setBrush(QBrush(grad))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawEllipse(QPointF(cx, cy), 11.5, 11.5)
        else:
            col = self.current_qcolor if self.current_qcolor else QColor(self.color_hex)
            painter.setBrush(QBrush(col))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawEllipse(QPointF(cx, cy), 11.5, 11.5)

        if self.is_selected:
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(255, 255, 255), 2.5))
            painter.drawEllipse(QPointF(cx, cy), 12.5, 12.5)
        else:
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(45, 45, 55), 1.0))
            painter.drawEllipse(QPointF(cx, cy), 12.0, 12.0)

        painter.end()


# --- Wheel-Proof Controls for Scroll Areas ---
class NoWheelComboBox(QComboBox):
    def wheelEvent(self, event):
        event.ignore()


class NoWheelSpinBox(QSpinBox):
    def wheelEvent(self, event):
        event.ignore()


class NoWheelDoubleSpinBox(QDoubleSpinBox):
    def wheelEvent(self, event):
        event.ignore()


# --- Interactive Clickable Number SpinBox for Sliders ---
class ValueSpinBox(QSpinBox):
    def __init__(self, min_val: int, max_val: int, default_val: int, suffix: str = "", parent=None):
        super().__init__(parent)
        self.setRange(min_val, max_val)
        self.setValue(default_val)
        self.setSuffix(suffix)
        self.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.setFixedWidth(54)
        self.setCursor(Qt.CursorShape.IBeamCursor)
        self.setStyleSheet("""
            QSpinBox {
                background-color: #24242e;
                border: 1px solid #3a3a48;
                border-radius: 3px;
                color: #ffffff;
                font-family: 'Segoe UI', 'Yu Gothic UI', 'Meiryo UI', 'Hiragino Sans', Arial;
                font-size: 11px;
                font-weight: bold;
                padding: 1px 3px;
            }
            QSpinBox:hover {
                border-color: #555566;
            }
            QSpinBox:focus {
                border: 1px solid #5a88c8;
                background-color: #1a1a24;
            }
        """)

    def wheelEvent(self, event):
        event.ignore()

    # Some Qt 6 versions give a spin box's text area a width of 1 pixel when the box
    # has no arrow buttons AND a stylesheet border or padding, which hides the number
    # completely. Qt recalculates that area on these events, so it is checked after
    # each one and, if collapsed, given the box's inside area (inside the 1px border
    # and 3px side padding set in the stylesheet above).
    _GEOMETRY_EVENTS = (QEvent.Type.Resize, QEvent.Type.Show, QEvent.Type.StyleChange,
                        QEvent.Type.FontChange, QEvent.Type.Polish, QEvent.Type.LayoutDirectionChange)

    def event(self, event):
        result = super().event(event)
        if event.type() in self._GEOMETRY_EVENTS:
            edit = self.lineEdit()
            if edit is not None and edit.width() < 8 < self.width():
                edit.setGeometry(self.rect().adjusted(4, 2, -4, -2))
        return result

    def mousePressEvent(self, event):
        super().mousePressEvent(event)
        self.selectAll()

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self.selectAll()


class ResetableSlider(QSlider):
    reset_requested = pyqtSignal()

    def __init__(self, orientation=Qt.Orientation.Horizontal, default_val=0, parent=None):
        super().__init__(orientation, parent)
        self.default_val = default_val

    def wheelEvent(self, event):
        event.ignore()

    def mouseDoubleClickEvent(self, event):
        self.setValue(self.default_val)
        self.reset_requested.emit()
        event.accept()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            opt = QStyleOptionSlider()
            self.initStyleOption(opt)
            sr = self.style().subControlRect(
                QStyle.ComplexControl.CC_Slider, opt,
                QStyle.SubControl.SC_SliderHandle, self
            )
            # Generous hit area around the circular slider handle (+12 pixels radius)
            expanded_rect = sr.adjusted(-12, -12, 12, 12)
            if expanded_rect.contains(event.position().toPoint()):
                super().mousePressEvent(event)
            else:
                handle_half = sr.width() / 2.0
                track_len = max(1.0, float(self.width() - sr.width()))
                rel_x = max(0.0, min(track_len, event.position().x() - handle_half))
                val_range = self.maximum() - self.minimum()
                new_val = int(round(self.minimum() + (rel_x / track_len) * val_range))
                self.setValue(new_val)
                super().mousePressEvent(event)
        else:
            super().mousePressEvent(event)


def draw_checkerboard(painter: QPainter, rect: QRect, cell: int = 8):
    """The usual grey checkerboard that shows where an image is see-through."""
    painter.save()
    painter.setClipRect(rect)
    painter.fillRect(rect, QColor(204, 204, 204))
    dark = QColor(153, 153, 153)
    y0 = rect.top() - rect.top() % (2 * cell)
    x0 = rect.left() - rect.left() % (2 * cell)
    for y in range(y0, rect.bottom() + 1, cell):
        for x in range(x0 + ((y - y0) // cell % 2) * cell, rect.right() + 1, 2 * cell):
            painter.fillRect(x, y, cell, cell, dark)
    painter.restore()


class ZoomablePreviewCanvas(QWidget):
    zoom_changed = pyqtSignal(float)
    pan_changed = pyqtSignal(float, float)
    load_image_requested = pyqtSignal()
    image_clicked = pyqtSignal(float, float)   # position inside the image, each 0..1

    def __init__(self, title="PC-98 STUDIO", parent=None):
        super().__init__(parent)
        self.title = title
        self.current_qimg = None
        self.aspect_stretch = 1.0

        self.zoom_factor = 1.0
        self.pan_x = 0.0
        self.pan_y = 0.0

        self.is_dragging = False
        self.pick_mode = False
        self.last_mouse_pos = QPoint()
        self.setMouseTracking(True)
        self.setStyleSheet("""
            ZoomablePreviewCanvas {
                background-color: #121214;
                border: 1px solid #2a2a2e;
                border-radius: 4px;
            }
        """)

        self.empty_overlay = QWidget(self)
        self.empty_overlay.setStyleSheet("background: transparent; border: none;")
        empty_layout = QVBoxLayout(self.empty_overlay)
        empty_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout.setSpacing(14)

        display_title = "PC-98 STUDIO" if self.title in ("PC-98 STUDIO", "PC-98 EMULATION") else self.title
        self.lbl_empty_title = QLabel(display_title)
        self.lbl_empty_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_empty_title.setStyleSheet("""
            QLabel {
                border: none;
                background: transparent;
                color: #778899;
                font-family: 'Segoe UI', 'Yu Gothic UI', 'Meiryo UI', 'Hiragino Sans', Arial;
                font-size: 18px;
                font-weight: bold;
                letter-spacing: 2px;
            }
        """)
        empty_layout.addWidget(self.lbl_empty_title)

        self.btn_empty_load = QPushButton("Load Image")
        self.btn_empty_load.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_empty_load.setStyleSheet("""
            QPushButton {
                background-color: #2a2a34;
                border: 1px solid #444455;
                border-radius: 4px;
                color: #dcdce0;
                font-family: 'Segoe UI', 'Yu Gothic UI', 'Meiryo UI', 'Hiragino Sans', Arial;
                font-size: 12px;
                font-weight: bold;
                padding: 6px 18px;
            }
            QPushButton:hover {
                background-color: #383848;
                border-color: #667799;
                color: #ffffff;
            }
            QPushButton:pressed {
                background-color: #1f1f27;
            }
        """)
        self.btn_empty_load.clicked.connect(self.load_image_requested.emit)
        empty_layout.addWidget(self.btn_empty_load, alignment=Qt.AlignmentFlag.AlignCenter)

        self.update_empty_overlay()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.empty_overlay.setGeometry(self.rect())

    def update_empty_overlay(self):
        has_image = self.current_qimg is not None and not self.current_qimg.isNull()
        self.empty_overlay.setVisible(not has_image)

    def set_image(self, qimg: QImage, aspect_stretch: float = 1.0):
        self.current_qimg = qimg
        self.aspect_stretch = aspect_stretch
        self.update_empty_overlay()
        self.update()

    def wheelEvent(self, event):
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            delta = event.angleDelta().y()
            if delta > 0:
                self.zoom_factor = min(8.0, self.zoom_factor * 1.15)
            elif delta < 0:
                self.zoom_factor = max(0.05, self.zoom_factor / 1.15)

            if abs(self.zoom_factor - 1.0) < 0.03:
                self.pan_x = 0.0
                self.pan_y = 0.0

            self.zoom_changed.emit(self.zoom_factor)
            self.pan_changed.emit(self.pan_x, self.pan_y)
            self.update()
            event.accept()
        else:
            dy = event.angleDelta().y() * 0.75
            dx = event.angleDelta().x() * 0.75
            if self.zoom_factor > 1.0:
                self.pan_x += dx
                self.pan_y += dy
                self.pan_changed.emit(self.pan_x, self.pan_y)
                self.update()
            event.accept()

    def set_pick_mode(self, enabled: bool):
        """While on, a left click reports where in the image it landed instead of panning."""
        self.pick_mode = enabled
        self.setCursor(Qt.CursorShape.CrossCursor if enabled else Qt.CursorShape.ArrowCursor)

    def image_rect(self):
        """Where the image is currently drawn inside the widget (None if no image)."""
        if self.current_qimg is None or self.current_qimg.isNull():
            return None
        vw, vh = self.width(), self.height()
        iw = self.current_qimg.width()
        eff_h = self.current_qimg.height() * self.aspect_stretch
        scale = min(vw / iw, vh / eff_h) * self.zoom_factor
        dw = int(round(iw * scale))
        dh = int(round(eff_h * scale))
        cx = int(round(vw / 2.0 + self.pan_x))
        cy = int(round(vh / 2.0 + self.pan_y))
        return QRect(cx - dw // 2, cy - dh // 2, dw, dh)

    def mousePressEvent(self, event):
        if self.pick_mode and event.button() == Qt.MouseButton.LeftButton:
            rect = self.image_rect()
            pos = event.position()
            if rect is not None and rect.width() > 0 and rect.height() > 0 and rect.contains(pos.toPoint()):
                self.image_clicked.emit((pos.x() - rect.x()) / rect.width(),
                                        (pos.y() - rect.y()) / rect.height())
            event.accept()
            return
        if event.button() in (Qt.MouseButton.LeftButton, Qt.MouseButton.MiddleButton):
            self.is_dragging = True
            self.last_mouse_pos = event.position().toPoint()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()

    def mouseMoveEvent(self, event):
        if self.is_dragging:
            cur = event.position().toPoint()
            dx = cur.x() - self.last_mouse_pos.x()
            dy = cur.y() - self.last_mouse_pos.y()
            self.last_mouse_pos = cur
            self.pan_x += dx
            self.pan_y += dy
            self.pan_changed.emit(self.pan_x, self.pan_y)
            self.update()
            event.accept()
        elif not self.pick_mode:
            self.setCursor(Qt.CursorShape.OpenHandCursor if self.zoom_factor > 1.0 else Qt.CursorShape.ArrowCursor)

    def mouseReleaseEvent(self, event):
        self.is_dragging = False
        if not self.pick_mode:
            self.setCursor(Qt.CursorShape.OpenHandCursor if self.zoom_factor > 1.0 else Qt.CursorShape.ArrowCursor)
        event.accept()

    def mouseDoubleClickEvent(self, event):
        if self.pick_mode:
            event.accept()
            return
        self.zoom_factor = 1.0
        self.pan_x = 0.0
        self.pan_y = 0.0
        self.zoom_changed.emit(self.zoom_factor)
        self.pan_changed.emit(self.pan_x, self.pan_y)
        self.update()
        event.accept()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
        vw, vh = self.width(), self.height()
        painter.fillRect(0, 0, vw, vh, QColor("#121214"))

        if self.current_qimg is None or self.current_qimg.isNull():
            painter.end()
            return

        iw = self.current_qimg.width()
        ih = self.current_qimg.height()
        eff_h = ih * self.aspect_stretch

        scale_fit = min(vw / iw, vh / eff_h)
        scale = scale_fit * self.zoom_factor

        dw = int(round(iw * scale))
        dh = int(round(eff_h * scale))

        cx = int(round(vw / 2.0 + self.pan_x))
        cy = int(round(vh / 2.0 + self.pan_y))

        dest_rect = QRect(cx - dw // 2, cy - dh // 2, dw, dh)
        if self.current_qimg.hasAlphaChannel():
            draw_checkerboard(painter, dest_rect.intersected(self.rect()))
        painter.drawImage(dest_rect, self.current_qimg)
        painter.end()


class ScreenPickerOverlay(QWidget):
    """Full-screen frozen screenshot of ONE monitor with a magnifier loupe.

    One overlay is created per monitor. It must be given the colour dialog as
    its parent: the dialog is modal, and Qt blocks input to every top-level
    window that is not owned by the modal dialog.
    """
    color_picked = pyqtSignal(tuple)
    canceled = pyqtSignal()

    GRID_DIM = 15       # loupe shows a 15x15 block of real screen pixels
    LOUPE_RADIUS = 56

    def __init__(self, screen, parent=None):
        super().__init__(parent)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint |
            Qt.WindowType.WindowStaysOnTopHint |
            Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.CrossCursor)

        geo = screen.geometry()
        self.setGeometry(geo)

        self.screenshot_pixmap = screen.grabWindow(0)
        self.screenshot_img = self.screenshot_pixmap.toImage()
        self.mouse_pos = None  # nothing is drawn until the cursor enters this monitor

    def is_valid(self) -> bool:
        return not self.screenshot_img.isNull()

    def image_pixel_at(self, pos: QPoint) -> tuple:
        """Maps a widget position to a physical pixel of the screenshot (HiDPI safe)."""
        iw, ih = self.screenshot_img.width(), self.screenshot_img.height()
        px = int(pos.x() * iw / max(1, self.width()))
        py = int(pos.y() * ih / max(1, self.height()))
        return max(0, min(iw - 1, px)), max(0, min(ih - 1, py))

    def enterEvent(self, event):
        # Give keyboard focus to whichever monitor the cursor is on so ESC works there
        self.activateWindow()
        self.setFocus()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.mouse_pos = None
        self.update()
        super().leaveEvent(event)

    def mouseMoveEvent(self, event):
        self.mouse_pos = event.position().toPoint()
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            px, py = self.image_pixel_at(event.position().toPoint())
            qcol = self.screenshot_img.pixelColor(px, py)
            self.color_picked.emit((qcol.red(), qcol.green(), qcol.blue()))
        elif event.button() == Qt.MouseButton.RightButton:
            self.canceled.emit()
        event.accept()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.canceled.emit()
        # Swallow every key so nothing reaches the colour dialog underneath
        event.accept()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.drawPixmap(self.rect(), self.screenshot_pixmap)

        painter.fillRect(0, 0, self.width(), 32, QColor(15, 15, 22, 220))
        painter.setPen(QColor(240, 240, 255))
        font = ui_font(10, QFont.Weight.Bold)
        painter.setFont(font)
        painter.drawText(20, 21, tr("🔍 EYEDROPPER: Click anywhere to sample color | Right-click or ESC to cancel"))

        if self.mouse_pos is None:
            painter.end()
            return

        mx, my = self.mouse_pos.x(), self.mouse_pos.y()
        px, py = self.image_pixel_at(self.mouse_pos)
        curr_col = self.screenshot_img.pixelColor(px, py)

        loupe_radius = self.LOUPE_RADIUS
        loupe_size = loupe_radius * 2
        lx = mx + 25 if mx + loupe_size + 50 < self.width() else mx - loupe_size - 25
        ly = my + 25 if my + loupe_size + 80 < self.height() else my - loupe_size - 80

        grid_dim = self.GRID_DIM
        half = grid_dim // 2
        # copy() pads with black where the sample block runs off the screen edge
        cropped_sample = self.screenshot_img.copy(QRect(px - half, py - half, grid_dim, grid_dim))
        cropped_sample.setDevicePixelRatio(1.0)

        loupe_rect = QRect(lx, ly, loupe_size, loupe_size)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
        clip = QPainterPath()
        clip.addEllipse(QRectF(loupe_rect))
        painter.setClipPath(clip)
        painter.drawImage(loupe_rect, cropped_sample)
        painter.setClipping(False)

        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(255, 255, 255), 3))
        painter.drawEllipse(loupe_rect)

        # Outline the centre cell = the exact pixel that will be sampled
        cw = loupe_size / grid_dim
        cell = QRectF(lx + half * cw, ly + half * cw, cw, cw)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        painter.setPen(QPen(QColor(0, 0, 0, 200), 3))
        painter.drawRect(cell)
        painter.setPen(QPen(QColor(255, 255, 255), 1))
        painter.drawRect(cell)
        painter.restore()

        badge_y = ly + loupe_size + 6
        painter.fillRect(lx - 10, badge_y, loupe_size + 20, 38, QColor(10, 10, 15, 240))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(90, 90, 110), 1))
        painter.drawRect(lx - 10, badge_y, loupe_size + 20, 38)

        painter.setPen(QPen(QColor(255, 255, 255), 1))
        painter.setBrush(QBrush(curr_col))
        painter.drawEllipse(lx - 2, badge_y + 9, 20, 20)
        painter.setPen(QColor(255, 255, 255))
        font.setPointSize(8)
        painter.setFont(font)
        hex_str = f"#{curr_col.red():02X}{curr_col.green():02X}{curr_col.blue():02X}"
        rgb_str = f"{curr_col.red()}, {curr_col.green()}, {curr_col.blue()}"
        painter.drawText(lx + 24, badge_y + 18, hex_str)
        painter.setPen(QColor(180, 180, 190))
        painter.drawText(lx + 24, badge_y + 31, rgb_str)

        painter.end()


class ColorSelectionDialog(QColorDialog):
    def __init__(self, initial_color, parent=None, title="Set Color"):
        super().__init__(initial_color, parent)
        self.setWindowTitle(title)
        self.setOption(QColorDialog.ColorDialogOption.DontUseNativeDialog, True)

        self._overlays = []
        self._picker_pending = False

        # Find Qt's own "Pick Screen Color" button. Its label depends on the language
        # Qt is running in, so ask Qt for the current wording instead of assuming English.
        wanted = {"pick screen color",
                  QCoreApplication.translate("QColorDialog", "&Pick Screen Color").replace("&", "").strip().lower()}
        self.eyedropper_btn = None
        for btn in self.findChildren(QPushButton):
            txt = btn.text().replace("&", "").strip().lower()
            if txt in wanted or "pick screen" in txt:
                self.eyedropper_btn = btn
                break

        if self.eyedropper_btn is not None:
            try:
                self.eyedropper_btn.clicked.disconnect()
            except Exception:
                pass
            self.eyedropper_btn.clicked.connect(self.start_loupe_eyedropper)
            self.eyedropper_btn.setText(tr("🔍 Pick Screen Color (Magnifier)"))
        else:
            self.eyedropper_btn = QPushButton(tr("🔍 Pick Screen Color (Magnifier)"))
            self.eyedropper_btn.clicked.connect(self.start_loupe_eyedropper)
            if self.layout() is not None:
                self.layout().addWidget(self.eyedropper_btn)
        self.eyedropper_btn.setAutoDefault(False)

    def start_loupe_eyedropper(self):
        if self._picker_pending or self._overlays:
            return
        self._picker_pending = True
        # IMPORTANT: never hide() this dialog here. Hiding a dialog that is running
        # exec() ends its event loop and makes exec() return "rejected", so the picked
        # colour was thrown away. Instead make it fully transparent, give the desktop
        # compositor a moment to redraw without it, then take the screenshots.
        self.setWindowOpacity(0.0)
        QTimer.singleShot(150, self._launch_overlays)

    def _launch_overlays(self):
        self._picker_pending = False
        try:
            for screen in QApplication.screens():
                ov = ScreenPickerOverlay(screen, self)
                if not ov.is_valid():
                    ov.deleteLater()
                    continue
                ov.color_picked.connect(self.on_color_picked)
                ov.canceled.connect(self.on_eyedropper_canceled)
                self._overlays.append(ov)

            focus_target = None
            for ov in self._overlays:
                ov.show()
                if ov.geometry().contains(QCursor.pos()):
                    focus_target = ov
            if focus_target is None and self._overlays:
                focus_target = self._overlays[0]
            if focus_target is not None:
                focus_target.raise_()
                focus_target.activateWindow()
                focus_target.setFocus()
                focus_target.mouse_pos = focus_target.mapFromGlobal(QCursor.pos())
                focus_target.update()
        finally:
            # The overlays (frozen screenshots) now cover the dialog, so it is safe to
            # make it visible again. Doing it here also guarantees it can never get
            # stuck invisible if something above fails.
            self.setWindowOpacity(1.0)

        if not self._overlays:
            QMessageBox.warning(
                self, tr("Eyedropper"),
                tr("Could not capture the screen on this system, so the eyedropper is unavailable.")
            )

    def _close_overlays(self):
        overlays, self._overlays = self._overlays, []
        for ov in overlays:
            ov.close()
        self.raise_()
        self.activateWindow()

    def on_color_picked(self, rgb: tuple):
        self.setCurrentColor(QColor(int(rgb[0]), int(rgb[1]), int(rgb[2])))
        self._close_overlays()

    def on_eyedropper_canceled(self):
        self._close_overlays()

    def done(self, result):
        # Make sure no overlay outlives the dialog
        overlays, self._overlays = self._overlays, []
        for ov in overlays:
            ov.close()
        super().done(result)


# --- Main Application Controller ---
IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".bmp", ".webp", ".gif", ".tif", ".tiff")


def load_image_file(path: str):
    """Opens an image file as (rgb, alpha): alpha is a greyscale "L" image, or None
    when the picture has no transparent pixels at all."""
    with Image.open(path) as opened:
        img = ImageOps.exif_transpose(opened)     # respect phone/camera rotation tags
        has_alpha = img.mode in ("RGBA", "LA", "PA", "RGBa", "La") or "transparency" in img.info
        if has_alpha:
            rgba = img.convert("RGBA")
            alpha = rgba.getchannel("A")
            if alpha.getextrema()[0] < 255:       # some pixel really is see-through
                return rgba.convert("RGB"), alpha
            return rgba.convert("RGB"), None
        return img.convert("RGB"), None


PROJECT_EXTENSION = ".pc98proj"
PROJECT_FORMAT_VERSION = 1


def state_to_json(state: dict) -> dict:
    """An image's settings in a form JSON can store (arrays and tuples become lists)."""
    out = {}
    for k, v in state.items():
        if isinstance(v, np.ndarray):
            out[k] = v.astype(int).tolist()
        elif isinstance(v, tuple):
            out[k] = list(v)
        elif isinstance(v, (np.integer,)):
            out[k] = int(v)
        elif isinstance(v, (np.floating,)):
            out[k] = float(v)
        else:
            out[k] = v
    return out


def state_from_json(data: dict, defaults: dict) -> dict:
    """Settings read from a project file, on top of the defaults: keys the file does
    not have keep their default (older files), keys this version does not know are
    ignored (newer files)."""
    state = dict(defaults)
    for k, v in data.items():
        if k not in defaults:
            continue
        if k == "active_palette":
            pal = np.clip(np.array(v, dtype=np.int64).reshape(-1, 3), 0, 255).astype(np.uint8)
            full = defaults["active_palette"].copy()
            full[:min(16, len(pal))] = pal[:16]
            state[k] = full
        elif k == "skin_pick":
            state[k] = tuple(float(x) for x in v) if v else None
        elif k == "locked_colors":
            state[k] = [bool(x) for x in (list(v) + [False] * 16)[:16]]
        elif k == "color_hsl":
            merged = {kk: {'shifts': list(vv['shifts']), 'range': list(vv['range'])}
                      for kk, vv in defaults["color_hsl"].items()}
            for kk, vv in v.items():
                if kk in merged:
                    merged[kk] = {'shifts': list(vv.get('shifts', merged[kk]['shifts'])),
                                  'range': list(vv.get('range', merged[kk]['range']))}
            state[k] = merged
        elif k == "master_hsl":
            state[k] = list(v)
        else:
            state[k] = v
    return state


class Document:
    """One image in the gallery, with its own settings and undo history."""

    def __init__(self, path: str, rgb: Image.Image, alpha):
        self.path = path
        self.name = os.path.basename(path)
        self.rgb = rgb
        self.alpha = alpha
        self.rgba = None
        if alpha is not None:
            self.rgba = rgb.copy()
            self.rgba.putalpha(alpha)
        self.state = None          # settings while another image is shown; None = not edited yet
        self.edited_before = False # True if it came from a project with saved edits
        self.undo_stack = []
        self.redo_stack = []
        self.thumb = None          # QPixmap shown in the gallery

    def is_edited(self) -> bool:
        return self.edited_before or bool(self.undo_stack)


# Settings that Copy / Paste / Sync can carry from one image to others
SETTING_GROUPS = [
    # id, label, state keys, ticked by default
    ("output", "Output size & aspect (incl. Tall Pixels)",
     ("res_idx", "res_mult", "aspect_idx", "custom_w", "custom_h", "aspect_toggle"), True),
    ("crop", "Crop (zoom & pan)", ("crop_zoom", "crop_pan_x", "crop_pan_y"), False),
    ("pre", "Pre-adjustments (sharpness, HSL)", ("sharp", "master_hsl", "color_hsl", "active_color_key"), True),
    ("post", "Post-color editing", ("post_bright", "post_sat"), True),
    ("dither", "Dithering", ("algo_idx", "dither", "perceptual"), True),
    ("palette", "Palette style & options", ("palette_idx", "snap", "eight_color", "skin_focus"), True),
    ("colors", "Exact palette colors (locks them)", ("active_palette", "locked_colors"), False),
]
VIEW_KEYS = ("compare_toggle", "compare_idx", "split_val")   # how the preview is shown, not edits


class SettingsGroupsDialog(QDialog):
    """Lets the user choose which groups of settings to copy or sync."""

    def __init__(self, title: str, intro: str, choice: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(intro))
        self.boxes = {}
        for gid, label, _keys, _default in SETTING_GROUPS:
            box = QCheckBox(tr(label))
            box.setChecked(choice.get(gid, False))
            self.boxes[gid] = box
            layout.addWidget(box)
        row = QHBoxLayout()
        btn_all = QPushButton(tr("Check All"))
        btn_none = QPushButton(tr("Check None"))
        btn_all.clicked.connect(lambda: [b.setChecked(True) for b in self.boxes.values()])
        btn_none.clicked.connect(lambda: [b.setChecked(False) for b in self.boxes.values()])
        row.addWidget(btn_all)
        row.addWidget(btn_none)
        row.addStretch()
        layout.addLayout(row)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def choice(self) -> dict:
        return {gid: box.isChecked() for gid, box in self.boxes.items()}


class BatchExportDialog(QDialog):
    def __init__(self, count: int, folder: str, size_note: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Export Images"))
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(tr("Export {n} images.", n=count)))
        row = QHBoxLayout()
        row.addWidget(QLabel(tr("Folder:")))
        self.edit_folder = QLineEdit(folder)
        row.addWidget(self.edit_folder, stretch=1)
        btn = QPushButton(tr("Browse…"))
        btn.clicked.connect(self.browse)
        row.addWidget(btn)
        layout.addLayout(row)
        row = QHBoxLayout()
        row.addWidget(QLabel(tr("Format:")))
        self.combo_format = QComboBox()
        self.combo_format.addItems([tr("Indexed PNG"), tr("Windows BMP")])
        row.addWidget(self.combo_format, stretch=1)
        layout.addLayout(row)
        row = QHBoxLayout()
        row.addWidget(QLabel(tr("File name ending:")))
        self.edit_suffix = QLineEdit("_pc98")
        row.addWidget(self.edit_suffix, stretch=1)
        layout.addLayout(row)
        note = QLabel(size_note)
        note.setStyleSheet("color: #8899aa;")
        note.setWordWrap(True)
        layout.addWidget(note)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.resize(480, self.sizeHint().height())

    def browse(self):
        folder = QFileDialog.getExistingDirectory(self, tr("Export Images"), self.edit_folder.text())
        if folder:
            self.edit_folder.setText(folder)


class PC98Studio(QMainWindow):
    DEFAULT_COLOR_HSL = {
        'red':     {'shifts': [0, 0, 0], 'range': [325.0, 342.5, 17.5, 35.0]},
        'orange':  {'shifts': [0, 0, 0], 'range': [355.0, 12.5, 47.5, 65.0]},
        'yellow':  {'shifts': [0, 0, 0], 'range': [25.0, 42.5, 77.5, 95.0]},
        'green':   {'shifts': [0, 0, 0], 'range': [85.0, 102.5, 137.5, 155.0]},
        'cyan':    {'shifts': [0, 0, 0], 'range': [145.0, 162.5, 197.5, 215.0]},
        'blue':    {'shifts': [0, 0, 0], 'range': [205.0, 222.5, 257.5, 275.0]},
        'magenta': {'shifts': [0, 0, 0], 'range': [265.0, 282.5, 317.5, 335.0]}
    }

    RES_PRESET_MULTS = [1.0, 0.5, 2.0, 4.0]   # matches the first four resolution-scale entries
    RES_CUSTOM_IDX = 4      # index of "Custom multiplier" in the resolution-scale combo
    RES_MIN = 16
    RES_MAX = 4096          # longest side the output may reach, whatever the multiplier
    PIXEL_ASPECT = 1.2      # PC-98 pixels are 1.2x taller than wide (640x400 on a 4:3 tube)
    EXPORT_EXACT_IDX = 4    # index of the "5x6 exact tall pixels" export entry
    AUTO_PRESET_COUNT = 8   # presets 0-7 are rebuilt from the image; the rest are fixed
    PRESET_NAMES = ["Default (Original Palette)", "Vibrant", "Warm", "Cool",
                    "Purple Accent", "Green Accent", "Red Accent", "Blue Accent",
                    "YU-NO", "Possessioner"]
    I18N_ROLE_TEXT = Qt.ItemDataRole.UserRole + 90      # combo items: English text
    I18N_ROLE_TIP = Qt.ItemDataRole.UserRole + 91       # combo items: English tooltip

    SWATCH_DEFS = [
        ('master', None, True),
        ('red', '#e53935', False),
        ('orange', '#fb8c00', False),
        ('yellow', '#fdd835', False),
        ('green', '#43a047', False),
        ('cyan', '#00acc1', False),
        ('blue', '#1e88e5', False),
        ('magenta', '#d81b60', False),
    ]

    def __init__(self):
        super().__init__()
        self.setWindowTitle("PC-98 STUDIO")

        icon_path = resource_path("app_icon.ico")
        if os.path.exists(icon_path):
            self.setWindowIcon(QIcon(icon_path))

        self.resize(1260, 780)

        self.source_image = None
        self.source_alpha = None     # "L" image, or None when the picture has no transparency
        self.source_rgba = None
        self.cached_framed_image = None
        self.cached_framed_alpha = None
        self.processed_indices = None
        self.processed_opaque = None # bool mask at output size, None = fully opaque
        self.palette_mask = None

        # Gallery: every opened image is a Document with its own settings and undo
        self.docs = []
        self.active_doc = None
        self.settings_clipboard = None
        self.project_path = None          # the .pc98proj file being worked on, if any
        self.project_saved_text = None    # contents when last opened / saved (to spot changes)
        self.copy_group_choice = {g[0]: g[3] for g in SETTING_GROUPS}
        self.gallery_updating = False
        self.active_palette = YUNO_PALETTE.copy()
        self.generated_palettes = []

        self.selected_swatch_idx = 0
        self.locked_colors = [False] * 16
        self.all_sliders = []
        self.is_updating = False

        # Colors of the current framed image (palette fitting input); None = no image yet
        self.palette_hist = None
        self.palette_pixels = None
        self.skin_region = None      # (mask, chroma) of the skin found for Skin Tone Focus
        self.skin_slot_count = 0     # how many leading palette slots are skin tones
        self.custom_res_seeded = False
        # Skin Tone Focus: where the user clicked on skin, as (x, y) fractions of the
        # SOURCE image (None = guess automatically), and the color sampled there
        self.skin_pick = None
        self.skin_ref_color = None
        self.skin_focus_missed = False
        self.last_crop_box = None

        # Photoshop / Affinity style HSL state
        self.master_hsl = [0, 0, 0]
        self.color_hsl = {
            k: {'shifts': list(v['shifts']), 'range': list(v['range'])}
            for k, v in self.DEFAULT_COLOR_HSL.items()
        }
        self.current_color_key = 'master'
        self.swatch_buttons = {}

        # Undo State Tracking
        self.undo_stack = []
        self.redo_stack = []
        self.committed_state = None
        self.is_undoing = False
        self.is_slider_down = False

        self.init_ui()
        self.apply_dark_theme()
        self.populate_palette_dropdown()
        self.default_state = self.serialize_state()   # settings a newly opened image starts with
        self.setAcceptDrops(True)

        self.undo_shortcut = QShortcut(QKeySequence.StandardKey.Undo, self)
        self.undo_shortcut.activated.connect(self.undo)
        self.redo_shortcuts = []
        self.cancel_pick_shortcut = QShortcut(QKeySequence("Esc"), self)
        self.cancel_pick_shortcut.activated.connect(lambda: self.set_skin_pick_mode(False))
        for seq in ("Ctrl+Y", "Ctrl+Shift+Z"):
            sc = QShortcut(QKeySequence(seq), self)
            sc.activated.connect(self.redo)
            self.redo_shortcuts.append(sc)
        # Lightroom's shortcuts for copying / pasting settings between photos
        self.copy_settings_shortcut = QShortcut(QKeySequence("Ctrl+Shift+C"), self)
        self.copy_settings_shortcut.activated.connect(self.copy_settings)
        self.paste_settings_shortcut = QShortcut(QKeySequence("Ctrl+Shift+V"), self)
        self.paste_settings_shortcut.activated.connect(self.paste_settings)
        for seq, fn in (("Ctrl+S", self.save_project), ("Ctrl+Shift+S", self.save_project_as),
                        ("Ctrl+O", self.open_project)):
            sc = QShortcut(QKeySequence(seq), self)
            sc.activated.connect(fn)

        # Qt's own wording (color picker dialog, OK / Cancel...) follows a Qt translator
        self.qt_translator = QTranslator(self)
        self.qt_translator_loaded = False
        self.settings = QSettings("PC98Studio", "PC-98 STUDIO")
        if self.settings.value("language", "en") == "ja":
            self.set_language("ja")

    # --- Interface language ---
    def set_status(self, maker):
        """Shows a status message. `maker` builds the text, so the message can be
        rebuilt in the other language when the language is switched."""
        self.status_maker = maker
        self.status_label.setText(maker())

    def toggle_language(self):
        self.set_language("en" if UI_LANGUAGE == "ja" else "ja")

    def set_language(self, lang: str):
        global UI_LANGUAGE
        UI_LANGUAGE = "ja" if lang == "ja" else "en"
        self.settings.setValue("language", UI_LANGUAGE)

        app = QApplication.instance()
        if UI_LANGUAGE == "ja":
            if not self.qt_translator_loaded:
                folder = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
                for folder_try in (folder, os.path.join(resource_path("PyQt6"), "Qt6", "translations")):
                    if self.qt_translator.load("qtbase_ja", folder_try):
                        self.qt_translator_loaded = True
                        break
            if self.qt_translator_loaded:
                app.installTranslator(self.qt_translator)
        else:
            app.removeTranslator(self.qt_translator)

        self.apply_language()

    def apply_language(self):
        """Puts every visible piece of text into the current language."""
        ja = UI_LANGUAGE == "ja"
        root = self.centralWidget()

        def swap(widget, key, getter, setter):
            english = widget.property(key)
            if english is None:
                english = getter()
                if not english or translate_fixed_text(english) is None:
                    return              # numbers, names, empty labels: nothing to translate
                widget.setProperty(key, english)
            setter(translate_fixed_text(english) if ja else english)

        for w in [root] + root.findChildren(QWidget):
            swap(w, "i18n_tip", w.toolTip, w.setToolTip)
            if w.property("i18n_dynamic"):
                continue                # its text is set by the code below instead
            if isinstance(w, QGroupBox):
                swap(w, "i18n_title", w.title, w.setTitle)
            elif isinstance(w, (QLabel, QAbstractButton)):
                swap(w, "i18n_text", w.text, w.setText)
            elif isinstance(w, QComboBox):
                for i in range(w.count()):
                    for role, current in ((self.I18N_ROLE_TEXT, w.itemText(i)),
                                          (self.I18N_ROLE_TIP, w.itemData(i, Qt.ItemDataRole.ToolTipRole))):
                        english = w.itemData(i, role)
                        if english is None:
                            if not current or translate_fixed_text(current) is None:
                                continue
                            english = current
                            w.setItemData(i, english, role)
                        text = translate_fixed_text(english) if ja else english
                        if role == self.I18N_ROLE_TEXT:
                            w.setItemText(i, text)
                        else:
                            w.setItemData(i, text, Qt.ItemDataRole.ToolTipRole)

        # text the program changes as it runs
        for i, name in enumerate(self.PRESET_NAMES[:self.palette_combo.count()]):
            self.palette_combo.setItemText(i, tr(name))
        self.update_active_target_label()
        self.update_framing_widgets()
        self.update_skin_pick_label()
        self.set_skin_pick_mode(self.btn_pick_skin.isChecked())
        self.status_label.setText(self.status_maker())
        self.hsl_wheel.update()
        self.update_gallery_count()

        self.btn_language.setText("English" if ja else "日本語")
        self.btn_language.setToolTip(tr("Switch the interface to English") if ja
                                     else tr("Switch the interface to Japanese"))

    def init_ui(self):
        main_splitter = QSplitter(Qt.Orientation.Horizontal)
        self.setCentralWidget(main_splitter)

        viewport_container = QWidget()
        v_layout = QVBoxLayout(viewport_container)
        v_layout.setContentsMargins(10, 10, 10, 10)

        top_bar = QHBoxLayout()
        self.compare_toggle = QCheckBox("Compare with Original")
        self.compare_toggle.setChecked(False)
        self.compare_toggle.stateChanged.connect(lambda: self.update_compare_layout())
        top_bar.addWidget(self.compare_toggle)

        self.compare_combo = NoWheelComboBox()
        self.compare_combo.addItems([
            "Above / Below (Original on Top)",
            "Side by Side (Original on Left)"
        ])
        self.compare_combo.currentIndexChanged.connect(lambda: self.update_compare_layout())
        self.compare_combo.setEnabled(False)
        top_bar.addWidget(self.compare_combo)

        self.lbl_split = QLabel("View Split:")
        top_bar.addWidget(self.lbl_split)
        self.slider_split = ResetableSlider(Qt.Orientation.Horizontal, default_val=50)
        self.slider_split.setRange(15, 85)
        self.slider_split.setValue(50)
        self.slider_split.setFixedWidth(80)
        self.slider_split.valueChanged.connect(self.on_split_slider_moved)
        self.slider_split.setEnabled(False)
        top_bar.addWidget(self.slider_split)

        self.spin_split = ValueSpinBox(15, 85, 50, "%")
        self.spin_split.setFixedWidth(46)
        self.spin_split.setEnabled(False)
        self.slider_split.valueChanged.connect(self.spin_split.setValue)
        self.spin_split.valueChanged.connect(self.slider_split.setValue)
        top_bar.addWidget(self.spin_split)

        top_bar.addSpacing(14)
        self.aspect_toggle = QCheckBox("Tall Pixels (CRT 1:1.2)")
        self.aspect_toggle.setChecked(False)
        self.aspect_toggle.setToolTip(
            "Builds the picture from pixels 1.2x taller than wide, like a real PC-98 screen.\n"
            "The picture keeps the same shape and proportions - it simply uses fewer,\n"
            "taller rows (for example a 640x400 frame becomes 640x333 tall pixels)."
        )
        self.aspect_toggle.toggled.connect(self.on_tall_pixels_toggled)
        top_bar.addWidget(self.aspect_toggle)

        top_bar.addSpacing(14)
        top_bar.addWidget(QLabel("Zoom:"))
        self.slider_view_zoom = ResetableSlider(Qt.Orientation.Horizontal, default_val=100)
        self.slider_view_zoom.setRange(5, 800)
        self.slider_view_zoom.setValue(100)
        self.slider_view_zoom.setFixedWidth(80)
        self.slider_view_zoom.valueChanged.connect(lambda v: self.set_viewport_zoom(v / 100.0))
        top_bar.addWidget(self.slider_view_zoom)

        self.spin_view_zoom = ValueSpinBox(5, 800, 100, "%")
        self.spin_view_zoom.setFixedWidth(52)
        self.slider_view_zoom.valueChanged.connect(self.spin_view_zoom.setValue)
        self.spin_view_zoom.valueChanged.connect(lambda v: self.set_viewport_zoom(v / 100.0))
        top_bar.addWidget(self.spin_view_zoom)

        btn_fit = QPushButton("↺ Fit")
        btn_fit.setToolTip("Reset Zoom to 100% (Fit) and center view")
        btn_fit.clicked.connect(lambda: self.set_viewport_zoom(1.0, reset_pan=True))
        top_bar.addWidget(btn_fit)

        top_bar.addStretch()
        # Language switch: always labelled in the language it switches TO
        self.btn_language = QPushButton("日本語")
        self.btn_language.setProperty("i18n_dynamic", True)
        self.btn_language.setToolTip(tr("Switch the interface to Japanese"))
        self.btn_language.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_language.clicked.connect(self.toggle_language)
        top_bar.addWidget(self.btn_language)
        v_layout.addLayout(top_bar)

        self.preview_splitter = QSplitter(Qt.Orientation.Vertical)
        self.preview_splitter.setHandleWidth(12)
        v_layout.addWidget(self.preview_splitter, stretch=1)

        self.canvas_orig = ZoomablePreviewCanvas(title="ORIGINAL SOURCE")
        self.canvas_orig.zoom_changed.connect(self.on_sync_zoom)
        self.canvas_orig.pan_changed.connect(self.on_sync_pan)
        self.canvas_orig.load_image_requested.connect(self.open_image)
        self.canvas_orig.image_clicked.connect(self.on_skin_picked)
        self.preview_splitter.addWidget(self.canvas_orig)
        self.canvas_orig.hide()

        self.canvas_edited = ZoomablePreviewCanvas(title="PC-98 STUDIO")
        self.canvas_edited.zoom_changed.connect(self.on_sync_zoom)
        self.canvas_edited.pan_changed.connect(self.on_sync_pan)
        self.canvas_edited.load_image_requested.connect(self.open_image)
        self.canvas_edited.image_clicked.connect(self.on_skin_picked)
        self.preview_splitter.addWidget(self.canvas_edited)

        # ---- Gallery (film strip) ----
        self.gallery_panel = QWidget()
        g_layout = QVBoxLayout(self.gallery_panel)
        g_layout.setContentsMargins(0, 6, 0, 0)
        g_layout.setSpacing(4)
        g_bar = QHBoxLayout()
        self.btn_add_images = QPushButton("＋ Add Images")
        self.btn_add_images.clicked.connect(self.open_image)
        g_bar.addWidget(self.btn_add_images)
        self.btn_copy_settings = QPushButton("Copy Settings…")
        self.btn_copy_settings.setToolTip("Copy settings of the image shown (Ctrl+Shift+C)")
        self.btn_copy_settings.clicked.connect(self.copy_settings)
        g_bar.addWidget(self.btn_copy_settings)
        self.btn_paste_settings = QPushButton("Paste Settings")
        self.btn_paste_settings.setToolTip("Apply the copied settings to every selected image (Ctrl+Shift+V)")
        self.btn_paste_settings.clicked.connect(self.paste_settings)
        g_bar.addWidget(self.btn_paste_settings)
        self.btn_sync_settings = QPushButton("Sync Settings…")
        self.btn_sync_settings.setToolTip("Copy settings from the image shown to the other selected images")
        self.btn_sync_settings.clicked.connect(self.sync_settings)
        g_bar.addWidget(self.btn_sync_settings)
        self.btn_shared_palette = QPushButton("Shared Palette")
        self.btn_shared_palette.setToolTip(
            "Fits ONE palette to all selected images together and locks it on each,\n"
            "so they all use exactly the same colors.")
        self.btn_shared_palette.clicked.connect(self.make_shared_palette)
        g_bar.addWidget(self.btn_shared_palette)
        g_bar.addStretch()
        self.lbl_gallery_count = QLabel("")
        self.lbl_gallery_count.setProperty("i18n_dynamic", True)
        self.lbl_gallery_count.setStyleSheet("color: #8899aa;")
        g_bar.addWidget(self.lbl_gallery_count)
        self.btn_export_selected = QPushButton("Export Selected…")
        self.btn_export_selected.clicked.connect(lambda: self.export_batch(selected_only=True))
        g_bar.addWidget(self.btn_export_selected)
        self.btn_export_all = QPushButton("Export All…")
        self.btn_export_all.clicked.connect(lambda: self.export_batch(selected_only=False))
        g_bar.addWidget(self.btn_export_all)
        self.btn_remove_images = QPushButton("Remove")
        self.btn_remove_images.setToolTip("Remove the selected images from the gallery (the files are not touched)")
        self.btn_remove_images.clicked.connect(self.remove_selected_images)
        g_bar.addWidget(self.btn_remove_images)
        g_layout.addLayout(g_bar)

        self.gallery = QListWidget()
        self.gallery.setViewMode(QListView.ViewMode.IconMode)
        self.gallery.setFlow(QListView.Flow.LeftToRight)
        self.gallery.setWrapping(False)
        self.gallery.setMovement(QListView.Movement.Static)
        self.gallery.setIconSize(QSize(120, 80))
        self.gallery.setGridSize(QSize(134, 112))
        self.gallery.setFixedHeight(132)
        self.gallery.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.gallery.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.gallery.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.gallery.setUniformItemSizes(True)
        self.gallery.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.gallery.customContextMenuRequested.connect(self.show_gallery_menu)
        self.gallery.currentItemChanged.connect(self.on_gallery_current_changed)
        self.gallery.itemSelectionChanged.connect(self.update_gallery_count)
        self.gallery.setStyleSheet("""
            QListWidget { background-color: #121214; border: 1px solid #2a2a2e; border-radius: 4px; }
            QListWidget::item { color: #9999aa; border: 2px solid transparent; border-radius: 3px; padding: 2px; }
            QListWidget::item:selected { background-color: #2b3b52; color: #ffffff; }
            QListWidget::item:hover { border-color: #444455; }
        """)
        g_layout.addWidget(self.gallery)
        v_layout.addWidget(self.gallery_panel)
        self.gallery_panel.hide()

        self.status_label = QLabel(tr("Ready"))
        self.status_label.setProperty("i18n_dynamic", True)
        self.status_maker = lambda: tr("Ready")
        self.status_label.setStyleSheet("color: #888899;")
        v_layout.addWidget(self.status_label, alignment=Qt.AlignmentFlag.AlignRight)
        main_splitter.addWidget(viewport_container)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFixedWidth(490)
        controls_widget = QWidget()
        layout = QVBoxLayout(controls_widget)
        layout.setSpacing(10)

        # 1. Resolution & Framing
        io_group = QGroupBox("1. Resolution && Framing")
        io_layout = QVBoxLayout(io_group)
        btn_open = QPushButton("Open Images…")
        btn_open.setStyleSheet("background-color: #2b3b52; font-weight: bold; padding: 8px;")
        btn_open.clicked.connect(self.open_image)
        io_layout.addWidget(btn_open)

        project_row = QHBoxLayout()
        btn_open_project = QPushButton("Open Project…")
        btn_open_project.setToolTip("Open a saved PC-98 Studio project (Ctrl+O)")
        btn_open_project.clicked.connect(lambda: self.open_project())
        project_row.addWidget(btn_open_project)
        btn_save_project = QPushButton("Save Project")
        btn_save_project.setToolTip("Save the images and all their settings as a project (Ctrl+S)")
        btn_save_project.clicked.connect(lambda: self.save_project())
        project_row.addWidget(btn_save_project)
        btn_save_project_as = QPushButton("Save Project As…")
        btn_save_project_as.setToolTip("Save the project under a new name (Ctrl+Shift+S)")
        btn_save_project_as.clicked.connect(lambda: self.save_project_as())
        project_row.addWidget(btn_save_project_as)
        io_layout.addLayout(project_row)

        aspect_box = QHBoxLayout()
        aspect_box.addWidget(QLabel("Aspect Ratio Frame:"))
        self.crop_aspect_combo = NoWheelComboBox()
        self.crop_aspect_combo.addItems([
            "PC-98 Standard (16:10 / 640x400)",
            "Original",
            "Custom Dimensions"
        ])
        self.crop_aspect_combo.currentIndexChanged.connect(self.on_aspect_mode_changed)
        aspect_box.addWidget(self.crop_aspect_combo)
        io_layout.addLayout(aspect_box)

        self.custom_dim_widget = QWidget()
        custom_layout = QHBoxLayout(self.custom_dim_widget)
        custom_layout.setContentsMargins(0, 0, 0, 0)
        custom_layout.addWidget(QLabel("Width:"))
        self.spin_custom_w = NoWheelSpinBox()
        self.spin_custom_w.setRange(16, 3840)
        self.spin_custom_w.setValue(640)
        self.spin_custom_w.setKeyboardTracking(False)
        self.spin_custom_w.valueChanged.connect(self.on_framing_changed)
        custom_layout.addWidget(self.spin_custom_w)
        custom_layout.addWidget(QLabel("Height:"))
        self.spin_custom_h = NoWheelSpinBox()
        self.spin_custom_h.setRange(16, 2160)
        self.spin_custom_h.setValue(480)
        self.spin_custom_h.setKeyboardTracking(False)
        self.spin_custom_h.valueChanged.connect(self.on_framing_changed)
        custom_layout.addWidget(self.spin_custom_h)
        io_layout.addWidget(self.custom_dim_widget)
        self.custom_dim_widget.hide()

        # Resolution scale multiplies whatever frame is chosen above
        res_box = QHBoxLayout()
        res_box.addWidget(QLabel("Resolution Scale:"))
        self.res_combo = NoWheelComboBox()
        self.res_combo.addItems([
            "x1 Base",
            "x0.5 Half",
            "x2 Double",
            "x4 Ultra",
            "Custom multiplier"
        ])
        self.res_combo.currentIndexChanged.connect(self.on_resolution_mode_changed)
        res_box.addWidget(self.res_combo, stretch=1)
        self.spin_res_mult = NoWheelDoubleSpinBox()
        self.spin_res_mult.setRange(0.10, 8.00)
        self.spin_res_mult.setDecimals(2)
        self.spin_res_mult.setSingleStep(0.25)
        self.spin_res_mult.setValue(1.0)
        self.spin_res_mult.setPrefix("x ")
        self.spin_res_mult.setKeyboardTracking(False)  # apply on Enter / focus-out, not per keystroke
        self.spin_res_mult.setToolTip("Multiplies the frame size above (0.10 - 8.00)")
        self.spin_res_mult.valueChanged.connect(self.on_custom_mult_edited)
        res_box.addWidget(self.spin_res_mult)
        self.spin_res_mult.hide()
        io_layout.addLayout(res_box)

        self.lbl_res_result = QLabel("")
        self.lbl_res_result.setProperty("i18n_dynamic", True)
        self.lbl_res_result.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.lbl_res_result.setStyleSheet("color: #8899aa; font-size: 11px;")
        io_layout.addWidget(self.lbl_res_result)

        self.slider_zoom = self.create_slider("Crop Zoom", 100, 400, 100, io_layout, "%", callback=self.on_framing_changed)
        self.slider_pan_x = self.create_slider("Crop Pan X", 0, 100, 50, io_layout, "%", callback=self.on_framing_changed)
        self.slider_pan_y = self.create_slider("Crop Pan Y", 0, 100, 50, io_layout, "%", callback=self.on_framing_changed)

        btn_rst_framing = QPushButton("↺ Reset Crop && Framing")
        btn_rst_framing.clicked.connect(self.reset_framing)
        io_layout.addWidget(btn_rst_framing)
        layout.addWidget(io_group)

        # 2. Pre-Adjustments (Sharpness + Photoshop/Affinity HSL Color Wheel)
        pre_group = QGroupBox("2. Pre-Adjustments (Image Source)")
        pre_layout = QVBoxLayout(pre_group)

        self.slider_sharp = self.create_slider("Sharpness", -100, 100, 0, pre_layout, callback=self.on_preprocessing_changed)

        lbl_wheel_title = QLabel("HSL Spectrum & Range:")
        lbl_wheel_title.setStyleSheet("color: #a0b0d0; font-weight: bold; margin-top: 4px;")
        pre_layout.addWidget(lbl_wheel_title)

        wheel_container = QHBoxLayout()
        self.hsl_wheel = HSLColorWheel()
        self.hsl_wheel.range_changed.connect(self.on_wheel_range_changed)
        self.hsl_wheel.range_editing_finished.connect(self.commit_state)
        wheel_container.addStretch()
        wheel_container.addWidget(self.hsl_wheel)
        wheel_container.addStretch()
        pre_layout.addLayout(wheel_container)

        swatches_row = QHBoxLayout()
        swatches_row.setSpacing(6)
        swatches_row.addStretch()
        for key, color_hex, is_master in self.SWATCH_DEFS:
            btn = ColorOptionButton(key, color_hex, is_master=is_master)
            btn.clicked.connect(lambda checked, k=key: self.select_color_swatch(k))
            self.swatch_buttons[key] = btn
            swatches_row.addWidget(btn)
        swatches_row.addStretch()
        pre_layout.addLayout(swatches_row)

        self.lbl_active_target = QLabel("Overall Shifts:")
        self.lbl_active_target.setProperty("i18n_dynamic", True)
        self.lbl_active_target.setStyleSheet("color: #a0b0d0; font-weight: bold; margin-top: 4px;")
        pre_layout.addWidget(self.lbl_active_target)

        self.slider_hue_shift = self.create_slider("Hue Shift", -180, 180, 0, pre_layout, "°", callback=self.on_active_hsl_slider_changed)
        self.slider_sat_shift = self.create_slider("Saturation Shift", -100, 100, 0, pre_layout, "%", callback=self.on_active_hsl_slider_changed)
        self.slider_light_shift = self.create_slider("Lightness Shift", -100, 100, 0, pre_layout, "%", callback=self.on_active_hsl_slider_changed)

        # Hook Hue Shift reset to restore 0 AND restore original range parameters on the wheel
        btn_rst_hue = self.slider_hue_shift.property("reset_button")
        if btn_rst_hue:
            try:
                btn_rst_hue.clicked.disconnect()
            except Exception:
                pass
            btn_rst_hue.clicked.connect(self.reset_hue_shift)
            btn_rst_hue.setToolTip("Reset Hue Shift to 0° and restore original range parameters")

        self.slider_hue_shift.reset_requested.connect(self.reset_hue_shift)

        btn_row_pre = QHBoxLayout()
        btn_rst_target = QPushButton("↺ Reset Selected Color")
        btn_rst_target.setToolTip("Resets Hue/Sat/Light and range limits for the currently selected color")
        btn_rst_target.clicked.connect(self.reset_current_color_hsl)
        btn_row_pre.addWidget(btn_rst_target)

        btn_rst_pre = QPushButton("↺ Reset All Pre-Adjustments")
        btn_rst_pre.clicked.connect(self.reset_image_adjustments)
        btn_row_pre.addWidget(btn_rst_pre)
        pre_layout.addLayout(btn_row_pre)

        layout.addWidget(pre_group)

        # 3. Post-Color Editing
        post_group = QGroupBox("3. Post-Color Editing (Current Palette)")
        post_layout = QVBoxLayout(post_group)
        post_desc = QLabel("Biases colors brighter & more saturated using the current palette:")
        post_desc.setStyleSheet("color: #8899aa; font-size: 11px;")
        post_layout.addWidget(post_desc)

        self.slider_post_bright = self.create_slider("Post Brightness", -100, 100, 0, post_layout, callback=self.process_render)
        self.slider_post_sat = self.create_slider("Post Saturation", -100, 100, 0, post_layout, callback=self.process_render)

        btn_rst_post = QPushButton("↺ Reset Post-Color Editing")
        btn_rst_post.clicked.connect(self.reset_post_color_editing)
        post_layout.addWidget(btn_rst_post)
        layout.addWidget(post_group)

        # 4. Shading & Dithering
        dither_group = QGroupBox("4. Shading && Dithering")
        dither_layout = QVBoxLayout(dither_group)
        algo_box = QHBoxLayout()
        algo_box.addWidget(QLabel("Algorithm:"))
        self.algo_combo = NoWheelComboBox()
        self.algo_combo.addItems([
            "Bayer 4x4 (Classic PC-98 Crosshatch)",
            "Bayer 2x2 (Coarse)",
            "Bayer 8x8 (Fine)",
            "Floyd-Steinberg (Error Diffusion)",
            "None (Posterized)"
        ])
        self.algo_combo.currentIndexChanged.connect(self.process_render)
        algo_box.addWidget(self.algo_combo)
        dither_layout.addLayout(algo_box)

        self.slider_dither = self.create_slider("Dither Strength", 0, 100, 50, dither_layout, "%", callback=self.process_render)
        self.check_perceptual = QCheckBox("Perceptually Weighted Color Distance")
        self.check_perceptual.setChecked(True)
        self.check_perceptual.stateChanged.connect(self.process_render)
        dither_layout.addWidget(self.check_perceptual)
        layout.addWidget(dither_group)

        # 5. Palette Studio
        pal_group = QGroupBox("5. Palette Studio")
        pal_layout = QVBoxLayout(pal_group)

        self.palette_combo = NoWheelComboBox()
        self.palette_combo.setProperty("i18n_dynamic", True)   # renamed in apply_language()
        self.palette_combo.setIconSize(QSize(180, 16))
        self.palette_combo.currentIndexChanged.connect(self.on_preset_changed)
        pal_layout.addWidget(self.palette_combo)

        pal_opts_layout = QHBoxLayout()
        self.snap_toggle = QCheckBox("Snap 12-Bit (RGB444)")
        self.snap_toggle.setChecked(True)
        self.snap_toggle.stateChanged.connect(self.on_snap_toggled)
        pal_opts_layout.addWidget(self.snap_toggle)

        self.eight_color_toggle = QCheckBox("8 Colors (PC-88 Mode)")
        self.eight_color_toggle.setChecked(False)
        self.eight_color_toggle.stateChanged.connect(self.on_eight_color_toggled)
        pal_opts_layout.addWidget(self.eight_color_toggle)

        self.skin_focus_toggle = QCheckBox("Skin Tone Focus")
        self.skin_focus_toggle.setChecked(False)
        self.skin_focus_toggle.setToolTip(
            "Dedicates half of the palette to the skin tones measured in this image,\n"
            "reaching slightly past its darkest shadow and brightest highlight.\n"
            "Skin is drawn ONLY with those tones, and washed-out highlights are given\n"
            "their color back, so a face never turns grey.\n"
            "The skin is guessed automatically - use 'Pick Skin From Image' if the guess is wrong."
        )
        self.skin_focus_toggle.stateChanged.connect(self.on_skin_focus_toggled)
        pal_opts_layout.addWidget(self.skin_focus_toggle)
        pal_layout.addLayout(pal_opts_layout)

        skin_pick_layout = QHBoxLayout()
        self.btn_pick_skin = QPushButton("🎯 Pick Skin From Image")
        self.btn_pick_skin.setProperty("i18n_dynamic", True)
        self.btn_pick_skin.setCheckable(True)
        self.btn_pick_skin.setToolTip(
            "Click this, then click on the skin in the preview (a mid-tone area works best).\n"
            "Skin Tone Focus will then build its tones around exactly that skin. Esc cancels."
        )
        self.btn_pick_skin.toggled.connect(self.set_skin_pick_mode)
        skin_pick_layout.addWidget(self.btn_pick_skin, stretch=1)
        self.lbl_skin_ref = QLabel("Auto")
        self.lbl_skin_ref.setProperty("i18n_dynamic", True)
        self.lbl_skin_ref.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_skin_ref.setFixedSize(64, 26)
        skin_pick_layout.addWidget(self.lbl_skin_ref)
        self.btn_skin_auto = QPushButton("↺ Auto")
        self.btn_skin_auto.setToolTip("Forget the picked skin and guess it from the image again")
        self.btn_skin_auto.clicked.connect(self.clear_skin_pick)
        skin_pick_layout.addWidget(self.btn_skin_auto)
        pal_layout.addLayout(skin_pick_layout)

        lock_btn_layout = QHBoxLayout()
        btn_lock_all = QPushButton("🔒 Lock All")
        btn_lock_all.clicked.connect(self.lock_all_colors)
        btn_unlock_all = QPushButton("🔓 Unlock All")
        btn_unlock_all.clicked.connect(self.unlock_all_colors)
        lock_btn_layout.addWidget(btn_lock_all)
        lock_btn_layout.addWidget(btn_unlock_all)
        pal_layout.addLayout(lock_btn_layout)

        grid_container = QWidget()
        grid = QVBoxLayout(grid_container)
        grid.setContentsMargins(0, 4, 0, 4)

        self.color_buttons = []
        self.lock_boxes = []
        for row in range(4):
            r_box = QHBoxLayout()
            for col in range(4):
                idx = row * 4 + col
                btn = QPushButton()
                btn.setFixedSize(48, 28)
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                btn.clicked.connect(lambda checked, i=idx: self.select_and_edit_color(i))
                self.color_buttons.append(btn)

                chk = QCheckBox()
                chk.setToolTip(f"Lock Color #{idx + 1}")
                chk.stateChanged.connect(lambda state, i=idx: self.toggle_lock(i, state))
                self.lock_boxes.append(chk)

                c_box = QVBoxLayout()
                c_box.setSpacing(2)
                c_box.addWidget(btn)
                c_box.addWidget(chk, alignment=Qt.AlignmentFlag.AlignCenter)
                r_box.addLayout(c_box)
            grid.addLayout(r_box)
        pal_layout.addWidget(grid_container)

        tools_layout = QHBoxLayout()
        btn_rst_pal = QPushButton("↺ Reset Palette to Default")
        btn_rst_pal.clicked.connect(self.reset_palette_settings)
        tools_layout.addWidget(btn_rst_pal)
        pal_layout.addLayout(tools_layout)

        io_pal_box = QHBoxLayout()
        btn_import = QPushButton("Import Palette")
        btn_import.clicked.connect(self.import_palette)
        btn_export_pal = QPushButton("Export Palette")
        btn_export_pal.clicked.connect(self.export_palette)
        io_pal_box.addWidget(btn_import)
        io_pal_box.addWidget(btn_export_pal)
        pal_layout.addLayout(io_pal_box)
        layout.addWidget(pal_group)

        # 6. Export Pipeline
        export_group = QGroupBox("6. Export Pipeline")
        exp_layout = QVBoxLayout(export_group)

        exp_scale_box = QHBoxLayout()
        exp_scale_box.addWidget(QLabel("Export Upscale:"))
        self.export_upscale_combo = NoWheelComboBox()
        self.export_upscale_combo.addItems([
            "1x (Native Resolution)",
            "2x (Crisp Integer - Default)",
            "4x (Crisp Integer)",
            "8x (Crisp Integer)",
            "5x6 Exact Tall Pixels (needs Tall Pixels on)"
        ])
        self.export_upscale_combo.setItemData(
            self.EXPORT_EXACT_IDX,
            "Every pixel is saved as a block exactly 5 wide and 6 high (1:1.2), so all rows\n"
            "are identical. The other sizes have to round, which makes some rows one\n"
            "output pixel taller than their neighbours.",
            Qt.ItemDataRole.ToolTipRole
        )
        self.export_upscale_combo.setCurrentIndex(1)
        exp_scale_box.addWidget(self.export_upscale_combo)
        exp_layout.addLayout(exp_scale_box)

        btn_save = QPushButton("Save Image (Indexed PNG / BMP)")
        btn_save.setStyleSheet("background-color: #2e5c8a; font-weight: bold; padding: 10px;")
        btn_save.clicked.connect(self.save_image)
        exp_layout.addWidget(btn_save)
        layout.addWidget(export_group)

        scroll.setWidget(controls_widget)
        main_splitter.addWidget(scroll)
        main_splitter.setStretchFactor(0, 1)
        main_splitter.setStretchFactor(1, 0)

        self.select_color_swatch('master')
        self.update_swatch_icons()
        self.update_framing_widgets()
        self.update_export_options()

    def create_slider(self, label: str, min_val: int, max_val: int, default: int,
                      parent_layout: QVBoxLayout, suffix="", callback=None):
        box = QHBoxLayout()
        lbl = QLabel(label)
        lbl.setFixedWidth(130)

        slider = ResetableSlider(Qt.Orientation.Horizontal, default_val=default)
        slider.setRange(min_val, max_val)
        slider.setValue(default)
        slider.setToolTip("Tip: Double-click slider to reset")

        spin = ValueSpinBox(min_val, max_val, default, suffix)

        btn_rst = QPushButton("↺")
        btn_rst.setFixedSize(26, 24)
        btn_rst.setStyleSheet("""
            QPushButton {
                padding: 0px;
                margin: 0px;
                font-family: 'Segoe UI', 'Yu Gothic UI', 'Meiryo UI', 'Hiragino Sans', Arial;
                font-size: 14px;
                font-weight: bold;
                background-color: #2a2a34;
                border: 1px solid #444455;
                border-radius: 4px;
                color: #dcdce0;
            }
            QPushButton:hover {
                background-color: #383848;
                border-color: #667799;
            }
        """)
        btn_rst.setToolTip(f"Reset {label} to {default}{suffix}")
        btn_rst.clicked.connect(lambda: slider.setValue(default))

        # Bidirectional synchronization between Slider and ValueSpinBox
        slider.valueChanged.connect(spin.setValue)
        spin.valueChanged.connect(slider.setValue)
        spin.editingFinished.connect(self.commit_state)

        if callback:
            slider.valueChanged.connect(callback)

        slider.sliderPressed.connect(self.on_slider_pressed)
        slider.sliderReleased.connect(self.on_slider_released)

        box.addWidget(lbl)
        box.addWidget(slider)
        box.addWidget(spin)
        box.addWidget(btn_rst)
        parent_layout.addLayout(box)

        slider.setProperty("default_value", default)
        slider.setProperty("spin_box", spin)
        slider.setProperty("suffix", suffix)
        slider.setProperty("reset_button", btn_rst)
        self.all_sliders.append(slider)
        return slider

    def on_slider_pressed(self):
        self.is_slider_down = True

    def on_slider_released(self):
        self.is_slider_down = False
        self.commit_state()

    def update_swatch_icons(self):
        """Updates the swatch buttons to represent the target color range defined on the wheel."""
        for key, data in self.color_hsl.items():
            if key in self.swatch_buttons:
                p0, p1, p2, p3 = data['range']
                d_hard = (p2 - p1) % 360.0
                center_h = (p1 + d_hard * 0.5) % 360.0
                self.swatch_buttons[key].set_color_from_hue(center_h)

    def update_active_target_label(self):
        key = self.current_color_key
        if key == 'master':
            self.lbl_active_target.setText(tr("Overall Shifts:"))
        else:
            self.lbl_active_target.setText(tr("{name} Shifts:", name=tr(key.capitalize())))

    def select_color_swatch(self, key: str):
        self.current_color_key = key
        for k, btn in self.swatch_buttons.items():
            btn.setSelected(k == key)

        self.update_active_target_label()
        if key == 'master':
            self.hsl_wheel.set_color_data('master', [0, 0, 0, 0])
            h, s, l = self.master_hsl
        else:
            c_data = self.color_hsl[key]
            self.hsl_wheel.set_color_data(key, c_data['range'])
            h, s, l = c_data['shifts']

        self.slider_hue_shift.blockSignals(True)
        self.slider_sat_shift.blockSignals(True)
        self.slider_light_shift.blockSignals(True)

        self.slider_hue_shift.setValue(h)
        self.slider_sat_shift.setValue(s)
        self.slider_light_shift.setValue(l)

        for s_widget, val in [
            (self.slider_hue_shift, h),
            (self.slider_sat_shift, s),
            (self.slider_light_shift, l)
        ]:
            spin = s_widget.property("spin_box")
            if spin:
                spin.blockSignals(True)
                spin.setValue(val)
                spin.blockSignals(False)

        self.slider_hue_shift.blockSignals(False)
        self.slider_sat_shift.blockSignals(False)
        self.slider_light_shift.blockSignals(False)

    def on_active_hsl_slider_changed(self):
        if self.is_updating:
            return
        h = self.slider_hue_shift.value()
        s = self.slider_sat_shift.value()
        l = self.slider_light_shift.value()

        if self.current_color_key == 'master':
            self.master_hsl = [h, s, l]
        else:
            self.color_hsl[self.current_color_key]['shifts'] = [h, s, l]

        self.on_preprocessing_changed()

    def on_wheel_range_changed(self, new_range: list):
        if self.current_color_key != 'master':
            self.color_hsl[self.current_color_key]['range'] = list(new_range)
            self.update_swatch_icons()
            self.on_preprocessing_changed()

    def reset_hue_shift(self):
        """Resets the active Hue shift to 0 and restores the original range parameters on the wheel."""
        self.slider_hue_shift.setValue(0)
        if self.current_color_key == 'master':
            self.master_hsl[0] = 0
        else:
            def_range = self.DEFAULT_COLOR_HSL[self.current_color_key]['range']
            self.color_hsl[self.current_color_key]['shifts'][0] = 0
            self.color_hsl[self.current_color_key]['range'] = list(def_range)
            self.hsl_wheel.set_color_data(self.current_color_key, def_range)
        self.update_swatch_icons()
        self.on_preprocessing_changed()
        self.commit_state()

    def reset_current_color_hsl(self):
        """Resets all shifts (Hue, Sat, Light) and range parameters of the selected color."""
        if self.current_color_key == 'master':
            self.master_hsl = [0, 0, 0]
        else:
            def_range = self.DEFAULT_COLOR_HSL[self.current_color_key]['range']
            self.color_hsl[self.current_color_key] = {
                'shifts': [0, 0, 0],
                'range': list(def_range)
            }
            self.hsl_wheel.set_color_data(self.current_color_key, def_range)

        self.select_color_swatch(self.current_color_key)
        self.update_swatch_icons()
        self.on_preprocessing_changed()
        self.commit_state()

    def serialize_state(self):
        return {
            "sharp": self.slider_sharp.value(),
            "master_hsl": list(self.master_hsl),
            "color_hsl": {
                k: {'shifts': list(v['shifts']), 'range': list(v['range'])}
                for k, v in self.color_hsl.items()
            },
            "active_color_key": self.current_color_key,
            "post_bright": self.slider_post_bright.value(),
            "post_sat": self.slider_post_sat.value(),
            "algo_idx": self.algo_combo.currentIndex(),
            "dither": self.slider_dither.value(),
            "perceptual": self.check_perceptual.isChecked(),
            "palette_idx": self.palette_combo.currentIndex(),
            "snap": self.snap_toggle.isChecked(),
            "eight_color": self.eight_color_toggle.isChecked(),
            "skin_focus": self.skin_focus_toggle.isChecked(),
            "skin_pick": self.skin_pick,
            "active_palette": self.active_palette.copy(),
            "locked_colors": list(self.locked_colors),
            "res_idx": self.res_combo.currentIndex(),
            "res_mult": round(self.spin_res_mult.value(), 2),
            "aspect_idx": self.crop_aspect_combo.currentIndex(),
            "custom_w": self.spin_custom_w.value(),
            "custom_h": self.spin_custom_h.value(),
            "crop_zoom": self.slider_zoom.value(),
            "crop_pan_x": self.slider_pan_x.value(),
            "crop_pan_y": self.slider_pan_y.value(),
            "aspect_toggle": self.aspect_toggle.isChecked(),
            "compare_toggle": self.compare_toggle.isChecked(),
            "compare_idx": self.compare_combo.currentIndex(),
            "split_val": self.slider_split.value(),
        }

    def state_equals(self, s1, s2):
        if s1 is None or s2 is None:
            return s1 == s2
        for k in s1:
            v1, v2 = s1[k], s2[k]
            if isinstance(v1, np.ndarray):
                if not np.array_equal(v1, v2):
                    return False
            elif isinstance(v1, dict):
                if v1 != v2:
                    return False
            elif v1 != v2:
                return False
        return True

    def commit_state(self):
        if self.is_updating or self.is_undoing or self.is_slider_down:
            return
        current = self.serialize_state()
        if self.committed_state is None:
            self.committed_state = current
            return
        if not self.state_equals(current, self.committed_state):
            self.undo_stack.append(self.committed_state)
            if len(self.undo_stack) > 50:
                self.undo_stack.pop(0)
            self.redo_stack.clear()  # a fresh edit starts a new timeline
            self.committed_state = current

    def undo(self):
        if not self.undo_stack:
            self.set_status(lambda: tr("Nothing to undo"))
            return
        self.redo_stack.append(self.serialize_state())
        self.apply_state(self.undo_stack.pop(), "Undo")

    def redo(self):
        if not self.redo_stack:
            self.set_status(lambda: tr("Nothing to redo"))
            return
        self.undo_stack.append(self.serialize_state())
        self.apply_state(self.redo_stack.pop(), "Redo")

    def apply_state(self, state, label: str = "Undo", render: bool = True, refit: bool = False):
        """Puts a saved set of settings back into the controls.
        label: status message (None = none). render: draw the result.
        refit: load the image's own fitted palette into every unlocked slot (used for an
        image that has not been edited yet, or after pasting a palette style)."""
        if state is None:
            return
        self.is_undoing = True
        self.is_updating = True
        self.cached_framed_image = None

        self.slider_sharp.setValue(state["sharp"])
        self.master_hsl = list(state["master_hsl"])
        self.color_hsl = {
            k: {'shifts': list(v['shifts']), 'range': list(v['range'])}
            for k, v in state["color_hsl"].items()
        }
        self.select_color_swatch(state["active_color_key"])

        self.slider_post_bright.setValue(state["post_bright"])
        self.slider_post_sat.setValue(state["post_sat"])
        self.algo_combo.setCurrentIndex(state["algo_idx"])
        self.slider_dither.setValue(state["dither"])
        self.check_perceptual.setChecked(state["perceptual"])

        self.eight_color_toggle.setChecked(state["eight_color"])
        self.skin_focus_toggle.setChecked(state["skin_focus"])
        self.skin_pick = state["skin_pick"]
        self.snap_toggle.setChecked(state["snap"])
        self.aspect_toggle.setChecked(state["aspect_toggle"])
        self.compare_toggle.setChecked(state["compare_toggle"])
        self.compare_combo.setCurrentIndex(state["compare_idx"])
        self.slider_split.setValue(state["split_val"])

        self.spin_res_mult.setValue(state["res_mult"])
        self.res_combo.setCurrentIndex(state["res_idx"])
        self.crop_aspect_combo.setCurrentIndex(state["aspect_idx"])
        self.spin_custom_w.setValue(state["custom_w"])
        self.spin_custom_h.setValue(state["custom_h"])
        self.slider_zoom.setValue(state["crop_zoom"])
        self.slider_pan_x.setValue(state["crop_pan_x"])
        self.slider_pan_y.setValue(state["crop_pan_y"])

        self.locked_colors = list(state["locked_colors"])
        for i, chk in enumerate(self.lock_boxes):
            chk.blockSignals(True)
            chk.setChecked(self.locked_colors[i])
            chk.blockSignals(False)

        self.cached_framed_image = None
        self.refresh_palette_source()
        self.populate_palette_dropdown()
        self.palette_combo.blockSignals(True)
        self.palette_combo.setCurrentIndex(state["palette_idx"])
        self.palette_combo.blockSignals(False)

        # The saved palette wins over anything the presets would put there
        self.active_palette = state["active_palette"].copy()
        if refit:
            idx = self.palette_combo.currentIndex()
            if 0 <= idx < len(self.generated_palettes):
                num_active = 8 if self.eight_color_toggle.isChecked() else 16
                for slot in range(num_active):
                    if not self.locked_colors[slot]:
                        self.active_palette[slot] = self.generated_palettes[idx][slot]

        self.update_palette_swatches()
        self.update_swatch_icons()
        self.update_framing_widgets()
        self.update_export_options()
        self.is_updating = False
        if render:
            self.process_render()
        else:
            self.processed_indices = None
            self.processed_opaque = None
        self.update_compare_layout()
        self.is_undoing = False
        self.committed_state = self.serialize_state()
        if label:
            self.set_status(lambda: tr(f"{label} successful"))

    def apply_dark_theme(self):
        self.setStyleSheet("""
            QMainWindow {
                background-color: #1a1a1e;
            }
            QWidget {
                color: #dcdce0;
                font-family: 'Segoe UI', 'Yu Gothic UI', 'Meiryo UI', 'Hiragino Sans', Arial;
                font-size: 12px;
            }
            QScrollArea, QScrollArea > QWidget > QWidget {
                background-color: #1a1a1e;
                border: none;
            }
            QGroupBox {
                background-color: #1a1a1e;
                border: 1px solid #33333d;
                border-radius: 6px;
                margin-top: 10px;
                padding-top: 10px;
                font-weight: bold;
                color: #a0b0d0;
            }
            QPushButton {
                background-color: #2a2a34;
                border: 1px solid #444455;
                border-radius: 4px;
                padding: 5px 10px;
                color: #dcdce0;
            }
            QPushButton:hover {
                background-color: #383848;
                border-color: #667799;
                color: #ffffff;
            }
            QPushButton:pressed {
                background-color: #1f1f27;
            }
            QComboBox, QSpinBox {
                background-color: #24242e;
                border: 1px solid #444455;
                border-radius: 4px;
                padding: 4px;
                color: #ffffff;
            }
            QComboBox QAbstractItemView {
                background-color: #24242e;
                color: #ffffff;
                selection-background-color: #383848;
                border: 1px solid #444455;
            }
            QSlider::groove:horizontal {
                height: 4px;
                background: #333340;
                border-radius: 2px;
            }
            QSlider::sub-page:horizontal {
                background: #4a77a8;
                border-radius: 2px;
            }
            QSlider::handle:horizontal {
                background: #d0d0e0;
                width: 16px;
                margin-top: -6px;
                margin-bottom: -6px;
                border-radius: 8px;
            }
            QSlider::handle:horizontal:hover {
                background: #ffffff;
            }
            QSplitter::handle {
                background-color: #2f2f3d;
                border: 1px solid #444455;
                border-radius: 4px;
            }
            QSplitter::handle:hover {
                background-color: #4a77a8;
            }
        """)

    def update_compare_layout(self):
        is_compare = self.compare_toggle.isChecked()
        self.compare_combo.setEnabled(is_compare)
        self.slider_split.setEnabled(is_compare)
        self.spin_split.setEnabled(is_compare)

        if not is_compare:
            self.canvas_orig.hide()
            self.canvas_edited.show()
        else:
            self.canvas_orig.show()
            self.canvas_edited.show()
            mode = self.compare_combo.currentIndex()
            if mode == 0:
                self.preview_splitter.setOrientation(Qt.Orientation.Vertical)
            else:
                self.preview_splitter.setOrientation(Qt.Orientation.Horizontal)
            self.on_split_slider_moved(self.slider_split.value())

        self.update_preview_display()
        self.commit_state()

    def on_split_slider_moved(self, val: int):
        total = sum(self.preview_splitter.sizes())
        if total > 0:
            s1 = int(total * (val / 100.0))
            s2 = total - s1
            self.preview_splitter.setSizes([s1, s2])

    def on_sync_zoom(self, z: float):
        val_int = int(round(z * 100))
        self.slider_view_zoom.blockSignals(True)
        self.slider_view_zoom.setValue(val_int)
        self.slider_view_zoom.blockSignals(False)

        self.spin_view_zoom.blockSignals(True)
        self.spin_view_zoom.setValue(val_int)
        self.spin_view_zoom.blockSignals(False)

        self.canvas_orig.zoom_factor = z
        self.canvas_edited.zoom_factor = z
        self.canvas_orig.update()
        self.canvas_edited.update()

    def on_sync_pan(self, px: float, py: float):
        self.canvas_orig.pan_x = px
        self.canvas_orig.pan_y = py
        self.canvas_edited.pan_x = px
        self.canvas_edited.pan_y = py
        self.canvas_orig.update()
        self.canvas_edited.update()

    def set_viewport_zoom(self, zoom: float, reset_pan: bool = False):
        if reset_pan:
            self.canvas_orig.pan_x = 0.0
            self.canvas_orig.pan_y = 0.0
            self.canvas_edited.pan_x = 0.0
            self.canvas_edited.pan_y = 0.0

        self.canvas_orig.zoom_factor = zoom
        self.canvas_edited.zoom_factor = zoom
        val_int = int(round(zoom * 100))

        self.slider_view_zoom.blockSignals(True)
        self.slider_view_zoom.setValue(val_int)
        self.slider_view_zoom.blockSignals(False)

        self.spin_view_zoom.blockSignals(True)
        self.spin_view_zoom.setValue(val_int)
        self.spin_view_zoom.blockSignals(False)

        self.canvas_orig.update()
        self.canvas_edited.update()

    def is_custom_resolution(self) -> bool:
        return self.res_combo.currentIndex() == self.RES_CUSTOM_IDX

    def is_tall_pixels(self) -> bool:
        return self.aspect_toggle.isChecked()

    def get_resolution_multiplier(self) -> float:
        idx = self.res_combo.currentIndex()
        if idx == self.RES_CUSTOM_IDX:
            return float(self.spin_res_mult.value())
        return self.RES_PRESET_MULTS[idx] if 0 <= idx < len(self.RES_PRESET_MULTS) else 1.0

    def update_framing_widgets(self):
        """Shows/hides the custom rows and refreshes the "base x multiplier" readout."""
        self.spin_res_mult.setVisible(self.is_custom_resolution())
        self.custom_dim_widget.setVisible(self.crop_aspect_combo.currentIndex() == 2)

        bw, bh = self.get_base_dimensions()
        tw, th = self.get_target_dimensions()
        text = tr("{bw}×{bh} frame  ×{mult}  =  {tw}×{th}", bw=bw, bh=bh,
                  mult=f"{self.get_resolution_multiplier():g}", tw=tw, th=th)
        if self.is_tall_pixels():
            gw, gh = self.get_grid_dimensions()
            text += tr("   (drawn as {gw}×{gh} tall pixels)", gw=gw, gh=gh)
        self.lbl_res_result.setText(text)

    def update_export_options(self):
        """The exact 5x6 export only makes sense for tall pixels."""
        tall = self.is_tall_pixels()
        item = self.export_upscale_combo.model().item(self.EXPORT_EXACT_IDX)
        if item is not None:
            item.setEnabled(tall)
        if not tall and self.export_upscale_combo.currentIndex() == self.EXPORT_EXACT_IDX:
            self.export_upscale_combo.setCurrentIndex(1)

    def on_resolution_mode_changed(self):
        if self.is_custom_resolution() and not self.is_updating and not self.custom_res_seeded:
            # First time: carry on from the preset that was selected a moment ago
            self.custom_res_seeded = True
            self.spin_res_mult.blockSignals(True)
            self.spin_res_mult.setValue(getattr(self, "last_preset_mult", 1.0))
            self.spin_res_mult.blockSignals(False)
        if not self.is_custom_resolution():
            self.last_preset_mult = self.get_resolution_multiplier()
        self.update_framing_widgets()
        self.on_framing_changed()

    def on_custom_mult_edited(self):
        self.custom_res_seeded = True
        self.update_framing_widgets()
        if self.is_custom_resolution():
            self.on_framing_changed()

    def on_tall_pixels_toggled(self):
        self.update_framing_widgets()
        self.update_export_options()
        if self.source_image is None:
            self.commit_state()
        self.on_framing_changed()

    def on_aspect_mode_changed(self):
        self.update_framing_widgets()
        self.on_framing_changed()

    # --- Section Resets ---
    def reset_framing(self):
        self.is_updating = True
        self.cached_framed_image = None
        self.slider_zoom.setValue(100)
        self.slider_pan_x.setValue(50)
        self.slider_pan_y.setValue(50)
        self.res_combo.setCurrentIndex(0)
        self.crop_aspect_combo.setCurrentIndex(0)
        self.is_updating = False
        self.update_framing_widgets()
        self.on_framing_changed()
        self.commit_state()

    def reset_image_adjustments(self):
        self.is_updating = True
        self.slider_sharp.setValue(0)
        self.master_hsl = [0, 0, 0]
        self.color_hsl = {
            k: {'shifts': [0, 0, 0], 'range': list(v['range'])}
            for k, v in self.DEFAULT_COLOR_HSL.items()
        }
        self.select_color_swatch(self.current_color_key)
        self.is_updating = False
        self.on_preprocessing_changed()
        self.commit_state()

    def reset_post_color_editing(self):
        self.is_updating = True
        self.slider_post_bright.setValue(0)
        self.slider_post_sat.setValue(0)
        self.is_updating = False
        self.process_render()
        self.commit_state()

    def reset_palette_settings(self):
        self.is_updating = True
        self.eight_color_toggle.setChecked(False)
        self.skin_focus_toggle.setChecked(False)
        self.snap_toggle.setChecked(True)
        self.unlock_all_colors()
        self.is_updating = False

        self.refresh_palette_source()
        self.populate_palette_dropdown()
        if self.source_image is not None:
            self.palette_combo.blockSignals(True)
            self.palette_combo.setCurrentIndex(0)
            self.palette_combo.blockSignals(False)
        self.on_preset_changed(self.palette_combo.currentIndex())
        self.commit_state()

    # --- Core Pipeline Operations ---
    def open_image(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self, tr("Open Images"), "", tr("Images (*.png *.jpg *.jpeg *.bmp *.webp)")
        )
        if paths:
            self.add_image_files(paths)

    # --- Gallery ---
    def add_image_files(self, paths: list):
        """Adds images to the gallery and shows the first of them."""
        failed, added = [], []
        for path in paths:
            try:
                rgb, alpha = load_image_file(path)
            except Exception as e:
                failed.append(f"{os.path.basename(path)}: {e}")
                continue
            if rgb.width < 2 or rgb.height < 2:
                failed.append(f"{os.path.basename(path)}: " + tr("The image must be at least 2x2 pixels."))
                continue
            doc = Document(path, rgb, alpha)
            doc.thumb = self.make_thumbnail(doc.rgba if doc.rgba is not None else doc.rgb)
            self.docs.append(doc)
            added.append(doc)
            item = QListWidgetItem(QIcon(doc.thumb), doc.name)
            item.setData(Qt.ItemDataRole.UserRole, doc)
            item.setToolTip(doc.path)
            self.gallery.addItem(item)
        if failed:
            QMessageBox.warning(self, tr("Error"), tr("Some files could not be opened:\n{files}",
                                                      files="\n".join(failed)))
        if added:
            self.gallery_panel.setVisible(True)
            self.activate_doc(added[0])
            self.select_gallery_docs([added[0]])
            self.update_gallery_count()

    def make_thumbnail(self, img: Image.Image) -> QPixmap:
        """Gallery thumbnail (fits 120x80) with see-through areas on a checkerboard."""
        t = img.copy()
        t.thumbnail((120, 80), Image.Resampling.BILINEAR)
        t = t.convert("RGBA")
        data = t.tobytes("raw", "RGBA")
        qimg = QImage(data, t.width, t.height, t.width * 4, QImage.Format.Format_RGBA8888).copy()
        return self.thumbnail_pixmap(qimg)

    def thumbnail_pixmap(self, qimg: QImage) -> QPixmap:
        pix = QPixmap(qimg.width(), qimg.height())
        pix.fill(QColor(0, 0, 0, 0))
        painter = QPainter(pix)
        if qimg.hasAlphaChannel():
            draw_checkerboard(painter, QRect(0, 0, qimg.width(), qimg.height()), 4)
        painter.drawImage(0, 0, qimg)
        painter.end()
        return pix

    def update_active_thumbnail(self, qimg: QImage, stretch: float):
        doc = self.active_doc
        if doc is None:
            return
        w, h = qimg.width(), max(1, int(round(qimg.height() * stretch)))
        scaled = qimg.scaled(w, h, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.FastTransformation)
        scaled = scaled.scaled(120, 80, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        doc.thumb = self.thumbnail_pixmap(scaled)
        item = self.gallery_item(doc)
        if item is not None:
            item.setIcon(QIcon(doc.thumb))

    def gallery_item(self, doc):
        for i in range(self.gallery.count()):
            if self.gallery.item(i).data(Qt.ItemDataRole.UserRole) is doc:
                return self.gallery.item(i)
        return None

    def selected_docs(self) -> list:
        """Selected images in gallery order (the image shown counts if nothing is selected)."""
        docs = [self.gallery.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.gallery.count())
                if self.gallery.item(i).isSelected()]
        if not docs and self.active_doc is not None:
            docs = [self.active_doc]
        return docs

    def select_gallery_docs(self, docs: list):
        self.gallery_updating = True
        for i in range(self.gallery.count()):
            item = self.gallery.item(i)
            item.setSelected(item.data(Qt.ItemDataRole.UserRole) in docs)
        cur = self.gallery_item(self.active_doc) if self.active_doc else None
        if cur is not None:
            self.gallery.setCurrentItem(cur, QItemSelectionModelFlag.NoUpdate)
            self.gallery.scrollToItem(cur)
        self.gallery_updating = False
        self.update_gallery_count()

    def update_gallery_count(self):
        n = len(self.docs)
        sel = len([1 for i in range(self.gallery.count()) if self.gallery.item(i).isSelected()])
        self.lbl_gallery_count.setText(tr("{sel} of {n} selected", sel=sel, n=n) if n else "")

    def on_gallery_current_changed(self, current, _previous):
        if self.gallery_updating or current is None:
            return
        doc = current.data(Qt.ItemDataRole.UserRole)
        if doc is not None and doc is not self.active_doc:
            self.activate_doc(doc)

    def show_gallery_menu(self, pos):
        menu = QMenu(self)
        for label, fn in ((tr("Copy Settings…"), self.copy_settings),
                          (tr("Paste Settings"), self.paste_settings),
                          (tr("Sync Settings…"), self.sync_settings),
                          (tr("Shared Palette"), self.make_shared_palette),
                          (tr("Export Selected…"), lambda: self.export_batch(selected_only=True)),
                          (tr("Remove"), self.remove_selected_images)):
            menu.addAction(label, fn)
        menu.exec(self.gallery.mapToGlobal(pos))

    def mark_active_in_gallery(self):
        """The image being shown gets a bright frame, like the 'most selected' photo in Lightroom."""
        for i in range(self.gallery.count()):
            item = self.gallery.item(i)
            active = item.data(Qt.ItemDataRole.UserRole) is self.active_doc
            font = item.font()
            font.setBold(active)
            item.setFont(font)
            item.setBackground(QColor("#3d5a80") if active else QColor(0, 0, 0, 0))

    def update_window_title(self):
        self.mark_active_in_gallery()
        parts = ["PC-98 STUDIO"]
        if self.project_path:
            parts.append(os.path.basename(self.project_path))
        if self.active_doc is not None:
            i = self.docs.index(self.active_doc) + 1
            parts.append(f"{self.active_doc.name} ({i}/{len(self.docs)})")
        self.setWindowTitle(" — ".join(parts))

    def store_active_doc(self):
        """Saves the settings shown into the image they belong to."""
        if getattr(self, "scratch_state", False):
            # the controls hold temporary settings (used for measuring), not real edits
            self.scratch_state = False
            return
        if self.active_doc is not None and self.source_image is not None:
            self.active_doc.state = self.serialize_state()

    def enter_doc(self, doc):
        """Makes `doc` the image being worked on, without loading its settings yet."""
        if doc is not self.active_doc:
            self.store_active_doc()
        self.set_skin_pick_mode(False)
        self.active_doc = doc
        self.source_image = doc.rgb
        self.source_alpha = doc.alpha
        self.source_rgba = doc.rgba
        self.cached_framed_image = None
        self.cached_framed_alpha = None
        self.undo_stack = doc.undo_stack
        self.redo_stack = doc.redo_stack

    def state_for(self, doc) -> dict:
        """The settings `doc` has, or the defaults if it was never edited; the preview
        options (compare view, split) always stay as they are now."""
        state = dict(doc.state if doc.state is not None else self.default_state)
        current = self.serialize_state()
        for k in VIEW_KEYS:
            state[k] = current[k]
        return state

    def activate_doc(self, doc, render: bool = True):
        if doc is self.active_doc and self.source_image is not None:
            return
        fresh = doc.state is None
        state = self.state_for(doc)
        self.enter_doc(doc)
        self.apply_state(state, None, render=render, refit=fresh)
        doc.state = self.committed_state
        self.update_window_title()
        if not self.gallery_updating:
            item = self.gallery_item(doc)
            if item is not None and self.gallery.currentItem() is not item:
                self.gallery_updating = True
                self.gallery.setCurrentItem(item, QItemSelectionModelFlag.NoUpdate)
                self.gallery_updating = False

    def run_on_docs(self, docs: list, title: str, step, finish_doc=None):
        """Calls step(doc) for every doc with a progress window; afterwards the image
        that was showing is shown again. Returns how many were done."""
        origin = self.active_doc
        self.store_active_doc()          # keep the shown image's latest edits
        progress = QProgressDialog(title, tr("Cancel"), 0, len(docs), self)
        progress.setWindowModality(Qt.WindowModality.WindowModal)
        progress.setMinimumDuration(300)
        done = 0
        self.gallery_updating = True
        try:
            for i, doc in enumerate(docs):
                progress.setValue(i)
                progress.setLabelText(f"{title}  ({i + 1} / {len(docs)})")
                QApplication.processEvents()
                if progress.wasCanceled():
                    break
                step(doc)
                done += 1
        finally:
            progress.setValue(len(docs))
            self.gallery_updating = False
        if origin is not None and origin in self.docs:
            if self.active_doc is not origin or self.processed_indices is None:
                state = self.state_for(origin)
                self.enter_doc(origin)
                self.apply_state(state, None)
                origin.state = self.committed_state
            self.update_window_title()
        return done

    def apply_changes_to_doc(self, doc, merge, refit: bool):
        """Applies merge(old_settings) -> new_settings to one image, as ONE undo step
        in that image's own history."""
        if doc.state is None:
            # never opened yet: give it its starting settings and own fitted palette
            # first, so undo can go back to exactly that
            start = self.state_for(doc)
            self.enter_doc(doc)
            self.apply_state(start, None, render=False, refit=True)
            doc.state = self.committed_state
        before = self.serialize_state() if doc is self.active_doc and self.source_image is not None \
            else self.state_for(doc)
        merged = merge(before)
        self.enter_doc(doc)
        self.apply_state(merged, None, render=True, refit=refit)
        after = self.committed_state
        if not self.state_equals(before, after):
            self.undo_stack.append(before)
            if len(self.undo_stack) > 50:
                self.undo_stack.pop(0)
            self.redo_stack.clear()
        doc.state = after

    def settings_subset(self, state: dict, choice: dict) -> dict:
        out = {}
        for gid, _label, keys, _default in SETTING_GROUPS:
            if choice.get(gid):
                for k in keys:
                    v = state[k]
                    out[k] = v.copy() if isinstance(v, np.ndarray) else \
                        ({kk: {'shifts': list(vv['shifts']), 'range': list(vv['range'])} for kk, vv in v.items()}
                         if k == "color_hsl" else (list(v) if isinstance(v, list) else v))
        return out

    def merge_settings(self, before: dict, subset: dict) -> dict:
        merged = dict(before)
        for k, v in subset.items():
            merged[k] = v.copy() if isinstance(v, (np.ndarray, list, dict)) else v
        if "active_palette" in subset:
            merged["locked_colors"] = [True] * 16      # the exact colors stay put on this image
        return merged

    def ask_setting_groups(self, title: str, intro: str):
        dlg = SettingsGroupsDialog(title, intro, self.copy_group_choice, self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return None
        choice = dlg.choice()
        self.copy_group_choice = choice
        return choice if any(choice.values()) else None

    def copy_settings(self):
        if self.active_doc is None:
            return
        choice = self.ask_setting_groups(tr("Copy Settings"), tr("Choose which settings to copy:"))
        if choice is None:
            return
        self.settings_clipboard = self.settings_subset(self.serialize_state(), choice)
        name = self.active_doc.name
        self.set_status(lambda: tr("Copied settings of {name}", name=name))

    def paste_settings(self):
        if self.active_doc is None:
            return
        if not self.settings_clipboard:
            QMessageBox.information(self, tr("Paste Settings"), tr("Copy settings first (Copy Settings…)."))
            return
        subset = self.settings_clipboard
        targets = self.selected_docs()
        refit = "active_palette" not in subset
        done = self.run_on_docs(targets, tr("Pasting settings"),
                                lambda d: self.apply_changes_to_doc(d, lambda b: self.merge_settings(b, subset), refit))
        self.set_status(lambda: tr("Pasted settings to {n} images", n=done))

    def sync_settings(self):
        if self.active_doc is None:
            return
        targets = [d for d in self.selected_docs() if d is not self.active_doc]
        if not targets:
            QMessageBox.information(self, tr("Sync Settings"),
                                    tr("Select the other images to sync in the gallery first (Ctrl+click or Shift+click)."))
            return
        choice = self.ask_setting_groups(tr("Sync Settings"),
                                         tr("Copy these settings from {name} to {n} selected images:",
                                            name=self.active_doc.name, n=len(targets)))
        if choice is None:
            return
        subset = self.settings_subset(self.serialize_state(), choice)
        refit = "active_palette" not in subset
        done = self.run_on_docs(targets, tr("Syncing settings"),
                                lambda d: self.apply_changes_to_doc(d, lambda b: self.merge_settings(b, subset), refit))
        self.set_status(lambda: tr("Synced settings to {n} images", n=done))

    def make_shared_palette(self):
        """Fits one palette to all selected images together and locks it on each."""
        targets = self.selected_docs()
        if len(targets) < 2:
            QMessageBox.information(self, tr("Shared Palette"),
                                    tr("Select at least two images in the gallery to share a palette."))
            return
        cur = self.serialize_state()
        options = {k: cur[k] for k in ("palette_idx", "snap", "eight_color", "skin_focus")}
        num_c = 8 if options["eight_color"] else 16
        hists, skins = [], []

        def measure(doc):
            state = dict(self.state_for(doc))
            state.update(options)
            self.enter_doc(doc)
            self.apply_state(state, None, render=False)
            if self.palette_hist is None or len(self.palette_hist[0]) == 0:
                return
            hists.append((self.palette_hist[0], self.palette_hist[1]))
            if options["skin_focus"] and self.palette_pixels is not None:
                found = extract_skin_region(self.palette_pixels, self.skin_ref_color, self.get_skin_seed(),
                                            mask=self.palette_mask)
                if found is not None:
                    skins.append((found[2], found[3]))
            self.scratch_state = True    # these measuring settings must not be saved

        if self.run_on_docs(targets, tr("Measuring colors"), measure) < len(targets) or not hists:
            return
        colors, weights = merge_histograms(hists)
        skin_hist = merge_histograms(skins) if skins else None
        auto, _ = build_preset_palettes(colors, weights, num_c, options["snap"], skin_hist)
        shared = (auto + [YUNO_PALETTE.copy(), POSSESSIONER_PALETTE.copy()])[options["palette_idx"]]

        def merge(before):
            merged = dict(before)
            merged.update(options)
            pal = before["active_palette"].copy()
            pal[:num_c] = shared[:num_c]
            merged["active_palette"] = pal
            merged["locked_colors"] = [i < num_c or before["locked_colors"][i] for i in range(16)]
            return merged

        done = self.run_on_docs(targets, tr("Applying shared palette"),
                                lambda d: self.apply_changes_to_doc(d, merge, refit=False))
        self.set_status(lambda: tr("Shared palette applied to {n} images", n=done))

    def remove_selected_images(self):
        targets = self.selected_docs()
        if not targets:
            return
        edited = any(d.undo_stack for d in targets)
        if edited and QMessageBox.question(
                self, tr("Remove Images"),
                tr("Remove {n} images from the gallery? Their edits will be lost.", n=len(targets))
        ) != QMessageBox.StandardButton.Yes:
            return
        next_doc = None
        if self.active_doc in targets:
            remaining = [d for d in self.docs if d not in targets]
            if remaining:
                pos = self.docs.index(self.active_doc)
                after = [d for d in self.docs[pos:] if d not in targets]
                next_doc = after[0] if after else remaining[-1]
        self.gallery_updating = True
        for doc in targets:
            item = self.gallery_item(doc)
            if item is not None:
                self.gallery.takeItem(self.gallery.row(item))
            self.docs.remove(doc)
        self.gallery_updating = False
        if self.active_doc in targets:
            self.active_doc = None
            if next_doc is not None:
                self.activate_doc(next_doc)
                self.select_gallery_docs([next_doc])
            else:
                self.clear_workspace()
        self.update_gallery_count()
        self.update_window_title()

    def clear_workspace(self):
        """Back to the empty start screen (no images open)."""
        self.source_image = self.source_alpha = self.source_rgba = None
        self.cached_framed_image = self.cached_framed_alpha = None
        self.processed_indices = self.processed_opaque = None
        self.undo_stack, self.redo_stack = [], []
        self.canvas_edited.set_image(None)
        self.canvas_orig.set_image(None)
        self.refresh_palette_source()
        self.populate_palette_dropdown()
        self.gallery_panel.hide()
        self.update_window_title()
        self.set_status(lambda: tr("Ready"))

    def export_batch(self, selected_only: bool):
        docs = self.selected_docs() if selected_only else list(self.docs)
        if not docs:
            return
        folder = self.settings.value("export_folder", "") or os.path.dirname(docs[0].path)
        size_note = tr("Size follows the Export Upscale setting: {setting}",
                       setting=self.export_upscale_combo.currentText())
        dlg = BatchExportDialog(len(docs), folder, size_note, self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        folder = dlg.edit_folder.text().strip()
        if not folder or not os.path.isdir(folder):
            QMessageBox.warning(self, tr("Export Images"), tr("Choose an existing folder."))
            return
        self.settings.setValue("export_folder", folder)
        bmp = dlg.combo_format.currentIndex() == 1
        suffix = dlg.edit_suffix.text()
        ext = ".bmp" if bmp else ".png"
        failed = []

        def export_one(doc):
            self.activate_doc(doc)
            stem = os.path.splitext(doc.name)[0] + suffix
            path = os.path.join(folder, stem + ext)
            n = 2
            while os.path.exists(path):          # never overwrite an existing file
                path = os.path.join(folder, f"{stem} ({n}){ext}")
                n += 1
            try:
                img, info = self.build_export_image(bmp)
                self.write_export_image(img, info, path)
            except Exception as e:
                failed.append(f"{doc.name}: {e}")

        done = self.run_on_docs(docs, tr("Exporting"), export_one)
        if failed:
            QMessageBox.warning(self, tr("Export Images"), tr("Some images could not be saved:\n{files}",
                                                              files="\n".join(failed)))
        count = done - len(failed)
        self.set_status(lambda: tr("Exported {n} images to {folder}", n=count, folder=folder))

    def dragEnterEvent(self, event):
        urls = event.mimeData().urls() if event.mimeData().hasUrls() else []
        if any(u.toLocalFile().lower().endswith(IMAGE_EXTENSIONS + (PROJECT_EXTENSION,)) for u in urls):
            event.acceptProposedAction()

    def dropEvent(self, event):
        files = [u.toLocalFile() for u in event.mimeData().urls()]
        projects = [f for f in files if f.lower().endswith(PROJECT_EXTENSION)]
        paths = [f for f in files if f.lower().endswith(IMAGE_EXTENSIONS)]
        if projects:
            event.acceptProposedAction()
            self.open_project(projects[0])
        elif paths:
            event.acceptProposedAction()
            self.add_image_files(paths)

    # --- Project files ---
    def build_project(self) -> dict:
        """Everything a project file holds: which images, in which order, and the
        settings of each. The images themselves stay where they are (linked)."""
        self.store_active_doc()
        base = os.path.dirname(os.path.abspath(self.project_path)) if self.project_path else None
        images = []
        for doc in self.docs:
            entry = {"path": os.path.abspath(doc.path)}
            if base:
                try:
                    entry["relative_path"] = os.path.relpath(os.path.abspath(doc.path), base)
                except ValueError:       # on another drive: no relative path possible
                    pass
            entry["settings"] = state_to_json(doc.state) if (doc.state is not None and doc.is_edited()) else None
            images.append(entry)
        return {
            "app": "PC-98 Studio",
            "format_version": PROJECT_FORMAT_VERSION,
            "images": images,
            "active_image": self.docs.index(self.active_doc) if self.active_doc in self.docs else 0,
            "export_upscale": self.export_upscale_combo.currentIndex(),
        }

    def project_text(self, project: dict) -> str:
        return json.dumps(project, indent=1, ensure_ascii=False)

    def has_unsaved_changes(self) -> bool:
        if not self.docs:
            return False
        if self.project_path is None:
            self.store_active_doc()
            return any(d.is_edited() for d in self.docs)
        return self.project_text(self.build_project()) != self.project_saved_text

    def confirm_discard_changes(self) -> bool:
        """Asks to save unsaved work. Returns False if the user cancelled."""
        if not self.has_unsaved_changes():
            return True
        box = QMessageBox(QMessageBox.Icon.Question, tr("Unsaved Changes"),
                          tr("Save the changes to this project first?"), parent=self)
        btn_save = box.addButton(tr("Save"), QMessageBox.ButtonRole.AcceptRole)
        box.addButton(tr("Don't Save"), QMessageBox.ButtonRole.DestructiveRole)
        btn_cancel = box.addButton(tr("Cancel"), QMessageBox.ButtonRole.RejectRole)
        box.exec()
        clicked = box.clickedButton()
        if clicked is btn_cancel or clicked is None:
            return False
        if clicked is btn_save:
            return self.save_project()
        return True

    def save_project(self) -> bool:
        if not self.docs:
            QMessageBox.information(self, tr("Save Project"), tr("Open some images first."))
            return False
        if self.project_path is None:
            return self.save_project_as()
        return self.write_project(self.project_path)

    def save_project_as(self) -> bool:
        if not self.docs:
            QMessageBox.information(self, tr("Save Project"), tr("Open some images first."))
            return False
        start = self.project_path or os.path.join(
            os.path.dirname(self.docs[0].path), "PC-98 project" + PROJECT_EXTENSION)
        path, _ = QFileDialog.getSaveFileName(self, tr("Save Project As"), start,
                                              tr("PC-98 Studio Project (*.pc98proj)"))
        if not path:
            return False
        if not path.lower().endswith(PROJECT_EXTENSION):
            path += PROJECT_EXTENSION
        return self.write_project(path)

    def write_project(self, path: str) -> bool:
        previous = self.project_path
        self.project_path = path            # relative paths are worked out from here
        text = self.project_text(self.build_project())
        tmp = path + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(text)
            os.replace(tmp, path)           # never leaves a half-written project behind
        except Exception as e:
            self.project_path = previous
            try:
                os.remove(tmp)
            except OSError:
                pass
            QMessageBox.critical(self, tr("Error"), tr("Could not save the project: {err}", err=str(e)))
            return False
        self.project_saved_text = text
        for doc in self.docs:
            if doc.is_edited():
                doc.edited_before = True    # stays "edited" even after its undo history is gone
        self.update_window_title()
        name = os.path.basename(path)
        self.set_status(lambda: tr("Saved project {name}", name=name))
        return True

    def find_image(self, entry: dict, base: str):
        """Where a project's image is now: its saved location, next to the project
        (same relative position), or in the project's own folder."""
        candidates = [entry.get("path")]
        if entry.get("relative_path"):
            candidates.append(os.path.join(base, entry["relative_path"]))
        if entry.get("path"):
            candidates.append(os.path.join(base, os.path.basename(entry["path"].replace("\\", "/"))))
        for c in candidates:
            if c and os.path.isfile(c):
                return c
        return None

    def open_project(self, path: str = None) -> bool:
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, tr("Open Project"), "",
                                                  tr("PC-98 Studio Project (*.pc98proj)"))
            if not path:
                return False
        if not self.confirm_discard_changes():
            return False
        try:
            with open(path, "r", encoding="utf-8") as f:
                project = json.load(f)
            if not isinstance(project, dict) or not isinstance(project.get("images"), list):
                raise ValueError(tr("This is not a PC-98 Studio project."))
        except Exception as e:
            QMessageBox.critical(self, tr("Error"), tr("Could not open the project: {err}", err=str(e)))
            return False

        base = os.path.dirname(os.path.abspath(path))
        loaded, failed, skip_all = [], [], False
        for entry in project["images"]:
            found = self.find_image(entry, base)
            if found is None and not skip_all:
                name = os.path.basename(str(entry.get("path", "")).replace("\\", "/"))
                box = QMessageBox(QMessageBox.Icon.Warning, tr("Image Not Found"),
                                  tr("Could not find {name}. Was it moved or renamed?", name=name), parent=self)
                btn_locate = box.addButton(tr("Locate…"), QMessageBox.ButtonRole.AcceptRole)
                box.addButton(tr("Skip"), QMessageBox.ButtonRole.RejectRole)
                btn_skip_all = box.addButton(tr("Skip All Missing"), QMessageBox.ButtonRole.DestructiveRole)
                box.exec()
                if box.clickedButton() is btn_locate:
                    found, _ = QFileDialog.getOpenFileName(
                        self, tr("Locate {name}", name=name), base,
                        tr("Images (*.png *.jpg *.jpeg *.bmp *.webp)"))
                    found = found or None
                elif box.clickedButton() is btn_skip_all:
                    skip_all = True
            if found is None:
                failed.append(os.path.basename(str(entry.get("path", "?")).replace("\\", "/")))
                continue
            try:
                rgb, alpha = load_image_file(found)
            except Exception as e:
                failed.append(f"{os.path.basename(found)}: {e}")
                continue
            loaded.append((found, rgb, alpha, entry.get("settings")))

        # replace whatever was open
        self.reset_gallery()
        self.project_path = path
        for found, rgb, alpha, settings in loaded:
            doc = Document(found, rgb, alpha)
            if isinstance(settings, dict):
                doc.state = state_from_json(settings, self.default_state)
                doc.edited_before = True
            doc.thumb = self.make_thumbnail(doc.rgba if doc.rgba is not None else doc.rgb)
            self.docs.append(doc)
            item = QListWidgetItem(QIcon(doc.thumb), doc.name)
            item.setData(Qt.ItemDataRole.UserRole, doc)
            item.setToolTip(doc.path)
            self.gallery.addItem(item)

        upscale = project.get("export_upscale")
        if isinstance(upscale, int) and 0 <= upscale < self.export_upscale_combo.count():
            self.export_upscale_combo.setCurrentIndex(upscale)

        if self.docs:
            self.gallery_panel.setVisible(True)
            active = project.get("active_image", 0)
            active = self.docs[active] if isinstance(active, int) and 0 <= active < len(self.docs) else self.docs[0]
            self.activate_doc(active)
            # draw the edited images once, so the gallery shows their finished look
            others = [d for d in self.docs if d is not active and d.state is not None]
            if others:
                self.run_on_docs(others, tr("Opening project"), lambda d: self.activate_doc(d))
            self.select_gallery_docs([active])
        else:
            self.clear_workspace()
        self.project_saved_text = self.project_text(self.build_project()) if not failed else None
        self.update_window_title()
        if failed:
            QMessageBox.warning(self, tr("Open Project"),
                                tr("These images could not be opened and were left out:\n{files}",
                                   files="\n".join(failed)))
        name = os.path.basename(path)
        self.set_status(lambda: tr("Opened project {name}", name=name))
        return True

    def reset_gallery(self):
        """Closes every image without asking (the caller has already asked)."""
        self.gallery_updating = True
        self.gallery.clear()
        self.gallery_updating = False
        self.docs = []
        self.active_doc = None
        self.project_path = None
        self.project_saved_text = None
        self.clear_workspace()

    def closeEvent(self, event):
        if self.confirm_discard_changes():
            event.accept()
        else:
            event.ignore()

    def get_base_dimensions(self):
        """Frame size chosen by the Aspect Ratio Frame option, before any multiplier."""
        aspect_mode = self.crop_aspect_combo.currentIndex()
        if aspect_mode == 1 and self.source_image is not None:
            sw, sh = self.source_image.width, self.source_image.height
            return 640, max(1, int(round(640 * (sh / sw))))
        if aspect_mode == 2:
            return self.spin_custom_w.value(), self.spin_custom_h.value()
        return 640, 400

    def get_target_dimensions(self):
        """Size of the finished picture as it is meant to be seen: frame x multiplier."""
        bw, bh = self.get_base_dimensions()
        mult = self.get_resolution_multiplier()
        tw = int(round(bw * mult))
        th = int(round(bh * mult))
        if self.crop_aspect_combo.currentIndex() != 0:
            if tw % 2 != 0: tw += 1
            if th % 2 != 0: th += 1

        # Keep huge combinations (e.g. 3840 wide x4) from exhausting memory
        longest = max(tw, th)
        if longest > self.RES_MAX:
            shrink = self.RES_MAX / longest
            tw = int(round(tw * shrink))
            th = int(round(th * shrink))

        return max(self.RES_MIN, tw), max(self.RES_MIN, th)

    def get_grid_dimensions(self):
        """Size of the pixel grid actually computed. With tall pixels the picture keeps
        its shape but is made of fewer rows, each drawn 1.2x taller."""
        tw, th = self.get_target_dimensions()
        if self.is_tall_pixels():
            th = max(8, int(round(th / self.PIXEL_ASPECT)))
        return tw, th

    def get_framed_image(self) -> Image.Image:
        if self.source_image is None:
            return None

        if self.cached_framed_image is not None:
            return self.cached_framed_image

        tw, th = self.get_target_dimensions()   # shape of the picture -> decides the crop
        gw, gh = self.get_grid_dimensions()     # pixels it is drawn with
        sw, sh = self.source_image.width, self.source_image.height
        zoom = max(1.0, self.slider_zoom.value() / 100.0)
        pan_x = self.slider_pan_x.value() / 100.0
        pan_y = self.slider_pan_y.value() / 100.0

        tgt_ratio = tw / th
        src_ratio = sw / sh

        if src_ratio >= tgt_ratio:
            base_h = sh
            base_w = min(sw, int(round(sh * tgt_ratio)))
        else:
            base_w = sw
            base_h = min(sh, int(round(sw / tgt_ratio)))

        crop_w = max(16, min(sw, int(round(base_w / zoom))))
        crop_h = max(16, min(sh, int(round(base_h / zoom))))
        left = int(round(max(0, sw - crop_w) * pan_x))
        top = int(round(max(0, sh - crop_h) * pan_y))

        self.last_crop_box = (left, top, crop_w, crop_h)
        box = (left, top, left + crop_w, top + crop_h)
        if self.source_rgba is None:
            self.cached_framed_alpha = None
            self.cached_framed_image = self.source_image.crop(box).resize((gw, gh), Image.Resampling.LANCZOS)
        else:
            # Resize with premultiplied alpha, so the color of see-through pixels
            # (often black) does not bleed into the edges as a dark fringe
            small = self.source_rgba.crop(box).convert("RGBa").resize((gw, gh), Image.Resampling.LANCZOS)
            small = small.convert("RGBA")
            self.cached_framed_alpha = np.asarray(small.getchannel("A"))
            self.cached_framed_image = small.convert("RGB")
        return self.cached_framed_image

    def apply_preprocessing(self, img: Image.Image) -> np.ndarray:
        sh_val = self.slider_sharp.value()
        if sh_val > 0:
            factor = 1.0 + (sh_val / 50.0)
            img = ImageEnhance.Sharpness(img).enhance(factor)
        elif sh_val < 0:
            blur_radius = (-sh_val / 100.0) * 3.0
            img = img.filter(ImageFilter.GaussianBlur(radius=blur_radius))

        arr = np.array(img, dtype=np.float32)
        arr = apply_hsl_transform(arr, self.master_hsl, self.color_hsl)
        return arr

    def apply_post_color_editing(self, arr: np.ndarray) -> np.ndarray:
        post_b = self.slider_post_bright.value()
        post_s = self.slider_post_sat.value()

        if post_b == 0 and post_s == 0:
            return arr

        res = arr.copy()
        if post_b != 0:
            res += (post_b * 1.25)

        if post_s != 0:
            lum = 0.299 * res[:, :, 0] + 0.587 * res[:, :, 1] + 0.114 * res[:, :, 2]
            sat_mult = max(0.0, 1.0 + (post_s / 100.0))
            res = lum[:, :, None] + (res - lum[:, :, None]) * sat_mult

        return np.clip(res, 0, 255)

    def generate_palette_icon(self, palette_array: np.ndarray) -> QIcon:
        num = 8 if self.eight_color_toggle.isChecked() else 16
        img = QImage(160, 16, QImage.Format.Format_RGB888)
        painter = QPainter(img)
        w_step = 160.0 / num
        for i in range(num):
            c = palette_array[i]
            painter.fillRect(int(i * w_step), 0, int(w_step + 1), 16, QColor(int(c[0]), int(c[1]), int(c[2])))
        painter.end()
        return QIcon(QPixmap.fromImage(img))

    def refresh_palette_source(self):
        """Samples the colors the palette has to reproduce: the framed (cropped) image
        after the pre-adjustments, shrunk for speed. Colors outside the crop are not
        in the output, so they must not influence the palette."""
        framed = self.get_framed_image()
        if framed is None:
            self.palette_hist = None
            self.palette_pixels = None
            self.skin_ref_color = None
            self.update_skin_pick_label()
            return
        small = framed.copy()
        small.thumbnail((320, 320), Image.Resampling.BILINEAR)
        adjusted = np.clip(self.apply_preprocessing(small), 0, 255).astype(np.uint8)
        self.palette_pixels = adjusted
        # Transparent pixels are not part of the picture: leave them out of the palette
        self.palette_mask = None
        if self.cached_framed_alpha is not None:
            a_small = Image.fromarray(self.cached_framed_alpha).resize(small.size, Image.Resampling.BILINEAR)
            mask = np.asarray(a_small) >= 128
            if mask.sum() >= 16:
                self.palette_mask = mask
        self.palette_hist = build_color_histogram(Image.fromarray(adjusted), mask=self.palette_mask)

        # Re-sample the picked skin spot from the source, so the reference follows any
        # hue / saturation pre-adjustment and survives re-cropping
        self.skin_ref_color = None
        if self.skin_pick is not None:
            sw, sh = self.source_image.width, self.source_image.height
            # Look at a small area around the click, not one spot: if the click landed on
            # a washed-out highlight, the properly colored skin right next to it still
            # tells us what color this skin is.
            half = max(3, int(round(min(sw, sh) * 0.04)))
            px = int(round(self.skin_pick[0] * (sw - 1)))
            py = int(round(self.skin_pick[1] * (sh - 1)))
            box = (max(0, px - half), max(0, py - half), min(sw, px + half + 1), min(sh, py + half + 1))
            patch_img = self.source_image.crop(box)
            patch_img.thumbnail((48, 48), Image.Resampling.BILINEAR)
            patch = np.clip(self.apply_preprocessing(patch_img), 0, 255).reshape(-1, 3)
            skin_like = skin_candidate_mask(patch)
            if skin_like.sum() >= max(4, len(patch) // 20):
                cand = patch[skin_like]
                mx = np.maximum(1.0, cand.max(axis=1))
                sat = (mx - cand.min(axis=1)) / mx
                rich = cand[sat >= np.median(sat)]       # the better-colored half
                self.skin_ref_color = tuple(float(v) for v in np.median(rich, axis=0))
            else:
                self.skin_ref_color = tuple(float(v) for v in np.median(patch, axis=0))
        self.update_skin_pick_label()

    def get_skin_seed(self):
        """The picked skin spot as (x, y) fractions of the current framed image, or
        None if nothing is picked or the spot has been cropped out of the frame."""
        if self.skin_pick is None or self.last_crop_box is None or self.source_image is None:
            return None
        left, top, crop_w, crop_h = self.last_crop_box
        u = (self.skin_pick[0] * (self.source_image.width - 1) - left) / max(1, crop_w)
        v = (self.skin_pick[1] * (self.source_image.height - 1) - top) / max(1, crop_h)
        return (u, v) if (0.0 <= u <= 1.0 and 0.0 <= v <= 1.0) else None

    def update_skin_pick_label(self):
        if self.skin_ref_color is None:
            self.lbl_skin_ref.setText(tr("Auto"))
            self.lbl_skin_ref.setStyleSheet("color: #8899aa; border: 1px dashed #444455; border-radius: 3px;")
        else:
            r, g, b = (int(round(v)) for v in self.skin_ref_color)
            text = "#000000" if (0.299 * r + 0.587 * g + 0.114 * b) > 130 else "#ffffff"
            self.lbl_skin_ref.setText(tr("Picked"))
            self.lbl_skin_ref.setStyleSheet(
                f"background-color: #{r:02x}{g:02x}{b:02x}; color: {text}; "
                "border: 1px solid #ffffff; border-radius: 3px; font-weight: bold;"
            )

    def set_skin_pick_mode(self, enabled: bool):
        if enabled and self.source_image is None:
            enabled = False
        self.btn_pick_skin.blockSignals(True)
        self.btn_pick_skin.setChecked(enabled)
        self.btn_pick_skin.blockSignals(False)
        self.btn_pick_skin.setText(tr("Click on skin in the preview…  (Esc cancels)") if enabled
                                   else tr("🎯 Pick Skin From Image"))
        self.canvas_orig.set_pick_mode(enabled)
        self.canvas_edited.set_pick_mode(enabled)

    def on_skin_picked(self, u: float, v: float):
        """A click in the preview: remember that spot of the source image as 'the skin'."""
        self.set_skin_pick_mode(False)
        if self.source_image is None or self.last_crop_box is None:
            return
        left, top, crop_w, crop_h = self.last_crop_box
        sw, sh = self.source_image.width, self.source_image.height
        self.skin_pick = (
            min(1.0, max(0.0, (left + u * crop_w) / max(1, sw - 1))),
            min(1.0, max(0.0, (top + v * crop_h) / max(1, sh - 1))),
        )
        self.is_updating = True
        self.skin_focus_toggle.setChecked(True)   # picking skin implies wanting the focus
        self.is_updating = False
        self.refresh_auto_palette()
        self.process_render()
        self.commit_state()

    def clear_skin_pick(self):
        self.set_skin_pick_mode(False)
        if self.skin_pick is None:
            return
        self.skin_pick = None
        self.refresh_auto_palette()
        self.process_render()
        self.commit_state()

    def refresh_auto_palette(self):
        """Re-fits the image-driven presets and, if one of them is selected, loads it
        into every unlocked slot."""
        self.refresh_palette_source()
        self.populate_palette_dropdown()
        curr_idx = self.palette_combo.currentIndex()
        if 0 <= curr_idx < self.AUTO_PRESET_COUNT:
            num_active = 8 if self.eight_color_toggle.isChecked() else 16
            target_pal = self.generated_palettes[curr_idx]
            for slot in range(num_active):
                if not self.locked_colors[slot]:
                    self.active_palette[slot] = target_pal[slot]
            self.update_palette_swatches()

    def populate_palette_dropdown(self):
        # Remember the caller's flag: this runs inside other "is_updating" blocks
        # (undo, resets) and must not switch their guard off half-way through.
        was_updating = self.is_updating
        self.is_updating = True
        current_idx = self.palette_combo.currentIndex()
        self.palette_combo.clear()

        num_c = 8 if self.eight_color_toggle.isChecked() else 16
        snap = self.snap_toggle.isChecked()

        if self.palette_hist is not None:
            colors, weights, _ = self.palette_hist
        else:
            # No image yet: treat the YU-NO palette as the "image" so the list is not empty
            colors = YUNO_PALETTE.astype(np.float32)
            weights = np.ones(len(colors), dtype=np.float32)

        want_skin = self.skin_focus_toggle.isChecked()
        skin_hist = None
        self.skin_region = None
        if want_skin and self.palette_pixels is not None:
            found = extract_skin_region(self.palette_pixels, self.skin_ref_color, self.get_skin_seed(),
                                        mask=self.palette_mask)
            if found is not None:
                self.skin_region = (found[0], found[1])
                skin_hist = (found[2], found[3])
        auto, has_skin = build_preset_palettes(colors, weights, num_c, snap, skin_hist)
        if not has_skin:
            self.skin_region = None
        self.skin_slot_count = num_c // 2 if has_skin else 0
        self.skin_focus_missed = want_skin and not has_skin and self.palette_hist is not None
        names = self.PRESET_NAMES
        self.generated_palettes = auto + [YUNO_PALETTE.copy(), POSSESSIONER_PALETTE.copy()]

        for name, pal_array in zip(names, self.generated_palettes):
            self.palette_combo.addItem(self.generate_palette_icon(pal_array), tr(name))

        target_idx = current_idx if (0 <= current_idx < len(names)) else 0
        self.palette_combo.setCurrentIndex(target_idx)
        self.is_updating = was_updating

    def update_palette_swatches(self):
        num_active = 8 if self.eight_color_toggle.isChecked() else 16
        for i in range(16):
            is_enabled = (i < num_active)
            self.color_buttons[i].setEnabled(is_enabled)
            self.lock_boxes[i].setEnabled(is_enabled)

            if is_enabled:
                c = self.active_palette[i]
                luminance = 0.299 * float(c[0]) + 0.587 * float(c[1]) + 0.114 * float(c[2])
                text_color = "#000000" if luminance > 130 else "#ffffff"
                hex_color = f"#{c[0]:02x}{c[1]:02x}{c[2]:02x}"
                border_color = "#ffffff" if i == self.selected_swatch_idx else "#555"
                border_width = "2px" if i == self.selected_swatch_idx else "1px"
                self.color_buttons[i].setStyleSheet(
                    f"background-color: {hex_color}; color: {text_color}; "
                    f"border: {border_width} solid {border_color}; border-radius: 3px; font-weight: bold;"
                )
                self.color_buttons[i].setText(str(i + 1))
            else:
                self.color_buttons[i].setStyleSheet(
                    "background-color: #1a1a20; color: #444; border: 1px dashed #333; border-radius: 3px;"
                )
                self.color_buttons[i].setText("—")

    def select_and_edit_color(self, index: int):
        self.selected_swatch_idx = index
        self.update_palette_swatches()

        cur = self.active_palette[index]
        init_col = QColor(int(cur[0]), int(cur[1]), int(cur[2]))
        dlg = ColorSelectionDialog(init_col, self, tr("Set Color #{n}", n=index + 1))
        accepted = dlg.exec()
        col = dlg.currentColor()
        dlg.deleteLater()  # otherwise every opened dialog stays alive as a child of the window
        if accepted:
            if col.isValid():
                c = np.array([col.red(), col.green(), col.blue()], dtype=np.uint8)
                self.active_palette[index] = snap_to_rgb444(c) if self.snap_toggle.isChecked() else c
                # A hand-picked color is locked so the automatic palette (which is
                # re-fitted whenever framing or pre-adjustments change) cannot replace it
                self.locked_colors[index] = True
                self.lock_boxes[index].blockSignals(True)
                self.lock_boxes[index].setChecked(True)
                self.lock_boxes[index].blockSignals(False)
                self.update_palette_swatches()
                self.process_render()
                self.commit_state()

    def toggle_lock(self, index: int, state: int):
        self.locked_colors[index] = (state == 2 or state == Qt.CheckState.Checked)
        self.commit_state()

    def lock_all_colors(self):
        num_active = 8 if self.eight_color_toggle.isChecked() else 16
        self.set_locks([i < num_active or self.locked_colors[i] for i in range(16)])

    def unlock_all_colors(self):
        self.set_locks([False] * 16)

    def set_locks(self, values: list):
        """Sets every lock at once so the whole change is a single undo step."""
        self.locked_colors = [bool(v) for v in values]
        for chk, val in zip(self.lock_boxes, self.locked_colors):
            chk.blockSignals(True)
            chk.setChecked(val)
            chk.blockSignals(False)
        self.commit_state()

    def on_eight_color_toggled(self):
        self.populate_palette_dropdown()
        self.on_preset_changed(self.palette_combo.currentIndex())
        self.commit_state()

    def on_skin_focus_toggled(self):
        self.populate_palette_dropdown()
        self.on_preset_changed(self.palette_combo.currentIndex())
        self.commit_state()

    def on_framing_changed(self):
        self.update_framing_widgets()
        if self.is_updating or self.source_image is None:
            return
        self.cached_framed_image = None
        self.refresh_auto_palette()   # the crop decides which colors are in the picture
        self.process_render()
        self.commit_state()

    def on_preprocessing_changed(self):
        if self.is_updating or self.source_image is None:
            return
        self.refresh_auto_palette()
        self.process_render()
        self.commit_state()

    def on_preset_changed(self, index: int):
        if self.is_updating or index < 0 or index >= len(self.generated_palettes):
            return
        num_active = 8 if self.eight_color_toggle.isChecked() else 16
        unlocked_slots = [i for i in range(num_active) if not self.locked_colors[i]]
        target_pal = self.generated_palettes[index]
        for slot in unlocked_slots:
            self.active_palette[slot] = target_pal[slot]
        self.update_palette_swatches()
        self.process_render()
        self.commit_state()

    def on_snap_toggled(self):
        self.populate_palette_dropdown()
        self.on_preset_changed(self.palette_combo.currentIndex())
        self.commit_state()

    def process_render(self):
        if self.source_image is None or self.is_updating:
            return
        framed = self.get_framed_image()
        if framed is None:
            return

        arr_pre = self.apply_preprocessing(framed)
        arr = self.apply_post_color_editing(arr_pre)

        h, w, _ = arr.shape
        num_colors = 8 if self.eight_color_toggle.isChecked() else 16
        algo = self.algo_combo.currentIndex()
        strength = self.slider_dither.value() / 100.0
        palette = self.active_palette[:num_colors].astype(np.float32)

        if self.check_perceptual.isChecked():
            weights = np.array([0.299, 0.587, 0.114], dtype=np.float32)
        else:
            weights = np.array([0.333, 0.333, 0.333], dtype=np.float32)
        sqrt_w = np.sqrt(weights)

        # Skin Tone Focus: inside the skin, give washed-out highlights their color back
        # and allow only the skin tones, so no part of a face is drawn in grey
        skin_mask, skin_slots = None, 0
        if (self.skin_region is not None and 0 < self.skin_slot_count < num_colors
                and 0 <= self.palette_combo.currentIndex() < self.AUTO_PRESET_COUNT):
            small_mask, chroma = self.skin_region
            mask_img = Image.fromarray(small_mask.astype(np.uint8) * 255).resize((w, h), Image.Resampling.BILINEAR)
            skin_mask = np.asarray(mask_img) > 127
            if skin_mask.any():
                skin_slots = self.skin_slot_count
                arr = arr.copy()
                arr[skin_mask] = restore_skin_color(arr[skin_mask], chroma)
            else:
                skin_mask = None

        opaque = None
        if self.cached_framed_alpha is not None and self.cached_framed_alpha.shape == (h, w):
            opaque = self.cached_framed_alpha >= 128
            if opaque.all():
                opaque = None
        self.processed_opaque = opaque

        if algo == 3:
            self.processed_indices = floyd_steinberg_indices(arr, palette, weights, strength,
                                                             skin_mask, skin_slots, opaque)
        else:
            if algo == 0:
                matrix, step = BAYER_4X4, 4
            elif algo == 1:
                matrix, step = BAYER_2X2, 2
            elif algo == 2:
                matrix, step = BAYER_8X8, 8
            else:
                matrix, step = np.zeros((1, 1), dtype=np.float32), 1

            if algo != 4 and strength > 0:
                t_y = (h + step - 1) // step
                t_x = (w + step - 1) // step
                tiled = np.tile(matrix, (t_y, t_x))[:h, :w, None]
                arr_dithered = np.clip(arr + tiled * (54.0 * strength), 0, 255)
            else:
                arr_dithered = arr

            pal_scaled = (palette * sqrt_w).astype(np.float32)
            pal_norm_sq = np.sum(pal_scaled ** 2, axis=1)
            # Match in bands of rows: the distance table is (pixels x colors) floats,
            # which reaches hundreds of MB in one piece at x4 / large custom sizes.
            indices = np.empty((h, w), dtype=np.uint8)
            rows_per_chunk = max(1, 262144 // max(1, w))
            for y0 in range(0, h, rows_per_chunk):
                band = arr_dithered[y0:y0 + rows_per_chunk]
                band_scaled = (band.reshape(-1, 3) * sqrt_w).astype(np.float32)
                logits = pal_norm_sq[None, :] - 2.0 * np.dot(band_scaled, pal_scaled.T)
                if skin_mask is not None:
                    band_skin = skin_mask[y0:y0 + band.shape[0]].reshape(-1)
                    logits[np.ix_(band_skin, np.arange(skin_slots, num_colors))] = np.inf
                indices[y0:y0 + band.shape[0]] = np.argmin(logits, axis=1).reshape(band.shape[0], w)
            self.processed_indices = indices

        self.update_preview_display()
        self.commit_state()

    def update_preview_display(self, *args):
        if self.source_image is None or self.processed_indices is None:
            return

        h, w = self.processed_indices.shape
        framed_orig = self.get_framed_image()
        if framed_orig is None:
            return

        rgb_output = self.active_palette[self.processed_indices]
        if self.processed_opaque is not None:
            rgba = np.ascontiguousarray(np.dstack([rgb_output, self.processed_opaque.astype(np.uint8) * 255]))
            qimg_edited = QImage(rgba.data, w, h, w * 4, QImage.Format.Format_RGBA8888).copy()
        else:
            rgb_output = np.ascontiguousarray(rgb_output)
            qimg_edited = QImage(rgb_output.data, w, h, w * 3, QImage.Format.Format_RGB888).copy()

        stretch = self.PIXEL_ASPECT if self.is_tall_pixels() else 1.0
        self.canvas_edited.set_image(qimg_edited, stretch)
        self.update_active_thumbnail(qimg_edited, stretch)

        if self.compare_toggle.isChecked():
            orig_bytes = np.array(framed_orig, dtype=np.uint8)
            if self.cached_framed_alpha is not None and self.cached_framed_alpha.shape == (h, w):
                orig_rgba = np.ascontiguousarray(np.dstack([orig_bytes, self.cached_framed_alpha]))
                qimg_orig = QImage(orig_rgba.data, w, h, w * 4, QImage.Format.Format_RGBA8888).copy()
            else:
                qimg_orig = QImage(orig_bytes.data, w, h, w * 3, QImage.Format.Format_RGB888).copy()
            self.canvas_orig.set_image(qimg_orig, stretch)

        num_colors = 8 if self.eight_color_toggle.isChecked() else 16
        tall = self.is_tall_pixels()
        tw, th = self.get_target_dimensions()
        skin_missed = getattr(self, "skin_focus_missed", False)

        def status_text():
            if tall:
                size_note = tr("Picture: {tw}x{th} | Drawn as {w}x{h} tall pixels (1:{ratio})",
                               tw=tw, th=th, w=w, h=h, ratio=f"{self.PIXEL_ASPECT:g}")
            else:
                size_note = tr("Canvas: {w}x{h} | Square pixels", w=w, h=h)
            skin_note = tr(" | Skin Tone Focus: no skin found - use Pick Skin From Image") if skin_missed else ""
            return size_note + tr(" | Active Colors: {n}", n=num_colors) + skin_note
        self.set_status(status_text)

    def import_palette(self):
        path, _ = QFileDialog.getOpenFileName(
            self, tr("Import Palette"), "", tr("Palettes (*.hex *.gpl *.txt *.png *.bmp)")
        )
        if not path:
            return
        colors = []
        try:
            if path.lower().endswith((".png", ".bmp")):
                pal_img = Image.open(path).convert("RGB")
                unique = np.unique(np.array(pal_img).reshape(-1, 3), axis=0)
                colors = [list(c) for c in unique[:16]]
            else:
                with open(path, "r", encoding="utf-8", errors="ignore") as f:
                    for line in f:
                        line = line.strip()
                        # "#RRGGBB" (this app's export) or bare "RRGGBB" (standard .hex files)
                        hex_part = line[1:] if line.startswith("#") else line
                        if len(hex_part) == 6 and all(ch in "0123456789abcdefABCDEF" for ch in hex_part):
                            colors.append([int(hex_part[0:2], 16), int(hex_part[2:4], 16), int(hex_part[4:6], 16)])
                        elif line and not line.startswith(("GIMP", ";", "#")):
                            parts = line.split()
                            if len(parts) >= 3 and all(p.isdigit() for p in parts[:3]):
                                colors.append([min(255, int(p)) for p in parts[:3]])
            if len(colors) > 0:
                for i in range(min(16, len(colors))):
                    c = np.array(colors[i], dtype=np.uint8)
                    self.active_palette[i] = snap_to_rgb444(c) if self.snap_toggle.isChecked() else c
                    # Lock each imported slot, as editing a swatch by hand does; otherwise the
                    # next palette rebuild (a slider, a toggle, a crop) replaces the import
                    self.locked_colors[i] = True
                    self.lock_boxes[i].blockSignals(True)
                    self.lock_boxes[i].setChecked(True)
                    self.lock_boxes[i].blockSignals(False)
                self.update_palette_swatches()
                self.process_render()
                self.commit_state()
            else:
                QMessageBox.warning(self, tr("Import Failed"), tr("No valid colors found in file."))
        except Exception as e:
            QMessageBox.critical(self, tr("Error"), tr("Failed to import palette: {err}", err=str(e)))

    def export_palette(self):
        path, _ = QFileDialog.getSaveFileName(
            self, tr("Export Palette"), "pc98_palette.hex", tr("Hex Palette (*.hex);;GIMP/Aseprite (*.gpl)")
        )
        if not path:
            return
        num_colors = 8 if self.eight_color_toggle.isChecked() else 16
        try:
            with open(path, "w", encoding="utf-8") as f:
                if path.endswith(".gpl"):
                    f.write("GIMP Palette\nChannels: RGB\n#\n")
                    for i in range(num_colors):
                        c = self.active_palette[i]
                        f.write(f"{c[0]:3d} {c[1]:3d} {c[2]:3d} Untitled\n")
                else:
                    for i in range(num_colors):
                        c = self.active_palette[i]
                        f.write(f"#{c[0]:02X}{c[1]:02X}{c[2]:02X}\n")
            name = os.path.basename(path)
            self.set_status(lambda: tr("Exported palette: {name}", name=name))
        except Exception as e:
            QMessageBox.critical(self, tr("Error"), tr("Failed to export palette: {err}", err=str(e)))

    def build_export_image(self, for_bmp: bool = False):
        """The finished picture as a paletted image at export size, plus save options."""
        h, w = self.processed_indices.shape
        num_colors = 8 if self.eight_color_toggle.isChecked() else 16
        indices = np.ascontiguousarray(self.processed_indices, dtype=np.uint8).copy()
        transparent_index = None
        note = ""
        if self.processed_opaque is not None:
            if for_bmp:
                # BMP has no transparency: see-through areas get the first palette color
                indices[~self.processed_opaque] = 0
                note = tr(" [no transparency in BMP]")
            else:
                transparent_index = num_colors        # one extra palette entry, marked see-through
                indices[~self.processed_opaque] = transparent_index
        # putpalette() turns the 8-bit greyscale image into a paletted ("P") one.
        # (Image.fromarray(..., mode="P") is deprecated in current Pillow.)
        indexed_img = Image.fromarray(indices)
        full_pal = np.zeros((256, 3), dtype=np.uint8)
        full_pal[:num_colors] = self.active_palette[:num_colors]
        indexed_img.putpalette(full_pal.flatten().tolist())

        upscale_idx = self.export_upscale_combo.currentIndex()
        tall = self.is_tall_pixels()
        if tall and upscale_idx == self.EXPORT_EXACT_IDX:
            # 5 wide x 6 high per pixel = exactly 1:1.2, every row identical
            target_w, target_h = w * 5, h * 6
        else:
            scale = {0: 1, 1: 2, 2: 4, 3: 8}.get(upscale_idx, 2)
            target_w = w * scale
            # Stretch and upscale in ONE step so rows differ by at most one output pixel
            target_h = int(round(h * scale * self.PIXEL_ASPECT)) if tall else h * scale
        if (target_w != w) or (target_h != h):
            indexed_img = indexed_img.resize((target_w, target_h), Image.Resampling.NEAREST)
        entries = num_colors + (1 if transparent_index is not None else 0)
        return indexed_img, {"transparency": transparent_index, "entries": entries,
                             "size": (target_w, target_h), "tall": tall, "note": note}

    def write_export_image(self, img: Image.Image, info: dict, path: str):
        if path.lower().endswith(".png"):
            options = {"format": "PNG", "bits": 4 if info["entries"] <= 16 else 8, "optimize": True}
            if info["transparency"] is not None:
                options["transparency"] = info["transparency"]
            img.save(path, **options)
        else:
            img.save(path, format="BMP")

    def save_image(self):
        if self.processed_indices is None:
            QMessageBox.warning(self, tr("Warning"), tr("No processed image to export."))
            return
        start = "pc98_output.png"
        if self.active_doc is not None:
            start = os.path.join(os.path.dirname(self.active_doc.path),
                                 os.path.splitext(self.active_doc.name)[0] + "_pc98.png")
        path, _ = QFileDialog.getSaveFileName(
            self, tr("Export Image"), start, tr("Indexed PNG (*.png);;Windows BMP (*.bmp)")
        )
        if not path:
            return
        try:
            img, info = self.build_export_image(for_bmp=not path.lower().endswith(".png"))
            self.write_export_image(img, info, path)
            name = os.path.basename(path)
            tw, th = info["size"]
            tall, extra = info["tall"], info["note"]
            self.set_status(lambda: tr("Exported: {name} ({w}x{h}){note}", name=name, w=tw, h=th,
                                       note=(tr(" [tall pixels]") if tall else "") + extra))
        except Exception as e:
            QMessageBox.critical(self, tr("Error"), tr("Failed to save image: {err}", err=str(e)))


def show_unhandled_exception(exc_type, exc_value, exc_tb):
    """PyQt6 aborts the whole program on an uncaught error inside a button/slider
    handler. Report it instead so the user keeps their work."""
    import traceback
    details = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
    print(details)
    if QApplication.instance() is not None:
        box = QMessageBox(QMessageBox.Icon.Critical, tr("PC-98 STUDIO - Unexpected Error"),
                          tr("Something went wrong:\n\n{err}", err=str(exc_value)))
        box.setDetailedText(details)
        box.exec()


if __name__ == "__main__":
    try:
        sys.excepthook = show_unhandled_exception
        print("[PC-98 STUDIO] [4/4] Creating application window...")
        app = QApplication(sys.argv)
        app.setStyle("Fusion")

        icon_path = resource_path("app_icon.ico")
        if os.path.exists(icon_path):
            app.setWindowIcon(QIcon(icon_path))

        window = PC98Studio()
        window.show()
        window.raise_()
        window.activateWindow()
        # files given on the command line (or by double-clicking a project)
        args = [a for a in sys.argv[1:] if os.path.isfile(a)]
        projects = [a for a in args if a.lower().endswith(PROJECT_EXTENSION)]
        if projects:
            window.open_project(projects[0])
        elif args:
            window.add_image_files([a for a in args if a.lower().endswith(IMAGE_EXTENSIONS)])
        print("[PC-98 STUDIO] Application running successfully!")
        print("=" * 55)
        sys.exit(app.exec())
    except Exception as e:
        import traceback
        print("\n" + "!" * 55)
        print("[FATAL ERROR DETECTED ON STARTUP]")
        traceback.print_exc()
        print("!" * 55)
        pause_before_exit()