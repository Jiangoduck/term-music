import glob
import os
import sys

try:
    import browser_cookie3
except Exception:
    browser_cookie3 = None

QQ_FIELDS = {
    "uin", "qqmusic_key", "qm_keyst", "login_type", "tmeLoginType", "qlogin_uid",
    "psrf_qqaccess_token", "psrf_qqrefresh_token", "psrf_qqopenid", "psrf_qqunionid",
    "psrf_musickey_createtime", "psrf_access_token_expiresAt", "euin",
    "music_ignore_pskey", "skey", "p_skey",
}
NE_FIELDS = {"MUSIC_U", "__csrf", "NMTID", "MUSIC_A"}


def available():
    return browser_cookie3 is not None


def _roots():
    home = os.path.expanduser("~")
    roots = []
    if sys.platform == "win32":
        local = os.environ.get("LOCALAPPDATA", "")
        appdata = os.environ.get("APPDATA", "")
        roots += [
            ("chrome", "Chrome", os.path.join(local, "Google", "Chrome", "User Data")),
            ("chromium", "Chromium", os.path.join(local, "Chromium", "User Data")),
            ("edge", "Edge", os.path.join(local, "Microsoft", "Edge", "User Data")),
            ("brave", "Brave", os.path.join(local, "BraveSoftware", "Brave-Browser", "User Data")),
            ("vivaldi", "Vivaldi", os.path.join(local, "Vivaldi", "User Data")),
        ]
        firefox = os.path.join(appdata, "Mozilla", "Firefox", "Profiles")
    elif sys.platform == "darwin":
        support = os.path.expanduser("~/Library/Application Support")
        roots += [
            ("chrome", "Chrome", os.path.join(support, "Google", "Chrome")),
            ("chromium", "Chromium", os.path.join(support, "Chromium")),
            ("edge", "Edge", os.path.join(support, "Microsoft Edge")),
            ("brave", "Brave", os.path.join(support, "BraveSoftware", "Brave-Browser")),
            ("vivaldi", "Vivaldi", os.path.join(support, "Vivaldi")),
        ]
        firefox = os.path.join(support, "Firefox", "Profiles")
    else:
        roots += [
            ("chrome", "Chrome", os.path.join(home, ".config/google-chrome")),
            ("chromium", "Chromium", os.path.join(home, ".config/chromium")),
            ("edge", "Edge", os.path.join(home, ".config/microsoft-edge")),
            ("brave", "Brave", os.path.join(home, ".config/BraveSoftware/Brave-Browser")),
            ("vivaldi", "Vivaldi", os.path.join(home, ".config/vivaldi")),
        ]
        firefox = os.path.join(home, ".mozilla/firefox")
    for browser, label, root in roots:
        for profile in sorted(glob.glob(os.path.join(root, "*"))):
            if not os.path.isdir(profile):
                continue
            for name in ("Network/Cookies", "Cookies"):
                path = os.path.join(profile, name)
                if os.path.isfile(path):
                    yield browser, label + " " + os.path.basename(profile), path
                    break
    for db in sorted(glob.glob(os.path.join(firefox, "*", "cookies.sqlite"))):
        yield "firefox", "Firefox " + os.path.basename(os.path.dirname(db)), db


def _load(browser, path):
    fn = getattr(browser_cookie3, browser, None)
    if fn is None:
        return None
    try:
        return fn(cookie_file=path)
    except Exception:
        return None


def _domain_ok(domain, suffix):
    domain = (domain or "").lstrip(".").lower()
    return domain == suffix or domain.endswith("." + suffix)


def _extract(jar, suffix, fields):
    out = {}
    for cookie in jar:
        if cookie.value and _domain_ok(cookie.domain, suffix) and cookie.name in fields:
            out[cookie.name] = cookie.value
    return out


def _qq_ok(cookies):
    return bool(cookies.get("uin") and (cookies.get("qqmusic_key") or cookies.get("qm_keyst")))


def _ne_ok(cookies):
    return bool(cookies.get("MUSIC_U"))


def scan():
    if not browser_cookie3:
        return {"qq": [], "netease": [], "error": "缺少 browser-cookie3（pip install browser-cookie3）"}
    qq, netease = [], []
    seen_qq, seen_ne = set(), set()
    for browser, label, path in _roots():
        jar = _load(browser, path)
        if jar is None:
            continue
        q = _extract(jar, "qq.com", QQ_FIELDS)
        if _qq_ok(q):
            sig = (q.get("uin"), q.get("qqmusic_key") or q.get("qm_keyst"))
            if sig not in seen_qq:
                seen_qq.add(sig)
                qq.append({"browser": label, "cookies": q})
        n = _extract(jar, "163.com", NE_FIELDS)
        if _ne_ok(n):
            sig = n.get("MUSIC_U")
            if sig not in seen_ne:
                seen_ne.add(sig)
                netease.append({"browser": label, "cookies": n})
    return {"qq": qq, "netease": netease, "error": ""}
