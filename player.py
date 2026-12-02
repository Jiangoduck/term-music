import json
import os
import queue
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time

IS_WINDOWS = os.name == "nt"


def find_binary(name):
    if IS_WINDOWS:
        exe_name = name if name.lower().endswith(".exe") else name + ".exe"
        bases = []
        if getattr(sys, "frozen", False):
            bases.append(os.path.dirname(sys.executable))
        bases.append(os.path.dirname(os.path.abspath(__file__)))
        for base in bases:
            candidate = os.path.join(base, exe_name)
            if os.path.exists(candidate):
                return candidate
        return shutil.which(exe_name)
    path = shutil.which(name)
    if path:
        return path
    base = os.path.dirname(os.path.abspath(__file__))
    candidate = os.path.join(base, name)
    return candidate if os.path.exists(candidate) else None


def popen_kwargs():
    if IS_WINDOWS and hasattr(subprocess, "CREATE_NO_WINDOW"):
        return {"creationflags": subprocess.CREATE_NO_WINDOW}
    return {}


if IS_WINDOWS:
    import ctypes
    from ctypes import wintypes

    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    _CreateFileW = _kernel32.CreateFileW
    _CreateFileW.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
        wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE,
    ]
    _CreateFileW.restype = wintypes.HANDLE

    _PeekNamedPipe = _kernel32.PeekNamedPipe
    _PeekNamedPipe.argtypes = [
        wintypes.HANDLE, wintypes.LPVOID, wintypes.DWORD,
        wintypes.LPDWORD, wintypes.LPDWORD, wintypes.LPDWORD,
    ]
    _PeekNamedPipe.restype = wintypes.BOOL

    _ReadFile = _kernel32.ReadFile
    _ReadFile.argtypes = [
        wintypes.HANDLE, wintypes.LPVOID, wintypes.DWORD,
        wintypes.LPDWORD, wintypes.LPVOID,
    ]
    _ReadFile.restype = wintypes.BOOL

    _WriteFile = _kernel32.WriteFile
    _WriteFile.argtypes = [
        wintypes.HANDLE, ctypes.c_char_p, wintypes.DWORD,
        wintypes.LPDWORD, wintypes.LPVOID,
    ]
    _WriteFile.restype = wintypes.BOOL

    _CloseHandle = _kernel32.CloseHandle
    _CloseHandle.argtypes = [wintypes.HANDLE]
    _CloseHandle.restype = wintypes.BOOL

    GENERIC_READ = 0x80000000
    GENERIC_WRITE = 0x40000000
    OPEN_EXISTING = 3
    INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value

    def valid_handle(handle):
        return handle not in (None, -1, INVALID_HANDLE_VALUE)


class NullPlayer:
    name = "null"

    def __init__(self):
        self.error = ""

    def play(self, url, track=None):
        self.error = "未接入播放内核"
        return False

    def stop(self):
        pass

    def toggle_pause(self):
        return False

    def seek(self, delta):
        return False

    def set_volume(self, value):
        pass

    def active(self):
        return False

    def is_paused(self):
        return False

    def position(self):
        return None

    def progress(self):
        return None

    def playing(self):
        return False


class FFplayPlayer:
    name = "ffplay"

    def __init__(self):
        self.proc = None
        self.track = None
        self.started = 0.0
        self.duration = 0
        self.error = ""
        self.paused = False
        self.url = None
        self.volume = 100
        self._pause_at = 0.0
        self._paused_total = 0.0

    def playing(self):
        return self.proc is not None and self.proc.poll() is None

    def active(self):
        return self.playing()

    def is_paused(self):
        return self.paused

    def play(self, url, track=None):
        self.stop()
        ffplay = find_binary("ffplay")
        if not ffplay:
            self.error = "找不到 ffplay"
            return False
        self.url = url
        self.proc = subprocess.Popen(
            [ffplay, "-nodisp", "-autoexit", "-loglevel", "error",
             "-volume", str(self.volume), "-i", url],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, **popen_kwargs(),
        )
        self.track = track
        self.started = time.time()
        self.duration = track.seconds if track else 0
        self.paused = False
        self._pause_at = 0.0
        self._paused_total = 0.0
        return True

    def toggle_pause(self):
        if not self.playing() or not hasattr(signal, "SIGSTOP"):
            return False
        try:
            if self.paused:
                os.kill(self.proc.pid, signal.SIGCONT)
                self._paused_total += time.time() - self._pause_at
                self.paused = False
            else:
                os.kill(self.proc.pid, signal.SIGSTOP)
                self._pause_at = time.time()
                self.paused = True
        except OSError:
            return self.paused
        return self.paused

    def seek(self, delta):
        return False

    def set_volume(self, value):
        try:
            self.volume = max(0, min(100, int(value)))
        except (TypeError, ValueError):
            pass

    def position(self):
        if not self.playing() or not self.duration:
            return None
        if self.paused:
            elapsed = self._pause_at - self.started - self._paused_total
        else:
            elapsed = time.time() - self.started - self._paused_total
        return max(0.0, min(elapsed, self.duration)), self.duration

    def progress(self):
        return self.position()

    def stop(self):
        if self.proc is not None and self.proc.poll() is None:
            if self.paused and hasattr(signal, "SIGCONT"):
                try:
                    os.kill(self.proc.pid, signal.SIGCONT)
                except OSError:
                    pass
            self.proc.terminate()
            try:
                self.proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.proc = None


