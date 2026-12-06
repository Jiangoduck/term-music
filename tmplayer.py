import curses
import shutil
import signal
import sys
import threading
import time
import unicodedata

import auth
import browser_import
import config
import lrc
import sources
import store
from player import FFplayPlayer, MpvPlayer
from spectrum import Spectrum

ELLIPSIS = "…"
DEFAULT_PLAYLIST = "我的歌单"


def disp_width(text):
    return sum(2 if unicodedata.east_asian_width(c) in ("W", "F") else 1 for c in text)


def fit(text, width):
    if width <= 0:
        return ""
    if disp_width(text) <= width:
        return text
    out = []
    used = 0
    for c in text:
        cw = 2 if unicodedata.east_asian_width(c) in ("W", "F") else 1
        if used + cw > width - 1:
            break
        out.append(c)
        used += cw
    return "".join(out) + ELLIPSIS


def pad(text, width):
    gap = width - disp_width(text)
    return text + " " * gap if gap > 0 else text


def fmt_time(seconds):
    seconds = int(seconds)
    return f"{seconds // 60}:{seconds % 60:02d}"


def progress_bar(elapsed, duration, width):
    if duration <= 0:
        return "░" * width
    ratio = max(0.0, min(1.0, elapsed / duration))
    filled = int(ratio * width)
    return "█" * filled + "░" * (width - filled)


class State:
    def __init__(self):
        store.create(DEFAULT_PLAYLIST)
        self.names = store.names()
        sizes = {name: len(store.tracks(name)) for name in self.names}
        nonempty = [name for name in self.names if sizes[name]]
        self.current = max(nonempty, key=lambda n: sizes[n]) if nonempty else self.names[0]
        self.tracks = store.tracks(self.current)
        self.sel = 0
        self.offset = 0
        self.mode = "browse"
        self.query = ""
        self.results = []
        self.rsel = 0
        self.roffset = 0
        self.msg = ""
        self.msg_until = 0.0
        self.ne = sources.Netease()
        self.qq = sources.QQ()
        if self.qq.logged_in:
            threading.Thread(target=self.qq.ensure_fresh, daemon=True).start()
        if self.ne.logged_in:
            threading.Thread(target=self.ne.ensure_fresh, daemon=True).start()
        self.player = MpvPlayer() if shutil.which("mpv") else FFplayPlayer()
        self.now = None
        self.started = 0.0
        self.lyrics = []
        self.sung_attr = curses.A_BOLD
        self.unsung_attr = curses.A_DIM
        self.accent_attr = curses.A_BOLD | curses.A_REVERSE
        self.near_attr = curses.A_NORMAL
        self.far_attr = curses.A_DIM
        self.wave_attr = curses.A_DIM
        self.high_attr = curses.A_BOLD
        self.spectrum = Spectrum()
        self.spectrum_started = False
        self.stop_requested = False

    def say(self, text, seconds=2.5):
        self.msg = text
        self.msg_until = time.time() + seconds

    def reload(self):
        self.tracks = store.tracks(self.current)
        if self.tracks:
            self.sel = max(0, min(self.sel, len(self.tracks) - 1))
        else:
            self.sel = 0

    def reload_sources(self):
        self.ne = sources.Netease()
        self.qq = sources.QQ()
        if self.qq.logged_in:
            threading.Thread(target=self.qq.ensure_fresh, daemon=True).start()
        if self.ne.logged_in:
            threading.Thread(target=self.ne.ensure_fresh, daemon=True).start()
        ne = ("网易✓" if self.ne.logged_in and self.ne.key_ok is not False
              else ("网易!" if self.ne.logged_in else "网易✗"))
        qq = ("QQ✓" if self.qq.logged_in and self.qq.key_ok is not False
              else ("QQ!" if self.qq.logged_in else "QQ✗"))
        self.say(f"刷新登录态: {ne} {qq}")

    def switch(self, step):
        if not self.names:
            return
        idx = self.names.index(self.current)
        self.current = self.names[(idx + step) % len(self.names)]
        self.sel = 0
        self.offset = 0
        self.reload()
        self.say(f"切换歌单: {self.current}")

    def do_search(self):
        results = []
        for src in (self.ne, self.qq):
            try:
                results.extend(src.search(self.query, limit=12))
            except Exception:
                continue
        self.results = results
        self.rsel = 0
        self.roffset = 0
        self.mode = "results"
        self.say(f"找到 {len(results)} 条")

    def add_result(self):
        if not self.results:
            return
        track = self.results[self.rsel]
        if store.add(self.current, track):
            self.reload()
            self.say(f"已加入 {self.current}: {track.title}")
        else:
            self.say("已在歌单中")

    def delete_current(self):
        if not self.tracks:
            return
        track = self.tracks[self.sel]
        if store.remove(self.current, self.sel):
            self.reload()
            self.say(f"已移除 {track.title}")

    def play(self):
        if not self.tracks:
            self.say("歌单为空，先按 / 搜索添加")
            return
        track = self.tracks[self.sel]
        src = self.ne if track.platform == "netease" else self.qq
        url = None
        try:
            url = src.resolve(track)
        except Exception:
            url = None
        if not url:
            self.say(getattr(src, "last_error", "") or "取流失败：VIP/无版权，或 QQ key 已过期", 4)
            return
        if self.player.play(url, track):
            self.now = track
            self.started = time.time()
            self.load_lyrics(track)
            self.say(f"▶ {track.title}")
        else:
            self.say(self.player.error or "播放失败")

    def load_lyrics(self, track):
        src = self.ne if track.platform == "netease" else self.qq
        data = {"lrc": "", "trans": ""}
        try:
            data = src.lyrics(track)
        except Exception:
            pass
        self.lyrics = lrc.parse(data.get("lrc", ""), data.get("trans", ""), data.get("yrc", ""))

    def open_lyrics(self):
        if not self.now:
            self.say("先回车播放一首")
            return
        if not self.lyrics:
            self.load_lyrics(self.now)
        if not self.spectrum_started:
            self.spectrum.start()
            self.spectrum_started = True
        self.mode = "lyrics"

    def stop_playback(self):
        self.player.stop()
        self.now = None
        if self.mode == "lyrics":
            self.mode = "browse"
        self.say("已停止")

    def play_index(self, index):
        if not self.tracks:
            return
        self.sel = max(0, min(len(self.tracks) - 1, index))
        self.play()

    def next_track(self):
        if not self.tracks:
            return
        if self.sel < len(self.tracks) - 1:
            self.play_index(self.sel + 1)
        else:
            self.say("已经是最后一首")

    def prev_track(self):
        if not self.tracks:
            return
        if self.sel > 0:
            self.play_index(self.sel - 1)
        else:
            self.say("已经是第一首")

    def toggle_pause(self):
        if not self.player.active():
            self.say("先回车播放一首")
            return
        paused = self.player.toggle_pause()
        self.say("已暂停" if paused else "继续播放")

    def seek(self, delta):
        if not self.player.active():
            self.say("先回车播放一首")
            return
        if self.player.seek(delta):
            self.say(f"跳转 {delta:+d} 秒")
        else:
            self.say("当前内核不支持跳转（装 mpv 后可用）")


