import glob
import math
import os
import random
import shutil
import signal
import sys
import threading
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import requests
from PyQt6.QtCore import QEvent, QObject, QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (
    QBrush, QColor, QFont, QFontMetrics, QLinearGradient, QPainter,
    QPainterPath, QPen, QPixmap, QRadialGradient,
)
from PyQt6.QtWidgets import (
    QApplication, QDialog, QHBoxLayout, QHeaderView, QInputDialog, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMenu, QMessageBox,
    QPushButton, QSlider, QSplitter, QStyle, QStyledItemDelegate, QTableWidget,
    QTableWidgetItem, QTextBrowser, QVBoxLayout, QWidget,
)

import browser_import
import config
import lrc
import sources
import store
from player import FFplayPlayer, MpvPlayer, find_binary
from spectrum import Spectrum

try:
    CHINA_TZ = ZoneInfo("Asia/Shanghai")
except Exception:
    from datetime import timezone
    CHINA_TZ = timezone(timedelta(hours=8))


def china_now():
    return datetime.now(CHINA_TZ)


QSS = """
QMainWindow, QWidget { background: #0f1016; color: #dcdce6; }
QLineEdit { background: #1b1d27; border: 1px solid #2c2f3d; border-radius: 8px;
            padding: 6px 10px; color: #eeeeF4; }
QPushButton { background: #232633; border: none; border-radius: 8px;
              padding: 7px 14px; color: #e8e8f0; }
QPushButton:hover { background: #2e3242; }
QPushButton:checked { background: #2f7a55; color: #eafff3; }
QListWidget, QTableWidget { background: #14161f; border: none;
                            gridline-color: #1f2230; color: #d7d7e2; }
QListWidget::item { padding: 8px; border-radius: 6px; }
QListWidget::item:selected { background: #2b3045; }
QTableWidget::item:selected { background: #262b3d; }
QHeaderView::section { background: #191b26; color: #9aa0b5; border: none; padding: 6px; }
QSlider::groove:horizontal { height: 4px; background: #2a2e3d; border-radius: 2px; }
QSlider::handle:horizontal { width: 12px; margin: -6px 0; border-radius: 6px; background: #6ee7a0; }
QSlider::sub-page:horizontal { background: #6ee7a0; border-radius: 2px; }
QMenu { background: #1b1d27; color: #e6e6f0; border: 1px solid #2c2f3d; padding: 4px; }
QMenu::item { padding: 6px 18px; border-radius: 6px; }
QMenu::item:selected { background: #2e3242; }
QMenu::separator { height: 1px; background: #2c2f3d; margin: 4px 8px; }
"""

HELP_HTML = """
<h3 style="color:#8fe3b0;">播放</h3>
<ul>
<li><b>双击歌曲</b>：播放</li>
<li><b>Space</b>：播放 / 暂停</li>
<li><b>← / →</b>：后退 / 前进 5 秒</li>
<li><b>, / .</b>：上一首 / 下一首</li>
<li><b>⏹</b>：停止（底部按钮）</li>
<li><b>↑ / ↓</b>：音量 ±5　<b>Ctrl + ↑ / ↓</b>：选歌　<b>M</b>：静音 / 取消</li>
</ul>
<h3 style="color:#8fe3b0;">歌单与搜索</h3>
<ul>
<li><b>/</b>：聚焦搜索框；输入后回车搜索网易 + QQ</li>
<li>搜索结果 <b>双击</b>：加入当前歌单</li>
<li><b>F</b> 或 <b>♥ 喜欢</b>：喜欢并存入「我的歌单」；再点一次取消喜欢</li>
<li><b>Delete</b>：删除当前选中的歌（歌单视图）</li>
<li><b>右键歌曲</b>：播放 / 喜欢 / 加入其他歌单 / 删除 / 复制</li>
<li><b>右键左侧歌单</b>：新建 / 重命名 / 删除</li>
<li><b>随机</b>：按固定洗牌序列播放</li>
</ul>
<h3 style="color:#8fe3b0;">推荐</h3>
<ul>
<li><b>每日推荐</b>：每天 12:00（中国时间）自动覆盖（网易 + QQ 混合），也可手动刷新</li>
<li><b>推荐歌单</b>：从网易 + QQ 的推荐歌单中选择导入</li>
</ul>
<h3 style="color:#8fe3b0;">界面</h3>
<ul>
<li>右侧歌词：逐字高亮、翻译、真实频谱</li>
<li><b>Y</b>：全屏歌词（Esc / Y 退出），带流光渐变与主题光晕</li>
<li>拖动/点击进度条：跳转到指定位置</li>
<li><b>?</b>：打开本帮助</li>
</ul>
"""


def fmt_time(seconds):
    seconds = int(seconds)
    return f"{seconds // 60}:{seconds % 60:02d}"


class Bridge(QObject):
    search_done = pyqtSignal(list)
    track_ready = pyqtSignal(object, str, list, bytes)
    play_failed = pyqtSignal(str)
    daily_ready = pyqtSignal(list)
    recommend_ready = pyqtSignal(list)
    import_ready = pyqtSignal(list, str)


