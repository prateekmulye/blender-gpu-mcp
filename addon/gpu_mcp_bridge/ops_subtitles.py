"""Subtitle files: SubRip (.srt) and WebVTT (.vtt) to and from text strips.

A cue becomes one text strip and the other way round. Times are kept to the
frame: a file written from an edit and read back lands on the same frames.
Same rules as ops.py: bounded arguments, workspace-only paths, no eval/exec.
"""

import html
import math
import os
import re
import tempfile
from fractions import Fraction

import bpy

from . import outputs
from .ops import OpError, _choice, _int, _num, _path, _scene
from .ops_editorial import _scene_fps, _which_scene
from .ops_video import MAX_CHANNEL, MAX_FRAME, _sed

SUB_EXT = (".srt", ".vtt")
MAX_CUES = 10000
CLOCK = r"(?:(\d{1,3}):)?(\d{1,2}):(\d{1,2})[,.](\d{1,3})"
TIMES = rf"^\s*{CLOCK}\s*-->\s*{CLOCK}(?:\s+(.*))?$"
# Common delivery limits (Netflix's English timed text guide uses 42 characters, 2 lines and 20 characters per second).
LINE, LINES, SPEED, SHORT, LONG = 42, 2, 20, Fraction(5, 6), 7


def _read(path):
    if os.path.getsize(path) > 16 << 20:
        raise OpError("the file is larger than 16 MB")
    with open(path, "rb") as f:
        raw = f.read()
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16", "replace"), None
    try:
        return raw.decode("utf-8-sig"), None
    except UnicodeDecodeError:
        return raw.decode("cp1252", "replace"), "the file is not UTF-8; it was read as Western European text, so check accents"


def _clock(groups):
    h, m, s, ms = groups
    if int(m) > 59 or int(s) > 59:
        return None
    return Fraction((int(h or 0) * 60 + int(m)) * 60 + int(s)) + Fraction(int(ms.ljust(3, "0")), 1000)


def _cues(text, vtt):
    """[(start, end, words, look)] in seconds, and what could not be used."""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    if vtt and not lines[0].startswith("WEBVTT"):
        raise OpError("a WebVTT file must start with WEBVTT")
    out, bad, lost, i = [], [], set(), 0
    while i < len(lines):
        m = re.match(TIMES, lines[i])
        if not m:
            if "-->" in lines[i]:
                bad.append(f"line {i + 1}: {lines[i].strip()[:60]}")
            i += 1
            continue
        at, i, words = i + 1, i + 1, []
        while i < len(lines) and lines[i].strip():
            if re.match(TIMES, lines[i]):  # no blank line before the next cue: its number is not text
                if words and words[-1].strip().isdigit():
                    words.pop()
                break
            words.append(lines[i].strip())
            i += 1
        start, end = _clock(m.groups()[:4]), _clock(m.groups()[4:8])
        if start is None or end is None or end <= start:
            bad.append(f"line {at}: the times are not in order")
            continue
        body, look = _plain("\n".join(words), m[9] or "", vtt, lost)
        if body:
            if len(out) >= MAX_CUES:
                raise OpError(f"the file has more than {MAX_CUES} subtitles")
            out.append((start, end, body[:2000], look))
    if not out:
        raise OpError("no subtitles found in the file" + (f" ({bad[0]})" if bad else ""))
    return sorted(out, key=lambda c: c[:2]), bad, sorted(lost)