def adjust(st, list_h):
    items = st.results if st.mode == "results" else st.tracks
    sel = st.rsel if st.mode == "results" else st.sel
    off = st.roffset if st.mode == "results" else st.offset
    if sel < off:
        off = sel
    elif sel >= off + list_h:
        off = sel - list_h + 1
    off = max(0, min(off, max(0, len(items) - list_h)))
    if st.mode == "results":
        st.roffset = off
    else:
        st.offset = off
    return off


HELP_LINES = [
    "↑↓ / j k   移动选择",
    "Enter      播放选中",
    "Space      暂停 / 继续",
    "s          停止播放（清空当前曲）",
    "y          歌词视图（再按 y / Esc 返回）",
    "← / →      后退 / 前进 5 秒（h / l 同）",
    ", / .      上一首 / 下一首",
    "/          搜索网易+QQ，回车把结果加入当前歌单",
    "n / p      切换歌单",
    "d          从当前歌单删除",
    "g / G      跳到顶 / 底",
    "L          重新加载登录态",
    "?          关闭本帮助",
    "q / Esc    退出",
]


def draw_help(scr, st, h, w):
    scr.erase()
    scr.addnstr(0, 0, pad(fit(" 键位帮助（按任意键关闭） ", w - 1), w - 1), w - 1, curses.A_REVERSE)
    for i, line in enumerate(HELP_LINES):
        if 1 + i >= h - 1:
            break
        scr.addnstr(1 + i, 2, fit(line, w - 3), max(w - 3, 1))
    scr.addnstr(h - 1, 0, fit(f" 内核: {st.player.name}", w - 1), w - 1, curses.A_DIM)
    scr.refresh()


