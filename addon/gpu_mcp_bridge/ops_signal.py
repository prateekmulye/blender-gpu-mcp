"""Reading sound and pictures as numbers: animation keys that follow a sound,
and the scopes a colourist looks at."""

import math

import numpy as np

from .ops import OpError, _choice, _int, _name, _num, _path, _scene, _vec
from .ops_anim import op_animate
from .ops_face import _load_audio
from .ops_handoff import _save_pixels
from .ops_rna import _resolve
from .ops_style import _picture

BANDS = {"all": (20, 20000), "bass": (20, 200), "mid": (200, 2500), "treble": (2500, 16000), "voice": (120, 4000)}
AUDIO_EXT = (".wav", ".mp3", ".ogg", ".flac", ".m4a", ".aac", ".opus")


def _powers(x, rate, times, low, high, width):
    """Power between two pitches around each time, from windowed spectra."""
    n = int(2 ** round(math.log2(rate * width)))
    win = np.hanning(n)
    f = np.fft.rfftfreq(n, 1 / rate)
    keep = (f >= low) & (f < high)
    if not keep.any():
        raise OpError(f"the band holds nothing at {rate:.0f} samples a second; make it at least {rate / n:.0f} Hz wide")
    pad = np.concatenate([np.zeros(n), x, np.zeros(2 * n)])
    at = np.clip((np.asarray(times) * rate).astype(int) + n // 2, 0, len(pad) - n)
    out = np.empty(len(at))
    for i in range(0, len(at), 512):
        spec = np.abs(np.fft.rfft(pad[at[i:i + 512, None] + np.arange(n)] * win, axis=1)[:, keep]) ** 2
        out[i:i + 512] = spec.sum(1)
    return out * 2 / (n * (win ** 2).sum())


def _beats(x, rate, low, high):
    """Times where new sound starts, and the tempo they repeat at."""
    step = 0.01
    t = np.arange(0, len(x) / rate, step)
    edges = np.geomspace(max(low, 30), min(high, rate / 2 * 0.98), 9)
    rise = np.zeros(len(t))
    for lo, hi in zip(edges[:-1], edges[1:]):
        try:
            p = 10 * np.log10(_powers(x, rate, t, lo, hi, 0.04) + 1e-9)
        except OpError:
            continue
        p = np.maximum(p, p.max() - 60)
        rise += np.maximum(0, p - np.concatenate([p[:2], p[:-2]]))
    if rise.max() < 6:
        return [], None
    k = 30
    base = np.convolve(np.pad(rise, k, "edge"), np.ones(2 * k + 1) / (2 * k + 1), "valid")
    lift = rise - base - 0.12 * rise.max()
    peaks = []
    for i in range(1, len(t) - 1):
        if lift[i] > 0 and rise[i] >= rise[i - 1] and rise[i] > rise[i + 1]:
            if peaks and t[i] - t[peaks[-1]] < 0.12:
                if rise[i] > rise[peaks[-1]]:
                    peaks[-1] = i
            else:
                peaks.append(i)
    tempo = None
    if len(peaks) >= 4:
        r = rise - rise.mean()
        lags = np.arange(int(0.3 / step), int(1.05 / step))
        if len(r) > 2 * lags[-1]:
            score = np.array([(r[:-n] * r[n:]).mean() for n in lags]) * np.exp(-0.5 * (np.log2(lags * step / 0.5) / 0.9) ** 2)
            i = int(np.argmax(score))
            if 0 < i < len(lags) - 1:
                a, b, c = score[i - 1:i + 2]
                if b > 0:
                    tempo = 60 / ((lags[i] + 0.5 * (a - c) / (a - 2 * b + c)) * step)
    return [float(t[i]) for i in peaks], tempo


def _span(args, key, default):
    v = args.get(key, default)
    if isinstance(v, list):
        return np.array(_vec(args, key, None, -1e6, 1e6, n=len(v) if 1 <= len(v) <= 4 else 3), float)
    return np.array([_num(args, key, default, -1e6, 1e6)])


def op_sound_keys(args):
    path = _path(args, "audio", AUDIO_EXT, must_exist=True)
    x, rate = _load_audio(path)
    band = args.get("band", "all")
    if isinstance(band, list):
        lo, hi = _vec(args, "band", None, 1, 48000, n=2)
        if hi <= lo:
            raise OpError("band must be [low, high] in Hz")
    else:
        lo, hi = BANDS[_choice(args, "band", "all", tuple(BANDS))]
    hi = min(hi, rate / 2)
    if lo >= hi:
        raise OpError(f"this recording has nothing above {rate / 2:.0f} Hz")
    follow = _choice(args, "follow", "level", ("level", "beats"))
    low, high = _span(args, "low", 0.0), _span(args, "high", 1.0)
    parts = max(len(low), len(high))
    if parts == 1 and "index" not in args:  # one number for a vector such as scale means the same for each part
        known = getattr(_resolve(args.get("target", "")), "bl_rna", None)
        known = known and known.properties.get(str(args.get("prop")))
        parts = max(getattr(known, "array_length", 0), 1)
    low, high = (np.repeat(v, parts) if len(v) == 1 else v for v in (low, high))
    if len(low) != len(high):
        raise OpError("low and high must have the same number of parts")
    attack, release = _num(args, "attack", 0.02, 0, 10), _num(args, "release", 0.15, 0, 10)
    curve = _num(args, "curve", 1, 0.1, 10)
    sc = _scene()
    fps = sc.render.fps / sc.render.fps_base
    start = _int(args, "start", sc.frame_start, -100_000, 1_000_000)
    count = int(math.ceil(len(x) / rate * fps)) + 1
    if "frames" in args:
        count = min(count, _int(args, "frames", count, 2, 4000))
    if count > 4000:
        raise OpError(f"the sound covers {count} frames, over 4000; give frames, or split the recording")
    t = np.arange(count) / fps
    beats, tempo = _beats(x, rate, lo, hi)
    if follow == "level":
        p = 10 * np.log10(_powers(x, rate, t, lo, hi, 0.046 if lo >= 60 else 0.09) + 1e-12)
        if p.max() < -100:
            raise OpError("the recording is silent in this band")
        top = np.percentile(p[p > p.max() - 40], 98)
        level = np.clip((p - (top - 30)) / 30, 0, 1)
    else:
        if not beats:
            raise OpError("no beats were found in this band; use follow level, or another band")
        level = np.zeros(count)
        for b in beats:
            i = int(round(b * fps))
            if i < count:
                level[i] = 1
    out, now = np.empty(count), 0.0
    up, down = (1 - math.exp(-1 / (fps * s)) if s > 0 else 1.0 for s in (attack if follow == "level" else 0, release))
    for i, v in enumerate(level):
        now += (v - now) * (up if v > now else down)
        out[i] = now
    if follow == "level" and out.max() > 0:
        out /= out.max()
    out = out ** curve
    values = low + (high - low) * out[:, None]
    done = op_animate({"target": args.get("target", ""), "prop": args.get("prop"), "interpolation": "LINEAR",
                       "keys": [[start + i, float(v[0]) if len(low) == 1 else [float(c) for c in v]] for i, v in enumerate(values)],
                       **({"index": args["index"]} if "index" in args else {})})
    made = 0
    if args.get("markers"):
        for b in beats[:500]:
            f = start + int(round(b * fps))
            if f <= start + count:
                sc.timeline_markers.new(f"beat {made + 1}", frame=f)
                made += 1
    return {"target": done["target"], "prop": done["prop"], "frames": done["frames"], "keys": done["keys"], "seconds": round(len(x) / rate, 2),
            "beats": [round(b, 2) for b in beats[:200]], "beat_count": len(beats), "tempo_bpm": round(tempo, 1) if tempo else None, "markers": made,
            "loudest_at": int(start + np.argmax(out)), "average": round(float(out.mean()), 3)}


# ---------------------------------------------------------------- scopes

LUMA = np.array([0.2126, 0.7152, 0.0722])


def _tone(rgb):
    """Blue and red difference signals (Rec. 709), as a vectorscope shows them."""
    y = rgb @ LUMA
    return (rgb[..., 2] - y) / 1.8556, (rgb[..., 0] - y) / 1.5748


def _plot(count, gain=1.0):
    peak = np.percentile(count[count > 0], 99) if (count > 0).any() else 1
    return np.clip(count / peak * gain, 0, 1) ** 0.5


def op_picture_scopes(args):
    path = _path(args, "picture", (".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff", ".bmp"), must_exist=True)
    px = _picture(path)
    h, w = px.shape[:2]
    if "region" in args:
        x0, y0, x1, y1 = _vec(args, "region", None, 0, 1, n=4)
        if x1 - x0 < 0.005 or y1 - y0 < 0.005:
            raise OpError("region must be [left, top, right, bottom] as shares of the picture")
        px = px[int((1 - y1) * h):max(int((1 - y0) * h), int((1 - y1) * h) + 1), int(x0 * w):max(int(x1 * w), int(x0 * w) + 1)]
        h, w = px.shape[:2]
    y = px @ LUMA
    cb, cr = _tone(px)
    sat = np.hypot(cb, cr) * 2
    flat = px.reshape(-1, 3)
    marks = np.percentile(y, [0.1, 1, 50, 99, 99.9])
    parts = {c: {"mean": round(float(flat[:, i].mean()), 4), "low": round(float(np.percentile(flat[:, i], 1)), 4), "high": round(float(np.percentile(flat[:, i], 99)), 4),
                 "clipped": round(float((flat[:, i] >= 254.5 / 255).mean()), 4), "crushed": round(float((flat[:, i] <= 0.5 / 255).mean()), 4)} for i, c in enumerate(("red", "green", "blue"))}
    calm = (sat < 0.12) & (y > 0.08) & (y < 0.95)
    cast = [round(float(v), 4) for v in (px[calm].mean(0) - px[calm].mean())] if calm.sum() > 0.01 * y.size else None
    angle = math.degrees(math.atan2(float(cr.mean()), float(cb.mean()))) % 360
    notes = []
    if (y >= 254.5 / 255).mean() > 0.01:
        notes.append("over 1% of the picture is pure white: lower the exposure or the lights")
    if (y <= 0.5 / 255).mean() > 0.05:
        notes.append("over 5% of the picture is pure black: lift the shadows or add fill light")
    if marks[3] - marks[1] < 0.35:
        notes.append("low contrast: the tones cover less than 35% of the range")
    if cast and max(np.abs(cast)) > 0.03:
        notes.append(f"the neutral parts lean {('red', 'green', 'blue')[int(np.argmax(cast))]}")
    hist = np.histogram(y, bins=16, range=(0, 1))[0] / y.size
    out = {"size": [w, h], "luma": {"black_point": round(float(marks[1]), 4), "middle": round(float(marks[2]), 4), "white_point": round(float(marks[3]), 4), "mean": round(float(y.mean()), 4),
                                    "clipped": round(float((y >= 254.5 / 255).mean()), 4), "crushed": round(float((y <= 0.5 / 255).mean()), 4)},
           "histogram_16": [round(float(v), 4) for v in hist], "channels": parts, "saturation": {"mean": round(float(sat.mean()), 4), "highest": round(float(np.percentile(sat, 99.5)), 4)},
           "hue_angle_deg": round(angle, 1) if sat.mean() > 0.01 else None, "neutral_cast": cast, "notes": notes}
    if "output" not in args:
        return out
    target = _path(args, "output", (".png",))
    H, W = 256, 384
    sheet = np.full((2 * H + 24, 2 * W + 24, 3), 0.07)

    def panel(row, col, a):  # row 0 is the upper row
        y0 = 8 + (1 - row) * (H + 8)
        x0 = 8 + col * (W + 8)
        a = np.maximum(a, 0.02)
        for v in (0, 0.25, 0.5, 0.75, 1):
            k = min(int(v * (H - 1)), H - 1)
            a[k] = np.maximum(a[k], 0.16)
        sheet[y0:y0 + H, x0:x0 + W] = a
    step = max(1, int(math.sqrt(h * w / 1_000_000)))
    small = px[::step, ::step]
    cols = np.broadcast_to((np.arange(small.shape[1]) + 0.5) / small.shape[1], small.shape[:2])

    def wave(v, width):
        n = min(width, v.shape[1])  # a narrow picture is stretched, not drawn with gaps
        c, _a, _b = np.histogram2d(np.clip(v, 0, 1).ravel(), cols.ravel(), bins=(H, n), range=((0, 1), (0, 1)))
        return _plot(c, 1.2)[:, np.arange(width) * n // width]
    panel(0, 0, np.repeat(wave(small @ LUMA, W)[..., None], 3, 2) * [0.75, 1, 0.8])
    parade = np.zeros((H, W, 3))
    for i in range(3):
        tint = np.full(3, 0.18)
        tint[i] = 1
        parade[:, i * (W // 3):(i + 1) * (W // 3)] = wave(small[..., i], W // 3)[..., None] * tint
    panel(0, 1, parade)
    bars = np.zeros((H, W, 3))
    for i in range(3):
        c = np.histogram(small[..., i], bins=W, range=(0, 1))[0].astype(float)
        c = np.minimum(c / max(np.percentile(c, 99), 1), 1)
        bars[..., i] = (np.arange(H)[:, None] / H < c[None]) * 0.8
    panel(1, 0, bars)
    u, v = _tone(small)
    c, _a, _b = np.histogram2d(v.ravel(), u.ravel(), bins=(H, H), range=((-0.6, 0.6), (-0.6, 0.6)))
    g = (np.arange(H) + 0.5) / H * 1.2 - 0.6
    V, U = np.meshgrid(g, g, indexing="ij")
    hue = np.clip(np.stack([0.5 + 1.5748 * V, 0.5 - 0.1873 * U - 0.4681 * V, 0.5 + 1.8556 * U], -1), 0.05, 1)
    scope = np.zeros((H, W, 3))
    ring = np.abs(np.hypot(U, V) - 0.5) < 0.003
    side = (W - H) // 2
    scope[:, side:side + H] = _plot(c, 1.5)[..., None] * hue + ring[..., None] * 0.25
    line = (np.abs(U * math.sin(math.radians(123)) - V * math.cos(math.radians(123))) < 0.003) & (V > 0) & (np.hypot(U, V) < 0.5)
    scope[:, side:side + H][line] = 0.4  # where skin of every colour falls
    panel(1, 1, scope)
    _save_pixels(target, sheet)
    out["output"] = target
    out["layout"] = "top left: brightness waveform, top right: red, green and blue parade, bottom left: histogram, bottom right: vectorscope with the skin line"
    return out


OPS = {"sound_keys": op_sound_keys, "picture_scopes": op_picture_scopes}
