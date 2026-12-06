import base64
import hashlib
import json
import os
import random
import string
import threading
import time
import urllib.parse

import requests

import config

UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"

_QQ_REFRESH_AT = 0.0
_QQ_REFRESH_INTERVAL = 6 * 3600
_QQ_REFRESH_LOCK = threading.Lock()
_NE_REFRESH_AT = 0.0
_NE_REFRESH_INTERVAL = 24 * 3600
_NE_REFRESH_LOCK = threading.Lock()


def _qq_sign(data):
    raw = json.dumps(data, separators=(",", ":"), ensure_ascii=False)
    digest = hashlib.md5(("CJBPACrRuNy7" + raw).encode("utf-8")).hexdigest()
    nonce = "a" + "".join(random.choice(string.ascii_lowercase + string.digits) for _ in range(12))
    return "zz" + nonce + digest


def _thumb(url, size=300):
    if not url:
        return ""
    sep = "&" if "?" in url else "?"
    return f"{url}{sep}param={size}y{size}"


class Track:
    def __init__(self, platform, sid, title, artist="", album="", seconds=0, vip=False, cover=""):
        self.platform = platform
        self.id = str(sid)
        self.title = title or ""
        self.artist = artist or ""
        self.album = album or ""
        self.seconds = seconds
        self.vip = vip
        self.cover = cover or ""

    @property
    def key(self):
        return f"{self.platform}:{self.id}"

    def label(self):
        tag = "VIP" if self.vip else ""
        return f"[{self.platform}]{tag} {self.title} - {self.artist}"

    def to_dict(self):
        return {
            "platform": self.platform,
            "id": self.id,
            "title": self.title,
            "artist": self.artist,
            "album": self.album,
            "seconds": self.seconds,
            "vip": self.vip,
            "cover": self.cover,
        }

    @classmethod
    def from_dict(cls, d):
        return cls(
            d["platform"], d["id"], d.get("title", ""), d.get("artist", ""),
            d.get("album", ""), d.get("seconds", 0), d.get("vip", False),
            d.get("cover", ""),
        )

    def __repr__(self):
        return f"Track({self.key!r}, {self.label()!r})"


def _names(items):
    names = []
    for it in items or []:
        if isinstance(it, dict):
            names.append(it.get("name", ""))
        elif isinstance(it, str):
            names.append(it)
    return ",".join(n for n in names if n)


