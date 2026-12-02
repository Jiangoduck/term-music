import getpass
import glob
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time

import requests
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

import config

UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"
SESSION_COOKIES = ("MUSIC_U", "MUSIC_A", "__csrf", "NMTID")
POLL_URL = "https://music.163.com/api/login/qrcode/client/login"
FIREFOX_GLOB = os.path.expanduser("~/.mozilla/firefox/*/cookies.sqlite")
EAPI_KEY = b"e82ckenh8dichen8"
EAPI_HEADERS = {
    "User-Agent": "NeteaseMusic/9.1.20.240823160749(8009020);Dalvik/2.1.0",
    "Cookie": "os=pc; appver=9.1.20; osver=Linux",
    "Referer": "https://music.163.com/",
}


def _eapi_params(path, data):
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    digest = hashlib.md5(f"nobody{path}use{text}md5forencrypt".encode()).hexdigest()
    raw = f"{path}-36cd479b6b5-{text}-36cd479b6b5-{digest}".encode()
    pad = 16 - len(raw) % 16
    raw += bytes([pad]) * pad
    enc = Cipher(algorithms.AES(EAPI_KEY), modes.ECB()).encryptor()
    return (enc.update(raw) + enc.finalize()).hex().upper()


def eapi_call(session, path, data):
    url = "https://music.163.com/eapi" + path[4:]
    response = session.post(url, data={"params": _eapi_params(path, data)}, timeout=15)
    return response.json()


def save_netease(session):
    found = {}
    for c in session.cookies:
        if c.name in SESSION_COOKIES:
            found[c.name] = c.value
    cookies = config.load_cookies()
    cookies.setdefault("netease", {}).update(found)
    config.save_json(config.COOKIES_FILE, cookies)
    os.chmod(config.COOKIES_FILE, 0o600)
    return found


def netease_sms(send_code=True):
    session = requests.Session()
    session.headers.update(EAPI_HEADERS)
    print("网易云 · 手机号验证码登录", flush=True)
    try:
        phone = input("手机号（留空取消）: ").strip()
    except (EOFError, KeyboardInterrupt):
        phone = ""
    phone = "".join(c for c in phone if c.isdigit())
    if not phone:
        print("已取消")
        return False
    try:
        country = input("国家区号 [86]（不带 +）: ").strip() or "86"
    except (EOFError, KeyboardInterrupt):
        country = "86"
    country = "".join(c for c in country if c.isdigit()) or "86"

    if send_code:
        try:
            sent = eapi_call(session, "/api/sms/captcha/sent", {"cellphone": phone, "ctcode": country})
        except Exception as exc:
            print("发送验证码失败:", exc, flush=True)
            return False
        if sent.get("code") != 200:
            print(f"发送验证码失败(code {sent.get('code')})：{sent.get('message') or sent}", flush=True)
            if sent.get("code") == 406:
                print("  → 发码太频繁被限流：等几分钟，或加 --no-send 用已有验证码登录", flush=True)
            if "安全风险" in str(sent.get("message", "")):
                print("  → 代理/VPN 出口被风控：关掉 Clash TUN 或加 DIRECT 规则后重试", flush=True)
            return False
        print("验证码已发送，请查收短信（有效期几分钟，尽快输入）", flush=True)
    else:
        print("跳过发码，直接用手上已有的验证码登录", flush=True)

    try:
        captcha = input("输入验证码（留空取消）: ").strip()
    except (EOFError, KeyboardInterrupt):
        captcha = ""
    if not captcha:
        print("已取消")
        return False

    try:
        data = eapi_call(session, "/api/login/cellphone", {
            "phone": phone, "countrycode": country,
            "captcha": captcha, "rememberLogin": "true",
        })
    except Exception as exc:
        print("登录请求失败:", exc, flush=True)
        return False
    if data.get("code") != 200:
        message = data.get("message") or data.get("msg") or data
        print(f"登录失败(code {data.get('code')})：{message}", flush=True)
        if "安全风险" in str(message):
            print("  → 代理/VPN 出口被风控：关掉 Clash TUN 或给网易加 DIRECT 规则后重试", flush=True)
        return False

    save_netease(session)
    who = verify_account(session)
    print(f"登录成功：{who}" if who else "登录成功（cookie 已保存）", flush=True)
    return True


def show_qr(text):
    try:
        sys.stdout.flush()
        subprocess.run(["qrencode", "-t", "ANSIUTF8", text], check=True)
        return True
    except (OSError, subprocess.CalledProcessError):
        return False