def _plain(body, settings, vtt, lost):
    look = {}
    spot = re.search(r"\{\\an(\d)\}", body)
    if spot:
        look["top"] = int(spot[1]) >= 7
    body = re.sub(r"\{\\[^}]*\}", "", body)
    line = re.search(r"\bline:(-?\d+(?:\.\d+)?)(%?)", settings)
    if line and vtt:
        v = float(line[1])
        look["top"] = v < 50 if line[2] else 0 <= v < 6
    for tag, key in (("i", "italic"), ("b", "bold")):
        whole = re.fullmatch(rf"\s*<{tag}>(.*)</{tag}>\s*", body, re.S | re.I)
        if whole and not re.search(rf"</?{tag}>", whole[1], re.I):
            look[key], body = True, whole[1]
            for t2, k2 in (("i", "italic"), ("b", "bold")):
                inner = re.fullmatch(rf"\s*<{t2}>(.*)</{t2}>\s*", body, re.S | re.I)
                if inner and not re.search(rf"</?{t2}>", inner[1], re.I):
                    look[k2], body = True, inner[1]
    known = r"</?(?:i|b|u|s|c|v|font|lang|ruby|rt)(?:[\s.][^>]*)?>" + (r"|<\d[\d:.]*>" if vtt else "")
    if re.search(known, body, re.I):
        lost.add("styling of part of a subtitle")
        body = re.sub(known, "", body, flags=re.I)
    if vtt:
        body = html.unescape(body)
    return body.strip(), look


def op_subtitles_import(args):
    path = _path(args, "path", SUB_EXT, must_exist=True)
    sc = _which_scene(args)
    fps, vtt = _scene_fps(sc), path.lower().endswith(".vtt")
    text, warning = _read(path)
    cues, bad, lost = _cues(text, vtt)
    offset = Fraction(_num(args, "offset_seconds", 0, -360000, 360000)).limit_denominator(1000)
    start = _int(args, "start", sc.frame_start, 0, MAX_FRAME)
    height = sc.render.resolution_y
    size = _num(args, "font_size", max(12, round(height / 18)), 1, 2000)
    back = _choice(args, "background", "box", ("box", "outline", "none"))
    spans, skipped = [], 0
    for a, b, words, look in cues:
        x, y = start + round((a + offset) * fps), start + round((b + offset) * fps)
        if x < 0 or y > MAX_FRAME or a + offset < 0:
            skipped += 1
            continue
        spans.append((x, max(x + 1, y), words, look))
    if not spans:
        raise OpError("every subtitle falls outside the timeline; check offset_seconds")
    sed = _sed(sc)
    busy = [(s.channel, s.left_handle, s.right_handle) for s in sed.strips]
    lo, hi = min(s[0] for s in spans), max(s[1] for s in spans)
    lanes = []  # end frame of the last subtitle on each channel; two at once need two channels
    where = []
    for x, y, *_ in spans:
        lane = next((i for i, end in enumerate(lanes) if end <= x), len(lanes))
        lanes[lane:lane + 1] = [y]
        where.append(lane)
    if "channel" in args:
        base = _int(args, "channel", 1, 1, MAX_CHANNEL)
        if any(base <= c < base + len(lanes) and a < hi and lo < b for c, a, b in busy):
            raise OpError(f"channel {base} already has strips there; leave channel out to use a free one")
    else:
        base = max((c for c, *_ in busy), default=0) + 1
    if base + len(lanes) - 1 > MAX_CHANNEL:
        raise OpError("no free channels left")
    stem = os.path.splitext(os.path.basename(path))[0][:40]
    for n, ((x, y, words, look), lane) in enumerate(zip(spans, where), 1):
        s = sed.strips.new_effect(name=f"{stem} {n:04d}", type="TEXT", channel=base + lane, frame_start=x, length=y - x)
        top = look.get("top", False)
        s.text, s.font_size, s.blend_type, s.wrap_width = words, size, "ALPHA_OVER", 0.9
        s.alignment_x, s.anchor_x, s.anchor_y = "CENTER", "CENTER", "TOP" if top else "BOTTOM"
        step = 0.12 * lane
        s.location = (0.5, 0.94 - step if top else 0.06 + step)
        s.use_box, s.use_outline = back == "box", back == "outline"
        s.use_italic, s.use_bold = look.get("italic", False), look.get("bold", False)
    sed.channels[base].name = stem[:63]
    notes = [x for x in (warning, *(f"dropped: {x}" for x in lost)) if x]
    return {"scene": sc.name, "subtitles": len(spans), "channels": list(range(base, base + len(lanes))), "frames": [lo, hi - 1],
            **({"outside_timeline": skipped} if skipped else {}), **({"not_read": bad[:20]} if bad else {}), **({"notes": notes} if notes else {})}