class Netease:
    name = "netease"
    BASE = "https://music.163.com"

    def __init__(self, raw=None):
        raw = raw if raw is not None else (config.load_cookies().get("netease") or {})
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": UA, "Referer": self.BASE + "/"})
        self.logged_in = False
        self.last_error = ""
        self.key_ok = None
        for key, value in raw.items():
            if value:
                self.session.cookies.set(key, str(value), domain=".music.163.com")
                self.logged_in = True

    def refresh(self):
        cookies = {k: str(v) for k, v in (config.load_cookies().get("netease") or {}).items() if v}
        music_u = cookies.get("MUSIC_U", "")
        if not music_u:
            self.last_error = "网易未登录"
            self.key_ok = False
            return False
        now = int(time.time() * 1000)
        header = {
            "osver": "Microsoft-Windows-10-Professional-build-19045-64bit",
            "deviceId": "tmplayer",
            "os": "pc",
            "appver": "3.1.17.204416",
            "versioncode": "140",
            "mobilename": "",
            "buildver": str(now)[:10],
            "resolution": "1920x1080",
            "__csrf": cookies.get("__csrf", ""),
            "channel": "netease",
            "requestId": f"{now}_{random.randint(0, 9999):04d}",
            "MUSIC_U": music_u,
        }
        if cookies.get("NMTID"):
            header["NMTID"] = cookies["NMTID"]
        cookie_header = "; ".join(f"{k}={v}" for k, v in header.items())
        try:
            r = self.session.post(
                "https://music.163.com/api/login/token/refresh",
                data={},
                headers={"Cookie": cookie_header, "User-Agent": UA,
                         "Referer": self.BASE + "/"},
                timeout=15,
            )
            j = r.json()
        except Exception as exc:
            self.last_error = repr(exc)
            self.key_ok = False
            return False
        if j.get("code") != 200:
            try:
                who = self._get("/api/nuser/account/get", {}).get("profile", {}).get("nickname")
            except Exception:
                who = ""
            if who:
                self.last_error = f"网易刷新返回 code {j.get('code')}，当前登录仍有效"
                self.key_ok = True
                return True
            self.last_error = f"网易刷新失败（code {j.get('code')}），请重新登录"
            self.key_ok = False
            return False
        found = {}
        for cookie in r.cookies:
            if cookie.name in ("MUSIC_U", "MUSIC_A", "__csrf", "NMTID"):
                found[cookie.name] = cookie.value
        current = config.load_cookies().get("netease") or {}
        changed = False
        for name, value in found.items():
            if current.get(name) != value:
                changed = True
            self.session.cookies.set(name, value, domain=".music.163.com")
        if changed:
            fresh = config.load_cookies()
            fresh.setdefault("netease", {}).update(found)
            config.save_json(config.COOKIES_FILE, fresh)
            try:
                os.chmod(config.COOKIES_FILE, 0o600)
            except OSError:
                pass
        self.logged_in = True
        self.key_ok = True
        self.last_error = ""
        return True

    def vip_info(self):
        try:
            j = self._get("/api/nuser/account/get", {})
        except Exception as exc:
            self.last_error = repr(exc)
            return {}
        prof = j.get("profile") or {}
        return {
            "nick": prof.get("nickname") or "",
            "uin": prof.get("userId") or prof.get("accountId") or "",
            "vip": int(prof.get("vipType") or 0) > 0,
            "vipType": prof.get("vipType"),
        }

    def ensure_fresh(self, force=False):
        global _NE_REFRESH_AT
        if not (config.load_cookies().get("netease") or {}).get("MUSIC_U"):
            self.key_ok = False
            return False
        if not force and time.time() - _NE_REFRESH_AT < _NE_REFRESH_INTERVAL:
            return self.key_ok is not False
        with _NE_REFRESH_LOCK:
            if not force and time.time() - _NE_REFRESH_AT < _NE_REFRESH_INTERVAL:
                return self.key_ok is not False
            ok = self.refresh()
            _NE_REFRESH_AT = time.time() if ok else time.time() - _NE_REFRESH_INTERVAL + 600
            return ok

    def _get(self, path, params):
        r = self.session.get(self.BASE + path, params=params, timeout=15)
        r.raise_for_status()
        return r.json()

    def search(self, query, limit=15):
        j = self._get("/api/search/get/web", {"s": query, "type": 1, "limit": limit, "offset": 0})
        songs = (j.get("result") or {}).get("songs") or []
        out = []
        for s in songs:
            album = s.get("album") or s.get("al") or {}
            out.append(Track(
                "netease", s["id"], s.get("name", ""),
                _names(s.get("artists") or s.get("ar")),
                album.get("name", ""),
                (s.get("duration") or s.get("dt") or 0) // 1000,
                vip=bool(s.get("fee")) and s.get("fee") != 0,
                cover=_thumb(album.get("picUrl", "")),
            ))
        return out

    def resolve(self, track, br=320000):
        self.ensure_fresh()
        j = self._get("/api/song/enhance/player/url", {"ids": json.dumps([int(track.id)]), "br": br})
        items = j.get("data") or []
        if items:
            return items[0].get("url") or None
        return None

    def lyrics(self, track):
        j = self._get("/api/song/lyric", {
            "id": track.id, "cp": "false", "lv": -1, "kv": -1, "tv": -1,
            "yv": 1, "ytv": -1, "yrv": -1,
        })
        return {
            "lrc": (j.get("lrc") or {}).get("lyric", ""),
            "trans": (j.get("tlyric") or {}).get("lyric", ""),
            "yrc": (j.get("yrc") or {}).get("lyric", ""),
        }

    def cover(self, track):
        j = self._get("/api/song/detail", {"ids": json.dumps([int(track.id)])})
        songs = j.get("songs") or []
        if songs:
            return _thumb((songs[0].get("album") or {}).get("picUrl") or "")
        return ""

    def daily_songs(self):
        params = {"timestamp": int(time.time() * 1000), "rnd": int(time.time() * 1000) % 1000000}
        headers = {"Referer": "https://music.163.com/", "Cache-Control": "no-cache", "Pragma": "no-cache"}
        items = []
        for path in ("/api/v1/discovery/recommend/songs", "/api/discovery/recommend/songs"):
            try:
                r = self.session.get(self.BASE + path, params=params, headers=headers, timeout=15)
                data = r.json()
            except Exception:
                continue
            items = data.get("recommend") or (data.get("data") or {}).get("dailySongs") or []
            if items:
                break
        if not items:
            return self.personalized_newsongs()
        out = []
        for s in items:
            if isinstance(s.get("song"), dict):
                s = s["song"]
            album = s.get("album") or s.get("al") or {}
            out.append(Track(
                "netease", s["id"], s.get("name", ""),
                _names(s.get("artists") or s.get("ar")),
                album.get("name", ""),
                (s.get("duration") or s.get("dt") or 0) // 1000,
                vip=bool(s.get("fee")),
                cover=_thumb(album.get("picUrl", "")),
            ))
        return out

    def personalized_newsongs(self, limit=30):
        try:
            j = self._get("/api/personalized/newsong", {"limit": limit})
        except Exception:
            return []
        out = []
        for item in j.get("result") or []:
            song = item.get("song") or {}
            if not song:
                continue
            album = song.get("album") or song.get("al") or {}
            out.append(Track(
                "netease", song["id"], song.get("name", ""),
                _names(song.get("artists") or song.get("ar")),
                album.get("name", ""),
                (song.get("duration") or song.get("dt") or 0) // 1000,
                vip=bool(song.get("fee")),
                cover=_thumb(album.get("picUrl", "")),
            ))
        return out

    def recommend_playlists(self, limit=20):
        j = self._get("/api/discovery/recommend/resource", {"timestamp": int(time.time() * 1000)})
        items = j.get("recommend") or []
        if not items:
            try:
                j = self._get("/api/personalized/playlist", {"limit": limit})
                items = j.get("result") or []
            except Exception:
                items = []
        out = []
        for p in items:
            out.append({
                "id": str(p.get("id")),
                "name": p.get("name", ""),
                "count": p.get("trackCount") or 0,
                "cover": p.get("picUrl", ""),
                "playcount": p.get("playcount") or p.get("playCount") or 0,
                "platform": "netease",
            })
        return out

    def account(self):
        j = self._get("/api/nuser/account/get", {})
        return j.get("account") or {}

    def my_playlists(self):
        uid = self.account().get("id")
        if not uid:
            return []
        j = self._get("/api/user/playlist", {"uid": uid, "limit": 1000, "offset": 0})
        return [
            {"id": str(p["id"]), "name": p.get("name", ""), "count": p.get("trackCount", 0)}
            for p in j.get("playlist", [])
        ]

    def playlist_tracks(self, pid):
        j = self._get("/api/v6/playlist/detail", {"id": pid, "n": 1000})
        tracks = (j.get("playlist") or {}).get("tracks") or []
        out = []
        for s in tracks:
            album = s.get("al") or s.get("album") or {}
            out.append(Track(
                "netease", s["id"], s.get("name", ""),
                _names(s.get("ar") or s.get("artists")),
                album.get("name", ""), (s.get("dt") or s.get("duration") or 0) // 1000,
                cover=_thumb(album.get("picUrl", "")),
            ))
        return out


