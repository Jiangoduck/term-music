import json
import os

CONFIG_DIR = os.path.expanduser("~/.config/tmplayer")
COOKIES_FILE = os.path.join(CONFIG_DIR, "cookies.json")
PLAYLISTS_FILE = os.path.join(CONFIG_DIR, "playlists.json")
DAILY_MARKER = os.path.join(CONFIG_DIR, "daily.txt")
VOLUME_FILE = os.path.join(CONFIG_DIR, "volume.txt")

COOKIE_TEMPLATE = {
    "netease": {"MUSIC_U": ""},
    "qq": {"uin": "", "qqmusic_key": "", "qm_keyst": ""},
}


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


def ensure_cookies_file():
    if not os.path.exists(COOKIES_FILE):
        os.makedirs(CONFIG_DIR, exist_ok=True)
        save_json(COOKIES_FILE, COOKIE_TEMPLATE)
        os.chmod(COOKIES_FILE, 0o600)
    return COOKIES_FILE


def load_cookies():
    return load_json(COOKIES_FILE, {})


def read_text(path, default=""):
    try:
        with open(path, encoding="utf-8") as handle:
            return handle.read().strip()
    except OSError:
        return default


def write_text(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        handle.write(text)
    os.replace(tmp, path)