def _stamp(seconds, vtt):
    ms = math.floor(seconds * 1000 + Fraction(1, 2))
    return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02}{'.' if vtt else ','}{ms % 1000:03}"


def op_subtitles_export(args):
    out = _path(args, "output", SUB_EXT)
    sc = _which_scene(args)
    fps, vtt = _scene_fps(sc), out.lower().endswith(".vtt")
    zero = _int(args, "start", sc.frame_start, 0, MAX_FRAME)
    offset = Fraction(_num(args, "offset_seconds", 0, 0, 360000)).limit_denominator(1000)
    wanted = args.get("channels")
    if wanted is not None and (not isinstance(wanted, list) or not all(isinstance(c, int) and 1 <= c <= MAX_CHANNEL for c in wanted)):
        raise OpError(f"channels must list numbers from 1 to {MAX_CHANNEL}")
    sed = sc.sequence_editor
    strips = [s for s in (sed.strips_all if sed else ()) if s.type == "TEXT" and s.text.strip() and not s.mute
              and not (s.parent_meta() is None and sed.channels[s.channel].mute) and (wanted is None or s.channel in wanted)]
    if not strips:
        raise OpError("no text strips to write" + (f" on channels {wanted}" if wanted else ""))
    early = [s.name for s in strips if s.left_handle < zero]
    strips = sorted((s for s in strips if s.left_handle >= zero), key=lambda s: (s.left_handle, s.right_handle, -s.location[1]))
    if not strips:
        raise OpError(f"every text strip starts before frame {zero}")
    blocks, review = [], []
    for n, s in enumerate(strips, 1):
        a, b = Fraction(s.left_handle - zero) / fps + offset, Fraction(s.right_handle - zero) / fps + offset
        rows = [x.strip() for x in s.text.replace("\r", "\n").split("\n") if x.strip()]  # a blank line would end the subtitle
        rows = [x.replace("-->", "->") for x in rows]
        body = "\n".join(html.escape(x, quote=False) if vtt else x for x in rows)
        for flag, tag in ((s.use_italic, "i"), (s.use_bold, "b")):
            body = f"<{tag}>{body}</{tag}>" if flag else body
        top = s.location[1] > 0.6
        head = f"{_stamp(a, vtt)} --> {_stamp(b, vtt)}" + (" line:5%" if vtt and top else "")
        blocks.append(f"{n}\n{head}\n{'' if vtt or not top else '{' + chr(92) + 'an8}'}{body}\n")
        long, chars = b - a, sum(map(len, rows))
        why = [w for bad, w in ((max(map(len, rows)) > LINE, f"a line of {max(map(len, rows))} characters (limit {LINE})"), (len(rows) > LINES, f"{len(rows)} lines (limit {LINES})"),
                                (chars / long > SPEED, f"{float(chars / long):.0f} characters per second (limit {SPEED})"),
                                (long < SHORT, f"on screen for {float(long):.2f} s (at least 0.83)"), (long > LONG, f"on screen for {float(long):.1f} s (at most {LONG})")) if bad]
        if why:
            review.append({"subtitle": n, "strip": s.name, "why": "; ".join(why)})
    fd, staged = tempfile.mkstemp(prefix=".bgmcp-sub-", dir=os.path.dirname(out))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(("WEBVTT\n\n" if vtt else "") + "\n".join(blocks))
        os.chmod(staged, 0o644)
        outputs.move(staged, out)
    finally:
        if os.path.exists(staged):
            os.remove(staged)
    return {"output": out, "subtitles": len(strips), "frames": [strips[0].left_handle, max(s.right_handle for s in strips) - 1], "to_review": len(review),
            **({"review": review[:20]} if review else {}), **({"before_start": early[:20]} if early else {})}


OPS = {
    "subtitles_import": op_subtitles_import,
    "subtitles_export": op_subtitles_export,
}