def _g_tk(skey):
    h = 5381
    for ch in skey:
        h = (h + (h << 5) + ord(ch)) & 0x7FFFFFFF
    return h


class QQ:
    name = "qq"
    SEARCH = "https://c.y.qq.com/soso/fcgi-bin/search_for_qq_cp"
    MUSICU = "https://u.y.qq.com/cgi-bin/musicu.fcg"

    def __init__(self, raw=None):
        raw = raw if raw is not None else (config.load_cookies().get("qq") or {})
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": UA, "Referer": "https://y.qq.com/"})
        self.raw = {k: str(v) for k, v in raw.items() if v}
        for key, value in self.raw.items():
            self.session.cookies.set(key, value, domain=".qq.com")
        uin = str(raw.get("uin") or raw.get("wxuin") or raw.get("p_uin") or "")
        self.uin = "".join(c for c in uin if c.isdigit()) or "0"
        skey = self.raw.get("skey") or self.raw.get("p_skey") or ""
        self.g_tk = _g_tk(skey) if skey else 5381
        self.last_error = ""
        self.logged_in = bool(self.raw.get("qqmusic_key") or self.raw.get("qm_keyst"))
        self.key_ok = None

    def refresh(self):
        key = self.raw.get("qm_keyst") or self.raw.get("qqmusic_key")
        if self.uin == "0" or not key:
            self.last_error = "QQ 未登录"
            self.key_ok = False
            return False
        data = {"req1": {"module": "QQConnectLogin.LoginServer", "method": "QQLogin", "param": {
            "expired_in": 7776000, "musicid": self.uin, "musickey": key}}}
        raw = json.dumps(data, separators=(",", ":"), ensure_ascii=False)
        url = ("https://u6.y.qq.com/cgi-bin/musics.fcg?sign=" + _qq_sign(data) +
               "&format=json&inCharset=utf8&outCharset=utf-8&data=" + urllib.parse.quote(raw))
        try:
            r = self.session.get(url, headers={"Referer": "https://y.qq.com/"}, timeout=15)
            j = r.json()
        except Exception as exc:
            self.last_error = repr(exc)
            self.key_ok = False
            return False
        new_key = ((j.get("req1") or {}).get("data") or {}).get("musickey") or ""
        if not new_key:
            code = (j.get("req1") or {}).get("code")
            if self.check_login():
                self.last_error = f"QQ 自动续期不可用（code {code}），当前 key 仍有效"
                self.key_ok = True
                return True
            self.last_error = f"QQ 续期失败（code {code}），请重新登录"
            self.key_ok = False
            return False
        current = (config.load_cookies().get("qq") or {})
        current_key = current.get("qm_keyst") or current.get("qqmusic_key")
        if str(current.get("uin") or "") != self.uin or current_key != key:
            self.last_error = "QQ cookie 已更新，忽略旧续期"
            self.key_ok = False
            return False
        self.raw["qqmusic_key"] = new_key
        self.raw["qm_keyst"] = new_key
        for name in ("qqmusic_key", "qm_keyst"):
            self.session.cookies.set(name, new_key, domain=".qq.com")
        try:
            cookies = config.load_cookies()
            cookies["qq"] = dict(self.raw)
            config.save_json(config.COOKIES_FILE, cookies)
            os.chmod(config.COOKIES_FILE, 0o600)
        except Exception:
            pass
        self.logged_in = True
        self.key_ok = True
        self.last_error = ""
        return True

    def vip_info(self):
        try:
            r = self.session.get("https://c.y.qq.com/rsc/fcgi-bin/fcg_get_profile_homepage.fcg",
                                 params={"cid": 205360838, "userid": self.uin, "reqfrom": 1},
                                 headers={"Referer": "https://y.qq.com/portal/profile.html"},
                                 timeout=15)
            j = r.json()
        except Exception as exc:
            self.last_error = repr(exc)
            return {}
        cr = (j.get("data") or {}).get("creator") or {}
        return {
            "nick": cr.get("nick") or "",
            "uin": self.uin,
            "vip": None,
            "vipKnown": False,
            "lvinfo": cr.get("lvinfo"),
        }

    def check_login(self):
        if self.uin == "0":
            return False
        try:
            r = self.session.get("https://c.y.qq.com/rsc/fcgi-bin/fcg_get_profile_homepage.fcg",
                                 params={"cid": 205360838, "userid": self.uin, "reqfrom": 1},
                                 headers={"Referer": "https://y.qq.com/portal/profile.html"},
                                 timeout=10)
            return r.json().get("code") == 0
        except Exception:
            return False

    def ensure_fresh(self, force=False):
        global _QQ_REFRESH_AT
        if not (self.raw.get("qqmusic_key") or self.raw.get("qm_keyst")):
            self.key_ok = False
            return False
        if not force and time.time() - _QQ_REFRESH_AT < _QQ_REFRESH_INTERVAL:
            return self.key_ok is not False
        with _QQ_REFRESH_LOCK:
            if not force and time.time() - _QQ_REFRESH_AT < _QQ_REFRESH_INTERVAL:
                return self.key_ok is not False
            ok = self.refresh()
            _QQ_REFRESH_AT = time.time() if ok else time.time() - _QQ_REFRESH_INTERVAL + 600
            return ok

    def search(self, query, limit=15):
        r = self.session.get(self.SEARCH, params={
            "w": query, "format": "json", "p": 1, "n": limit,
            "new_json": 1, "catZhida": 1, "remoteplace": "txt.yqq.song",
        }, timeout=15)
        r.raise_for_status()
        songs = (((r.json().get("data") or {}).get("song") or {}).get("list")) or []
        out = []
        for s in songs:
            out.append(Track(
                "qq",
                s.get("mid") or s.get("songmid"),
                s.get("name") or s.get("songname", ""),
                _names(s.get("singer")),
                s.get("albumname", ""),
                s.get("interval", 0),
                vip=bool(s.get("pay", {}).get("pay_play")) if isinstance(s.get("pay"), dict) else False,
                cover=(f"https://y.gtimg.cn/music/photo_new/T002R300x300M000{s['albummid']}.jpg"
                       if s.get("albummid") else ""),
            ))
        return out

    def resolve(self, track):
        self.ensure_fresh()
        body = {
            "req_0": {"module": "vkey.GetVkeyServer", "method": "CgiGetVkey", "param": {
                "guid": "10000", "songmid": [track.id], "songtype": [0],
                "uin": self.uin, "loginflag": 1, "platform": "20",
            }},
            "comm": {"uin": int(self.uin), "format": "json", "ct": 24, "cv": 0},
        }
        r = self.session.get(self.MUSICU, params={"data": json.dumps(body)}, timeout=15)
        r.raise_for_status()
        data = ((r.json().get("req_0") or {}).get("data")) or {}
        sip = data.get("sip") or []
        result = None
        for item in data.get("midurlinfo") or []:
            purl = item.get("purl")
            result = item.get("result") or result
            if purl and sip:
                return sip[0] + purl
        if result in (104003, "104003"):
            self.last_error = "QQ 会员已过期/需购买数字专辑，或无版权（104003）"
        elif not self.last_error:
            self.last_error = "VIP/无版权或 QQ key 已过期，请重新登录"
        return None

    def lyrics(self, track):
        try:
            r = self.session.get("http://c.y.qq.com/lyric/fcgi-bin/fcg_query_lyric_new.fcg", params={
                "songmid": track.id, "pcachetime": int(time.time() * 1000),
                "g_tk": 5381, "loginUin": 0, "hostUin": 0, "inCharset": "utf8",
                "outCharset": "utf-8", "notice": 0, "platform": "yqq",
                "needNewCode": 0, "format": "json",
            }, headers={"Referer": "https://y.qq.com"}, timeout=15)
            data = r.json()

            def decode(value):
                if not value:
                    return ""
                try:
                    return base64.b64decode(value).decode("utf-8", "replace")
                except Exception:
                    return ""

            return {"lrc": decode(data.get("lyric", "")), "trans": decode(data.get("trans", ""))}
        except Exception:
            return {"lrc": "", "trans": ""}

    def cover(self, track):
        try:
            r = self.session.get("https://c.y.qq.com/v8/fcg-bin/fcg_play_single_song.fcg",
                                 params={"songmid": track.id, "format": "json"},
                                 headers={"Referer": "https://y.qq.com"}, timeout=15)
            data = r.json().get("data") or []
            if data:
                mid = (data[0].get("album") or {}).get("mid")
                if mid:
                    return f"https://y.gtimg.cn/music/photo_new/T002R300x300M000{mid}.jpg"
        except Exception:
            pass
        return ""

    def my_playlists(self):
        if self.uin == "0":
            self.last_error = "没有 uin（先 tmplayer cookie qq）"
            return []
        login_uin = self.uin if self.logged_in else 0
        try:
            r = self.session.get("https://c.y.qq.com/rsc/fcgi-bin/fcg_user_created_diss", params={
                "hostUin": 0, "hostuin": self.uin, "sin": 0, "size": 200,
                "g_tk": self.g_tk, "loginUin": login_uin, "format": "json",
                "inCharset": "utf8", "outCharset": "utf-8", "notice": 0,
                "platform": "yqq.json", "needNewCode": 0,
            }, headers={"Referer": "https://y.qq.com/portal/profile.html"}, timeout=15)
            r.encoding = "utf-8"
            data = r.json()
            if data.get("code") not in (None, 0):
                self.last_error = f"code {data.get('code')} {data.get('message') or data.get('msg') or ''}".strip()
            items = ((data.get("data") or {}).get("disslist")) or data.get("disslist") or []
            out = []
            for d in items:
                pid = d.get("dissid") or d.get("tid") or d.get("dirid")
                name = d.get("diss_name") or d.get("dissname") or ""
                count = d.get("song_cnt") if d.get("song_cnt") is not None else d.get("songnum", 0)
                if pid:
                    out.append({"id": str(pid), "name": name, "count": count})
            return out
        except Exception as exc:
            self.last_error = repr(exc)
            return []

    def playlist_tracks(self, pid, timeout=15):
        try:
            body = {
                "req": {"module": "music.srfDissInfo.aiDissInfo", "method": "uniform_get_Dissinfo", "param": {
                    "disstid": int(pid), "enc_host_uin": "", "tag": 1,
                    "userinfo": 1, "song_begin": 0, "song_num": 500,
                }},
                "comm": {"uin": int(self.uin), "format": "json", "ct": 24, "cv": 0},
            }
            r = self.session.get(self.MUSICU, params={"data": json.dumps(body)},
                                 headers={"Referer": "https://y.qq.com/"}, timeout=timeout)
            data = ((r.json().get("req") or {}).get("data")) or {}
            out = []
            for s in data.get("songlist") or []:
                album = s.get("album") or {}
                out.append(Track(
                    "qq", s.get("mid") or s.get("songmid"),
                    s.get("name") or s.get("songname", ""),
                    _names(s.get("singer")), album.get("name", ""), s.get("interval", 0),
                    cover=(f"https://y.gtimg.cn/music/photo_new/T002R300x300M000{album['mid']}.jpg"
                           if album.get("mid") else ""),
                ))
            return out
        except Exception as exc:
            self.last_error = repr(exc)
            return []

    def recommend_playlists(self, limit=10):
        try:
            r = self.session.get("https://c.y.qq.com/splcloud/fcgi-bin/fcg_get_diss_by_tag.fcg", params={
                "format": "json", "inCharset": "utf8", "outCharset": "utf-8", "notice": 0,
                "platform": "yqq.json", "needNewCode": 0, "categoryId": "10000000",
                "sortId": "5", "sin": 0, "ein": limit, "rnd": int(time.time() * 1000) % 100000,
            }, headers={"Referer": "https://y.qq.com/"}, timeout=15)
            r.encoding = "utf-8"
            data = r.json().get("data") or {}
            out = []
            for item in data.get("list") or []:
                out.append({
                    "id": str(item.get("dissid")),
                    "name": item.get("dissname", ""),
                    "count": 0,
                    "cover": item.get("imgurl", ""),
                    "platform": "qq",
                })
            return out
        except Exception as exc:
            self.last_error = repr(exc)
            return []

    def daily_songs(self, limit=15):
        playlists = self.recommend_playlists(limit=3)
        if not playlists:
            return []
        out = []
        seen = set()
        per = max(3, limit // len(playlists))
        for playlist in playlists:
            try:
                tracks = self.playlist_tracks(playlist["id"])
            except Exception:
                continue
            picked = 0
            for track in tracks:
                if track.key in seen:
                    continue
                seen.add(track.key)
                out.append(track)
                picked += 1
                if picked >= per:
                    break
            if len(out) >= limit:
                break
        return out[:limit]


REGISTRY = {"netease": Netease, "qq": QQ}


def make(platform):
    return REGISTRY[platform]()


def search_all(query, limit=10):
    results = []
    for platform in ("netease", "qq"):
        try:
            results.extend(make(platform).search(query, limit=limit))
        except Exception:
            continue
    return results
