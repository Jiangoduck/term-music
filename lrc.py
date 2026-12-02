import re

TIME_RE = re.compile(r"\[(\d{1,3}):(\d{1,2})(?:[.:](\d{1,3}))?\]")
META_RE = re.compile(r"\[(ti|ar|al|by|offset):(.*?)\]")
YRC_LINE_RE = re.compile(r"^\[(\d+),(\d+)\](.*)$")
YRC_SEG_RE = re.compile(r"\((\d+),(\d+),\d+\)([^(]*)")


def _seconds(mm, ss, frac):
    total = int(mm) * 60 + int(ss)
    if frac:
        if len(frac) == 1:
            total += int(frac) / 10
        elif len(frac) == 2:
            total += int(frac) / 100
        else:
            total += int(frac) / 1000
    return total


def _lrc_map(text, offset=0.0):
    out = {}
    for raw in text.splitlines():
        stamps = TIME_RE.findall(raw)
        if not stamps:
            continue
        content = raw[raw.rfind("]") + 1:].strip()
        for mm, ss, frac in stamps:
            out[round(_seconds(mm, ss, frac) + offset, 2)] = content
    return out


def _attach_trans(entries, trans_text):
    if not trans_text:
        return
    trans = _lrc_map(trans_text)
    for entry in entries:
        value = trans.get(entry["t"])
        if value is None:
            for when, text in trans.items():
                if abs(when - entry["t"]) <= 0.5:
                    value = text
                    break
        entry["trans"] = value or ""


def _synthesize(entries):
    n = len(entries)
    for i, entry in enumerate(entries):
        end = entries[i + 1]["t"] if i + 1 < n else entry["t"] + 4.0
        duration = max(0.5, end - entry["t"])
        chars = list(entry["text"])
        if not chars:
            entry["tokens"] = []
            continue
        step = duration / len(chars)
        entry["tokens"] = [
            {"t": entry["t"] + j * step, "d": step, "text": ch}
            for j, ch in enumerate(chars)
        ]


def parse_lrc(lrc_text, trans_text=""):
    if not lrc_text:
        return []
    entries = []
    offset = 0.0
    for raw in lrc_text.splitlines():
        line = raw.strip()
        if not line:
            continue
        meta = META_RE.match(line)
        if meta:
            if meta.group(1) == "offset":
                try:
                    offset = int(meta.group(2)) / 1000.0
                except ValueError:
                    pass
            continue
        stamps = TIME_RE.findall(line)
        if not stamps:
            continue
        content = line[line.rfind("]") + 1:].strip()
        for mm, ss, frac in stamps:
            entries.append({
                "t": round(_seconds(mm, ss, frac) + offset, 2),
                "text": content, "trans": "", "tokens": [],
            })
    entries.sort(key=lambda e: e["t"])
    _attach_trans(entries, trans_text)
    _synthesize(entries)
    return entries


def parse_yrc(yrc_text, trans_text=""):
    entries = []
    for raw in yrc_text.splitlines():
        match = YRC_LINE_RE.match(raw.strip())
        if not match:
            continue
        start = int(match.group(1)) / 1000.0
        tokens = []
        for seg_start, seg_dur, text in YRC_SEG_RE.findall(match.group(3)):
            tokens.append({
                "t": int(seg_start) / 1000.0,
                "d": int(seg_dur) / 1000.0,
                "text": text,
            })
        content = "".join(tk["text"] for tk in tokens).strip()
        entries.append({
            "t": round(start, 2), "text": content, "trans": "", "tokens": tokens,
        })
    entries.sort(key=lambda e: e["t"])
    _attach_trans(entries, trans_text)
    return entries


def parse(lrc_text, trans_text="", yrc_text=""):
    if yrc_text:
        entries = parse_yrc(yrc_text, trans_text)
        if entries:
            return entries
    return parse_lrc(lrc_text, trans_text)


def active_index(entries, position):
    if not entries:
        return -1
    idx = -1
    for i, entry in enumerate(entries):
        if entry["t"] <= position + 0.15:
            idx = i
        else:
            break
    return idx
