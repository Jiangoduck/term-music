import os

import browsers
import config
import sources


def _with_qq(candidate):
    q = sources.QQ(candidate["cookies"])
    info = q.vip_info()
    if not info.get("nick"):
        return None
    candidate["info"] = info
    return candidate


def _with_netease(candidate):
    n = sources.Netease(candidate["cookies"])
    info = n.vip_info()
    if not info.get("nick"):
        return None
    candidate["info"] = info
    return candidate


def _best(candidates):
    valid = [c for c in candidates if c.get("info")]
    vips = [c for c in valid if c["info"].get("vip")]
    return (vips or valid or [None])[0]


def _logged(platform, current):
    if platform == "qq":
        return bool(current.get("qqmusic_key") or current.get("qm_keyst"))
    return bool(current.get("MUSIC_U"))


def import_best():
    if not browsers.available():
        return {"qq": None, "netease": None, "changed": False,
                "error": "缺少 browser-cookie3（pip install browser-cookie3）"}
    found = browsers.scan()
    chosen = {
        "qq": _best([c for c in (_with_qq(x) for x in found["qq"]) if c]),
        "netease": _best([c for c in (_with_netease(x) for x in found["netease"]) if c]),
    }
    cookies = config.load_cookies()
    changed = False
    result = {"qq": None, "netease": None, "changed": False,
              "error": found.get("error", "")}
    for platform in ("qq", "netease"):
        candidate = chosen[platform]
        if not candidate:
            continue
        info = candidate["info"]
        current = cookies.get(platform) or {}
        save = bool(info.get("vip")) or not _logged(platform, current)
        result[platform] = {
            "browser": candidate["browser"],
            "nick": info.get("nick", ""),
            "vip": bool(info.get("vip")),
            "saved": save,
        }
        if save:
            cookies[platform] = candidate["cookies"]
            changed = True
    if changed:
        config.save_json(config.COOKIES_FILE, cookies)
        try:
            os.chmod(config.COOKIES_FILE, 0o600)
        except OSError:
            pass
    result["changed"] = changed
    return result
