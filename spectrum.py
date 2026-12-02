import os
import shutil
import subprocess
import tempfile
import threading

CAVA_CONF = """[general]
bars = 64
framerate = 30

[input]
method = pulse
source = auto

[output]
method = raw
raw_target = /dev/stdout
data_format = ascii
channels = mono
bar_delimiter = 59
frame_delimiter = 10
"""


class Spectrum:
    def __init__(self):
        self.proc = None
        self.thread = None
        self.conf_path = None
        self.values = []
        self.error = ""
        self._lock = threading.Lock()

    def available(self):
        return shutil.which("cava") is not None

    def start(self):
        if self.proc is not None and self.proc.poll() is None:
            return True
        if not self.available():
            self.error = "找不到 cava"
            return False
        fd, path = tempfile.mkstemp(prefix="tmplayer-cava-", suffix=".conf")
        with os.fdopen(fd, "w") as handle:
            handle.write(CAVA_CONF)
        self.conf_path = path
        try:
            self.proc = subprocess.Popen(
                ["cava", "-p", path],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
            )
        except OSError as exc:
            self.error = str(exc)
            return False
        self.thread = threading.Thread(target=self._read, daemon=True)
        self.thread.start()
        return True

    def _read(self):
        proc = self.proc
        if proc is None or proc.stdout is None:
            return
        while True:
            line = proc.stdout.readline()
            if not line:
                break
            parts = [p for p in line.decode("utf-8", "ignore").strip().split(";") if p]
            if not parts:
                continue
            try:
                values = [int(float(p)) for p in parts]
            except ValueError:
                continue
            with self._lock:
                self.values = values

    def snapshot(self):
        with self._lock:
            return list(self.values)

    def stop(self):
        proc = self.proc
        self.proc = None
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=1.5)
            except subprocess.TimeoutExpired:
                proc.kill()
        if self.conf_path:
            try:
                os.unlink(self.conf_path)
            except OSError:
                pass
            self.conf_path = None
        with self._lock:
            self.values = []