class MpvPlayer:
    name = "mpv"

    def __init__(self):
        self.proc = None
        self.sock = None
        self.sock_path = None
        self.track = None
        self.time_pos = 0.0
        self.duration = 0.0
        self.paused = False
        self.idle = True
        self.pending = False
        self.loaded = False
        self.volume = 100
        self.error = ""
        self._lock = threading.Lock()
        self._reader = None
        self._stop = False
        self._win_handle = None
        self._send_queue = None

    def active(self):
        return self.proc is not None and self.proc.poll() is None and (self.loaded or self.pending)

    def is_paused(self):
        return self.paused

    def position(self):
        if not self.active() or not self.duration:
            return None
        return max(0.0, min(self.time_pos, self.duration)), self.duration

    def progress(self):
        return self.position()

    def _start(self):
        if self.proc is not None and self.proc.poll() is None and self.sock is not None:
            return True
        mpv = find_binary("mpv")
        if not mpv:
            self.error = "找不到 mpv（把 mpv.exe 放到程序目录或 PATH）" if IS_WINDOWS else "找不到 mpv"
            return False
        self.stop()
        if IS_WINDOWS:
            pipe = r"\\.\pipe\tmplayer-mpv-%d-%d" % (os.getpid(), int(time.time() * 1000))
            args = [mpv, "--no-video", "--idle=yes", "--no-terminal", "--really-quiet",
                    "--no-config", "--input-ipc-server=" + pipe, f"--volume={self.volume}"]
            if os.environ.get("TMPLAYER_MUTE"):
                args.append("--ao=null")
            self.proc = subprocess.Popen(
                args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, **popen_kwargs(),
            )
            handle = None
            for _ in range(60):
                if self.proc.poll() is not None:
                    break
                candidate = _CreateFileW(pipe, GENERIC_READ | GENERIC_WRITE, 0, None,
                                         OPEN_EXISTING, 0, None)
                if valid_handle(candidate):
                    handle = candidate
                    break
                time.sleep(0.05)
            if handle is None:
                self.error = "mpv 启动失败（命名管道）"
                self.stop()
                return False
            self._win_handle = handle
            self.sock = 1
            self.sock_path = pipe
        else:
            fd, path = tempfile.mkstemp(prefix="tmplayer-mpv-", suffix=".sock")
            os.close(fd)
            os.unlink(path)
            args = [mpv, "--no-video", "--idle=yes", "--no-terminal", "--really-quiet",
                    "--no-config", "--input-ipc-server=" + path, f"--volume={self.volume}"]
            if os.environ.get("TMPLAYER_MUTE"):
                args.append("--ao=null")
            self.proc = subprocess.Popen(
                args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, **popen_kwargs(),
            )
            sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            connected = False
            for _ in range(40):
                if self.proc.poll() is not None:
                    break
                if os.path.exists(path):
                    try:
                        sock.connect(path)
                        connected = True
                        break
                    except OSError:
                        pass
                time.sleep(0.05)
            if not connected:
                self.error = "mpv 启动失败"
                try:
                    sock.close()
                except OSError:
                    pass
                self.stop()
                return False
            self.sock = sock
            self.sock_path = path
        self._stop = False
        self._send_queue = queue.Queue() if IS_WINDOWS else None
        target = self._win_ipc_loop if IS_WINDOWS else self._read_loop
        self._reader = threading.Thread(target=target, daemon=True)
        self._reader.start()
        for idx, prop in enumerate(("time-pos", "duration", "pause", "idle-active"), start=1):
            self._send(["observe_property", idx, prop])
        return True

    def _send(self, command):
        if self.sock is None:
            return
        line = (json.dumps({"command": command}) + "\n").encode()
        if IS_WINDOWS:
            if self._send_queue is not None:
                self._send_queue.put(line)
            return
        with self._lock:
            try:
                self.sock.sendall(line)
            except (OSError, ValueError):
                pass

    def _read_loop(self):
        buf = b""
        sock = self.sock
        while not self._stop and sock is not None:
            try:
                chunk = sock.recv(4096)
            except (OSError, ValueError):
                break
            if not chunk:
                break
            buf += chunk
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                try:
                    self._handle(json.loads(line))
                except Exception:
                    continue

    def _win_write(self, data):
        handle = self._win_handle
        if not handle:
            return False
        offset = 0
        while offset < len(data):
            written = wintypes.DWORD(0)
            if not _WriteFile(handle, data[offset:], len(data) - offset,
                              ctypes.byref(written), None) or written.value == 0:
                return False
            offset += written.value
        return True

    def _win_ipc_loop(self):
        buf = b""
        while not self._stop and self._win_handle:
            try:
                while True:
                    data = self._send_queue.get_nowait()
                    if not self._win_write(data):
                        self._stop = True
                        break
            except queue.Empty:
                pass
            if self._stop:
                break
            available = wintypes.DWORD(0)
            if not _PeekNamedPipe(self._win_handle, None, 0, None,
                                  ctypes.byref(available), None):
                break
            if available.value:
                read = wintypes.DWORD(0)
                buffer = ctypes.create_string_buffer(available.value)
                if not _ReadFile(self._win_handle, buffer, available.value,
                                 ctypes.byref(read), None):
                    break
                buf += buffer.raw[:read.value]
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    try:
                        self._handle(json.loads(line))
                    except Exception:
                        continue
            else:
                time.sleep(0.01)

    def _handle(self, msg):
        event = msg.get("event")
        if event == "property-change":
            name = msg.get("name")
            data = msg.get("data")
            if name == "time-pos" and isinstance(data, (int, float)):
                self.time_pos = float(data)
            elif name == "duration" and isinstance(data, (int, float)) and data > 0:
                self.duration = float(data)
            elif name == "pause":
                self.paused = bool(data)
            elif name == "idle-active":
                self.idle = bool(data)
        elif event == "file-loaded":
            self.loaded = True
            self.idle = False
            self.pending = False
        elif event == "end-file":
            self.loaded = False
            self.idle = True

    def play(self, url, track=None):
        if not self._start():
            return False
        self.track = track
        self.time_pos = 0.0
        self.duration = track.seconds if track else 0.0
        self.paused = False
        self.idle = False
        self.pending = True
        self.loaded = False
        self._send(["loadfile", url, "replace"])
        return True

    def toggle_pause(self):
        if not self.active():
            return False
        self.paused = not self.paused
        self._send(["set_property", "pause", self.paused])
        return self.paused

    def seek(self, delta):
        if not self.active():
            return False
        self._send(["seek", delta, "relative"])
        return True

    def set_volume(self, value):
        try:
            self.volume = max(0, min(100, int(value)))
        except (TypeError, ValueError):
            return
        if self.sock is not None:
            self._send(["set_property", "volume", self.volume])

    def stop(self):
        self._stop = True
        if IS_WINDOWS:
            self.sock = None
            handle = self._win_handle
            self._win_handle = None
            if handle:
                try:
                    _CloseHandle(handle)
                except Exception:
                    pass
            self._send_queue = None
        else:
            sock = self.sock
            self.sock = None
            if sock is not None:
                data = (json.dumps({"command": ["quit"]}) + "\n").encode()
                try:
                    with self._lock:
                        sock.sendall(data)
                except (OSError, ValueError):
                    pass
                try:
                    sock.close()
                except (OSError, ValueError):
                    pass
        proc = self.proc
        self.proc = None
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
            except OSError:
                pass
            try:
                proc.wait(timeout=1.5)
            except subprocess.TimeoutExpired:
                try:
                    proc.kill()
                except OSError:
                    pass
                try:
                    proc.wait(timeout=1.0)
                except subprocess.TimeoutExpired:
                    pass
        if self.sock_path:
            if not IS_WINDOWS:
                try:
                    os.unlink(self.sock_path)
                except OSError:
                    pass
            self.sock_path = None
        self.idle = True
        self.pending = False
        self.loaded = False