def collect_cookies(session, response):
    found = {}
    for jar in (session.cookies, response.cookies):
        for c in jar:
            if c.name in SESSION_COOKIES:
                found[c.name] = c.value
    raw = response.headers.get("Set-Cookie", "")
    for name in SESSION_COOKIES:
        m = re.search(rf"{name}=([^;]+)", raw)
        if m:
            found.setdefault(name, m.group(1))
    return found


def verify_account(session):
    try:
        data = session.get("https://music.163.com/api/nuser/account/get", timeout=10).json()
    except Exception:
        return ""
    profile = data.get("profile") or {}
    account = data.get("account") or {}
    if profile.get("nickname"):
        return profile["nickname"]
    if account.get("id"):
        return f"uid {account['id']}"
    return ""


def firefox_cookies(needles):
    rows = []
    for db in glob.glob(FIREFOX_GLOB):
        tmpdir = tempfile.mkdtemp(prefix="tmplayer-cookies-")
        try:
            target = os.path.join(tmpdir, "cookies.sqlite")
            shutil.copy2(db, target)
            for suffix in ("-wal", "-shm"):
                if os.path.exists(db + suffix):
                    shutil.copy2(db + suffix, target + suffix)
            con = sqlite3.connect(target)
            rows.extend(con.execute("SELECT name, value, host FROM moz_cookies").fetchall())
            con.close()
        except Exception:
            continue
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)
    return [(n, v, h) for n, v, h in rows if any(x in (h or "") for x in needles)]


def netease_qr():
    session = requests.Session()
    session.headers.update({"User-Agent": UA, "Referer": "https://music.163.com/"})
    print("正在获取登录二维码…", flush=True)
    try:
        key = session.get("https://music.163.com/api/login/qrcode/unikey",
                          params={"type": 1}, timeout=10).json().get("unikey")
    except Exception as exc:
        print("获取二维码失败:", exc, flush=True)
        return False
    if not key:
        print("获取二维码失败（接口没返回 unikey）", flush=True)
        return False

    url = f"https://music.163.com/login?codekey={key}"
    print("用「网易云音乐」App 扫描下方二维码：\n", flush=True)
    if not show_qr(url):
        print("（没有 qrencode，用手机打开这个链接）", flush=True)
    print(url, "\n", flush=True)
    print("等待扫码…（在手机上还要点「确认登录」；Ctrl-C 取消）", flush=True)

    deadline = time.time() + 180
    last = None
    while time.time() < deadline:
        try:
            response = session.get(POLL_URL, params={"key": key, "type": 1}, timeout=10)
            data = response.json()
        except Exception as exc:
            if last != "err":
                print("  轮询异常，重试中:", exc, flush=True)
                last = "err"
            time.sleep(2)
            continue

        code = data.get("code")
        if code != last:
            if code == 801:
                print("  等待扫码…", flush=True)
            elif code == 802:
                print("  已扫描，请在手机上点「确认登录」…", flush=True)
            elif code == 800:
                print("二维码已过期，请重新运行: tmplayer login netease", flush=True)
                return False
            elif code == 803:
                print("  手机已确认，正在保存登录态…", flush=True)
            else:
                print(f"  网易拦截了扫码登录（code {code}）：{data.get('message', '')}", flush=True)
                print("  改用 cookie: tmplayer cookie netease", flush=True)
                return False
            last = code

        if code == 803:
            found = collect_cookies(session, response)
            cookies = config.load_cookies()
            block = cookies.setdefault("netease", {})
            block.update(found)
            config.save_json(config.COOKIES_FILE, cookies)
            os.chmod(config.COOKIES_FILE, 0o600)
            who = verify_account(session)
            print(f"登录成功：{who}" if who else "登录成功（cookie 已保存）", flush=True)
            return True

        time.sleep(2)

    print("等待超时（3 分钟），请改用: tmplayer cookie netease", flush=True)
    return False


