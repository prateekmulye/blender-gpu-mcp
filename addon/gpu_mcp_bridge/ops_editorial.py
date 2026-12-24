"""Editorial exchange: the sequencer's edit to and from other editing programs,
as OpenTimelineIO (.otio) and CMX 3600 edit decision lists (.edl).

Both formats go through one plain description of a cut (tracks of clips, in
exact fractions of a frame), so an edit, a file and an imported file can be
compared frame by frame.

Blender 5.3 has its own OTIO exporter, but it drops speed changes, reversed
clips, dissolves between channels and the timecode inside the media. This
module works those out itself and only asks that exporter for the parts it does
well: each clip's transform, crop, opacity and volume as DaVinci Resolve and
Blender store them.

A timeline file can name any path. Media is only opened from inside the
workspace. Same rules as ops.py otherwise: bounded arguments, workspace-only
paths, no eval/exec.
"""

import json
import math
import os
import re
import shutil
import struct
import tempfile
from fractions import Fraction
from types import SimpleNamespace

import bpy

from . import ops as _ops
from . import outputs
from .ops import OpError, _choice, _guard_output_path, _int, _name, _path, _scene
from .ops_handoff import _Saved
from .ops_video import IMAGE_EXT, MAX_CHANNEL, MOVIE_EXT, SOUND_EXT, _sed

EDIT_EXT = (".otio", ".edl")
JOINS = {"CROSS": "cross", "GAMMA_CROSS": "gamma_cross", "WIPE": "wipe"}
MEDIA = ("movie", "sequence", "still", "sound", "scene", "offline")
MAX_FILE = 64 << 20
MAX_CLIPS = 20000
MAX_INDEX = 100000
# Strip settings that a file written here brings back. The rest of a strip stays in the .blend.
KEEP = ("alpha_mode", "blend_type", "blend_alpha", "color_multiply", "color_saturation", "multiply_alpha", "strobe",
        "use_flip_x", "use_flip_y", "use_deinterlace", "volume", "pan", "pitch_correction", "color", "text", "font_size",
        "location", "wrap_width", "alignment_x", "anchor_x", "anchor_y", "space_line", "use_shadow", "shadow_color",
        "shadow_angle", "shadow_offset", "shadow_blur", "use_outline", "outline_color", "outline_width", "use_box",
        "box_color", "box_margin", "box_roundness", "use_bold", "use_italic", "color_tag")
ENGINES = {"cycles": "CYCLES", "eevee": None, "workbench": "BLENDER_WORKBENCH"}
WHY_NOT = {"ADJUSTMENT": "adjustment layer", "MULTICAM": "multicam selector", "GLOW": "glow effect", "GAUSSIAN_BLUR": "blur effect",
           "SPEED": "speed effect; set the speed on the clip itself with retiming keys", "CLIP": "movie clip strip; add the footage as a movie strip",
           "MASK": "mask strip"}


# ------------------------------------------------------------- time

def _snap(rate):
    """24, 25 or 29.97: files hold rounded rates, the real ones are fractions."""
    f = Fraction(rate).limit_denominator(1000000)
    near = round(f)
    if near < 1:
        raise OpError("the file has an impossible frame rate")
    ntsc = Fraction(near * 1000, 1001)
    if abs(f - near) < Fraction(1, 2000):
        return Fraction(near)
    return ntsc if abs(f - ntsc) < Fraction(1, 200) else f.limit_denominator(1001)


def _scene_fps(sc):
    return _snap(Fraction(sc.render.fps) / Fraction(sc.render.fps_base).limit_denominator(1000000))


def _is_drop(fps):
    return fps.denominator == 1001 and round(fps) % 30 == 0