def center_put(scr, y, text, w, attr):
    text = fit(text, w - 3)
    left = max(0, (w - 1 - disp_width(text)) // 2)
    try:
        scr.addnstr(y, left, text, max(w - 1 - left, 1), attr)
    except curses.error:
        pass


def draw_karaoke(scr, y, entry, pos, w, st):
    tokens = entry.get("tokens") or []
    if not tokens:
        center_put(scr, y, entry["text"], w, curses.A_BOLD)
        return
    total = sum(disp_width(tk["text"]) for tk in tokens)
    x = max(0, (w - 1 - total) // 2)
    for token in tokens:
        if x >= w - 1:
            break
        start = token["t"]
        duration = token.get("d", 0)
        if pos < start:
            attr = st.unsung_attr
        elif duration and start <= pos < start + duration:
            attr = st.accent_attr
        else:
            attr = st.sung_attr
        try:
            scr.addnstr(y, x, token["text"], max(w - 1 - x, 1), attr)
        except curses.error:
            pass
        x += disp_width(token["text"])


BLOCKS = "▁▂▃▄▅▆▇█"


def draw_spectrum(scr, y, w, values, st):
    if not values or max(values) < 5:
        return
    count = max(8, w - 2)
    total = len(values)
    seq = []
    for i in range(count):
        value = values[int(i * total / count)] / 1000.0
        value = max(0.0, min(1.0, value))
        char = BLOCKS[int(value * (len(BLOCKS) - 1))]
        attr = st.high_attr if value > 0.55 else st.wave_attr
        seq.append((char, attr))
    x = 1
    i = 0
    while i < len(seq):
        attr = seq[i][1]
        run = []
        while i < len(seq) and seq[i][1] == attr:
            run.append(seq[i][0])
            i += 1
        try:
            scr.addnstr(y, x, "".join(run), max(w - 1 - x, 1), attr)
        except curses.error:
            pass
        x += len(run)


def draw_lyrics(scr, st, h, w):
    scr.erase()
    title = st.now.title if st.now else "（未播放）"
    artist = st.now.artist if st.now else ""
    scr.addnstr(0, 0, pad(fit(f" ♪ {title} — {artist}", w - 1), w - 1), w - 1, curses.A_REVERSE)

    pos = 0.0
    p = st.player.position()
    if p:
        pos = p[0]

    entries = st.lyrics
    active = -1
    body_h = max(1, h - 5)
    if not entries:
        scr.addnstr(2, 2, fit("暂无歌词（y/Esc 返回）", w - 3), max(w - 3, 1))
    else:
        active = lrc.active_index(entries, pos)
        off = max(0, active - body_h // 2) if active >= 0 else 0
        off = min(off, max(0, len(entries) - body_h))
        for row in range(body_h):
            i = off + row
            if i >= len(entries):
                break
            text = entries[i]["text"] or "♪"
            if i == active:
                draw_karaoke(scr, 1 + row, entries[i], pos, w, st)
            else:
                distance = abs(i - active) if active >= 0 else 99
                attr = st.near_attr if distance <= 2 else st.far_attr
                center_put(scr, 1 + row, text, w, attr)

    draw_spectrum(scr, h - 4, w, st.spectrum.snapshot(), st)

    if st.msg and time.time() < st.msg_until:
        scr.addnstr(h - 3, 0, pad(fit(" " + st.msg, w - 1), w - 1), w - 1, curses.A_REVERSE)
    elif entries and active >= 0 and entries[active].get("trans"):
        center_put(scr, h - 3, entries[active]["trans"], w, st.far_attr)

    if p:
        elapsed, duration = p
        line = f" {fmt_time(elapsed)} {progress_bar(elapsed, duration, 24)} {fmt_time(duration)}"
        attr = st.wave_attr
    elif st.now:
        line = f" 缓冲中… {st.now.title}"
        attr = curses.A_DIM
    else:
        line = " 未播放"
        attr = curses.A_DIM
    scr.addnstr(h - 2, 0, pad(fit(line, w - 1), w - 1), w - 1, attr)
    hint = " Space 暂停 · ←→ 跳 · ,. 换歌 · s 停止 · y/Esc 返回 · q 退出"
    scr.addnstr(h - 1, 0, pad(fit(hint, w - 1), w - 1), w - 1, curses.A_DIM)
    scr.refresh()


def draw(scr, st):
    scr.erase()
    h, w = scr.getmaxyx()
    if h < 6 or w < 24:
        scr.addnstr(0, 0, "窗口太小，放大一点", max(w - 1, 1))
        scr.refresh()
        return

    if st.mode == "help":
        draw_help(scr, st, h, w)
        return
    if st.mode == "lyrics":
        draw_lyrics(scr, st, h, w)
        return

    list_h = h - 3
    off = adjust(st, list_h)
    items = st.results if st.mode == "results" else st.tracks
    sel = st.rsel if st.mode == "results" else st.sel

    if st.mode == "results":
        head = f" 搜索「{st.query}」 {len(items)} 条   Enter=加入歌单  Esc=返回"
    else:
        ne = ("网易✓" if st.ne.logged_in and st.ne.key_ok is not False
              else ("网易!" if st.ne.logged_in else "网易✗"))
        qq = ("QQ✓" if st.qq.logged_in and st.qq.key_ok is not False
              else ("QQ!" if st.qq.logged_in else "QQ✗"))
        head = f" 歌单 {st.current} · {len(items)} 首 · {ne} {qq} · {st.player.name}"
    scr.addnstr(0, 0, pad(fit(head, w - 1), w - 1), w - 1, curses.A_REVERSE)

    if not items:
        tip = "结果为空，换个词试试" if st.mode == "results" else "歌单为空，按 / 搜索添加"
        scr.addnstr(2, 2, fit(tip, w - 3), max(w - 3, 1))
    else:
        for row in range(list_h):
            idx = off + row
            if idx >= len(items):
                break
            track = items[idx]
            marker = "▶ " if st.now and track.key == st.now.key else "  "
            if st.mode == "results":
                text = f"{marker}{idx + 1:>3} {track.label()}"
            else:
                text = f"{marker}{idx + 1:>3} {track.title} - {track.artist}  [{track.platform}]"
            attr = curses.A_REVERSE if idx == sel else curses.A_NORMAL
            scr.addnstr(1 + row, 0, pad(fit(text, w - 1), w - 1), w - 1, attr)

    status = ""
    if st.now:
        if st.player.active():
            mark = "⏸" if st.player.is_paused() else "▶"
            left = f" {mark} {st.now.title} · {st.now.artist}"
            pos = st.player.position()
            if pos:
                elapsed, duration = pos
                right = f"{fmt_time(elapsed)} {progress_bar(elapsed, duration, 14)} {fmt_time(duration)} "
                gap = (w - 1) - disp_width(left) - disp_width(right)
                status = left + " " * max(gap, 1) + right
            else:
                status = left
        elif time.time() - st.started < 2.0:
            status = f" ▶ {st.now.title} · 缓冲中…"
        else:
            status = f" ■ {st.now.title} (已停止)"
    scr.addnstr(h - 2, 0, pad(fit(status, w - 1), w - 1), w - 1, curses.A_BOLD)

    if st.mode == "search":
        bottom = f" 搜索: {st.query}_   Enter 搜索 · Esc 取消"
    elif st.mode == "results":
        bottom = " ↑↓ 选择 · Enter 加入歌单 · Esc 返回 · q 退出"
    else:
        bottom = " Enter 播 · Space 暂停 · s 停止 · y 歌词 · ←→ 跳 · / 搜 · ? 键 · q 退"
    scr.addnstr(h - 1, 0, pad(fit(bottom, w - 1), w - 1), w - 1, curses.A_DIM)

    if st.msg and time.time() < st.msg_until:
        scr.addnstr(h - 3, 0, pad(fit(" " + st.msg, w - 1), w - 1), w - 1, curses.A_REVERSE)

    scr.refresh()


def handle(st, ch):
    if st.mode == "help":
        st.mode = "browse"
        return None

    if st.mode == "lyrics":
        if ch in ("y", "\x1b"):
            st.mode = "browse"
        elif ch in ("q", "Q"):
            return "quit"
        elif ch == " ":
            st.toggle_pause()
        elif ch in (",", "[", "<"):
            st.prev_track()
        elif ch in (".", "]", ">"):
            st.next_track()
        elif ch in (curses.KEY_LEFT, "h"):
            st.seek(-5)
        elif ch in (curses.KEY_RIGHT, "l"):
            st.seek(5)
        elif ch == "s":
            st.stop_playback()
        return None

    enter = ch in ("\n", "\r") or ch == curses.KEY_ENTER
    backspace = ch in ("\x7f", "\b") or ch == curses.KEY_BACKSPACE

    if st.mode == "search":
        if ch == "\x1b":
            st.mode = "browse"
            st.query = ""
        elif enter:
            if st.query.strip():
                st.do_search()
            else:
                st.mode = "browse"
        elif backspace:
            st.query = st.query[:-1]
        elif isinstance(ch, str) and ch.isprintable():
            st.query += ch
        return None

    if st.mode == "results":
        if ch == "\x1b":
            st.mode = "browse"
        elif ch in (curses.KEY_UP, "k"):
            st.rsel = max(0, st.rsel - 1)
        elif ch in (curses.KEY_DOWN, "j"):
            st.rsel = min(len(st.results) - 1, st.rsel + 1)
        elif enter:
            st.add_result()
        elif ch in ("q", "Q"):
            return "quit"
        return None

    if ch in ("q", "Q"):
        return "quit"
    if ch in (curses.KEY_UP, "k"):
        st.sel = max(0, st.sel - 1)
    elif ch in (curses.KEY_DOWN, "j"):
        st.sel = min(len(st.tracks) - 1, st.sel + 1) if st.tracks else 0
    elif ch in (curses.KEY_HOME, "g"):
        st.sel = 0
    elif ch in (curses.KEY_END, "G"):
        st.sel = max(0, len(st.tracks) - 1)
    elif enter:
        st.play()
    elif ch == "/":
        st.mode = "search"
        st.query = ""
    elif ch == "n":
        st.switch(1)
    elif ch == "p":
        st.switch(-1)
    elif ch == "d":
        st.delete_current()
    elif ch == " ":
        st.toggle_pause()
    elif ch in (",", "[", "<"):
        st.prev_track()
    elif ch in (".", "]", ">"):
        st.next_track()
    elif ch in (curses.KEY_LEFT, "h"):
        st.seek(-5)
    elif ch in (curses.KEY_RIGHT, "l"):
        st.seek(5)
    elif ch == "y":
        st.open_lyrics()
    elif ch == "s":
        st.stop_playback()
    elif ch == "L":
        st.reload_sources()
    elif ch == "?":
        st.mode = "help"
    return None


def run(scr, st):
    def request_stop(signum, frame):
        st.stop_requested = True

    for sig in (signal.SIGHUP, signal.SIGTERM):
        try:
            signal.signal(sig, request_stop)
        except (ValueError, OSError):
            pass
    curses.curs_set(0)
    scr.nodelay(True)
    scr.keypad(True)
    st.sung_attr = curses.A_BOLD
    st.unsung_attr = curses.A_DIM
    st.accent_attr = curses.A_BOLD | curses.A_REVERSE
    st.near_attr = curses.A_NORMAL
    st.far_attr = curses.A_DIM
    st.wave_attr = curses.A_DIM
    st.high_attr = curses.A_BOLD
    try:
        if curses.has_colors():
            curses.start_color()
            curses.use_default_colors()
            curses.init_pair(1, curses.COLOR_GREEN, -1)
            curses.init_pair(2, curses.COLOR_CYAN, -1)
            curses.init_pair(3, curses.COLOR_YELLOW, -1)
            curses.init_pair(4, curses.COLOR_MAGENTA, -1)
            st.sung_attr = curses.color_pair(1) | curses.A_BOLD
            st.accent_attr = curses.color_pair(3) | curses.A_BOLD
            st.wave_attr = curses.color_pair(2)
            st.high_attr = curses.color_pair(4) | curses.A_BOLD
    except curses.error:
        pass
    try:
        while True:
            if st.stop_requested:
                break
            draw(scr, st)
            try:
                ch = scr.get_wch()
            except curses.error:
                time.sleep(0.05)
                continue
            if ch == curses.KEY_RESIZE:
                continue
            if handle(st, ch) == "quit":
                break
    finally:
        st.player.stop()
        st.spectrum.stop()


def import_platform(target):
    if target not in sources.REGISTRY:
        print(f"未知平台: {target}")
        return False
    src = sources.REGISTRY[target]()
    if not src.logged_in:
        print(f"{target} 未登录，先运行: tmplayer login")
        return False
    playlists = src.my_playlists()
    if not playlists:
        print(f"{target} 没读到歌单（cookie 可能失效或账号无歌单）")
        return False
    total = 0
    for p in playlists:
        try:
            tracks = src.playlist_tracks(p["id"])
        except Exception as exc:
            print(f"  跳过 {p.get('name')}: {exc}")
            continue
        if not tracks:
            continue
        name = f"{target}·{p['name']}"
        store.replace(name, tracks)
        total += len(tracks)
        print(f"  导入 {name}: {len(tracks)} 首")
    print(f"完成，共 {total} 首，进 TUI 用 n/p 切换歌单")
    return True


HELP = """终端音乐播放器（网易云 + QQ 音乐，混合本地歌单）

用法:
  tmplayer                      打开播放器（TUI）
  tmplayer login [netease]      手机号+验证码登录网易云
  tmplayer login netease --no-send    不发码，用手上已有的验证码登录
  tmplayer login netease --password   用账号密码登录（免短信，输入不回显）
  tmplayer login netease --qr   改用扫码（可能被风控拦）
  tmplayer cookie [netease]     用浏览器 cookie 登录网易云
  tmplayer cookie qq            用浏览器 cookie 登录 QQ 音乐
  tmplayer cookie netease --firefox   直接从 Firefox 读 cookie
  tmplayer browser              自动导入 Chrome/Edge/Firefox 已登录 VIP 账号
  tmplayer import [netease]     把账号里的歌单导入本地
  tmplayer import qq            导入 QQ 账号歌单（需 QQ cookie）
  tmplayer help                 显示本帮助

界面按键:
  ↑↓ / j k   选择            Enter   播放
  Space      暂停 / 继续      ← / →   后退/前进 5 秒 (h/l 同)
  s          停止播放          y       歌词视图
  , / .      上一首 / 下一首
  /          搜索(双平台)     Enter   把搜索结果加入当前歌单
  n / p      下一个/上一个歌单
  d          从歌单删除        g / G   跳到顶/底
  L          重新加载登录态（别处登录后按）
  ?          界面内键位帮助     ← / →   后退 / 前进 5 秒
  Esc        返回 / 退出       q       退出

数据文件:
  ~/.config/tmplayer/playlists.json   本地歌单
  ~/.config/tmplayer/cookies.json     登录 cookie (chmod 600)
"""


def main():
    config.ensure_cookies_file()
    args = sys.argv[1:]
    if args and args[0] in ("-h", "--help", "help"):
        print(HELP.rstrip("\n"))
        return
    if args and args[0] == "login":
        target = next((a for a in args[1:] if not a.startswith("-")), "netease")
        use_qr = "--qr" in args
        no_send = "--no-send" in args
        use_password = "--password" in args
        try:
            if target == "qq":
                ok = auth.qq()
            elif use_qr:
                ok = auth.netease_qr()
            elif use_password:
                ok = auth.netease_password()
            else:
                ok = auth.netease_sms(send_code=not no_send)
        except KeyboardInterrupt:
            print("\n已取消登录", flush=True)
            raise SystemExit(130)
        raise SystemExit(0 if ok else 1)
    if args and args[0] == "import":
        target = args[1] if len(args) > 1 and not args[1].startswith("-") else "netease"
        raise SystemExit(0 if import_platform(target) else 1)
    if args and args[0] == "browser":
        import browser_import
        result = browser_import.import_best()
        for key, label in (("qq", "QQ"), ("netease", "网易")):
            item = result.get(key)
            if item:
                suffix = "" if item.get("saved") else "（未切换，保留当前）"
                print(f"{label}: {item['nick']}{' VIP' if item['vip'] else ''}（{item['browser']}）{suffix}")
            else:
                print(f"{label}: 未找到浏览器登录")
        if result.get("error"):
            print("错误:", result["error"])
        print("已保存" if result.get("changed") else "未更改")
        raise SystemExit(0 if result.get("changed") else 1)
    if args and args[0] == "cookie":
        target = args[1] if len(args) > 1 and not args[1].startswith("-") else "netease"
        from_firefox = "--firefox" in args
        try:
            ok = auth.qq_cookie(from_firefox) if target == "qq" else auth.netease_cookie(from_firefox)
        except KeyboardInterrupt:
            print("\n已取消", flush=True)
            raise SystemExit(130)
        raise SystemExit(0 if ok else 1)
    if args:
        print(f"未知参数: {' '.join(args)}\n", file=sys.stderr)
        print(HELP.rstrip("\n"), file=sys.stderr)
        raise SystemExit(2)
    try:
        curses.wrapper(run, State())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