def netease_password():
    session = requests.Session()
    session.headers.update(EAPI_HEADERS)
    print("网易云 · 手机号密码登录", flush=True)
    try:
        phone = input("手机号（留空取消）: ").strip()
    except (EOFError, KeyboardInterrupt):
        phone = ""
    phone = "".join(c for c in phone if c.isdigit())
    if not phone:
        print("已取消")
        return False
    try:
        country = input("国家区号 [86]（不带 +）: ").strip() or "86"
    except (EOFError, KeyboardInterrupt):
        country = "86"
    country = "".join(c for c in country if c.isdigit()) or "86"
    try:
        password = getpass.getpass("账号密码（输入不显示）: ")
    except (EOFError, KeyboardInterrupt):
        password = ""
    if not password:
        print("已取消")
        return False

    data = {
        "phone": phone, "countrycode": country,
        "password": hashlib.md5(password.encode()).hexdigest(),
        "rememberLogin": "true",
    }
    try:
        result = eapi_call(session, "/api/login/cellphone", data)
    except Exception as exc:
        print("登录请求失败:", exc, flush=True)
        return False
    if result.get("code") != 200:
        message = result.get("message") or result.get("msg") or result
        print(f"登录失败(code {result.get('code')})：{message}", flush=True)
        if "安全风险" in str(message):
            print("  → 代理/VPN 出口被风控，确认网易走直连后重试", flush=True)
        elif result.get("code") in (501, 502):
            print("  → 需要短信验证：改用 tmplayer login netease（验证码）", flush=True)
        return False

    save_netease(session)
    who = verify_account(session)
    print(f"登录成功：{who}" if who else "登录成功（cookie 已保存）", flush=True)
    return True


def netease_cookie(from_firefox=False):
    value = ""
    if from_firefox:
        for name, val, _host in firefox_cookies(["music.163.com"]):
            if name == "MUSIC_U":
                value = val
                print("已从 Firefox 读到 MUSIC_U", flush=True)
                break
        if not value:
            print("Firefox 里没找到 MUSIC_U（要先用 Firefox 登录 music.163.com）", flush=True)
    if not value:
        print("手动获取 MUSIC_U：")
        print("  1) 浏览器打开 https://music.163.com 并登录")
        print("  2) F12 → Application/存储 → Cookies → https://music.163.com")
        print("  3) 复制 MUSIC_U 的值")
        try:
            value = input("粘贴 MUSIC_U（留空取消）: ").strip()
        except (EOFError, KeyboardInterrupt):
            value = ""
    if not value:
        print("已取消")
        return False

    cookies = config.load_cookies()
    cookies.setdefault("netease", {})["MUSIC_U"] = value
    config.save_json(config.COOKIES_FILE, cookies)
    os.chmod(config.COOKIES_FILE, 0o600)

    session = requests.Session()
    session.headers.update({"User-Agent": UA, "Referer": "https://music.163.com/"})
    session.cookies.set("MUSIC_U", value, domain=".music.163.com")
    who = verify_account(session)
    print(f"已保存 MUSIC_U。账号校验: {who}" if who else "已保存 MUSIC_U，但账号校验没通过（cookie 可能不完整）", flush=True)
    return True


def qq_cookie(from_firefox=False):
    got = {}
    if from_firefox:
        for name, val, _host in firefox_cookies(["qq.com"]):
            got[name] = val
        if got.get("qqmusic_key") or got.get("qm_keyst"):
            print("已从 Firefox 读到 QQ cookie", flush=True)
    if not (got.get("qqmusic_key") or got.get("qm_keyst")):
        print("QQ 音乐 cookie 获取：")
        print("  1) 浏览器打开 https://y.qq.com 并登录")
        print("  2) F12 → Network → 任意 y.qq.com 请求 → Request Headers")
        print("  3) 复制整个 Cookie 值，直接粘贴到下面")
        try:
            line = input("粘贴整行 Cookie（回车改为分项输入）: ").strip()
        except (EOFError, KeyboardInterrupt):
            line = ""
        if line:
            for part in line.split(";"):
                if "=" in part:
                    k, v = part.split("=", 1)
                    got[k.strip()] = v.strip()
    if not (got.get("qqmusic_key") or got.get("qm_keyst")):
        try:
            uin = input("uin（可留空）: ").strip()
        except (EOFError, KeyboardInterrupt):
            uin = ""
        try:
            key = input("qqmusic_key / qm_keyst（留空取消）: ").strip()
        except (EOFError, KeyboardInterrupt):
            key = ""
        if uin:
            got["uin"] = uin
        if key:
            got["qqmusic_key"] = key
    if not (got.get("qqmusic_key") or got.get("qm_keyst")):
        print("已取消")
        return False

    cookies = config.load_cookies()
    block = cookies.setdefault("qq", {})
    block.update(got)
    config.save_json(config.COOKIES_FILE, cookies)
    os.chmod(config.COOKIES_FILE, 0o600)
    print(f"已保存 QQ cookie（{len(got)} 项，uin={block.get('uin', '')}）", flush=True)
    return True


def qq():
    qq_cookie(False)
    return True