class LyricsWidget(QWidget):
    def __init__(self):
        super().__init__()
        self.entries = []
        self.position = 0.0
        self.spectrum = []
        self.title = ""
        self.artist = ""
        self.cover = None
        self.theme = QColor(34, 36, 54)
        self.theme_a = QColor(90, 225, 150)
        self.theme_b = QColor(139, 92, 246)
        self.bg = None
        self.bg_key = None
        self.fullscreen = False
        self._scroll = None
        self.setMinimumWidth(340)

    def set_cover(self, data, track=None):
        self.cover = None
        if data:
            pixmap = QPixmap()
            if pixmap.loadFromData(data):
                self.cover = pixmap
        seed = 0
        for ch in self.title + self.artist:
            seed = (seed * 131 + ord(ch)) & 0xFFFFFFFF
        self.theme_a = QColor(90, 225, 150)
        self.theme_b = QColor(139, 92, 246)
        self.theme = QColor(34 + seed % 50, 34 + (seed // 7) % 50, 64 + (seed // 13) % 90)
        if self.cover is not None and not self.cover.isNull():
            image = self.cover.toImage().scaled(24, 24)
            red = green = blue = count = 0
            best = None
            for y in range(image.height()):
                for x in range(image.width()):
                    color = image.pixelColor(x, y)
                    if color.value() < 32:
                        continue
                    red += color.red()
                    green += color.green()
                    blue += color.blue()
                    count += 1
                    if best is None or color.saturation() > best.saturation():
                        best = color
            if count:
                average = QColor(red // count, green // count, blue // count)
                first = best or average
                if first.value() < 120:
                    first = first.lighter(160)
                second = QColor.fromHsv((first.hue() + 70) % 360,
                                        min(255, first.saturation() + 60),
                                        max(190, first.value()))
                self.theme_a = first
                self.theme_b = second
                self.theme = average.darker(220)
        self.bg = None
        self.bg_key = None
        self.update()

    def _square(self, pixmap, size):
        scaled = pixmap.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                               Qt.TransformationMode.SmoothTransformation)
        x = max(0, (scaled.width() - size) // 2)
        y = max(0, (scaled.height() - size) // 2)
        return scaled.copy(x, y, size, size)

    def _build_bg(self, w, h):
        key = (w, h, id(self.cover))
        if self.bg is not None and self.bg_key == key:
            return self.bg
        if self.cover is not None and not self.cover.isNull():
            scaled = self.cover.scaled(w, h, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                                       Qt.TransformationMode.SmoothTransformation)
            x = max(0, (scaled.width() - w) // 2)
            y = max(0, (scaled.height() - h) // 2)
            cropped = scaled.copy(x, y, w, h)
            small = cropped.scaled(max(1, w // 22), max(1, h // 22),
                                   Qt.AspectRatioMode.IgnoreAspectRatio,
                                   Qt.TransformationMode.SmoothTransformation)
            self.bg = small.scaled(w, h, Qt.AspectRatioMode.IgnoreAspectRatio,
                                   Qt.TransformationMode.SmoothTransformation)
        else:
            self.bg = None
        self.bg_key = key
        return self.bg

    def set_lyrics(self, entries, track=None):
        self.entries = entries or []
        self._scroll = None
        if track is not None:
            self.title = track.title
            self.artist = track.artist
        self.update()

    def set_position(self, position):
        self.position = position

    def set_spectrum(self, values):
        self.spectrum = values or []

    def _draw_line(self, painter, entry, y, w, active, distance, scale=1.0):
        text = entry["text"] or "♪"
        font = QFont("Sans Serif")
        if active:
            font.setPixelSize(max(12, int(21 * scale)))
        else:
            shrink = max(0.72, 1.0 - distance * 0.055)
            font.setPixelSize(max(11, int(16 * scale * shrink)))
        font.setBold(active)
        painter.setFont(font)
        if not active:
            alpha = max(40, int(200 - distance * 55))
            painter.setPen(QColor(150, 152, 165, alpha))
            painter.drawText(QRectF(0, y - 18 * scale, w, 36 * scale),
                             int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter), text)
            return

        metrics = QFontMetrics(font)
        tokens = entry.get("tokens") or []
        if not tokens:
            tokens = [{"t": entry["t"], "d": 0, "text": ch} for ch in text]
        total = sum(metrics.horizontalAdvance(tk["text"]) for tk in tokens)
        start_x = (w - total) / 2
        x = start_x
        phase = (self.position * 0.12) % 1.0
        gradient = QLinearGradient(start_x - total * phase, 0,
                                   start_x + total - total * phase, 0)
        gradient.setColorAt(0.0, self.theme_a.lighter(125))
        gradient.setColorAt(0.5, self.theme_b.lighter(125))
        gradient.setColorAt(1.0, self.theme_a.lighter(125))
        sung_pen = QPen(QBrush(gradient), 1)
        for token in tokens:
            start = token["t"]
            duration = token.get("d", 0)
            if self.position < start:
                painter.setPen(QColor(140, 142, 158))
            elif duration and start <= self.position < start + duration:
                painter.setPen(QColor(255, 246, 210))
            else:
                painter.setPen(sung_pen)
            painter.drawText(QRectF(x, y - 18 * scale, 600 * scale, 36 * scale),
                             int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                             token["text"])
            x += metrics.horizontalAdvance(token["text"])

        if entry.get("trans"):
            trans_font = QFont("Sans Serif")
            trans_font.setPixelSize(max(10, int(13 * scale)))
            painter.setFont(trans_font)
            painter.setPen(QColor(150, 152, 170, 200))
            painter.drawText(QRectF(0, y + 18 * scale, w, 22 * scale),
                             int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter),
                             entry["trans"])

    def _draw_spectrum(self, painter, w, h, scale=1.0):
        values = self.spectrum
        if not values or max(values) < 5:
            return
        count = min(64, len(values))
        bar_w = max(2.0, (w - 40 * scale) / count)
        x = 20 * scale
        base = h - 16 * scale
        painter.setPen(Qt.PenStyle.NoPen)
        for i in range(count):
            value = values[int(i * len(values) / count)] / 1000.0
            value = max(0.0, min(1.0, value))
            bar_h = max(1.0, value * 34 * scale)
            t = i / max(1, count - 1)
            painter.setBrush(QColor(int(60 + 160 * t), int(210 - 120 * t), 220))
            painter.drawRect(QRectF(x, base - bar_h, bar_w - 1, bar_h))
            x += bar_w
    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        w, h = self.width(), self.height()
        scale = max(1.0, min(2.8, h / 700.0)) if self.fullscreen else 1.0

        background = self._build_bg(w, h)
        if background is not None:
            painter.drawPixmap(0, 0, background)
            painter.fillRect(0, 0, w, h, QColor(9, 10, 15, 200))
        else:
            gradient = QLinearGradient(0, 0, 0, h)
            gradient.setColorAt(0.0, self.theme)
            gradient.setColorAt(1.0, QColor(12, 13, 19))
            painter.fillRect(0, 0, w, h, gradient)
            painter.fillRect(0, 0, w, h, QColor(9, 10, 15, 120))

        phase = self.position * 0.18
        radius = max(w, h) * 0.55
        for ox, oy, color in (
            (0.5 + 0.32 * math.sin(phase), 0.42 + 0.24 * math.cos(phase * 0.7), self.theme_a),
            (0.5 + 0.30 * math.cos(phase * 0.8 + 1.7), 0.58 + 0.22 * math.sin(phase * 0.6), self.theme_b),
        ):
            glow = QColor(color)
            glow.setAlpha(42)
            clear = QColor(color)
            clear.setAlpha(0)
            radial = QRadialGradient(w * ox, h * oy, radius)
            radial.setColorAt(0.0, glow)
            radial.setColorAt(1.0, clear)
            painter.fillRect(0, 0, w, h, QBrush(radial))

        header_h = 116 * scale
        size = 76 * scale
        cx, cy = 18 * scale, 18 * scale
        if self.cover is not None and not self.cover.isNull():
            thumb = self._square(self.cover, int(size))
            clip = QPainterPath()
            clip.addRoundedRect(QRectF(cx, cy, size, size), 12 * scale, 12 * scale)
            painter.setClipPath(clip)
            painter.drawPixmap(int(cx), int(cy), thumb)
            painter.setClipping(False)
        else:
            placeholder = QLinearGradient(cx, cy, cx + size, cy + size)
            placeholder.setColorAt(0.0, self.theme)
            placeholder.setColorAt(1.0, QColor(24, 26, 38))
            clip = QPainterPath()
            clip.addRoundedRect(QRectF(cx, cy, size, size), 12 * scale, 12 * scale)
            painter.fillPath(clip, placeholder)
            note_font = QFont("Sans Serif")
            note_font.setPixelSize(max(16, int(30 * scale)))
            painter.setFont(note_font)
            painter.setPen(QColor(210, 210, 225, 180))
            painter.drawText(QRectF(cx, cy, size, size), int(Qt.AlignmentFlag.AlignCenter), "♪")

        text_x = cx + size + 16 * scale
        text_w = max(60, w - text_x - 16 * scale)
        title_font = QFont("Sans Serif")
        title_font.setPixelSize(max(12, int(18 * scale)))
        title_font.setBold(True)
        painter.setFont(title_font)
        metrics = QFontMetrics(title_font)
        shown = metrics.elidedText(self.title or "未播放", Qt.TextElideMode.ElideRight, int(text_w))
        painter.setPen(QColor(236, 236, 246))
        painter.drawText(QRectF(text_x, 26 * scale, text_w, 24 * scale),
                         int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), shown)

        artist_font = QFont("Sans Serif")
        artist_font.setPixelSize(max(10, int(13 * scale)))
        painter.setFont(artist_font)
        metrics = QFontMetrics(artist_font)
        shown_artist = metrics.elidedText(self.artist or "", Qt.TextElideMode.ElideRight, int(text_w))
        painter.setPen(QColor(168, 170, 188))
        painter.drawText(QRectF(text_x, 54 * scale, text_w, 20 * scale),
                         int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), shown_artist)

        if not self.entries:
            empty_font = QFont("Sans Serif")
            empty_font.setPixelSize(max(12, int(16 * scale)))
            painter.setFont(empty_font)
            painter.setPen(QColor(140, 142, 160))
            painter.drawText(QRectF(0, header_h, w, h - header_h - 60 * scale),
                             int(Qt.AlignmentFlag.AlignCenter), "暂无歌词")
            self._draw_spectrum(painter, w, h, scale)
            painter.end()
            return

        active = lrc.active_index(self.entries, self.position)
        if active < 0:
            active = 0
        if active + 1 < len(self.entries):
            t0 = self.entries[active]["t"]
            t1 = self.entries[active + 1]["t"]
            frac = 0.0 if t1 <= t0 else max(0.0, min(1.0, (self.position - t0) / (t1 - t0)))
        else:
            frac = 0.0
        target = active + frac
        if self._scroll is None:
            self._scroll = target
        elif abs(target - self._scroll) > 3.0:
            self._scroll = target
        else:
            self._scroll += (target - self._scroll) * 0.22
        scroll = self._scroll
        line_h = 44 * scale
        center_y = header_h + (h - header_h - 70 * scale) * 0.46
        for i, entry in enumerate(self.entries):
            y = center_y - (scroll - i) * line_h
            if y < header_h - 4 * scale or y > h - 86 * scale:
                continue
            distance = abs(y - center_y) / line_h
            self._draw_line(painter, entry, y, w, i == active, distance, scale)

        self._draw_spectrum(painter, w, h, scale)
        painter.end()


class FullLyricsWindow(QWidget):
    def __init__(self, main):
        super().__init__(None)
        self.main = main
        self.setWindowTitle("TMPlayer · 歌词")
        self.setStyleSheet("background:#000;")
        self.lyrics = LyricsWidget()
        self.lyrics.fullscreen = True
        self.lyrics.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.lyrics, 1)
        hint = QLabel("Esc / Y 退出 · Space 暂停 · ←/→ 快进 · ↑/↓ 音量 · M 静音")
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hint.setStyleSheet("color:#8c90a5; background:#0b0c12; padding:6px;")
        layout.addWidget(hint)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Escape, Qt.Key.Key_Y):
            self.close()
            return
        super().keyPressEvent(event)

    def closeEvent(self, event):
        self.main.full_window = None
        self.main.full_lyrics = None
        super().closeEvent(event)


class TrackDelegate(QStyledItemDelegate):
    def paint(self, painter, option, index):
        track = index.data(Qt.ItemDataRole.UserRole)
        if track is None:
            super().paint(painter, option, index)
            return
        rect = option.rect
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if option.state & QStyle.StateFlag.State_Selected:
            painter.fillRect(rect, QColor(44, 49, 72))
        else:
            painter.fillRect(rect, QColor(20, 22, 31))

        title_font = QFont("Sans Serif")
        title_font.setPixelSize(15)
        title_font.setBold(True)
        title_metrics = QFontMetrics(title_font)

        tag = "网易" if track.platform == "netease" else "QQ"
        tag_color = QColor(240, 120, 145) if track.platform == "netease" else QColor(110, 220, 160)
        if track.vip:
            tag += " VIP"
            tag_color = QColor(250, 200, 90)
        tag_font = QFont("Sans Serif")
        tag_font.setPixelSize(11)
        tag_font.setBold(True)
        tag_width = QFontMetrics(tag_font).horizontalAdvance(tag) + 10

        painter.setFont(title_font)
        painter.setPen(QColor(234, 234, 244))
        title = title_metrics.elidedText(track.title, Qt.TextElideMode.ElideRight,
                                         max(40, rect.width() - 24 - tag_width))
        painter.drawText(QRectF(rect.x() + 12, rect.y() + 8, rect.width() - 24 - tag_width, 22),
                         int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), title)

        painter.setFont(tag_font)
        painter.setPen(tag_color)
        painter.drawText(QRectF(rect.right() - tag_width - 10, rect.y() + 8, tag_width, 22),
                         int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter), tag)

        sub_font = QFont("Sans Serif")
        sub_font.setPixelSize(12)
        painter.setFont(sub_font)
        painter.setPen(QColor(140, 143, 162))
        subtitle = track.artist or "未知歌手"
        if track.album:
            subtitle += f"  ·  {track.album}"
        subtitle = QFontMetrics(sub_font).elidedText(subtitle, Qt.TextElideMode.ElideRight,
                                                     max(40, rect.width() - 24))
        painter.drawText(QRectF(rect.x() + 12, rect.y() + 28, rect.width() - 24, 18),
                         int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), subtitle)
        painter.restore()

    def sizeHint(self, option, index):
        return QSize(200, 54)