def _tc(frame, fps, drop=False):
    n, frame = round(fps), int(frame)
    if drop:
        skip, ten = n // 15, n * 600 - 9 * (n // 15)
        tens, rest = divmod(frame, ten)
        frame += 9 * skip * tens + (skip * ((rest - skip) // (n * 60 - skip)) if rest >= skip else 0)
    s, f = divmod(frame, n)
    return f"{s // 3600 % 24:02}:{s // 60 % 60:02}:{s % 60:02}{';' if drop else ':'}{f:02}"


def _untc(text, fps):
    m = re.fullmatch(r"(\d\d):(\d\d):(\d\d)([:;.,])(\d\d)", text)
    if not m:
        raise OpError(f"{text!r} is not a timecode (HH:MM:SS:FF)")
    h, mi, s, f = int(m[1]), int(m[2]), int(m[3]), int(m[5])
    n = round(fps)
    if mi > 59 or s > 59 or f >= n:
        raise OpError(f"{text} is not a timecode at {n} frames per second")
    frame = ((h * 60 + mi) * 60 + s) * n + f
    if m[4] == ";":
        if not _is_drop(fps):
            raise OpError(f"{text} is drop-frame timecode, which only exists at 29.97 and 59.94 frames per second")
        minutes = h * 60 + mi
        if s == 0 and f < n // 15 and mi % 10:
            raise OpError(f"{text} does not exist in drop-frame timecode")
        frame -= n // 15 * (minutes - minutes // 10)
    return frame


def _mov_timecode(path):
    """First frame number of the timecode track in a QuickTime or MP4 file, else None."""
    size = os.path.getsize(path)
    with open(path, "rb") as f:
        def boxes(at, end):
            while at + 8 <= end:
                f.seek(at)
                head = f.read(16)
                if len(head) < 8:
                    return
                n, kind = struct.unpack(">I4s", head[:8])
                skip = 8
                if n == 1 and len(head) == 16:
                    n, skip = struct.unpack(">Q", head[8:])[0], 16
                elif n == 0:
                    n = end - at
                if n < skip or at + n > end:
                    return
                yield kind, at + skip, at + n
                at += n

        def find(at, end, *names):
            for kind, a, b in boxes(at, end):
                if kind == names[0]:
                    if len(names) == 1:
                        yield a, b
                    else:
                        yield from find(a, b, *names[1:])

        for a, b in find(0, size, b"moov", b"trak", b"mdia", b"minf", b"stbl"):
            kinds = {k: (x, y) for k, x, y in boxes(a, b)}
            if b"stsd" not in kinds:
                continue
            f.seek(kinds[b"stsd"][0])
            entry = f.read(16)
            if entry[12:16] != b"tmcd":
                continue
            where, wide = (kinds[b"co64"], 8) if b"co64" in kinds else (kinds.get(b"stco"), 4)
            if where is None:
                continue
            f.seek(where[0] + 8)
            f.seek(int.from_bytes(f.read(wide), "big"))
            raw = f.read(4)
            return int.from_bytes(raw, "big") if len(raw) == 4 else None
    return None


def _wav_time(path):
    """Start of a Broadcast WAV in seconds since midnight, else None."""
    with open(path, "rb") as f:
        if f.read(12)[8:12] != b"WAVE":
            return None
        rate = since = None
        while len(head := f.read(8)) == 8:
            kind, n = struct.unpack("<4sI", head)
            at = f.tell()
            if kind == b"fmt ":
                rate = struct.unpack("<4xI", f.read(8))[0]
            elif kind == b"bext":
                f.seek(at + 338)
                raw = f.read(8)
                since = struct.unpack("<Q", raw)[0] if len(raw) == 8 else None
            if rate and since is not None:
                return Fraction(since, rate)
            f.seek(at + n + n % 2)
    return None


_SEEN = {}


def _measure(path, kind):
    """Frames, frame rate and first timecode frame of a movie or sound file."""
    fps = _scene_fps(_scene())
    key = (path, kind, os.path.getmtime(path), os.path.getsize(path), fps)
    if key in _SEEN:
        return _SEEN[key]
    tmp = bpy.data.scenes.new("bgmcp measure")
    had = set(bpy.data.sounds)
    try:
        tmp.render.fps, tmp.render.fps_base = _scene().render.fps, _scene().render.fps_base
        strips = tmp.sequence_editor_create().strips
        make = strips.new_movie if kind == "movie" else strips.new_sound
        s = make(name="m", filepath=path, channel=1, frame_start=1)
        own = _snap(s.fps) if kind == "movie" and s.fps > 0 else fps
        found = (int(s.content_duration), own)
    except RuntimeError as e:
        raise OpError(f"Blender cannot read {os.path.basename(path)}: {str(e)[:120]}")
    finally:
        bpy.data.scenes.remove(tmp)
        for sound in set(bpy.data.sounds) - had:  # looking at a file adds nothing to the scene
            bpy.data.sounds.remove(sound)
    low = path.lower()
    start = 0
    try:
        if low.endswith((".mov", ".mp4", ".m4a")):
            start = _mov_timecode(path) or 0
            if kind == "sound" and start:  # sound counts in timeline frames
                start = round(start / _scene_video_rate(path, fps) * fps)
        elif low.endswith(".wav"):
            start = round((_wav_time(path) or 0) * fps)
    except (OSError, struct.error, ZeroDivisionError):
        start = 0
    _SEEN[key] = (*found, start)
    return _SEEN[key]


def _scene_video_rate(path, fallback):
    try:
        return _measure(path, "movie")[1]
    except OpError:
        return fallback  # a file with sound only


# ------------------------------------------------------------- the edit in Blender

def _clip(**kw):
    """A piece of one track. lo is the first media frame used, in media frames; rate is how many
    media frames pass per timeline frame. A reversed clip plays the same media from its end."""
    base = dict(name="", kind="movie", start=0, end=0, lo=Fraction(0), rate=Fraction(1), reverse=False, media=None, frames=None,
                media_fps=None, tc=0, strip=None, fade_in=0, fade_out=0, ease="LINEAR", scene=None, text=None, color=None, number=None, pad=0,
                props=None, resolve=None, mute=False)
    return SimpleNamespace(**{**base, **kw})


def _trim(c, start, end):
    """Cut a clip to a range of the timeline, keeping the picture in place."""
    cut = {"start": max(c.start, start), "end": min(c.end, end)}
    head, tail = cut["start"] - c.start, c.end - cut["end"]
    if c.kind != "still":
        c.lo += (tail if c.reverse else head) * c.rate
    if head:
        c.fade_in = 0
    if tail:
        c.fade_out = 0
    c.start, c.end = cut["start"], cut["end"]


def _shown(c, f):
    """The media frame seen at timeline frame f."""
    if c.kind in ("still", "text", "color"):
        return 0
    i = c.end - 1 - f if c.reverse else f - c.start
    return math.floor(c.lo + i * c.rate + Fraction(1, 100000))


def _curve(sc, s, prop):
    ad = sc.animation_data
    path = s.path_from_id(prop)
    if not ad or not ad.action:
        return None
    for layer in ad.action.layers:
        for part in layer.strips:
            for bag in part.channelbags:
                if bag.slot == ad.action_slot and (fc := bag.fcurves.find(path)):
                    return fc
    return None


def _fades(sc, s):
    """(fade in, fade out, plain): lengths in frames; plain is False if the setting moves in another way."""
    fc = _curve(sc, s, "volume" if s.type == "SOUND" else "blend_alpha")
    if fc is None:
        return 0, 0, True
    keys = sorted((k.co[0], k.co[1]) for k in fc.keyframe_points)
    fade_in = fade_out = 0
    if len(keys) >= 2 and keys[0][0] == s.left_handle and keys[0][1] == 0 and keys[1][1] > 0:
        fade_in, keys = int(keys[1][0] - keys[0][0]), keys[2:]
    if len(keys) >= 2 and keys[-1][0] == s.right_handle and keys[-1][1] == 0 and keys[-2][1] > 0:
        fade_out, keys = int(keys[-1][0] - keys[-2][0]), keys[:-2]
    # Keys left over from a cut are fine as long as nothing moves in the part that is seen.
    seen = [fc.evaluate(f) for f in range(s.left_handle + fade_in, s.right_handle - fade_out)] if keys else []
    return fade_in, fade_out, not seen or max(seen) - min(seen) < 1e-5


def _pieces(s, frames):
    """How a strip runs through its media: [(offset, end offset, media frame, rate)] from content_start, or None when
    Blender does not say (speed that changes part-way, set by hand)."""
    first = int(getattr(s, "content_trim_start", 0))
    length = int(s.content_end - s.content_start)
    keys = [k.timeline_frame - round(s.content_start) for k in s.retiming_keys]
    if not keys:
        return [(0, length, Fraction(first), Fraction(1))]
    left = frames - first - int(getattr(s, "content_trim_end", 0))
    if len(keys) == 2 and keys[0] == 0 and keys[1] == length and length:
        return [(0, length, Fraction(first), Fraction(left, length))]
    own = s.get("bgmcp_speed")
    own = own.to_dict() if hasattr(own, "to_dict") else own
    if own and list(own["keys"]) == keys:
        media = [Fraction(m) for m in own["media"]]
        return [(a, b, m, (n - m) / (b - a)) for a, b, m, n in zip(keys, keys[1:], media, media[1:]) if b > a]
    return None


def _segments(s, clip, pieces):
    """The visible part of a strip as clips of constant speed."""
    cs, ce = round(s.content_start), round(s.content_end)
    left, right = s.left_handle, s.right_handle
    out = []
    for i, (a, b, media, rate) in enumerate(pieces):
        lo, hi = cs + a, cs + b
        if i == 0:
            media, lo = media - (lo - min(left, lo)) * rate, min(left, lo)
        if i == len(pieces) - 1:
            hi = max(right, hi)
        if clip.reverse:
            lo, hi = cs + ce - hi, cs + ce - lo
        c = SimpleNamespace(**{**vars(clip), "start": lo, "end": hi, "lo": media, "rate": rate})
        _trim(c, left, right)
        if c.end > c.start:
            out.append(c)
    return sorted(out, key=lambda c: c.start)


def _numbered(files):
    """(prefix, first number, digits, suffix) when the files count up by one, else None."""
    m = re.fullmatch(r"(.*?)(\d+)(\.[^.]+)", files[0])
    if not m:
        return None
    first, pad = int(m[2]), len(m[2])
    for i, f in enumerate(files):
        if f != f"{m[1]}{first + i:0{pad}d}{m[3]}":
            return None
    return m[1], first, pad, m[3]


def _offline(s):
    ref = s.get("bgmcp_offline")
    return ref.to_dict() if hasattr(ref, "to_dict") else ref


def _strip_clips(sc, s, edit):
    """One strip as clips, or a reason why it cannot leave Blender."""
    c = _clip(name=s.name, strip=s.name)
    fps = edit.fps
    c.reverse = bool(getattr(s, "use_reverse_frames", False))
    frames = None
    ref = _offline(s)
    if ref:
        c.kind, c.media, c.reverse = "offline", ref["url"], bool(ref["reverse"])
        c.lo, c.rate, c.media_fps, c.tc = Fraction(ref["lo"]), Fraction(ref["rate"]), Fraction(ref["fps"]), int(ref["tc"])
        c.start, c.end = int(ref["start"]), int(ref["end"])
        shift = s.left_handle - int(ref["left"])
        c.start, c.end = c.start + shift, c.end + shift
        _trim(c, s.left_handle, s.right_handle)
        return [c], None
    if s.type in ("MOVIE", "SOUND"):
        c.kind = s.type.lower()
        raw = s.filepath if s.type == "MOVIE" else s.sound.filepath if s.sound else ""
        c.media = os.path.realpath(bpy.path.abspath(raw)) if raw else None
        if not c.media or not os.path.isfile(c.media):
            return [], "its file is missing (or packed into the .blend)"
        frames, c.media_fps, c.tc = _measure(c.media, c.kind)
    elif s.type == "IMAGE":
        folder = os.path.realpath(bpy.path.abspath(s.directory))
        files = [e.filename for e in s.elements]
        c.media, c.media_fps, frames = os.path.join(folder, files[0]), fps, len(files)
        if frames == 1:
            c.kind, c.start, c.end = "still", s.left_handle, s.right_handle
        else:
            named = _numbered(files)
            if named is None:
                return [], "its pictures are not numbered in a row"
            c.kind, (c.media, c.number, c.pad, tail) = "sequence", named
            c.media = os.path.join(folder, c.media + "#" * c.pad + tail)
    elif s.type == "SCENE":
        if s.scene is None:
            return [], "it has no scene"
        c.kind, c.scene, c.media_fps = "scene", s.scene.name, fps
        frames = s.scene.frame_end - s.scene.frame_start + 1
    elif s.type in ("TEXT", "COLOR"):
        c.kind, c.start, c.end = s.type.lower(), s.left_handle, s.right_handle
        c.text, c.color = getattr(s, "text", None) if s.type == "TEXT" else None, list(s.color)[:3]
    else:
        return [], WHY_NOT.get(s.type, f"{s.type.lower().replace('_', ' ')} effect")
    c.frames = frames
    if c.start == c.end:
        pieces = _pieces(s, frames)
        if pieces is None:
            return [], "its speed changes part-way, and Blender does not say by how much; split it and give each part one speed"
        parts = _segments(s, c, pieces)
    else:
        parts = [c]
    if parts:
        a, b, plain = _fades(sc, s)
        parts[0].fade_in, parts[-1].fade_out = a, b
        if a or b:
            parts[0].ease = parts[-1].ease = _curve(sc, s, "volume" if s.type == "SOUND" else "blend_alpha").keyframe_points[0].interpolation
        if not plain:
            edit.notes.append(f"{s.name}: its {'volume' if s.type == 'SOUND' else 'opacity'} is animated; only fades at the ends are carried")
    if len(getattr(s, "modifiers", ())):
        edit.notes.append(f"{s.name}: its modifiers (grade or sound effects) stay in Blender")
    return parts, None


def _read_scene(sc):
    """The sequencer's edit as tracks of clips. Frames count from the edit's first frame."""
    sed = sc.sequence_editor
    if not sed or not len(sed.strips):
        raise OpError(f"scene {sc.name!r} has no strips in its sequencer")
    fps = _scene_fps(sc)
    edit = SimpleNamespace(name=sc.name, fps=fps, tracks=[], left_out=[], notes=[], markers=[],
                           size=[sc.render.resolution_x, sc.render.resolution_y], start=0,
                           view={k: getattr(sc.view_settings, k) for k in ("view_transform", "look", "exposure", "gamma")})
    lanes, joins, spans = {}, [], {}

    def walk(strips, home, lo, hi, depth):
        for s in sorted(strips, key=lambda s: (s.channel, s.left_handle)):
            key = (*home, s.channel)
            quiet = s.mute or (not home and s.channel < len(sed.channels) and sed.channels[s.channel].mute)
            if quiet:
                edit.left_out.append({"strip": s.name, "why": "muted"})
            elif s.right_handle <= lo or s.left_handle >= hi:
                continue
            elif s.type == "META":
                if len(s.retiming_keys if hasattr(s, "retiming_keys") else ()) or depth > 8:
                    edit.left_out.append({"strip": s.name, "why": "a group with its own speed"})
                    continue
                if s.blend_alpha < 1 or s.transform.scale_x != 1 or s.transform.scale_y != 1 or s.transform.offset_x or s.transform.offset_y or len(s.modifiers):
                    edit.notes.append(f"{s.name}: the group is opened up into its clips; its own opacity, position and modifiers stay in Blender")
                walk(s.strips, key, max(lo, s.left_handle), min(hi, s.right_handle), depth + 1)
            elif s.type in JOINS:
                joins.append((s, lo, hi))
            else:
                parts, why = _strip_clips(sc, s, edit)
                if why:
                    edit.left_out.append({"strip": s.name, "why": why})
                    continue
                for c in parts:
                    _trim(c, lo, hi)
                parts = [c for c in parts if c.end > c.start]
                if parts:
                    spans[s.name] = (key, parts)
                    lanes.setdefault((s.type == "SOUND", key), []).extend(parts)

    walk(sed.strips, (), -(1 << 30), 1 << 30, 0)
    _join(edit, lanes, joins, spans)
    every = [c for clips in lanes.values() for c in clips]
    if not every:
        raise OpError("nothing in this edit can go into a timeline file: " + "; ".join(f"{x['strip']}: {x['why']}" for x in edit.left_out[:5]))
    origin = min(sc.frame_start, min(c.start for c in every))
    edit.origin = origin
    for c in every:
        c.start, c.end = c.start - origin, c.end - origin
    named = {}
    for (sound, key), clips in sorted(lanes.items(), key=lambda kv: kv[0]):
        clips.sort(key=lambda c: c.start)
        ch = int(key[0])
        name = sed.channels[ch].name if ch < len(sed.channels) else f"Channel {ch}"
        named[name] = named.get(name, 0) + 1
        edit.tracks.append(SimpleNamespace(kind="audio" if sound else "video", name=name if named[name] == 1 else f"{name}.{named[name]}",
                                           clips=clips, joins=[j for j in edit.joins if j.track == (sound, key)]))
    for j in edit.joins:
        j.at -= origin
    edit.length = max(c.end for c in every)
    edit.markers = [(m.frame - origin, m.name) for m in sorted(sc.timeline_markers, key=lambda m: m.frame) if m.frame >= origin]
    return edit


def _join(edit, lanes, joins, spans):
    """Other editors keep both sides of a dissolve on one track. Blender keeps them on two: bring them together."""
    edit.joins, group = [], {}

    def root(n):
        while group.setdefault(n, n) != n:
            n = group[n]
        return n

    good = []
    for s, lo, hi in sorted(joins, key=lambda j: j[0].left_handle):
        a, b = getattr(s, "input_1", None), getattr(s, "input_2", None)
        why = None
        if a is None or b is None or a.name not in spans or b.name not in spans:
            why = "one of its clips could not be exported"
        else:
            first, second = spans[a.name][1][-1], spans[b.name][1][0]
            if second.start < first.start:
                first, second, a, b = spans[b.name][1][-1], spans[a.name][1][0], b, a
            at, length = second.start, first.end - second.start
            if length <= 0:
                why = "its clips do not overlap"
            elif second.end < first.end or at <= first.start or any(j.b is first and j.at + j.length > at for j in good):
                why = "it covers a whole clip"
        if why:
            edit.left_out.append({"strip": s.name, "why": f"{JOINS[s.type].replace('_', ' ')}: {why}"})
            continue
        good.append(SimpleNamespace(at=at, length=length, kind=JOINS[s.type], a=first, b=second, track=None))
        group[root(b.name)] = root(a.name)
    for name in {root(n) for n in list(group)}:
        members = [n for n in group if root(n) == name]
        mine = [c for n in members for c in spans[n][1]]
        keys = sorted({spans[n][0] for n in members})

        def free(key):
            return not any(c.start < m.end and m.start < c.end for c in lanes.get((False, key), []) if not any(c is x for x in mine) for m in mine)

        if len(keys) > 1 and any(keys[0] < k < keys[-1] and any(c.start < m.end and m.start < c.end for c in clips for m in mine)
                                 for (snd, k), clips in lanes.items() if not snd):
            edit.notes.append(f"{members[0]}: its dissolve crosses a channel with other clips; check which one is on top")
        home = next((k for k in (keys[0], keys[-1]) if free(k)), (*keys[-1][:-1], keys[-1][-1] + 0.5))
        for n in members:
            old = lanes[False, spans[n][0]]
            old[:] = [c for c in old if not any(c is x for x in spans[n][1])]
            spans[n] = (home, spans[n][1])
        for k in keys:
            if not lanes[False, k]:
                del lanes[False, k]
        lanes.setdefault((False, home), []).extend(mine)
        for j in good:
            if any(j.a is c for c in mine):
                j.track = (False, home)
    edit.joins = good


# ------------------------------------------------------------- OTIO

def _rt(value, rate):
    value = Fraction(value)
    return {"OTIO_SCHEMA": "RationalTime.1", "rate": float(rate), "value": float(value)}


def _range(start, start_rate, length, rate):
    return {"OTIO_SCHEMA": "TimeRange.1", "start_time": _rt(start, start_rate), "duration": _rt(length, rate)}


def _quote(text, keep):
    """Text with everything but plain letters percent-encoded, as addresses need it."""
    plain = b"abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.-~" + keep.encode()
    return "".join(chr(b) if b in plain else f"%{b:02X}" for b in text.encode("utf-8", "surrogateescape"))


def _unquote(text):
    raw = re.sub(rb"%([0-9A-Fa-f]{2})", lambda m: bytes([int(m[1], 16)]), text.encode("utf-8", "surrogateescape"))
    return raw.decode("utf-8", "surrogateescape")


def _url(path, links):
    """How a file is written in the timeline: as a file URL, a plain path, or relative to the timeline."""
    if links["as"] == "relative":
        return _quote(os.path.relpath(path, links["home"]).replace(os.sep, "/"), "/#")
    root = os.path.realpath(_ops.WORKSPACE)
    full = path.replace(os.sep, "/")
    if links["root"] and (path == root or path.startswith(root + os.sep)):
        full = links["root"].replace("\\", "/").rstrip("/") + "/" + os.path.relpath(path, root).replace(os.sep, "/")
    if links["as"] == "path":
        return full
    return "file://" + ("" if full.startswith("/") else "/") + _quote(full, "/:#")


def _native_clips(sc):
    """Blender's own OTIO export of this scene, clip by clip: {strip name: clip}. Empty where Blender has no exporter."""
    if "otio_export" not in dir(bpy.ops.wm):
        return {}
    home = tempfile.mkdtemp(prefix="bgmcp-otio-")
    keep = _Saved()
    found = {}
    try:
        keep.set(bpy.context.window_manager.windows[0], "scene", sc)
        keep.set(bpy.context.workspace, "sequencer_scene", sc)
        out = os.path.join(home, "native.otio")
        bpy.ops.wm.otio_export(filepath=out, check_existing=False, use_resolve_metadata=True)
        with open(out, encoding="utf-8") as f:
            todo = [json.load(f)["tracks"]]
        while todo:
            item = todo.pop()
            if item.get("OTIO_SCHEMA", "").startswith("Clip."):
                found[item["name"]] = item
            todo.extend(item.get("children") or [])
    except (RuntimeError, OSError, ValueError, KeyError, IndexError, AttributeError):
        return found
    finally:
        keep.restore()
        shutil.rmtree(home, ignore_errors=True)
    return found


def _otio_effects(c, native):
    keep = []
    for e in (native or {}).get("effects") or []:
        info = e.get("metadata", {}).get("Resolve_OTIO")
        if not info or info.get("Effect Name") == "Retime and Scaling":
            continue
        for p in info.get("Parameters", []):
            # A fade is written as a dissolve from black, so it must not be written twice.
            if p.get("Parameter ID") in ("opacity", "volume") and p.get("Key Frames") and (c.fade_in or c.fade_out):
                values = [k.get("Value", 0) for k in p["Key Frames"].values()]
                p["Key Frames"], p["Parameter Value"] = {}, max(values)
        keep.append(e)
    if c.kind in ("movie", "sequence", "sound", "scene", "offline"):
        speed = c.rate * c.fps / c.media_fps
        warp = {"metadata": {}, "name": "", "enabled": True}
        if c.end - c.start > 1 and _shown(c, c.start) == _shown(c, c.end - 1):
            keep.append({"OTIO_SCHEMA": "FreezeFrame.1", "effect_name": "FreezeFrame", "time_scalar": 0.0, **warp})
        elif speed != 1 or c.reverse:
            keep.append({"OTIO_SCHEMA": "LinearTimeWarp.1", "effect_name": "LinearTimeWarp", "time_scalar": float(-speed if c.reverse else speed), **warp})
    return keep


def _otio_media(c, links, native):
    base = {"metadata": {}, "name": "", "available_image_bounds": None}
    if c.kind in ("text", "color"):
        ref = next(iter((native or {}).get("media_references", {}).values()), None)
        return ref or {"OTIO_SCHEMA": "GeneratorReference.1", **base, "name": c.name, "available_range": None,
                       "generator_kind": "Rich" if c.kind == "text" else "Solid Color",
                       "parameters": {"text": c.text} if c.kind == "text" else {"color": c.color}}
    if c.media is None:
        return {"OTIO_SCHEMA": "MissingReference.1", **base, "name": c.name, "available_range": None}
    frames = c.end - c.start if c.kind == "still" else c.frames
    span = _range(c.tc, c.media_fps, frames, c.media_fps) if frames else None
    if c.kind == "sequence":
        folder, name = os.path.split(c.media)
        head, tail = name.split("#" * c.pad, 1)
        return {"OTIO_SCHEMA": "ImageSequenceReference.1", **base, "available_range": _range(0, c.media_fps, frames, c.media_fps),
                "target_url_base": _url(folder, links).rstrip("/") + "/", "name_prefix": head, "name_suffix": tail, "start_frame": c.number,
                "frame_step": 1, "rate": float(c.media_fps), "frame_zero_padding": c.pad, "missing_frame_policy": "error"}
    return {"OTIO_SCHEMA": "ExternalReference.1", **base, "name": os.path.basename(c.media.replace("\\", "/")), "available_range": span,
            "target_url": c.media if c.kind == "offline" else _url(c.media, links)}


def _write_otio(edit, out, links, native):
    fps, tracks = edit.fps, []

    def gap(n):
        return {"OTIO_SCHEMA": "Gap.1", "name": "", "metadata": {}, "source_range": _range(0, fps, n, fps), "effects": [], "markers": [], "enabled": True}

    def dissolve(before, after, kind="cross"):
        wipe = kind == "wipe"
        return {"OTIO_SCHEMA": "Transition.1", "name": "Wipe" if wipe else "Cross Dissolve", "metadata": {"bgmcp": {"kind": kind}},
                "transition_type": "Custom_Transition" if wipe else "SMPTE_Dissolve", "in_offset": _rt(before, fps), "out_offset": _rt(after, fps)}

    for t in edit.tracks:
        kids, at = [], 0
        for i, c in enumerate(t.clips):
            c.fps = fps
            into = next((j for j in t.joins if j.b is c), None)
            onto = next((j for j in t.joins if j.a is c), None)
            cut = SimpleNamespace(**vars(c))
            _trim(cut, into.at + into.length // 2 if into else c.start, onto.at + onto.length // 2 if onto else c.end)
            follows = t.clips[i + 1].start if i + 1 < len(t.clips) else None
            if cut.start > at:
                kids.append(gap(cut.start - at))
            if into:
                kids.append(dissolve(into.length // 2, into.length - into.length // 2, into.kind))
            elif c.fade_in:
                if cut.start > at or not kids:
                    kids.append(dissolve(0, c.fade_in, "fade"))
                else:
                    edit.notes.append(f"{c.name}: its fade in starts right at a cut, where OTIO can only hold a dissolve; it is left out")
            known = native.get(c.strip)
            meta = {k: v for k, v in (known or {}).get("metadata", {}).items() if k == "blender"}
            extra = {"strip": c.strip, **({"scene": c.scene} if c.scene else {}), **({"text": c.text} if c.text is not None else {}),
                     **({"color": c.color} if c.kind == "color" else {}),
                     **({"fade": c.ease} if (c.fade_in or c.fade_out) and c.ease != "LINEAR" else {})}
            media = _otio_media(c, links, known)
            start = Fraction(0) if c.kind in ("still", "text", "color") else cut.lo
            kids.append({"OTIO_SCHEMA": "Clip.2", "name": c.name, "metadata": {**meta, "bgmcp": extra},
                         "source_range": _range(start + c.tc, c.media_fps or fps, cut.end - cut.start, fps),
                         "effects": _otio_effects(c, known), "markers": [], "enabled": True, "color": None,
                         "media_references": {"DEFAULT_MEDIA": media}, "active_media_reference_key": "DEFAULT_MEDIA"})
            if c.fade_out and not onto:
                if follows is None or follows > c.end:
                    kids.append(dissolve(c.fade_out, 0, "fade"))
                else:
                    edit.notes.append(f"{c.name}: its fade out ends right at a cut, where OTIO can only hold a dissolve; it is left out")
            at = cut.end
        tracks.append({"OTIO_SCHEMA": "Track.1", "name": t.name, "kind": t.kind.title(), "metadata": {}, "source_range": None, "effects": [],
                       "markers": [], "enabled": True, "color": None, "children": kids})
    marks = [{"OTIO_SCHEMA": "Marker.2", "name": n, "color": "GREEN", "comment": "", "metadata": {}, "marked_range": _range(f, fps, 1, fps)} for f, n in edit.markers]
    doc = {"OTIO_SCHEMA": "Timeline.1", "name": edit.name, "global_start_time": _rt(edit.start, fps),
           "metadata": {"bgmcp": {"size": edit.size, "view": edit.view}},
           "tracks": {"OTIO_SCHEMA": "Stack.1", "name": "tracks", "metadata": {}, "source_range": None, "effects": [], "markers": marks,
                      "enabled": True, "color": None, "children": tracks}}
    with open(out, "w", encoding="utf-8") as f:
        json.dump(doc, f, indent=1, ensure_ascii=False)


def _seconds(t):
    try:
        return Fraction(t["value"]).limit_denominator(1000000) / _snap(t["rate"])
    except (KeyError, TypeError, ValueError, ZeroDivisionError, OverflowError):
        raise OpError("the file has a time that is not a number")


def _resolve_props(effects):
    """What Resolve calls zoom, position, crop, opacity and volume."""
    got = {}
    for e in effects:
        info = (e.get("metadata") or {}).get("Resolve_OTIO")
        for p in (info.get("Parameters") or []) if isinstance(info, dict) and info.get("Enabled", True) else []:
            v = p.get("Parameter Value") if isinstance(p, dict) else None
            if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v):
                got[p.get("Parameter ID")] = float(v)
    return got


def _read_otio(path):
    try:
        with open(path, encoding="utf-8-sig") as f:
            doc = json.load(f)
        if not isinstance(doc, dict) or not str(doc.get("OTIO_SCHEMA", "")).startswith("Timeline."):
            raise OpError("this OTIO file does not hold a timeline")
        return _otio_edit(doc)
    except (ValueError, RecursionError) as e:
        raise OpError(f"this is not a readable OTIO file: {str(e)[:120]}")
    except (KeyError, TypeError, AttributeError) as e:
        raise OpError(f"this OTIO file is damaged: {type(e).__name__} {str(e)[:120]}")


def _otio_edit(doc):
    stack = doc["tracks"]
    begin = doc.get("global_start_time")
    rates = [begin["rate"]] if begin else []
    todo, count = [stack], 0
    while todo and not rates:
        item = todo.pop(0)
        span = item.get("source_range")
        if span:
            rates.append(span["duration"]["rate"])
        todo.extend(item.get("children") or [])
    fps = _snap(rates[0]) if rates else _scene_fps(_scene())
    meta = (doc.get("metadata") or {}).get("bgmcp") or {}
    meta = meta if isinstance(meta, dict) else {}
    size, view = meta.get("size"), meta.get("view")
    edit = SimpleNamespace(name=str(doc.get("name") or "")[:63], fps=fps, tracks=[], left_out=[], notes=[], markers=[], size=size, view=view,
                           start=round(_seconds(begin) * fps) if begin else 0, joins=[], format="otio")

    def frames(t):
        return _seconds(t) * fps

    def mark(items, base):
        for m in items or []:
            at = base + frames(m["marked_range"]["start_time"])
            label = str(m.get("name") or m.get("comment") or "Marker").replace("\n", " ")[:63]
            edit.markers.append((round(at), label))

    def tracks(stack, base, lo, hi, depth):
        nonlocal count
        if depth > 8:
            raise OpError("the timeline nests more than 8 levels deep")
        shift = frames(stack["source_range"]["start_time"]) if stack.get("source_range") else Fraction(0)
        mark(stack.get("markers"), base - shift)
        for t in stack.get("children") or []:
            if not str(t.get("OTIO_SCHEMA", "")).startswith("Track."):
                t = {"kind": "Video", "name": t.get("name"), "children": [t]}
            kind = "audio" if str(t.get("kind")).lower() == "audio" else "video"
            off = t.get("enabled") is False
            row = SimpleNamespace(kind=kind, name=str(t.get("name") or "")[:63], clips=[], joins=[])
            edit.tracks.append(row)
            at, last, pending = base - shift, None, None
            if t.get("source_range"):
                at -= frames(t["source_range"]["start_time"])
            left = max(lo, base - shift) if t.get("source_range") else lo
            right = min(hi, base - shift + frames(t["source_range"]["duration"])) if t.get("source_range") else hi
            for item in t.get("children") or []:
                count += 1
                if count > MAX_CLIPS:
                    raise OpError(f"the timeline has more than {MAX_CLIPS} clips")
                what = str(item.get("OTIO_SCHEMA", "")).split(".")[0]
                if what == "Transition":
                    pending = (last, item, frames(item["in_offset"]), frames(item["out_offset"]), at)
                    if last is None or last.end != round(at):
                        pending = (None, *pending[1:])
                    continue
                length = _otio_length(item, frames)
                start, end = round(at), round(at + length)
                c = None
                if what == "Clip" and end > start:
                    c = _otio_clip(item, start, end, fps, edit)
                    c.mute = off or item.get("enabled") is False
                    mark(item.get("markers"), at - (frames(item["source_range"]["start_time"]) if item.get("source_range") else 0))
                elif what in ("Stack", "Track") and end > start:
                    if any(str(e.get("OTIO_SCHEMA", "")).startswith(("LinearTime", "Freeze", "TimeEffect")) for e in item.get("effects") or []):
                        edit.notes.append(f"{item.get('name') or 'a nested sequence'}: the speed of a nested sequence is not carried")
                    inner = item if what == "Stack" else {"children": [item]}
                    tracks(inner, at, max(left, Fraction(start)), min(right, Fraction(end)), depth + 1)
                elif what not in ("Gap", "Clip"):
                    edit.left_out.append({"clip": str(item.get("name") or what), "why": f"{what} is not known"})
                if pending:
                    _otio_join(edit, row, pending, c)
                    pending = None
                if c:
                    row.clips.append(c)
                last, at = c, at + length
            if pending:
                _otio_join(edit, row, pending, None)
            for c in row.clips:
                head, tail = max(0, round(left) - c.start), max(0, c.end - round(right))
                if hasattr(c, "begin"):  # not measured yet: its place in the media is still in seconds
                    c.begin += (tail if c.reverse else head) * c.speed / fps
                _trim(c, round(left), round(right))
            row.clips = [c for c in row.clips if c.end > c.start]
            row.joins = [j for j in row.joins if any(j.a is c for c in row.clips) and any(j.b is c for c in row.clips)]

    tracks(stack, Fraction(0), Fraction(-(1 << 30)), Fraction(1 << 30), 0)
    edit.tracks = [t for t in edit.tracks if t.clips]
    return _finish(edit)


def _finish(edit):
    every = [c for t in edit.tracks for c in t.clips]
    if not every:
        raise OpError("the file has no clips")
    if min(c.start for c in every) < 0:
        raise OpError("the file has clips before its own start")
    edit.length = max(c.end for c in every)
    if edit.length > 1000000:
        raise OpError("the timeline is longer than Blender's 1,048,574 frames")
    return edit


def _otio_length(item, frames):
    if item.get("source_range"):
        n = frames(item["source_range"]["duration"])
    elif str(item.get("OTIO_SCHEMA", "")).startswith("Clip"):
        ref = _otio_ref(item)
        n = frames(ref["available_range"]["duration"]) if ref.get("available_range") else Fraction(0)
    else:
        kids = [x for x in item.get("children") or [] if not str(x.get("OTIO_SCHEMA", "")).startswith("Transition")]
        sizes = [_otio_length(x, frames) for x in kids]
        n = (max if str(item.get("OTIO_SCHEMA", "")).startswith("Stack") else sum)(sizes or [Fraction(0)])
    if n < 0:
        raise OpError("the file has a clip of negative length")
    return n


def _otio_ref(item):
    refs = item.get("media_references")
    if refs:
        return refs.get(item.get("active_media_reference_key") or "DEFAULT_MEDIA") or {}
    return item.get("media_reference") or {}


def _otio_clip(item, start, end, fps, edit):
    ref, meta = _otio_ref(item), item.get("metadata") or {}
    own = meta.get("bgmcp") if isinstance(meta.get("bgmcp"), dict) else {}
    what = str(ref.get("OTIO_SCHEMA", "")).split(".")[0]
    c = _clip(name=str(item.get("name") or ref.get("name") or "Clip"), start=start, end=end, kind="offline", media_fps=fps)
    blender = meta.get("blender")
    c.props = blender.get("strip") if isinstance(blender, dict) and isinstance(blender.get("strip"), dict) else None
    effects = [e for e in item.get("effects") or [] if isinstance(e, dict) and e.get("enabled") is not False]
    c.resolve = _resolve_props(effects)
    avail = ref.get("available_range")
    span = item.get("source_range") or avail
    if what == "GeneratorReference":
        params = ref.get("parameters") or {}
        kind = str(ref.get("generator_kind"))
        text = own.get("text", params.get("text") if isinstance(params, dict) else None)
        if kind in ("Rich", "Text") or text is not None:
            c.kind, c.text = "text", str(text if text is not None else _rich_text(ref) or c.name)[:2000]
        else:
            c.kind, c.color = "color", own.get("color") or [0.0, 0.0, 0.0]
            if kind not in ("Solid Color", "black"):
                edit.notes.append(f"{c.name}: the generator {kind!r} is not known; a plain color stands in")
        return c
    c.scene, c.ease = own.get("scene"), "BEZIER" if own.get("fade") == "BEZIER" else "LINEAR"
    speed, frozen = Fraction(1), False
    for e in effects:
        tag = str(e.get("OTIO_SCHEMA", "")).split(".")[0]
        if tag == "FreezeFrame":
            frozen = True
        elif tag == "LinearTimeWarp":
            speed *= Fraction(e.get("time_scalar", 1)).limit_denominator(100000)
            frozen = frozen or speed == 0
        elif tag == "TimeEffect":
            edit.notes.append(f"{c.name}: a speed ramp is not carried by OTIO; the clip plays at normal speed")
    if what == "ImageSequenceReference":
        c.kind = "sequence"
        c.number, c.pad = int(ref.get("start_frame", 1)), int(ref.get("frame_zero_padding", 0))
        c.media_fps = _snap(ref.get("rate") or fps)
        if int(ref.get("frame_step", 1)) != 1:
            edit.notes.append(f"{c.name}: its pictures skip numbers; every picture is used")
        c.media = f"{ref.get('target_url_base', '')}{ref.get('name_prefix', '')}{'#' * max(1, c.pad)}{ref.get('name_suffix', '')}"
    else:
        c.media = str(ref.get("target_url") or "") or None
        if avail:
            c.media_fps = _snap(avail["start_time"]["rate"])
    begin = _seconds(span["start_time"]) if span else Fraction(0)
    c.begin, c.avail = begin, _seconds(avail["start_time"]) if avail else None
    c.reverse, c.speed = speed < 0, Fraction(0) if frozen else abs(speed)
    return c


def _rich_text(ref):
    """The words inside Resolve's text generator."""
    for fx in (ref.get("parameters") or {}).get("Resolve_OTIO") or []:
        for p in fx.get("Parameters") or []:
            if "Title HTML" in p:
                import html
                return html.unescape(re.sub(r"<[^>]*>", "", re.sub(r"(?i)<br\s*/?>|</p>\s*<p[^>]*>", "\n", str(p["Title HTML"]))))
    return None


def _otio_join(edit, row, pending, b):
    a, item, before, after, at = pending
    before, after = round(before), round(after)
    named = f"{item.get('name', '')} {item.get('transition_type', '')}".lower()
    meta = (item.get("metadata") or {}).get("bgmcp") or {}
    kind = meta.get("kind") if meta.get("kind") in JOINS.values() else "wipe" if "wipe" in named else "cross"
    if kind == "cross" and "dissolve" not in named and "fade" not in named:
        edit.notes.append(f"the transition {str(item.get('name') or item.get('transition_type'))!r} is not known; it became a cross dissolve")
    if a and b:
        if before + after > 0:
            row.joins.append(SimpleNamespace(at=round(at) - before, length=before + after, kind=kind, a=a, b=b, before=before, after=after))
    elif b:
        b.fade_in = before + after
    elif a:
        a.fade_out = before + after


# ------------------------------------------------------------- EDL

def _reel(c, used, style):
    if c.kind == "color":
        return "BL"
    if style == "ax" or not c.media:
        return "AX"
    stem = os.path.splitext(os.path.basename(c.media.replace("\\", "/")))[0].rstrip("#")
    name = re.sub(r"[^A-Z0-9_]", "_", stem.upper())[:32 if style == "file" else 8].strip("_") or "CLIP"
    top, n = name, 1
    while used.setdefault(top, c.media) != c.media or top in ("AX", "BL"):
        n += 1
        top = f"{name[:(32 if style == 'file' else 8) - len(str(n))]}{n}"
    return top


def _write_edl(edit, video, sounds, out, style, drop, links):
    fps, lines, used, number = edit.fps, [f"TITLE: {edit.name}", f"FCM: {'DROP FRAME' if drop else 'NON-DROP FRAME'}", ""], {}, 0
    marks = list(edit.markers)

    def rec(f):
        return _tc(edit.start + f, fps, drop)

    def src(c, media):
        return _tc(round((c.tc + math.floor(media)) / c.media_fps * fps) if c.media_fps != fps else c.tc + math.floor(media), fps, drop)

    def label(c):
        if c.kind == "sequence":
            folder, name = os.path.split(c.media)
            head, tail = name.split("#" * c.pad, 1)
            return f"{head}[{c.number:0{c.pad}d}-{c.number + (c.frames or 1) - 1:0{c.pad}d}]{tail}"
        return os.path.basename(c.media.replace("\\", "/")) if c.media else c.name

    def row(reel, ch, how, long, a, b, x, y):
        lines.append(f"{number:03d}  {reel:<8} {ch:<5} {how:<4} {long:<3} {a} {b} {rec(x)} {rec(y)}")

    def event(ch, c, start, end, before=None, how="C", length=0):
        """One event. before is the clip it dissolves from (None with a length: from black)."""
        nonlocal number
        number += 1
        cut = SimpleNamespace(**vars(c))
        _trim(cut, start, end)
        zero = _tc(0, fps, drop)
        if length:
            if before is None:
                row("BL", ch, "C", "", zero, zero, start, start)
            else:
                gone = SimpleNamespace(**vars(before))
                _trim(gone, start, before.end)
                t = src(before, gone.lo + (gone.end - gone.start) * gone.rate if gone.reverse else gone.lo)
                row(_reel(before, used, style), ch, "C", "", t, t, start, start)
        reel = _reel(c, used, style)
        if c.kind == "color":
            row("BL", ch, how, f"{length:03d}" if length else "", zero, _tc(end - start, fps, drop), start, end)
        else:
            lo = cut.lo if c.kind != "still" else Fraction(0)
            hi = math.floor(lo) + max(1, round((end - start) * (c.rate if c.kind != "still" else 1)))
            row(reel, ch, how, f"{length:03d}" if length else "", src(c, lo), src(c, hi), start, end)
            speed = c.rate * fps / c.media_fps if c.kind != "still" else Fraction(1)
            if speed != 1 or c.reverse:
                moved = float((-speed if c.reverse else speed) * round(fps))
                lines.append(f"M2   {reel:<8} {'-' if moved < 0 else ''}{abs(moved):05.1f} {src(c, hi if c.reverse else lo):>28}")
        if before is not None:
            lines.append(f"* FROM CLIP NAME: {label(before)}")
            lines.append(f"* TO CLIP NAME: {label(c)}")
        elif c.kind != "color":
            lines.append(f"* {'TO' if length else 'FROM'} CLIP NAME: {label(c)}")
        if c.kind != "color" and c.media:
            lines.append(f"* SOURCE FILE: {c.media if c.kind == 'offline' else _unquote(_url(c.media, links))}")
        while marks and ch == "V" and marks[0][0] < end:
            f, name = marks.pop(0)
            lines.append(f"* LOC: {rec(f)} GREEN   {name}")

    def black(ch, start, end, before=None, length=0):
        nonlocal number
        number += 1
        zero = _tc(0, fps, drop)
        if before is not None:
            gone = SimpleNamespace(**vars(before))
            _trim(gone, start, before.end)
            t = src(before, gone.lo + (gone.end - gone.start) * gone.rate if gone.reverse else gone.lo)
            row(_reel(before, used, style), ch, "C", "", t, t, start, start)
        row("BL", ch, "D" if length else "C", f"{length:03d}" if length else "", zero, _tc(end - start, fps, drop), start, end)
        if before is not None:
            lines.append(f"* FROM CLIP NAME: {label(before)}")

    for ch, t in ([("V", video)] if video else []) + [("A" if i == 0 else f"A{i + 1}", t) for i, t in enumerate(sounds)]:
        clips = [c for c in t.clips if c.kind != "text"]
        for i, c in enumerate(clips):
            into = next((j for j in t.joins if j.b is c), None)
            onto = next((j for j in t.joins if j.a is c), None)
            if i == 0 and c.start and ch == "V":
                black(ch, 0, c.start)  # keeps the space before the first clip
            start = into.at if into else c.start
            end = onto.at if onto else c.end
            follows = clips[i + 1].start if i + 1 < len(clips) else None
            out_of = c.fade_out if not onto and c.fade_out and (follows is None or follows >= c.end) else 0
            if into:
                event(ch, c, start, end - out_of, into.a, "W001" if into.kind == "wipe" else "D", into.length)
            else:
                event(ch, c, start, end - out_of, None, "D" if c.fade_in else "C", c.fade_in)
            if out_of:
                black(ch, end - out_of, end, c, out_of)
    if number > 999:
        edit.notes.append(f"the list has {number} events; CMX 3600 stops at 999, so some programs may refuse it")
    text = "\n".join(lines) + "\n"
    if not text.isascii():
        edit.notes.append("some names use letters outside ASCII; the EDL is written as UTF-8, which older programs may show wrongly")
    with open(out, "w", encoding="utf-8", newline="\r\n") as f:
        f.write(text)


EVENT = (r"^\s*(\d{1,6})\s+(\S+)\s+(\S+)\s+(C|D|W\d{3}|KB|K|KO)\s+(?:(\d{1,4})\s+)?"
         r"(\d\d:\d\d:\d\d[:;.,]\d\d)\s+(\d\d:\d\d:\d\d[:;.,]\d\d)\s+(\d\d:\d\d:\d\d[:;.,]\d\d)\s+(\d\d:\d\d:\d\d[:;.,]\d\d)\s*$")


def _edl_rows(path, fps):
    try:
        raw = open(path, "rb").read()
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("latin-1")
    title, drop, rows, notes = "", False, [], []
    for n, line in enumerate(text.splitlines(), 1):
        line = line.rstrip()
        m = re.match(EVENT, line, re.I)
        if m:
            if len(rows) >= MAX_CLIPS:
                raise OpError(f"the list has more than {MAX_CLIPS} events")
            rows.append(SimpleNamespace(event=m[1], reel=m[2], ch=m[3].upper(), how=m[4].upper(), long=int(m[5] or 0), src=[m[6], m[7]], rec=[m[8], m[9]],
                                        speed=None, names={}, file=None, drop=drop, line=n))
        elif line.upper().startswith("TITLE:"):
            title = line[6:].strip()
        elif line.upper().startswith("FCM:"):
            drop = "NON" not in line.upper()
            if drop and fps is not None and not _is_drop(fps):
                raise OpError("this list uses drop-frame timecode: pass fps 29.97 or 59.94")
        elif rows and re.match(r"M2\s", line, re.I):
            m = re.match(r"M2\s+(\S+)\s+(-?\s*\d+(?:\.\d+)?)", line, re.I)
            if m:
                same = [r for r in rows if r.event == rows[-1].event]
                hit = next((r for r in reversed(same) if r.reel == m[1]), same[-1])
                hit.speed = Fraction(m[2].replace(" ", ""))
        elif rows and line.lstrip().startswith("*"):
            note = line.lstrip()[1:].strip()
            m = re.match(r"(FROM|TO) CLIP NAME:\s*(.+)", note, re.I)
            if m:
                rows[-1].names[m[1].upper()] = m[2].strip()
            elif m := re.match(r"SOURCE FILE(?: PATH)?:\s*(.+)", note, re.I):
                rows[-1].file = m[1].strip()
            elif m := re.match(r"LOC:\s*(\S+)\s+(\S+)\s*(.*)", note, re.I):
                rows[-1].names.setdefault("LOC", []).append((m[1], m[3].strip() or m[2]))
        elif line.strip() and not line.startswith((">>>", "#")) and re.match(r"\s*\d+\s+\S+\s+\S+\s", line):
            notes.append(f"line {n} is not a CMX 3600 event: {line.strip()[:60]}")
    if not rows:
        raise OpError("no events found: is this a CMX 3600 edit list?")
    return title, rows, notes


def _read_edl(path, fps, start_tc):
    title, rows, notes = _edl_rows(path, fps)
    edit = SimpleNamespace(name=title[:63], fps=fps, tracks=[], left_out=[], notes=notes, markers=[], size=None, view=None, joins=[], format="edl")
    lanes = {}

    def at(text, r):
        return _untc(text.replace(";", ":") if not _is_drop(fps) else text if ";" in text or not r.drop else text[:8] + ";" + text[9:], fps)

    edit.start = _untc(start_tc, fps) if start_tc else min(at(r.rec[0], r) for r in rows)

    def clip(r, name, file, start, end):
        c = _clip(name=name or r.reel, kind="offline", start=start, end=end, media=file or name or r.reel, media_fps=None)
        c.begin, c.avail, c.reel = Fraction(at(r.src[0], r)) / fps, None, r.reel
        used, runs = at(r.src[1], r) - at(r.src[0], r), end - start
        c.speed = Fraction(1)
        if r.speed is not None:
            c.speed, c.reverse = abs(r.speed) / round(fps), r.speed < 0
            # M2 is rounded to a tenth of a frame; the source in and out are exact to a frame, so use the simplest
            # speed that agrees with both.
            if used > 0 and runs > 0 and c.speed:
                lo, hi = max(c.speed - Fraction(1, 20) / round(fps), Fraction(2 * used - 1, 2 * runs)), min(c.speed + Fraction(1, 20) / round(fps), Fraction(2 * used + 1, 2 * runs))
                if lo <= hi:
                    c.speed = next((g for d in range(1, 101) if lo <= (g := Fraction(round((lo + hi) / 2 * d), d)) <= hi), (lo + hi) / 2)
        elif runs > 0 and used > 0 and abs(used - runs) > 1:
            c.speed = Fraction(used, runs)
            edit.notes.append(f"event {r.event}: source and record lengths differ, so it plays at {float(c.speed) * 100:.1f}%")
        m = re.fullmatch(r"(.*)\[(\d+)-(\d+)\](\.\w+)", name or "")
        if m:
            c.kind, c.number, c.pad = "sequence", int(m[2]), len(m[2])
            c.media = file if file and "#" in file else f"{m[1]}{'#' * len(m[2])}{m[4]}"
        return c

    i = 0
    while i < len(rows):
        r = rows[i]
        prior = None
        if i + 1 < len(rows) and rows[i + 1].event == r.event and rows[i + 1].how[0] in "DW" and rows[i + 1].ch == r.ch:
            prior, r = r, rows[i + 1]
            i += 1
        i += 1
        if r.how[0] == "K":
            edit.left_out.append({"clip": f"event {r.event}", "why": "key effects are not supported"})
            continue
        start, end = at(r.rec[0], r) - edit.start, at(r.rec[1], r) - edit.start
        for when, name in r.names.get("LOC", []):
            try:
                edit.markers.append((at(when, r) - edit.start, name[:63]))
            except OpError:
                pass
        if end <= start:
            continue
        black = r.reel.upper() in ("BL", "BLK", "BLACK")
        names = {**(prior.names if prior else {}), **r.names}
        for lane in _edl_channels(r.ch):
            clips, joins = lanes.setdefault(lane, ([], []))
            before = clips[-1] if clips and clips[-1].end == start and not clips[-1].fade_out else None
            fade = min(r.long, end - start) if r.how[0] in "DW" else 0
            if fade and prior and prior.reel.upper() not in ("BL", "BLK", "BLACK") and (before is None or before.reel != prior.reel):
                # The outgoing side was not cut in just before: bring it in for the length of the dissolve.
                before = clip(prior, names.get("FROM"), prior.file, start, start)
                before.end = start
                before.fresh = True
                clips.append(before)
            if fade and prior and prior.reel.upper() in ("BL", "BLK", "BLACK"):
                before = None
            if black:
                if fade and before:
                    before.fade_out = fade
                    _stretch(before, fade)
                continue
            c = clip(r, names.get("TO") if prior else names.get("FROM") or names.get("TO"), r.file, start, end)
            if fade and before:
                _stretch(before, fade)
                joins.append(SimpleNamespace(at=start, length=fade, kind="wipe" if r.how[0] == "W" else "cross", a=before, b=c, before=0, after=0))
            elif fade:
                c.fade_in = fade
            clips.append(c)
    for (sound, _n), (clips, joins) in sorted(lanes.items()):
        if clips:
            edit.tracks.append(SimpleNamespace(kind="audio" if sound else "video", name=f"{'A' if sound else 'V'}{_n}", clips=clips, joins=joins))
    return _finish(edit)


def _stretch(c, n):
    """Let a clip run on under the dissolve that follows it."""
    c.end += n
    if c.reverse and c.media_fps is None:
        c.under = getattr(c, "under", 0) + n


def _edl_channels(text):
    if text == "B":
        return [(False, 1), (True, 1)]
    out = []
    for part in text.split("/"):
        if part.startswith("V"):
            out.append((False, int(part[1:] or 1) if part[1:].isdigit() or part == "V" else 1))
        elif re.fullmatch(r"A+", part):
            out += [(True, i + 1) for i in range(len(part))]
        elif m := re.fullmatch(r"A(\d+)", part):
            out.append((True, int(m[1])))
    return out


# ------------------------------------------------------------- finding the media

def _split_url(ref):
    """A file reference as path parts, whichever computer wrote it."""
    if ref.lower().startswith("file:"):
        ref = ref[5:]
        if ref.startswith("//"):  # the computer's name comes first, usually empty or localhost
            ref = "/" + ref[2:].partition("/")[2]
        ref = _unquote(ref)
        if re.match(r"/[A-Za-z]:", ref):
            ref = ref[1:]
    return ref.replace("\\", "/")


class _Finder:
    """Media named by a timeline, found inside the workspace. Nothing outside it is ever opened."""

    def __init__(self, home, folder):
        self.root = os.path.realpath(_ops.WORKSPACE)
        self.home, self.folder, self.index = home, folder or self.root, None

    def inside(self, path):
        real = os.path.realpath(path)
        return real if real.startswith(self.root + os.sep) else None

    def files(self):
        if self.index is None:
            self.index, n = {}, 0
            for folder, dirs, files in os.walk(self.folder):
                dirs[:] = sorted(d for d in dirs if not d.startswith("."))
                for f in sorted(files):
                    n += 1
                    if n > MAX_INDEX:
                        raise OpError(f"more than {MAX_INDEX} files to search; name the folder with the media in media_folder")
                    if f.lower().endswith((*MOVIE_EXT, *IMAGE_EXT, *SOUND_EXT)):
                        full = os.path.join(folder, f)
                        self.index.setdefault(f.lower(), []).append(full)
                        self.index.setdefault("\0" + re.sub(r"[^a-z0-9_]", "_", os.path.splitext(f)[0].lower()), []).append(full)
        return self.index

    def find(self, ref):
        """(path, None) or (None, why)."""
        text = _split_url(ref)
        tries = [text] if os.path.isabs(text) else [os.path.join(self.home, text), os.path.join(self.root, text)]
        for t in tries + ([os.path.join(self.home, _unquote(text))] if "%" in text else []):
            real = self.inside(t)
            if real and os.path.isfile(real):
                return real, None
        parts = [p.lower() for p in text.split("/") if p not in ("", ".", "..")]
        if not parts:
            return None, "the file does not say which media it uses"
        hits = self.files().get(parts[-1]) or ([] if "." in parts[-1] else self.files().get("\0" + re.sub(r"[^a-z0-9_]", "_", parts[-1]), []))
        ranked = {}
        for h in hits:
            if self.inside(h):
                same = 0
                for a, b in zip(reversed(h.lower().split(os.sep)), reversed(parts)):
                    if a != b:
                        break
                    same += 1
                ranked.setdefault(same, []).append(os.path.realpath(h))
        if not ranked:
            return None, "not found in the workspace"
        best = sorted(set(ranked[max(ranked)]))
        if len(best) > 1:
            return None, f"{len(best)} files have this name ({', '.join(os.path.relpath(b, self.root) for b in best[:3])}); name one folder in media_folder"
        return best[0], None


def _locate(edit, finder):
    """Find every clip's media and turn its times into frames of that media."""
    edit.missing = {}
    for t in edit.tracks:
        for c in t.clips:
            if c.kind in ("text", "color"):
                continue
            path = why = None
            if c.kind == "sequence":
                head, tail = re.split(r"#+", c.media, maxsplit=1) if "#" in c.media else (c.media, "")
                path, why = finder.find(f"{head}{c.number:0{max(1, c.pad)}d}{tail}")
                if path:
                    c.first = path
                    folder, base = os.path.split(path)
                    m = re.fullmatch(r"(.*?)(\d+)(\.[^.]+)", base)
                    n = c.number
                    have = set(os.listdir(folder))
                    while f"{m[1]}{n:0{c.pad}d}{m[3]}" in have:
                        n += 1
                    c.frames, c.media = n - c.number, os.path.join(folder, m[1] + "#" * c.pad + m[3])
                    c.media_fps, c.tc = edit.fps if edit.format == "edl" else c.media_fps, 0
            elif c.media:
                path, why = finder.find(c.media)
                if path:
                    low = path.lower()
                    c.media = path
                    if t.kind == "audio":
                        c.kind = "sound"
                    elif low.endswith(IMAGE_EXT):
                        c.kind = "still"
                    elif low.endswith(MOVIE_EXT):
                        c.kind = "movie"
                    else:
                        path, why = None, "a sound file on a picture track"
                    if path and c.kind != "still":
                        try:
                            c.frames, c.media_fps, c.tc = _measure(path, c.kind)
                        except OpError as e:
                            path, why = None, str(e)
            else:
                why = f"scene {c.scene!r} was not rendered" if c.scene else "the file does not say which media it uses"
            if not path:
                c.kind = "offline"
                edit.missing.setdefault(c.media or c.name, why)
            if c.kind == "still":
                c.media_fps = edit.fps
                continue
            c.media_fps = c.media_fps or edit.fps
            _place(c, edit)
        for j in t.joins:
            if edit.format == "otio":
                # OTIO gives the cut; the dissolve reaches into both clips around it.
                _grow(j.a, tail=j.after)
                _grow(j.b, head=j.before)
    return edit


def _grow(c, head=0, tail=0):
    c.start, c.end = c.start - head, c.end + tail
    if c.kind not in ("still", "text", "color"):
        c.lo -= (tail if c.reverse else head) * c.rate


def _place(c, edit):
    begin = c.begin * c.media_fps
    zero = c.avail * c.media_fps if c.avail is not None else Fraction(0)
    if c.avail is None and c.tc and begin >= c.tc - Fraction(1, 2):
        zero = Fraction(c.tc)
    if c.kind == "offline":
        c.tc = round(zero)
    lo = begin - zero
    c.lo = Fraction(round(lo)) if abs(lo - round(lo)) < Fraction(1, 100) else lo.limit_denominator(1000)
    c.rate = c.speed * c.media_fps / edit.fps
    c.rate = c.rate.limit_denominator(1000)
    if edit.format == "edl" and c.reverse:
        c.lo -= getattr(c, "under", 0) * c.rate
    if c.frames and (c.lo < 0 or c.lo >= c.frames):
        edit.notes.append(f"{c.name}: the file asks for frame {math.floor(c.lo)}, but the media has {c.frames}; check its timecode")


# ------------------------------------------------------------- building the edit

def _retime(s, c):
    """Give a new strip one constant speed over its visible part, exact to the frame."""
    n = c.frames
    length = c.end - c.start
    if c.rate == 0 or _shown(c, c.start) == _shown(c, c.end - 1) and length > 1:  # a held frame
        media, j, rate = min(max(0, _shown(c, c.start)), n - 1), 0, Fraction(1, length)
        c.lo, c.rate = Fraction(media), rate
    else:
        rate = c.rate
        j = next((j for j in range(rate.denominator) if (c.lo - j * rate).denominator == 1 and c.lo - j * rate >= 0), None)
        if j is None:  # the wanted start falls between frames: take the nearest one Blender can hold
            c.lo, j = Fraction(max(0, math.floor(c.lo))), 0
        media = int(c.lo - j * rate)
    p, q = rate.numerator, rate.denominator
    steps = max(1, min(math.ceil(Fraction(length + j, q)), (n - media) // p))
    points = [(0, 0)]  # (media frame, timeline offset) of each speed key
    if media:
        points.append((media, max(1, round(media / rate)) if rate >= Fraction(1, 50) else media))
    base = points[-1][1]
    if media + p * steps <= n:
        points.append((media + p * steps, base + q * steps))
    if points[-1][0] < n:
        rest = n - points[-1][0]
        points.append((n, points[-1][1] + (max(1, round(rest / rate)) if rate >= Fraction(1, 50) else rest)))
    zero = round(s.content_start)
    keys = s.retiming_keys
    for m, _t in points:
        keys.add(timeline_frame=zero + m)
    if len(keys) != len(points):
        raise OpError(f"Blender could not set the speed of {s.name}")
    # Keys cannot pass each other, so move those that go right from the last one back, then the rest.
    order = [i for i in reversed(range(1, len(points))) if points[i][1] > points[i][0]] + [i for i in range(1, len(points)) if points[i][1] <= points[i][0]]
    for i in order:
        keys[i].timeline_frame = zero + points[i][1]
    got = [k.timeline_frame - zero for k in keys]
    if got != [t for _m, t in points]:
        raise OpError(f"Blender could not set the speed of {s.name} exactly")
    s["bgmcp_speed"] = {"keys": got, "media": [m for m, _t in points]}
    return base + j, points[-1][1]


def _set(owner, key, value):
    try:
        setattr(owner, key, value)
    except (TypeError, ValueError, AttributeError):
        pass  # a setting this Blender does not have


def _dress(s, c, size):
    p = c.props
    if p:
        for k in KEEP:
            if k in p and hasattr(s, k) and not (isinstance(p[k], float) and not math.isfinite(p[k])):
                _set(s, k, p[k])
        for box in ("transform", "crop"):
            for k, v in (p.get(box) or {}).items() if isinstance(p.get(box), dict) and hasattr(s, box) else ():
                if k in ("offset_x", "offset_y", "scale_x", "scale_y", "rotation", "origin", "filter", "min_x", "max_x", "min_y", "max_y"):
                    _set(getattr(s, box), k, v)
        full = 1.0
        if c.fade_in or c.fade_out:  # what was stored may be the faded value of the frame it was saved on
            r = c.resolve or {}
            full = r["opacity"] / 100 if "opacity" in r and s.type != "SOUND" else 10 ** (r["volume"] / 20) if "volume" in r and s.type == "SOUND" else 1.0
            _set(s, "volume" if s.type == "SOUND" else "blend_alpha", full)
    elif c.resolve:
        r = c.resolve
        if s.type == "SOUND":
            if "volume" in r:
                s.volume = min(100.0, 10 ** (r["volume"] / 20))
            if "pan" in r:
                s.pan = max(-1.0, min(1.0, r["pan"] / 100))
        elif hasattr(s, "transform"):
            t, w, h = s.transform, *size
            for k, attr, scale in (("transformationZoomX", "scale_x", 1), ("transformationZoomY", "scale_y", 1), ("transformationPan", "offset_x", w),
                                   ("transformationTilt", "offset_y", h), ("transformationRotationAngle", "rotation", math.pi / 180)):
                if k in r:
                    setattr(t, attr, r[k] * scale)
            for k, attr, scale in (("cropLeft", "min_x", w), ("cropRight", "max_x", w), ("cropBottom", "min_y", h), ("cropTop", "max_y", h)):
                if k in r:
                    setattr(s.crop, attr, max(0, round(r[k] * scale)))
            if "opacity" in r:
                s.blend_alpha = max(0.0, min(1.0, r["opacity"] / 100))
    if c.fade_in or c.fade_out:
        prop = "volume" if s.type == "SOUND" else "blend_alpha"
        full = getattr(s, prop) or 1.0
        spots = ([(s.left_handle, 0.0), (s.left_handle + c.fade_in, full)] if c.fade_in else []) + \
                ([(s.right_handle - c.fade_out, full), (s.right_handle, 0.0)] if c.fade_out else [])
        for f, v in spots:
            setattr(s, prop, v)
            s.keyframe_insert(prop, frame=f)
        setattr(s, prop, full)
        fc = _curve(s.id_data, s, prop)
        for k in fc.keyframe_points if fc else ():
            k.interpolation = c.ease


def _build(edit, sc, first):
    """Lay the edit out in an empty scene."""
    strips = sc.sequence_editor_create().strips
    ch, size, made, taken = 1, (sc.render.resolution_x, sc.render.resolution_y), {}, set()

    def title(c):
        base = re.sub(r"[/\\\0]", "_", c.name).strip() or "Clip"
        name, n = base[:63], 1
        while name in taken:
            n += 1
            name = f"{base[:58]}.{n:03d}"
        taken.add(name)
        return name

    for t in [t for t in edit.tracks if t.kind == "video"] + [t for t in edit.tracks if t.kind == "audio"]:
        lanes = [-1 << 30, -1 << 30] if any(a.end > b.start for a, b in zip(sorted(t.clips, key=lambda c: c.start), sorted(t.clips, key=lambda c: c.start)[1:])) else [-1 << 30]
        need = len(lanes) + bool(t.joins)
        if ch + need - 1 > MAX_CHANNEL:
            raise OpError(f"the timeline needs more than Blender's {MAX_CHANNEL} channels")
        for c in sorted(t.clips, key=lambda c: c.start):
            lane = next((i for i, end in enumerate(lanes) if end <= c.start), None)
            if lane is None:
                raise OpError(f"{c.name}: more than two clips overlap on one track")
            lanes[lane] = c.end
            at, name, start = ch + lane, title(c), first + c.start
            length = c.end - c.start
            # Media is trimmed past the end of the edit and then moved in, or its unused part would push its neighbors away.
            far = first + edit.length + (c.frames or 0) + length
            if c.kind in ("movie", "sound"):
                make = strips.new_movie if c.kind == "movie" else strips.new_sound
                s = make(name=name, filepath=c.media, channel=at, frame_start=far)
            elif c.kind == "sequence":
                s = strips.new_image(name=name, filepath=c.first, channel=at, frame_start=far)
                head, tail = os.path.basename(c.media).split("#" * c.pad, 1)
                for n in range(c.number + 1, c.number + c.frames):
                    s.elements.append(f"{head}{n:0{c.pad}d}{tail}")
            elif c.kind == "still":
                s = strips.new_image(name=name, filepath=c.media, channel=at, frame_start=start)
            else:
                s = strips.new_effect(name=name, type="TEXT" if c.kind == "text" else "COLOR", channel=at, frame_start=start, length=length)
                if c.kind == "text":
                    s.text = c.text
                else:
                    s.color = [float(x) for x in c.color[:3]] if c.color else (0.35, 0.05, 0.05)
                if c.kind == "offline":
                    s["bgmcp_offline"] = {"url": c.media or "", "lo": str(c.lo), "rate": str(c.rate), "fps": str(c.media_fps), "tc": c.tc,
                                          "reverse": c.reverse, "start": start, "end": first + c.end, "left": start}
            if c.kind in ("movie", "sound", "sequence"):
                whole = c.frames
                if c.rate != 1:
                    offset, whole = _retime(s, c)
                else:
                    if c.lo.denominator != 1:
                        c.lo = Fraction(math.floor(c.lo))
                    offset = int(c.lo)
                if c.reverse:
                    s.use_reverse_frames = True
                    home = first + c.end + offset - whole
                else:
                    home = start - offset
                s.right_handle = far + start - home + length
                s.left_handle = far + start - home
                s.frame_start = home
            else:
                s.left_handle, s.right_handle = start, first + c.end
            if (s.left_handle, s.right_handle) != (start, first + c.end):
                raise OpError(f"{name}: Blender put the clip on other frames")
            if s.channel != at:
                raise OpError(f"{name}: Blender moved the clip to another channel")
            s.mute = c.mute
            if c.kind != "offline":
                _dress(s, c, size)
            made[id(c)] = s
        for j in t.joins:
            a, b = made[id(j.a)], made[id(j.b)]
            strips.new_effect(name=title(_clip(name=f"{j.kind} {a.name}>{b.name}")), type=j.kind.upper(), channel=ch + len(lanes),
                              frame_start=b.left_handle, length=j.length, input1=a, input2=b)
        label = sc.sequence_editor.channels[ch]
        if t.name:
            label.name = t.name
        ch += need
    for f, name in edit.markers:
        sc.timeline_markers.new(name, frame=first + f)
    sc.frame_start, sc.frame_end = first, first + edit.length - 1


# ------------------------------------------------------------- comparing

def _label(c):
    """What a clip shows, in words that are the same on both sides."""
    if c.kind == "text":
        return f"text {c.text!r}"
    if c.kind == "color":
        return "color"
    return os.path.basename(_split_url(c.media)) if c.kind == "offline" and c.media else c.media or f"scene {c.scene}"


def _frames_of(track, length):
    """For every frame: what is seen, which frame of it, and any dissolve."""
    out = [()] * length
    for c in track.clips:
        name = _label(c)
        fast = c.kind in ("still", "text", "color")
        for f in range(max(0, c.start), min(length, c.end)):
            out[f] += ((name, 0 if fast else _shown(c, f), c.reverse),)
        for n, a in ((c.fade_in, c.start), (c.fade_out, c.end - c.fade_out)):
            for f in range(max(0, a), min(length, a + n)):
                out[f] += (("fade", n, a),)
    for j in track.joins:
        for f in range(max(0, j.at), min(length, j.at + j.length)):
            out[f] += (("wipe" if j.kind == "wipe" else "dissolve", j.length, j.at),)
    return [tuple(sorted(x, key=str)) for x in out]


def _compare(one, two):
    """Frame-by-frame differences between two edits, track by track."""
    length = max(one.length, two.length)
    rows, wrong = [], set()
    for kind in ("video", "audio"):
        a, b = [t for t in one.tracks if t.kind == kind], [t for t in two.tracks if t.kind == kind]
        for i in range(max(len(a), len(b))):
            empty = SimpleNamespace(clips=[], joins=[], name=None)
            x, y = a[i] if i < len(a) else empty, b[i] if i < len(b) else empty
            off, first = 0, None
            for f, (p, q) in enumerate(zip(_frames_of(x, length), _frames_of(y, length))):
                if p != q:
                    off += 1
                    wrong.add(f)
                    first = first or (f, p, q)
            row = {"track": f"{kind} {i + 1}", "name": y.name or x.name, "clips": len(y.clips), "frames_different": off}
            if first:
                said = lambda v: ", ".join(f"{os.path.basename(str(n))} {k}" for n, k, *_ in v) or "nothing"  # noqa: E731
                row["first"] = {"frame": first[0], "timeline": said(first[1]), "file": said(first[2])}
            rows.append(row)
    return length, sorted(wrong), rows


def _sibling(path, n):
    stem, ext = os.path.splitext(path)
    return f"{stem}_V{n}{ext}"


def _load(path, fps, start_tc):
    """A timeline file as an edit. An .edl brings its _V2, _V3 ... siblings along, one per picture track."""
    if os.path.getsize(path) > MAX_FILE:
        raise OpError("the file is larger than 64 MB")
    if path.lower().endswith(".otio"):
        return _read_otio(path), [path]
    files = [path]
    while os.path.isfile(more := _sibling(path, len(files) + 1)) and len(files) < 64:
        files.append(more)
    if len(files) > 1 and not start_tc:
        start_tc = min((_edl_first(f, fps) for f in files), key=lambda x: x[0])[1]
    edits = [_read_edl(f, fps, start_tc) for f in files]
    top = edits[0]
    for e in edits[1:]:
        top.tracks[sum(t.kind == "video" for t in top.tracks):0] = [t for t in e.tracks if t.kind == "video"]
        top.notes += e.notes
        top.left_out += e.left_out
        top.length = max(top.length, e.length)
    return top, files


def _edl_first(path, fps):
    _title, rows, _notes = _edl_rows(path, fps)
    return min((_untc(r.rec[0] if _is_drop(fps) else r.rec[0].replace(";", ":"), fps), r.rec[0]) for r in rows)


# ------------------------------------------------------------- tools

def _which_scene(args):
    name = _name(args, "scene", required=False)
    sc = bpy.data.scenes.get(name) if name else _scene()
    if sc is None:
        raise OpError(f"no scene named {name!r}. There is: {', '.join(s.name for s in bpy.data.scenes)}")
    return sc


def _fps_arg(args, default):
    if "fps" not in args:
        return default
    v = args["fps"]
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not 1 <= v <= 240:
        raise OpError("fps must be between 1 and 240")
    return _snap(v)


def _folder_arg(args):
    raw = args.get("media_folder")
    if raw is None:
        return None
    if not isinstance(raw, str) or raw.startswith(("/", "\\")) or ".." in raw.replace("\\", "/").split("/") or ":" in raw:
        raise OpError("media_folder must be a folder in the workspace")
    root = os.path.realpath(_ops.WORKSPACE)
    real = os.path.realpath(os.path.join(root, raw))
    if os.path.commonpath([real, root]) != root or not os.path.isdir(real):
        raise OpError(f"media_folder: no folder {raw!r} in the workspace")
    return real


def _use_renders(edit, sc, out, args):
    """Scenes are not media anyone else can open: point them at a rendered movie."""
    from .ops_render import op_render_animation
    render, handles = bool(args.get("render_scenes")), _int(args, "handles", 12, 0, 1000)
    root = os.path.realpath(_ops.WORKSPACE)
    engine = _choice(args, "engine", None, tuple(ENGINES)) if args.get("engine") else None
    todo, done, reused = {}, [], []
    for t in edit.tracks:
        for c in t.clips:
            if c.kind == "scene":
                todo.setdefault(c.strip, []).append(c)
    win = bpy.context.window_manager.windows[0]
    for name, clips in todo.items():
        s = sc.sequence_editor.strips_all[name]
        lo = max(0, math.floor(min(c.lo for c in clips)) - handles)
        hi = min(clips[0].frames, max(math.floor(c.lo + (c.end - c.start - 1) * c.rate) for c in clips) + 1 + handles)
        if render:
            safe = re.sub(r"[^A-Za-z0-9_.-]", "_", name).strip(".") or "scene"
            path = os.path.join(os.path.splitext(out)[0] + "_media", f"{safe}.mov")
            _guard_output_path(os.path.realpath(path), root)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            was, keep = win.scene, _Saved()
            tmp = bpy.data.scenes.new("bgmcp render")
            try:
                r, q = tmp.render, sc.render
                r.fps, r.fps_base, r.resolution_x, r.resolution_y, r.resolution_percentage = q.fps, q.fps_base, q.resolution_x, q.resolution_y, 100
                tmp.view_settings.view_transform = "Standard"
                one = tmp.sequence_editor_create().strips.new_scene(name="s", scene=s.scene, channel=1, frame_start=1)
                one.scene_camera, one.scene_input = s.scene_camera, s.scene_input
                if engine:  # the scene inside the strip is what gets rendered, with its own settings
                    keep.set(s.scene.render, "engine", _ops._eevee_id() if engine == "eevee" else ENGINES[engine])
                win.scene = tmp
                op_render_animation({"video": path, "start": 1 + lo, "end": hi, "width": r.resolution_x, "height": r.resolution_y, "isolated": True})
            finally:
                win.scene = was
                keep.restore()
                bpy.data.scenes.remove(tmp)
            s["bgmcp_render"] = {"path": os.path.relpath(path, root), "first": lo, "count": hi - lo}
            done.append(os.path.relpath(path, root))
        kept = _rendered(s, clips, root)
        if kept is None:
            edit.notes.append(f"{name}: shows scene {clips[0].scene!r}, which only Blender can open; it is an empty clip in the file. Pass render_scenes to render it")
            continue
        if not render:
            reused.append(kept["path"])
        _point(clips, kept, root)
    return done, reused


def _rendered(s, clips, root):
    kept = s.get("bgmcp_render")
    kept = kept.to_dict() if hasattr(kept, "to_dict") else kept
    if not kept or not os.path.isfile(os.path.join(root, kept["path"])):
        return None
    need = max(math.floor(c.lo + (c.end - c.start - 1) * c.rate) for c in clips)
    return kept if min(c.lo for c in clips) >= kept["first"] and need < kept["first"] + kept["count"] else None


def _point(clips, kept, root):
    path = os.path.realpath(os.path.join(root, kept["path"]))
    frames, fps, tc = _measure(path, "movie")
    for c in clips:
        c.kind, c.media, c.lo, c.frames, c.media_fps, c.tc = "movie", path, c.lo - kept["first"], frames, fps, tc


def _settle_scenes(edit, sc):
    """For a comparison: scenes that were rendered for an export count as those movies."""
    root = os.path.realpath(_ops.WORKSPACE)
    groups = {}
    for t in edit.tracks:
        for c in t.clips:
            if c.kind == "scene":
                groups.setdefault(c.strip, []).append(c)
    for name, clips in groups.items():
        kept = _rendered(sc.sequence_editor.strips_all[name], clips, root)
        if kept:
            _point(clips, kept, root)


def _for_edl(edit):
    """What an EDL can hold of an edit: clips and black, one picture track per file, four sound tracks."""
    pictures = []
    for t in edit.tracks:
        if t.kind == "video":
            lost = [c for c in t.clips if c.kind == "text" or c.kind == "scene"]
            for c in lost:
                edit.left_out.append({"strip": c.name, "why": "titles do not fit in an EDL; send them with subtitles_export" if c.kind == "text"
                                      else f"shows scene {c.scene!r}; pass render_scenes to render it"})
            if any(c.kind == "color" and max(c.color or [0]) > 0 for c in t.clips):
                edit.notes.append("an EDL only knows black, so colored strips become black")
            t.clips = [c for c in t.clips if c not in lost]
            t.joins = [j for j in t.joins if j.a in t.clips and j.b in t.clips]
            if t.clips:
                pictures.append(t)
    sounds = [t for t in edit.tracks if t.kind == "audio"]
    for t in sounds[4:]:
        edit.left_out.append({"strip": t.name, "why": "an EDL holds four sound tracks"})
    edit.tracks = pictures + sounds[:4]
    if not edit.tracks:
        raise OpError("nothing in this edit fits in an EDL; use .otio")
    return pictures, sounds[:4]


def _spread(edit):
    """Black in an EDL is the same as nothing, so leave it out of a comparison."""
    for t in edit.tracks:
        t.clips = [c for c in t.clips if c.kind != "color"]
        t.joins = [j for j in t.joins if j.a in t.clips and j.b in t.clips]
    edit.tracks = [t for t in edit.tracks if t.clips]


def _check_file(sc, path, fps, start_tc, folder=None):
    mine = _read_scene(sc)
    _settle_scenes(mine, sc)
    theirs, files = _load(path, fps, start_tc)
    _locate(theirs, _Finder(os.path.dirname(path), folder))
    if path.lower().endswith(".edl"):
        _for_edl(mine)
        _spread(mine)
        _spread(theirs)
        # An EDL does not say where the programme starts: line both up on the first picture or sound.
        for e in (mine, theirs):
            shift = min((c.start for t in e.tracks for c in t.clips), default=0)
            for t in e.tracks:
                for x in t.clips:
                    x.start, x.end = x.start - shift, x.end - shift
                for j in t.joins:
                    j.at -= shift
            e.length = max((c.end for t in e.tracks for c in t.clips), default=1)
    return (*_compare(mine, theirs), mine, theirs, files)


def op_edit_export(args):
    out = _path(args, "output", EDIT_EXT)
    sc = _which_scene(args)
    edl = out.lower().endswith(".edl")
    style = _choice(args, "reels", "file", ("file", "short", "ax"))
    links = {"as": _choice(args, "links", "url", ("url", "path", "relative")), "root": args.get("media_root") or "", "home": os.path.dirname(out)}
    if not isinstance(links["root"], str) or len(links["root"]) > 240 or any(ord(x) < 32 for x in links["root"]):
        raise OpError("media_root must be a folder path on the receiver's computer")
    edit = _read_scene(sc)
    drop = bool(args.get("drop_frame", _is_drop(edit.fps) and edl))
    if drop and not _is_drop(edit.fps):
        raise OpError("drop-frame timecode only exists at 29.97 and 59.94 frames per second")
    start_tc = args.get("start_timecode", "01:00:00;00" if drop else "01:00:00:00")
    if not isinstance(start_tc, str):
        raise OpError("start_timecode must look like 01:00:00:00")
    edit.start = _untc(start_tc, edit.fps)
    rendered, reused = _use_renders(edit, sc, out, args)
    home = tempfile.mkdtemp(prefix=".bgmcp-export-", dir=os.path.dirname(out))
    try:
        made = []
        if edl:
            pictures, sounds = _for_edl(edit)
            odd = sorted({float(round(c.media_fps, 3)) for t in edit.tracks for c in t.clips if c.media_fps and c.media_fps != edit.fps})
            if odd:
                edit.notes.append(f"media at {', '.join(map(str, odd))} fps in a {float(edit.fps):.3f} fps edit: an EDL counts everything in timeline frames, so source frames can be off by one. OTIO is exact")
            for i, t in enumerate(pictures or [None]):
                final = out if i == 0 else _sibling(out, i + 1)
                _guard_output_path(os.path.realpath(final), os.path.realpath(_ops.WORKSPACE))
                staged = os.path.join(home, os.path.basename(final))
                _write_edl(edit, t, sounds if i == 0 else [], staged, style, drop, links)
                made.append((staged, final))
        else:
            staged = os.path.join(home, os.path.basename(out))
            _write_otio(edit, staged, links, _native_clips(sc))
            made.append((staged, out))
        for a, b in made:
            outputs.move(a, b)
        if edl:  # a track fewer than last time must not leave its old file behind
            n = len(made) + 1
            while os.path.isfile(stale := _sibling(out, n)):
                with open(stale, encoding="utf-8", errors="replace") as f:
                    if f.readline().strip() != f"TITLE: {edit.name}":
                        break
                os.remove(stale)
                n += 1
    finally:
        shutil.rmtree(home, ignore_errors=True)
    root = os.path.realpath(_ops.WORKSPACE)
    length, wrong, rows, _mine, _theirs, _files = _check_file(sc, out, edit.fps, start_tc if edl else None)
    reply = {"files": [os.path.relpath(b, root) for _a, b in made], "fps": float(round(edit.fps, 3)), "start_timecode": start_tc, "frames": edit.length,
             "tracks": [{"name": t.name, "kind": t.kind, "clips": len(t.clips), **({"transitions": len(t.joins)} if t.joins else {})} for t in edit.tracks],
             "read_back": {"frames_compared": length, "frames_different": len(wrong)}}
    if wrong:
        reply["read_back"]["tracks"] = [r for r in rows if r["frames_different"]][:8]
    for k, v in (("rendered", rendered), ("reused_renders", reused), ("left_out", edit.left_out), ("notes", list(dict.fromkeys(edit.notes)))):
        if v:
            reply[k] = v[:40]
    return reply


def op_edit_import(args):
    path = _path(args, "path", EDIT_EXT, must_exist=True)
    folder = _folder_arg(args)
    first = _int(args, "start", 1, 0, 1000000)
    was = _scene()
    edit, files = _load(path, _fps_arg(args, _scene_fps(was)), args.get("start_timecode"))
    if "fps" in args and edit.format == "otio" and _snap(args["fps"]) != edit.fps:
        raise OpError(f"this OTIO file says {float(edit.fps):.3f} fps; leave fps out")
    name = _name(args, "scene", required=False) or (re.sub(r"[/\\\0]", "_", edit.name).lstrip(".") or os.path.splitext(os.path.basename(path))[0])[:63]
    if name in bpy.data.scenes:
        raise OpError(f"a scene named {name!r} exists; give the new one another name in scene")
    root = os.path.realpath(_ops.WORKSPACE)
    win = bpy.context.window_manager.windows[0]
    sc = bpy.data.scenes.new(name)
    try:
        r, q = sc.render, was.render
        size = edit.size if isinstance(edit.size, list) and len(edit.size) == 2 and all(isinstance(x, int) and 4 <= x <= 16384 for x in edit.size) else None
        r.resolution_x, r.resolution_y = size or (q.resolution_x, q.resolution_y)
        r.fps = round(edit.fps)
        r.fps_base = float(round(edit.fps) / edit.fps)
        sc.view_settings.view_transform = "Standard"  # footage is already graded for the screen
        for k, v in edit.view.items() if isinstance(edit.view, dict) else ():  # unless the edit left Blender with another view
            if k in ("view_transform", "look", "exposure", "gamma"):
                _set(sc.view_settings, k, v)
        win.scene = sc
        _locate(edit, _Finder(os.path.dirname(path), folder))
        if edit.missing and not args.get("allow_missing", True):
            raise OpError("missing media: " + "; ".join(f"{k} ({v})" for k, v in list(edit.missing.items())[:10]))
        _build(edit, sc, first)
        length, wrong, rows = _compare(_read_scene(sc), edit)
    except Exception:
        win.scene = was
        bpy.data.scenes.remove(sc)
        raise
    reply = {"scene": sc.name, "files": [os.path.relpath(f, root) for f in files], "fps": float(round(edit.fps, 3)), "frames": [sc.frame_start, sc.frame_end],
             "start_timecode": _tc(edit.start, edit.fps, _is_drop(edit.fps) and edit.format == "edl"),
             "tracks": [{"name": t.name, "kind": t.kind, "clips": len(t.clips), **({"transitions": len(t.joins)} if t.joins else {})} for t in edit.tracks],
             "markers": len(edit.markers), "built": {"frames_compared": length, "frames_different": len(wrong)}}
    if wrong:
        reply["built"]["tracks"] = [r for r in rows if r["frames_different"]][:8]
    if edit.missing:
        reply["missing"] = [{"media": k, "why": v} for k, v in edit.missing.items()][:40]
    for k, v in (("left_out", edit.left_out), ("notes", list(dict.fromkeys(edit.notes)))):
        if v:
            reply[k] = v[:40]
    return reply


def op_edit_info(args):
    path = _path(args, "path", EDIT_EXT, must_exist=True)
    limit = _int(args, "limit", 60, 1, 500)
    edit, files = _load(path, _fps_arg(args, _scene_fps(_scene())), args.get("start_timecode"))
    _locate(edit, _Finder(os.path.dirname(path), _folder_arg(args)))
    root = os.path.realpath(_ops.WORKSPACE)
    drop = _is_drop(edit.fps) and edit.format == "edl"
    rows = []
    for i, t in enumerate(edit.tracks):
        for c in t.clips:
            row = {"track": i + 1, "name": c.name, "timecode": _tc(edit.start + c.start, edit.fps, drop), "frames": [c.start, c.end - 1], "kind": c.kind}
            if c.kind in MEDIA:
                row["media"] = os.path.relpath(c.media, root) if c.kind not in ("offline", "scene") else c.media
                if c.kind != "still":
                    row["media_frame"] = _shown(c, c.start)
                    speed = c.rate * edit.fps / c.media_fps
                    if speed != 1 or c.reverse:
                        row["speed_percent"] = round(float(-speed if c.reverse else speed) * 100, 2)
            for k in ("fade_in", "fade_out"):
                if getattr(c, k):
                    row[k] = getattr(c, k)
            rows.append(row)
    return {"format": edit.format, "title": edit.name, "files": [os.path.relpath(f, root) for f in files], "fps": float(round(edit.fps, 3)),
            "start_timecode": _tc(edit.start, edit.fps, drop), "frames": edit.length,
            "tracks": [{"name": t.name, "kind": t.kind, "clips": len(t.clips)} for t in edit.tracks],
            "clips": rows[:limit], **({"clips_not_listed": len(rows) - limit} if len(rows) > limit else {}),
            "transitions": [{"track": i + 1, "kind": j.kind, "frames": [j.at, j.at + j.length - 1], "from": j.a.name, "to": j.b.name}
                            for i, t in enumerate(edit.tracks) for j in t.joins][:limit],
            "markers": [{"frame": f, "name": n} for f, n in edit.markers][:limit],
            "missing": [{"media": k, "why": v} for k, v in edit.missing.items()][:40],
            "left_out": edit.left_out[:40], "notes": list(dict.fromkeys(edit.notes))[:40]}


def op_edit_check(args):
    path = _path(args, "path", EDIT_EXT, must_exist=True)
    sc = _which_scene(args)
    length, wrong, rows, mine, theirs, files = _check_file(sc, path, _scene_fps(sc), args.get("start_timecode"), _folder_arg(args))
    root = os.path.realpath(_ops.WORKSPACE)
    same_rate = mine.fps == theirs.fps
    spans = []
    for f in wrong:
        if spans and spans[-1][1] == f - 1:
            spans[-1][1] = f
        else:
            spans.append([f, f])
    return {"verdict": "pass" if not wrong and same_rate else "fail", "files": [os.path.relpath(f, root) for f in files], "scene": sc.name,
            "frames_compared": length, "frames_different": len(wrong), "different_at": spans[:20], "tracks": rows[:64],
            **({} if same_rate else {"fps": {"timeline": float(round(mine.fps, 3)), "file": float(round(theirs.fps, 3))}}),
            "missing": [{"media": k, "why": v} for k, v in theirs.missing.items()][:40], "not_compared": mine.left_out[:40]}


OPS = {
    "edit_export": op_edit_export,
    "edit_import": op_edit_import,
    "edit_info": op_edit_info,
    "edit_check": op_edit_check,
}