class SeekSlider(QSlider):
    seekRequested = pyqtSignal(float)

    def __init__(self, orientation, parent=None):
        super().__init__(orientation, parent)
        self.dragging = False
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def _value_at(self, x):
        width = max(1, self.width())
        pos = max(0, min(width, int(x)))
        return QStyle.sliderValueFromPosition(self.minimum(), self.maximum(), pos, width)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.dragging = True
            self.setValue(self._value_at(event.position().x()))
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.dragging:
            self.setValue(self._value_at(event.position().x()))
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self.dragging and event.button() == Qt.MouseButton.LeftButton:
            self.dragging = False
            self.seekRequested.emit(float(self.value()))
            event.accept()
            return
        super().mouseReleaseEvent(event)


class MainWindow(QMainWindow):
    qq_refreshed = pyqtSignal(object, bool)
    ne_refreshed = pyqtSignal(object, bool)
    browser_ready = pyqtSignal(object)

    def __init__(self):
        super().__init__()
        self.setWindowTitle("tmplayer")
        self.resize(1120, 700)
        self.setStyleSheet(QSS)

        self.bridge = Bridge()
        self.bridge.search_done.connect(self.on_search_done)
        self.bridge.track_ready.connect(self.on_track_ready)
        self.bridge.play_failed.connect(self.on_play_failed)
        self.bridge.daily_ready.connect(self.on_daily_ready)
        self.bridge.recommend_ready.connect(self.on_recommend_ready)
        self.bridge.import_ready.connect(self.on_import_ready)

        self.player = MpvPlayer() if find_binary("mpv") else FFplayPlayer()
        self.spectrum = Spectrum()
        self.spectrum_started = False
        self.now = None
        self.current_playlist = None
        self.mode = "library"
        self.current_tracks = []
        self.cover_cache = {}
        self.shuffle = False
        self.shuffle_order = []
        self.shuffle_pos = -1
        self.loading = False
        self.was_active = False
        self.closing = False
        self.daily_loading = False
        self.recommend_loading = False
        self.liked_keys = set()
        self._last_volume = 100
        self.full_window = None
        self.full_lyrics = None
        self.ne = sources.Netease()
        self.qq = sources.QQ()
        self.qq_refreshed.connect(self.on_qq_refreshed)
        self.ne_refreshed.connect(self.on_ne_refreshed)
        self.browser_ready.connect(self.on_browser_ready)

        self._build_ui()
        self._load_playlists()
        self.refresh_liked()
        self.update_like_button()
        saved_volume = config.read_text(config.VOLUME_FILE, "100")
        try:
            volume = max(0, min(100, int(saved_volume)))
        except ValueError:
            volume = 100
        self.volume_slider.setValue(volume)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(50)
        self.daily_timer = QTimer(self)
        self.daily_timer.setSingleShot(True)
        self.daily_timer.timeout.connect(self.on_daily_alarm)
        self.schedule_daily_alarm()
        QApplication.instance().installEventFilter(self)
        self.table.setFocus()
        QTimer.singleShot(1500, self.maybe_daily)
        self.qq_timer = QTimer(self)
        self.qq_timer.timeout.connect(self.refresh_qq_key)
        self.qq_timer.start(6 * 3600 * 1000)
        QTimer.singleShot(1800, self.refresh_qq_key)
        self.ne_timer = QTimer(self)
        self.ne_timer.timeout.connect(self.refresh_ne_key)
        self.ne_timer.start(24 * 3600 * 1000)
        QTimer.singleShot(2200, self.refresh_ne_key)
        QTimer.singleShot(3000, lambda: self.import_browser(auto=True))

    def _build_ui(self):
        central = QWidget()
        outer = QVBoxLayout(central)
        outer.setContentsMargins(12, 12, 12, 12)
        outer.setSpacing(10)

        top = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索网易云 + QQ 音乐，回车搜索…")
        self.search.returnPressed.connect(self.start_search)
        search_btn = QPushButton("搜索")
        search_btn.clicked.connect(self.start_search)
        add_btn = QPushButton("加入歌单")
        add_btn.clicked.connect(self.add_selected)
        daily_btn = QPushButton("每日推荐")
        daily_btn.clicked.connect(self.load_daily)
        rec_btn = QPushButton("推荐歌单")
        rec_btn.clicked.connect(self.load_recommend_playlists)
        self.login_label = QLabel(self.login_text())
        self.login_label.setStyleSheet("color:#8fe3b0;")
        browser_btn = QPushButton("浏览器导入")
        browser_btn.setToolTip("自动读取 Chrome/Edge/Firefox 已登录的 VIP 账号")
        browser_btn.clicked.connect(self.import_browser)
        login_btn = QPushButton("登录")
        login_btn.clicked.connect(self.show_login_dialog)
        top.addWidget(self.search, 1)
        top.addWidget(search_btn)
        top.addWidget(add_btn)
        top.addWidget(daily_btn)
        top.addWidget(rec_btn)
        top.addWidget(browser_btn)
        top.addWidget(login_btn)
        top.addWidget(self.login_label)
        outer.addLayout(top)

        filter_row = QHBoxLayout()
        filter_row.addWidget(QLabel("筛选"))
        self.filter_edit = QLineEdit()
        self.filter_edit.setPlaceholderText("在当前歌单内筛选歌名 / 歌手 / 专辑…")
        self.filter_edit.textChanged.connect(self.on_filter_changed)
        clear_filter = QPushButton("清除")
        clear_filter.clicked.connect(self.filter_edit.clear)
        filter_row.addWidget(self.filter_edit, 1)
        filter_row.addWidget(clear_filter)
        outer.addLayout(filter_row)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        self.playlist_list = QListWidget()
        self.playlist_list.setMaximumWidth(180)
        self.playlist_list.currentItemChanged.connect(self.on_playlist_changed)
        self.playlist_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.playlist_list.customContextMenuRequested.connect(self.show_playlist_menu)
        splitter.addWidget(self.playlist_list)

        self.table = QTableWidget()
        self.table.setColumnCount(1)
        self.table.setHorizontalHeaderLabels(["歌曲"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(54)
        self.table.setShowGrid(False)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setItemDelegate(TrackDelegate(self.table))
        self.table.cellDoubleClicked.connect(self.on_double_click)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self.show_context_menu)
        splitter.addWidget(self.table)

        self.lyrics = LyricsWidget()
        splitter.addWidget(self.lyrics)
        splitter.setSizes([170, 520, 430])
        outer.addWidget(splitter, 1)

        bottom = QHBoxLayout()
        self.now_label = QLabel("未播放")
        self.now_label.setMinimumWidth(220)
        self.slider = SeekSlider(Qt.Orientation.Horizontal)
        self.slider.seekRequested.connect(self.seek_to)
        self.time_label = QLabel("0:00 / 0:00")
        prev_btn = QPushButton("⏮")
        prev_btn.setToolTip("上一首 (,)")
        prev_btn.clicked.connect(self.prev_track)
        rew_btn = QPushButton("⏪")
        rew_btn.setToolTip("后退 5 秒 (←)")
        rew_btn.clicked.connect(lambda: self.seek_rel(-5))
        self.play_btn = QPushButton("▶")
        self.play_btn.setToolTip("播放 / 暂停 (Space)")
        self.play_btn.clicked.connect(self.toggle_play)
        ff_btn = QPushButton("⏩")
        ff_btn.setToolTip("前进 5 秒 (→)")
        ff_btn.clicked.connect(lambda: self.seek_rel(5))
        next_btn = QPushButton("⏭")
        next_btn.setToolTip("下一首 (.)")
        next_btn.clicked.connect(self.next_track)
        stop_btn = QPushButton("⏹")
        stop_btn.clicked.connect(self.stop_playback)
        self.shuffle_btn = QPushButton("随机")
        self.shuffle_btn.setCheckable(True)
        self.shuffle_btn.toggled.connect(self.on_shuffle_toggled)
        self.like_btn = QPushButton("♥ 喜欢")
        self.like_btn.setToolTip("喜欢并存入 我的歌单 (F)")
        self.like_btn.clicked.connect(self.like_current)
        self.status = QLabel("就绪")
        self.status.setStyleSheet("color:#8c90a5;")

        bottom.addWidget(self.now_label)
        bottom.addWidget(prev_btn)
        bottom.addWidget(rew_btn)
        bottom.addWidget(self.play_btn)
        bottom.addWidget(ff_btn)
        bottom.addWidget(next_btn)
        bottom.addWidget(stop_btn)
        bottom.addWidget(self.shuffle_btn)
        bottom.addWidget(self.like_btn)
        bottom.addWidget(self.slider, 1)
        bottom.addWidget(self.time_label)
        volume_label = QLabel("音量")
        self.volume_slider = QSlider(Qt.Orientation.Horizontal)
        self.volume_slider.setRange(0, 100)
        self.volume_slider.setValue(100)
        self.volume_slider.setFixedWidth(90)
        self.volume_slider.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.volume_slider.setToolTip("音量（↑/↓ 调节，Ctrl+↑/↓ 选歌，M 静音）")
        self.volume_slider.valueChanged.connect(self.on_volume_changed)
        self.volume_slider.sliderReleased.connect(self.save_volume)
        bottom.addWidget(volume_label)
        bottom.addWidget(self.volume_slider)
        bottom.addWidget(self.status, 1)
        self.help_btn = QPushButton("帮助")
        self.help_btn.setToolTip("使用说明 (?)")
        self.help_btn.clicked.connect(self.show_help)
        bottom.addWidget(self.help_btn)
        full_btn = QPushButton("全屏歌词")
        full_btn.setToolTip("全屏歌词 (Y)")
        full_btn.clicked.connect(self.toggle_fullscreen_lyrics)
        bottom.addWidget(full_btn)
        outer.addLayout(bottom)

        self.setCentralWidget(central)

    def _load_playlists(self):
        names = store.names()
        self.playlist_list.blockSignals(True)
        self.playlist_list.clear()
        for name in names:
            self.playlist_list.addItem(QListWidgetItem(name))
        self.playlist_list.blockSignals(False)
        if not names:
            return
        sizes = {name: len(store.tracks(name)) for name in names}
        nonempty = [name for name in names if sizes[name]]
        target = max(nonempty, key=lambda n: sizes[n]) if nonempty else names[0]
        self.playlist_list.setCurrentRow(names.index(target))

    def on_playlist_changed(self, current, previous):
        if current is not None:
            self.load_playlist(current.text())

    def load_playlist(self, name):
        self.current_playlist = name
        self.current_tracks = store.tracks(name)
        self.mode = "library"
        self.filter_edit.blockSignals(True)
        self.filter_edit.clear()
        self.filter_edit.blockSignals(False)
        if self.shuffle:
            self.shuffle_order = []
            self.shuffle_pos = -1
        self.apply_filter()
        if self.shuffle and not self.shuffle_order:
            self.build_shuffle_order()
        self.status.setText(f"歌单 {name} · {len(self.current_tracks)} 首")

    def apply_filter(self):
        if self.mode != "library":
            return
        pattern = self.filter_edit.text().strip().lower()
        if pattern:
            tracks = [
                track for track in self.current_tracks
                if pattern in (track.title or "").lower()
                or pattern in (track.artist or "").lower()
                or pattern in (track.album or "").lower()
            ]
        else:
            tracks = list(self.current_tracks)
        self.fill_table(tracks, "library")

    def on_filter_changed(self, text):
        if self.mode != "library":
            return
        self.apply_filter()
        pattern = text.strip()
        if pattern:
            self.status.setText(
                f"筛选「{pattern}」：{self.table.rowCount()} / {len(self.current_tracks)} 首"
            )
        elif self.current_playlist:
            self.status.setText(f"歌单 {self.current_playlist} · {len(self.current_tracks)} 首")

    def reload_current(self):
        if not self.current_playlist:
            return
        self.current_tracks = store.tracks(self.current_playlist)
        self.apply_filter()
        if self.shuffle and not self.shuffle_order:
            self.build_shuffle_order()

    def fill_table(self, tracks, mode):
        self.mode = mode
        self.table.setRowCount(0)
        for i, track in enumerate(tracks):
            self.table.insertRow(i)
            item = QTableWidgetItem(track.title)
            item.setData(Qt.ItemDataRole.UserRole, track)
            self.table.setItem(i, 0, item)
            self.table.setRowHeight(i, 54)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.filter_edit.setEnabled(mode == "library")

    def start_search(self):
        query = self.search.text().strip()
        if not query:
            return
        self.status.setText(f"搜索「{query}」…")
        bridge = self.bridge

        def work():
            results = []
            for platform in ("netease", "qq"):
                try:
                    results.extend(sources.make(platform).search(query, limit=20))
                except Exception:
                    pass
            bridge.search_done.emit(results)

        threading.Thread(target=work, daemon=True).start()

    def on_search_done(self, results):
        self.fill_table(results, "search")
        self.status.setText(f"找到 {len(results)} 条，双击加入当前歌单")
        self.table.setFocus()

    def login_text(self):
        ne = ("网易✓" if self.ne.logged_in and self.ne.key_ok is not False
              else ("网易!" if self.ne.logged_in else "网易✗"))
        qq = ("QQ✓" if self.qq.logged_in and self.qq.key_ok is not False
              else ("QQ!" if self.qq.logged_in else "QQ✗"))
        return f"{ne}  {qq}"

    def update_login_label(self):
        self.login_label.setText(self.login_text())
        expired = ((self.ne.logged_in and self.ne.key_ok is False) or
                   (self.qq.logged_in and self.qq.key_ok is False))
        self.login_label.setStyleSheet("color:#e0b050;" if expired else "color:#8fe3b0;")

    def refresh_qq_key(self):
        if self.closing or not self.qq.logged_in:
            return
        qq = self.qq

        def work():
            ok = qq.ensure_fresh()
            try:
                self.qq_refreshed.emit(qq, bool(ok))
            except RuntimeError:
                pass

        threading.Thread(target=work, daemon=True).start()

    def on_qq_refreshed(self, qq, ok):
        if self.closing or qq is not self.qq:
            return
        self.qq.key_ok = ok
        self.update_login_label()
        if not ok:
            self.status.setText("QQ 登录已过期，请重新登录")

    def refresh_ne_key(self):
        if self.closing or not self.ne.logged_in:
            return
        ne = self.ne

        def work():
            ok = ne.ensure_fresh()
            try:
                self.ne_refreshed.emit(ne, bool(ok))
            except RuntimeError:
                pass

        threading.Thread(target=work, daemon=True).start()

    def on_ne_refreshed(self, ne, ok):
        if self.closing or ne is not self.ne:
            return
        self.ne.key_ok = ok
        self.update_login_label()
        if not ok:
            self.status.setText("网易登录已过期，请重新登录")

    def import_browser(self, auto=False):
        if self.closing:
            return
        if not auto:
            self.status.setText("正在扫描浏览器登录态…")

        def work():
            try:
                import browser_import
                result = browser_import.import_best()
            except Exception as exc:
                result = {"error": repr(exc), "changed": False, "qq": None, "netease": None}
            result["auto"] = auto
            try:
                self.browser_ready.emit(result)
            except RuntimeError:
                pass

        threading.Thread(target=work, daemon=True).start()

    def on_browser_ready(self, result):
        if self.closing:
            return
        if result.get("changed"):
            self.ne = sources.Netease()
            self.qq = sources.QQ()
            self.update_login_label()
            parts = []
            for key, label in (("qq", "QQ"), ("netease", "网易")):
                item = result.get(key)
                if item:
                    if item.get("saved"):
                        parts.append(f"{label}: {item['nick']}{' VIP' if item['vip'] else ''}（{item['browser']}）")
                    else:
                        parts.append(f"{label}: 浏览器账号 {item['nick']} 未切换（保留当前）")
            if not result.get("netease") and self.ne.logged_in:
                try:
                    info = self.ne.vip_info()
                except Exception:
                    info = {}
                nick = info.get("nick") or "当前账号"
                parts.append(f"网易: {nick}{' VIP' if info.get('vip') else ''}（保留）")
            self.status.setText("浏览器导入：" + "；".join(parts) if parts else "浏览器登录态已更新")
            return
        if result.get("auto"):
            return
        if result.get("error"):
            self.status.setText("浏览器导入失败：" + result["error"])
        else:
            self.status.setText("浏览器里没找到可用的 VIP 登录")

    def show_login_dialog(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("登录")
        dialog.resize(640, 460)
        dialog.setStyleSheet(QSS)
        layout = QVBoxLayout(dialog)
        title = QLabel("登录（从浏览器复制 Cookie）")
        title.setStyleSheet("font-size: 17px; font-weight: bold; color: #eaeaf4;")
        layout.addWidget(title)
        info = QLabel(
            "网易云：登录 music.163.com → F12 → Application/存储 → Cookies → "
            "https://music.163.com → 复制 MUSIC_U\n"
            "QQ 音乐：登录 y.qq.com → F12 → Network → 任意请求 → Request Headers → 复制整行 Cookie"
        )
        info.setWordWrap(True)
        info.setStyleSheet("color: #9aa0b5;")
        layout.addWidget(info)

        layout.addWidget(QLabel("网易云 MUSIC_U"))
        ne_edit = QLineEdit()
        ne_edit.setPlaceholderText("粘贴 MUSIC_U 的值")
        layout.addWidget(ne_edit)
        ne_btn = QPushButton("保存网易")
        ne_status = QLabel("")
        ne_status.setWordWrap(True)
        ne_status.setStyleSheet("color:#8fe3b0;")
        layout.addWidget(ne_btn)
        layout.addWidget(ne_status)

        layout.addWidget(QLabel("QQ 音乐 整行 Cookie"))
        qq_edit = QLineEdit()
        qq_edit.setPlaceholderText("uin=...; qqmusic_key=...; qm_keyst=...")
        layout.addWidget(qq_edit)
        qq_btn = QPushButton("保存 QQ")
        qq_status = QLabel("")
        qq_status.setWordWrap(True)
        qq_status.setStyleSheet("color:#8fe3b0;")
        layout.addWidget(qq_btn)
        layout.addWidget(qq_status)

        close_btn = QPushButton("关闭")
        close_btn.clicked.connect(dialog.accept)
        layout.addWidget(close_btn, alignment=Qt.AlignmentFlag.AlignRight)

        def save_ne():
            value = ne_edit.text().strip()
            ne_status.setText(self.save_netease_cookie(value) if value else "请粘贴 MUSIC_U")

        def save_qq():
            line = qq_edit.text().strip()
            qq_status.setText(self.save_qq_cookie(line) if line else "请粘贴 Cookie")

        ne_btn.clicked.connect(save_ne)
        qq_btn.clicked.connect(save_qq)
        dialog.exec()

    def save_netease_cookie(self, music_u):
        if music_u.lower().startswith("music_u="):
            music_u = music_u.split("=", 1)[1]
        cookies = config.load_cookies()
        cookies.setdefault("netease", {})["MUSIC_U"] = music_u
        config.save_json(config.COOKIES_FILE, cookies)
        try:
            os.chmod(config.COOKIES_FILE, 0o600)
        except OSError:
            pass
        self.ne = sources.Netease()
        QTimer.singleShot(0, self.refresh_ne_key)
        who = ""
        try:
            data = self.ne._get("/api/nuser/account/get", {})
            profile = data.get("profile") or {}
            account = data.get("account") or {}
            who = profile.get("nickname") or (f"uid {account['id']}" if account.get("id") else "")
        except Exception:
            pass
        self.update_login_label()
        return f"网易登录成功：{who}" if who else "已保存 MUSIC_U，但账号校验未通过"

    def save_qq_cookie(self, line):
        if line.lower().startswith("cookie:"):
            line = line.split(":", 1)[1]
        block = {}
        for part in line.split(";"):
            if "=" in part:
                key, value = part.split("=", 1)
                block[key.strip()] = value.strip()
        if not (block.get("qqmusic_key") or block.get("qm_keyst")):
            return "没找到 qqmusic_key / qm_keyst，请粘贴整行 Cookie"
        cookies = config.load_cookies()
        cookies.setdefault("qq", {}).update(block)
        config.save_json(config.COOKIES_FILE, cookies)
        try:
            os.chmod(config.COOKIES_FILE, 0o600)
        except OSError:
            pass
        self.qq = sources.QQ()
        self.update_login_label()
        QTimer.singleShot(0, self.refresh_qq_key)
        return "QQ cookie 已保存" if self.qq.logged_in else "已保存，但未识别为登录状态"

    def maybe_daily(self):
        if self.closing or os.environ.get("TMPLAYER_SELFTEST") or os.environ.get("TMPLAYER_SELFTEST_PLAY"):
            return
        now = china_now()
        if now.hour < 12:
            return
        today = now.strftime("%Y-%m-%d")
        marker = config.read_text(config.DAILY_MARKER)
        if "每日推荐" in store.names() and marker == today:
            return
        self.load_daily()

    def schedule_daily_alarm(self):
        now = china_now()
        target = now.replace(hour=12, minute=0, second=0, microsecond=0)
        if now >= target:
            target += timedelta(days=1)
        delay = max(1000, int((target - now).total_seconds() * 1000))
        self.daily_timer.start(delay)

    def on_daily_alarm(self):
        if not self.closing:
            self.load_daily()
        self.schedule_daily_alarm()

    def load_daily(self):
        if self.daily_loading or self.closing:
            return
        self.daily_loading = True
        self.status.setText("获取每日推荐…")
        bridge = self.bridge

        def work():
            netease = []
            qq = []
            try:
                netease = sources.make("netease").daily_songs()
            except Exception:
                pass
            try:
                qq = sources.make("qq").daily_songs(limit=15)
            except Exception:
                pass
            tracks = []
            for i in range(max(len(netease), len(qq))):
                if i < len(netease):
                    tracks.append(netease[i])
                if i < len(qq):
                    tracks.append(qq[i])
            bridge.daily_ready.emit(tracks)

        threading.Thread(target=work, daemon=True).start()

    def on_daily_ready(self, tracks):
        self.daily_loading = False
        if self.closing:
            return
        if not tracks:
            self.status.setText("每日推荐为空（可能未登录或接口变动）")
            return
        name = "每日推荐"
        store.replace(name, tracks)
        config.write_text(config.DAILY_MARKER, china_now().strftime("%Y-%m-%d"))
        self.current_playlist = name
        self.refresh_playlists()
        self.load_playlist(name)
        netease_count = sum(1 for track in tracks if track.platform == "netease")
        qq_count = len(tracks) - netease_count
        self.status.setText(
            f"每日推荐已更新（中国时间 {china_now():%m-%d %H:%M}）· "
            f"{len(tracks)} 首（网易 {netease_count} + QQ {qq_count}）"
        )

    def load_recommend_playlists(self):
        if self.recommend_loading or self.closing:
            return
        self.recommend_loading = True
        self.status.setText("获取推荐歌单…")
        bridge = self.bridge

        def work():
            playlists = []
            try:
                playlists.extend(sources.make("netease").recommend_playlists()[:10])
            except Exception:
                pass
            qq_playlists = []
            try:
                qq_playlists = sources.make("qq").recommend_playlists()
            except Exception:
                pass
            if qq_playlists:
                def fill_count(item):
                    try:
                        item["count"] = len(
                            sources.make("qq").playlist_tracks(item["id"], timeout=5)
                        )
                    except Exception:
                        item["count"] = 0

                workers = [
                    threading.Thread(target=fill_count, args=(item,), daemon=True)
                    for item in qq_playlists
                ]
                for worker in workers:
                    worker.start()
                deadline = time.time() + 7
                for worker in workers:
                    worker.join(max(0.0, deadline - time.time()))
            playlists.extend(qq_playlists)
            bridge.recommend_ready.emit(playlists)

        threading.Thread(target=work, daemon=True).start()

    def on_recommend_ready(self, playlists):
        self.recommend_loading = False
        if self.closing:
            return
        if not playlists:
            self.status.setText("没拿到推荐歌单（可能未登录或接口变动）")
            return
        labels = []
        for playlist in playlists:
            tag = "QQ" if playlist.get("platform") == "qq" else "网易"
            count = playlist.get("count") or 0
            suffix = f"（{count} 首）" if count else ""
            labels.append(f"[{tag}] {playlist['name']}{suffix}")
        choice, ok = QInputDialog.getItem(self, "推荐歌单", "选择要导入的歌单:", labels, 0, False)
        if not ok or not choice:
            return
        index = labels.index(choice)
        playlist = playlists[index]
        platform = playlist.get("platform", "netease")
        self.status.setText(f"导入「{playlist['name']}」…")
        bridge = self.bridge

        def work():
            source = sources.make(platform)
            try:
                tracks = source.playlist_tracks(playlist["id"])
            except Exception:
                tracks = []
            name = f"QQ推荐·{playlist['name']}" if platform == "qq" else f"推荐·{playlist['name']}"
            bridge.import_ready.emit(tracks, name)

        threading.Thread(target=work, daemon=True).start()

    def on_import_ready(self, tracks, name):
        if self.closing:
            return
        if not tracks:
            self.status.setText("歌单为空或读取失败")
            return
        store.replace(name, tracks)
        self.current_playlist = name
        self.refresh_playlists()
        self.load_playlist(name)
        self.status.setText(f"已导入 {name}：{len(tracks)} 首")

    def add_selected(self):
        row = self.table.currentRow()
        if row < 0 or not self.current_playlist:
            return
        track = self.table.item(row, 0).data(Qt.ItemDataRole.UserRole)
        if track is None:
            return
        if store.add(self.current_playlist, track):
            self.status.setText(f"已加入 {self.current_playlist}: {track.title}")
            if self.mode == "library":
                self.reload_current()
        else:
            self.status.setText("已在歌单中")

    def refresh_liked(self):
        store.create("我的歌单")
        self.liked_keys = {track.key for track in store.tracks("我的歌单")}

    def update_like_button(self):
        liked = self.now is not None and self.now.key in self.liked_keys
        self.like_btn.setText("♥ 已喜欢" if liked else "♥ 喜欢")
        self.like_btn.setToolTip(
            "已在我的歌单，再点一次取消喜欢 (F)" if liked else "喜欢并存入 我的歌单 (F)"
        )

    def toggle_like(self, track):
        if track is None:
            self.status.setText("没有可操作的歌曲")
            return
        store.create("我的歌单")
        tracks = store.tracks("我的歌单")
        index = next((i for i, item in enumerate(tracks) if item.key == track.key), None)
        if index is not None:
            store.remove("我的歌单", index)
            self.status.setText(f"已取消喜欢：{track.title}")
        else:
            store.add("我的歌单", track)
            self.status.setText(f"已喜欢：{track.title} → 我的歌单")
        self.refresh_liked()
        self.update_like_button()
        self.refresh_playlists()
        if self.current_playlist == "我的歌单":
            self.reload_current()

    def like_current(self):
        track = None
        if self.table.hasFocus() and self.table.currentRow() >= 0:
            item = self.table.item(self.table.currentRow(), 0)
            if item is not None:
                track = item.data(Qt.ItemDataRole.UserRole)
        if track is None:
            track = self.now
        self.toggle_like(track)

    def refresh_playlists(self):
        names = store.names()
        current = self.current_playlist
        self.playlist_list.blockSignals(True)
        self.playlist_list.clear()
        for name in names:
            self.playlist_list.addItem(QListWidgetItem(name))
        if current in names:
            self.playlist_list.setCurrentRow(names.index(current))
        self.playlist_list.blockSignals(False)

    def add_track_to(self, name, track):
        if not name:
            return
        if store.add(name, track):
            if name == self.current_playlist:
                self.reload_current()
            self.refresh_playlists()
            self.status.setText(f"已加入 {name}: {track.title}")
        else:
            self.status.setText(f"已在 {name} 中")
        self.refresh_liked()
        self.update_like_button()

    def new_playlist_dialog(self, track=None):
        name, ok = QInputDialog.getText(self, "新建歌单", "歌单名称:")
        name = name.strip()
        if not ok or not name:
            return
        store.create(name)
        if track is not None:
            store.add(name, track)
            self.status.setText(f"已新建「{name}」并加入 {track.title}")
            self.refresh_playlists()
        else:
            self.current_playlist = name
            self.refresh_playlists()
            self.load_playlist(name)
            self.status.setText(f"已新建「{name}」")

    def show_playlist_menu(self, pos):
        item = self.playlist_list.itemAt(pos)
        if item is not None:
            self.playlist_list.setCurrentItem(item)
        menu = QMenu(self)
        menu.addAction("新建歌单…", lambda: self.new_playlist_dialog(None))
        if item is not None:
            name = item.text()
            menu.addSeparator()
            menu.addAction("重命名歌单…", lambda: self.rename_playlist_dialog(name))
            menu.addAction("删除歌单", lambda: self.delete_playlist_dialog(name))
            if self.now is not None:
                menu.addSeparator()
                menu.addAction("把当前歌曲加入此歌单", lambda: self.add_track_to(name, self.now))
        menu.exec(self.playlist_list.viewport().mapToGlobal(pos))

    def rename_playlist_dialog(self, old):
        new, ok = QInputDialog.getText(self, "重命名歌单", "新名称:", text=old)
        new = new.strip()
        if not ok or not new or new == old:
            return
        if new in store.names():
            QMessageBox.warning(self, "重命名歌单", f"已存在歌单「{new}」")
            return
        if store.rename(old, new):
            if self.current_playlist == old:
                self.current_playlist = new
            self.refresh_playlists()
            self.status.setText(f"已重命名「{old}」为「{new}」")

    def delete_playlist_dialog(self, name):
        answer = QMessageBox.question(
            self, "删除歌单",
            f"删除歌单「{name}」？\n（只删除本地歌单，不会删除平台上的歌）",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        was_current = name == self.current_playlist
        store.delete(name)
        if was_current:
            store.create("我的歌单")
            names = store.names()
            sizes = {item: len(store.tracks(item)) for item in names}
            nonempty = [item for item in names if sizes[item]]
            target = max(nonempty, key=lambda item: sizes[item]) if nonempty else names[0]
            self.current_playlist = target
            self.refresh_playlists()
            self.load_playlist(target)
        else:
            self.refresh_playlists()
        self.status.setText(f"已删除歌单「{name}」")

    def delete_row(self, row, track):
        if not self.current_playlist:
            return
        answer = QMessageBox.question(
            self, "从歌单删除",
            f"从「{self.current_playlist}」移除：\n{track.title} - {track.artist}",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        tracks = store.tracks(self.current_playlist)
        index = next((i for i, item in enumerate(tracks) if item.key == track.key), None)
        if index is None:
            self.status.setText("该歌曲已不在歌单中")
            return
        if store.remove(self.current_playlist, index):
            self.reload_current()
            self.refresh_liked()
            self.update_like_button()
            self.status.setText(f"已移除 {track.title}")

    def show_context_menu(self, pos):
        row = self.table.rowAt(pos.y())
        if row < 0:
            return
        self.table.setCurrentCell(row, 0)
        item = self.table.item(row, 0)
        if item is None:
            return
        track = item.data(Qt.ItemDataRole.UserRole)
        if track is None:
            return

        menu = QMenu(self)
        menu.addAction("播放", lambda: self.play_track(track))
        liked = track.key in self.liked_keys
        menu.addAction(
            "♥ 取消喜欢（从 我的歌单 移除）" if liked else "♥ 喜欢（存入 我的歌单）",
            lambda: self.toggle_like(track),
        )
        menu.addSeparator()
        if self.current_playlist:
            menu.addAction("加入当前歌单", lambda: self.add_track_to(self.current_playlist, track))
        other = menu.addMenu("加入其他歌单")
        names = store.names()
        if names:
            for name in names:
                other.addAction(name, lambda n=name: self.add_track_to(n, track))
            other.addSeparator()
        other.addAction("新建歌单…", lambda: self.new_playlist_dialog(track))
        if self.mode == "library" and self.current_playlist:
            menu.addSeparator()
            menu.addAction("从当前歌单删除", lambda: self.delete_row(row, track))
        menu.addSeparator()
        menu.addAction(
            "复制 歌名 - 歌手",
            lambda: QApplication.clipboard().setText(f"{track.title} - {track.artist}"),
        )
        menu.exec(self.table.viewport().mapToGlobal(pos))

    def on_double_click(self, row, column):
        track = self.table.item(row, 0).data(Qt.ItemDataRole.UserRole)
        if track is None:
            return
        if self.mode == "search":
            self.add_selected()
        else:
            self.sync_shuffle_row(row)
            self.play_track(track)

    def play_track(self, track):
        if self.closing:
            return
        self.loading = True
        self.was_active = False
        self.status.setText(f"解析 {track.title} …")
        bridge = self.bridge
        cached_cover = self.cover_cache.get(track.key, b"")

        def work():
            source = sources.make(track.platform)
            try:
                url = source.resolve(track)
            except Exception:
                url = None
            if not url:
                message = getattr(source, "last_error", "") or "取流失败：VIP/无版权或需登录"
                bridge.play_failed.emit(message)
                return
            try:
                data = source.lyrics(track)
            except Exception:
                data = {}
            entries = lrc.parse(data.get("lrc", ""), data.get("trans", ""), data.get("yrc", ""))
            cover = cached_cover
            if not cover:
                try:
                    cover_url = track.cover or source.cover(track)
                    if cover_url:
                        response = requests.get(cover_url, timeout=10)
                        if response.ok:
                            cover = response.content
                except Exception:
                    cover = b""
            bridge.track_ready.emit(track, url, entries, cover)

        threading.Thread(target=work, daemon=True).start()

    def on_track_ready(self, track, url, entries, cover):
        if self.closing:
            return
        if not self.player.play(url, track):
            self.loading = False
            self.status.setText(self.player.error or "播放失败")
            return
        self.now = track
        self.loading = False
        self.was_active = True
        self.update_like_button()
        self.lyrics.set_lyrics(entries, track)
        if cover:
            self.cover_cache[track.key] = cover
        self.lyrics.set_cover(cover, track)
        self.now_label.setText(f"{track.title} — {track.artist}")
        if not self.spectrum_started:
            self.spectrum.start()
            self.spectrum_started = True
        self.status.setText("播放中")
        self.lyrics.update()

    def on_play_failed(self, message):
        self.loading = False
        self.status.setText(message)

    def toggle_play(self):
        if self.player.active():
            self.player.toggle_pause()
            return
        row = self.table.currentRow()
        if row >= 0 and self.mode == "library":
            track = self.table.item(row, 0).data(Qt.ItemDataRole.UserRole)
            if track is not None:
                self.sync_shuffle_row(row)
                self.play_track(track)
                return
        if self.now is not None:
            self.play_track(self.now)

    def stop_playback(self):
        self.player.stop()
        self.now = None
        self.loading = False
        self.was_active = False
        self.status.setText("已停止")

    def seek_to(self, absolute):
        position = self.player.position()
        if not position:
            self.status.setText("先播放一首")
            return
        self.player.seek(absolute - position[0])
        self.status.setText(f"跳转到 {fmt_time(absolute)}")

    def seek_rel(self, delta):
        if not self.player.active():
            self.status.setText("先播放一首")
            return
        self.player.seek(delta)
        self.status.setText(f"跳转 {delta:+d} 秒")

    def on_volume_changed(self, value):
        self.player.set_volume(value)

    def save_volume(self):
        config.write_text(config.VOLUME_FILE, str(self.volume_slider.value()))

    def nudge_volume(self, delta):
        self.volume_slider.setValue(self.volume_slider.value() + delta)

    def move_selection(self, delta):
        if self.table.rowCount() == 0:
            return
        row = self.table.currentRow()
        if row < 0:
            row = 0
        row = max(0, min(self.table.rowCount() - 1, row + delta))
        self.table.setCurrentCell(row, 0)

    def toggle_mute(self):
        if self.volume_slider.value() > 0:
            self._last_volume = self.volume_slider.value()
            self.volume_slider.setValue(0)
            self.status.setText("已静音")
        else:
            self.volume_slider.setValue(self._last_volume or 60)
            self.status.setText("取消静音")

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.KeyPress:
            if QApplication.activeModalWidget() is not None:
                return super().eventFilter(obj, event)
            focus = QApplication.focusWidget()
            if not isinstance(focus, QLineEdit):
                key = event.key()
                if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and focus is self.table:
                    row = self.table.currentRow()
                    if row >= 0:
                        item = self.table.item(row, 0)
                        track = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
                        if track is not None:
                            if self.mode == "search":
                                self.add_selected()
                            else:
                                self.sync_shuffle_row(row)
                                self.play_track(track)
                            return True
                if key == Qt.Key.Key_Left:
                    self.seek_rel(-5)
                    return True
                if key == Qt.Key.Key_Right:
                    self.seek_rel(5)
                    return True
                if key == Qt.Key.Key_Space and not isinstance(focus, QPushButton):
                    self.toggle_play()
                    return True
                if key == Qt.Key.Key_F:
                    self.like_current()
                    return True
                if key in (Qt.Key.Key_Up, Qt.Key.Key_Down):
                    if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
                        self.move_selection(-1 if key == Qt.Key.Key_Up else 1)
                    else:
                        self.nudge_volume(5 if key == Qt.Key.Key_Up else -5)
                    return True
                if key == Qt.Key.Key_M:
                    self.toggle_mute()
                    return True
                if key == Qt.Key.Key_Y:
                    self.toggle_fullscreen_lyrics()
                    return True
                if key == Qt.Key.Key_Comma:
                    self.prev_track()
                    return True
                if key == Qt.Key.Key_Period:
                    self.next_track()
                    return True
                if key == Qt.Key.Key_Slash:
                    self.search.setFocus()
                    self.search.selectAll()
                    return True
                if key == Qt.Key.Key_Question:
                    self.show_help()
                    return True
                if key == Qt.Key.Key_MediaTogglePlayPause:
                    self.toggle_play()
                    return True
                if key == Qt.Key.Key_MediaNext:
                    self.next_track()
                    return True
                if key == Qt.Key.Key_MediaPrevious:
                    self.prev_track()
                    return True
                if key == Qt.Key.Key_Delete and self.mode == "library":
                    row = self.table.currentRow()
                    if row >= 0:
                        track = self.table.item(row, 0).data(Qt.ItemDataRole.UserRole)
                        if track is not None:
                            self.delete_row(row, track)
                            return True
        return super().eventFilter(obj, event)

    def keyPressEvent(self, event):
        key = event.key()
        if key == Qt.Key.Key_Space:
            self.toggle_play()
            event.accept()
            return
        if key == Qt.Key.Key_Left:
            self.seek_rel(-5)
            event.accept()
            return
        if key == Qt.Key.Key_Right:
            self.seek_rel(5)
            event.accept()
            return
        if key == Qt.Key.Key_MediaTogglePlayPause:
            self.toggle_play()
            event.accept()
            return
        if key == Qt.Key.Key_MediaNext:
            self.next_track()
            event.accept()
            return
        if key == Qt.Key.Key_MediaPrevious:
            self.prev_track()
            event.accept()
            return
        super().keyPressEvent(event)

    def _play_row(self, delta):
        row = self.table.currentRow()
        if self.mode != "library" or row < 0:
            return
        new_row = row + delta
        if 0 <= new_row < self.table.rowCount():
            self.table.setCurrentCell(new_row, 0)
            track = self.table.item(new_row, 0).data(Qt.ItemDataRole.UserRole)
            if track is not None:
                self.play_track(track)

    def _current_row_for_now(self):
        if self.now is None:
            return None
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            if item is not None:
                track = item.data(Qt.ItemDataRole.UserRole)
                if track is not None and track.key == self.now.key:
                    return row
        return None

    def _row_for_key(self, key):
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            if item is not None:
                track = item.data(Qt.ItemDataRole.UserRole)
                if track is not None and track.key == key:
                    return row
        return None

    def build_shuffle_order(self, start_row=None):
        keys = []
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            if item is not None:
                track = item.data(Qt.ItemDataRole.UserRole)
                if track is not None:
                    keys.append(track.key)
        random.shuffle(keys)
        start_key = None
        if start_row is not None and 0 <= start_row < self.table.rowCount():
            item = self.table.item(start_row, 0)
            if item is not None:
                track = item.data(Qt.ItemDataRole.UserRole)
                if track is not None:
                    start_key = track.key
        if start_key is None and self.now is not None:
            start_key = self.now.key
        if start_key is not None and start_key in keys:
            keys.remove(start_key)
            keys.insert(0, start_key)
        self.shuffle_order = keys
        self.shuffle_pos = 0

    def sync_shuffle_row(self, row):
        if not self.shuffle:
            return
        item = self.table.item(row, 0)
        track = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
        if track is None:
            return
        if track.key in self.shuffle_order:
            self.shuffle_pos = self.shuffle_order.index(track.key)
        else:
            self.build_shuffle_order(row)

    def _step_shuffle(self, direction):
        if not self.shuffle_order:
            self.build_shuffle_order()
        if not self.shuffle_order:
            return False
        pos = self.shuffle_pos
        while True:
            pos += direction
            if pos < 0 or pos >= len(self.shuffle_order):
                self.shuffle_pos = max(0, min(pos, len(self.shuffle_order) - 1))
                return False
            row = self._row_for_key(self.shuffle_order[pos])
            if row is not None:
                self.shuffle_pos = pos
                self.table.setCurrentCell(row, 0)
                track = self.table.item(row, 0).data(Qt.ItemDataRole.UserRole)
                if track is not None:
                    self.play_track(track)
                    return True
        return False

    def prev_track(self):
        if self.mode != "library" or self.table.rowCount() == 0:
            return
        if self.shuffle:
            if not self.shuffle_order:
                self.build_shuffle_order()
                return
            if not self._step_shuffle(-1):
                self.status.setText("已是随机序列第一首")
        else:
            self._play_row(-1)

    def next_track(self):
        if self.mode != "library" or self.table.rowCount() == 0:
            return
        if self.shuffle:
            if not self._step_shuffle(1):
                self.status.setText("随机序列播放完")
        else:
            self._play_row(1)

    def auto_advance(self):
        if self.mode != "library" or self.table.rowCount() == 0:
            return
        if self.shuffle:
            self.next_track()
            return
        row = self.table.currentRow()
        if 0 <= row < self.table.rowCount() - 1:
            self._play_row(1)
        else:
            self.status.setText("播放结束")

    def on_shuffle_toggled(self, checked):
        self.shuffle = checked
        if checked:
            self.build_shuffle_order(self.table.currentRow())
            self.status.setText(f"随机播放：开（{len(self.shuffle_order)} 首随机序列）")
        else:
            self.shuffle_order = []
            self.shuffle_pos = -1
            self.status.setText("顺序播放")

    def tick(self):
        active = self.player.active()
        if self.loading:
            self.was_active = False
        elif self.was_active and not active and self.now is not None:
            self.was_active = False
            self.auto_advance()
        else:
            self.was_active = active

        position = self.player.position()
        if position:
            elapsed, duration = position
            if self.slider.dragging:
                self.time_label.setText(f"{fmt_time(self.slider.value())} / {fmt_time(duration)}")
            else:
                self.slider.blockSignals(True)
                self.slider.setMaximum(max(1, int(duration)))
                self.slider.setValue(int(elapsed))
                self.slider.blockSignals(False)
                self.time_label.setText(f"{fmt_time(elapsed)} / {fmt_time(duration)}")
            self.lyrics.set_position(elapsed)
        else:
            self.lyrics.set_position(0.0)
        self.lyrics.set_spectrum(self.spectrum.snapshot() if self.spectrum_started else [])
        self.lyrics.update()
        if self.full_lyrics is not None:
            full = self.full_lyrics
            if full.entries is not self.lyrics.entries:
                full.entries = self.lyrics.entries
                full._scroll = None
            full.position = self.lyrics.position
            full.spectrum = self.lyrics.spectrum
            full.cover = self.lyrics.cover
            full.theme_a = self.lyrics.theme_a
            full.theme_b = self.lyrics.theme_b
            full.title = self.lyrics.title
            full.artist = self.lyrics.artist
            full.update()
        if self.player.active() and self.player.is_paused():
            self.play_btn.setText("▶")
        else:
            self.play_btn.setText("⏸")
        busy = (active and not self.player.is_paused()) or self.loading
        if self.full_window is not None or busy:
            self.timer.setInterval(33)
        else:
            self.timer.setInterval(200)

    def make_help_dialog(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("使用说明")
        dialog.resize(560, 600)
        dialog.setStyleSheet(QSS)
        layout = QVBoxLayout(dialog)
        title = QLabel("TMPlayer 使用说明")
        title.setStyleSheet("font-size: 18px; font-weight: bold; color: #eaeaf4;")
        body = QTextBrowser()
        body.setHtml(HELP_HTML)
        body.setStyleSheet(
            "QTextBrowser { background: #14161f; border: 1px solid #2c2f3d;"
            " border-radius: 8px; color: #d7d7e2; padding: 8px; }"
        )
        close_btn = QPushButton("关闭")
        close_btn.clicked.connect(dialog.accept)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(close_btn)
        layout.addWidget(title)
        layout.addWidget(body, 1)
        layout.addLayout(row)
        return dialog

    def show_help(self):
        self.make_help_dialog().exec()

    def toggle_fullscreen_lyrics(self):
        if self.full_window is not None:
            self.full_window.close()
            return
        if self.now is None and not self.lyrics.entries:
            self.status.setText("先播放一首")
            return
        self.full_window = FullLyricsWindow(self)
        self.full_lyrics = self.full_window.lyrics
        self.full_lyrics.entries = self.lyrics.entries
        self.full_lyrics.position = self.lyrics.position
        self.full_lyrics.spectrum = self.lyrics.spectrum
        self.full_lyrics.cover = self.lyrics.cover
        self.full_lyrics.theme_a = self.lyrics.theme_a
        self.full_lyrics.theme_b = self.lyrics.theme_b
        self.full_lyrics.title = self.lyrics.title
        self.full_lyrics.artist = self.lyrics.artist
        self.full_window.showFullScreen()
        self.full_window.setFocus()

    def stop_children(self):
        self.player.stop()
        self.spectrum.stop()

    def cleanup(self):
        self.closing = True
        if self.full_window is not None:
            try:
                self.full_window.close()
            except Exception:
                pass
            self.full_window = None
            self.full_lyrics = None
        try:
            self.save_volume()
        except Exception:
            pass
        try:
            self.timer.stop()
            self.daily_timer.stop()
        except Exception:
            pass
        self.stop_children()

    def closeEvent(self, event):
        self.cleanup()
        super().closeEvent(event)


def cleanup_stale():
    if os.name == "nt" or not os.path.isdir("/proc"):
        return
    for entry in os.listdir("/proc"):
        if not entry.isdigit():
            continue
        pid = int(entry)
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as handle:
                command = handle.read().decode("utf-8", "ignore")
            with open(f"/proc/{pid}/stat", "r") as handle:
                ppid = int(handle.read().split()[3])
            with open(f"/proc/{pid}/comm", "r") as handle:
                comm = handle.read().strip()
        except (OSError, IndexError, ValueError):
            continue
        if comm not in ("mpv", "cava"):
            continue
        if "tmplayer-mpv-" not in command and "tmplayer-cava-" not in command:
            continue
        parent = ""
        try:
            with open(f"/proc/{ppid}/cmdline", "rb") as handle:
                parent = handle.read().decode("utf-8", "ignore")
        except OSError:
            pass
        if "gui.py" in parent or "tmplayer.py" in parent:
            continue
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
    for pattern in ("/tmp/tmplayer-mpv-*.sock", "/tmp/tmplayer-cava-*.conf"):
        for path in glob.glob(pattern):
            try:
                os.unlink(path)
            except OSError:
                pass


def main():
    cleanup_stale()
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    window = MainWindow()
    window.show()
    if os.environ.get("TMPLAYER_SELFTEST_PLAY"):
        def start_play():
            if window.table.rowCount() > 0:
                window.table.setCurrentCell(0, 0)
                track = window.table.item(0, 0).data(Qt.ItemDataRole.UserRole)
                if track is not None:
                    window.play_track(track)

        def report():
            line = (f"SELFTEST slider={window.slider.value()} max={window.slider.maximum()} "
                    f"now={window.now.title if window.now else None}")
            print(line, flush=True)
            log_path = os.environ.get("TMPLAYER_SELFTEST_LOG")
            if log_path:
                try:
                    with open(log_path, "a", encoding="utf-8") as handle:
                        handle.write(line + "\n")
                except OSError:
                    pass
            window.close()

        QTimer.singleShot(300, start_play)
        QTimer.singleShot(4500, lambda: window.seek_rel(15))
        QTimer.singleShot(8000, report)
    elif os.environ.get("TMPLAYER_SELFTEST"):
        demo = [
            {"t": 0.0, "text": "测试歌词第一行", "trans": "demo translation",
             "tokens": [{"t": i * 0.1, "d": 0.1, "text": ch} for i, ch in enumerate("测试歌词第一行")]},
            {"t": 2.0, "text": "第二行 逐字高亮",
             "tokens": [{"t": 2.0 + i * 0.1, "d": 0.1, "text": ch} for i, ch in enumerate("第二行 逐字高亮")]},
        ]
        window.lyrics.title = "测试歌曲"
        window.lyrics.artist = "demo"
        window.lyrics.set_lyrics(demo)
        cover = QPixmap(240, 240)
        cover.fill(QColor(64, 96, 180))
        window.lyrics.cover = cover
        window.lyrics.theme = QColor(64, 96, 180)
        window.lyrics.position = 0.7
        window.lyrics.set_spectrum([300] * 64)
        QTimer.singleShot(1400, window.close)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
