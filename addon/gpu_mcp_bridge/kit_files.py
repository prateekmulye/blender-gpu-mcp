"""What is in a kit somebody sent, and whether it is what it says. No Blender here, and nothing of a kit is ever run.

A kit is a folder, or the same folder as one zip file, with a kit.json that names every part: models, pictures, a look, a
drawing and a world plan. All of it is data. The files are first copied to a place of their own and only that copy is read,
so what was checked is also what is used. What is wrong is collected in `stops`; some of it only the artist can judge."""

import hashlib
import json
import math
import os
import stat
import struct
import zipfile
import zlib

from . import editable_math as M
from . import gltf_measure

SCHEMA = "bgmcp.kit/1"
ADAPTERS = {"model": 1, "image": 1, "style": 1, "world": 1, "sketch": 1}  # the kinds of part this version reads, each with its newest format
ENDS = {"model": (".glb",), "image": (".png", ".jpg", ".jpeg", ".hdr", ".exr"), "style": (".json",), "world": (".json",), "sketch": (".json",)}
FIELDS = {"schema", "name", "version", "title", "brief", "prompt", "license", "author", "source", "preview", "cost", "parts"}
OF_PART = {"id", "adapter", "file", "sha256", "bytes", "license", "author", "source", "size", "fallback"}
CLOSED = ("all rights reserved", "proprietary", "editorial", "no redistribution", "not for redistribution", "unknown")  # words in a license that mean: do not pass this on
READS = {"KHR_texture_transform", "KHR_materials_unlit", "EXT_texture_webp", "KHR_lights_punctual", "KHR_materials_emissive_strength", "KHR_materials_ior",
         "KHR_materials_specular", "KHR_materials_transmission", "KHR_materials_clearcoat", "KHR_materials_sheen", "KHR_materials_volume", "KHR_materials_anisotropy"}
MAX_PARTS, MAX_FILES = 256, 2000
MAX_TEXT = 4_000_000
MAX_BYTES = 1_000_000_000
MAX_TRIANGLES = 20_000_000
MAX_SIDE = 16384


class KitError(Exception):
    pass


def text_of(v, most):
    """Text a person can read: no signs that hide or turn it round, and one line unless it is long."""
    if not isinstance(v, str):
        return ""
    v = "".join(c for c in v if c.isprintable() or c.isspace())
    return (v.strip() if most >= 1000 else " ".join(v.split()))[:most]


def plain_id(v):
    return isinstance(v, str) and 1 <= len(v) <= 48 and all(c.isascii() and (c.isalnum() or c in "_-") for c in v)


def plain_name(v):
    return plain_id(v) and v == v.lower() and v[0].isalpha() and v not in ("con", "prn", "aux", "nul") and v[:-1] not in ("com", "lpt")


def _safe(v):
    """A path that stays inside, on every system."""
    if not isinstance(v, str) or not 1 <= len(v) <= 200 or any(c in v for c in "\\:\0") or v.startswith("/"):
        return False
    return all(p and p not in (".", "..") and p == p.strip() and not p.endswith(".") for p in v.split("/"))


def read_json(raw, what):
    try:
        v = json.loads(raw.decode("utf-8"), parse_constant=lambda c: (_ for _ in ()).throw(ValueError(f"{c} is not a number")))
        json.dumps(v, ensure_ascii=False).encode("utf-8")  # half a sign cannot be passed on
    except (ValueError, RecursionError) as e:
        raise KitError(f"{what} cannot be read: {str(e)[:120]}") from None
    if not isinstance(v, dict):
        raise KitError(f"{what} must hold one object")
    return v


# ---------------------------------------------------------------- where the files come from

class _Folder:
    def __init__(self, path):
        self.path = path

    def names(self):
        out = []
        for d, dirs, files in os.walk(self.path):
            out += [os.path.relpath(os.path.join(d, f), self.path).replace(os.sep, "/") for f in files]
            if len(out) > MAX_FILES:
                raise KitError(f"the folder holds more than {MAX_FILES} files")
        return out

    def open(self, name):
        at = self.path
        for p in name.split("/"):
            at = os.path.join(at, p)
            try:
                mode = os.lstat(at).st_mode
            except OSError:
                return None
            if stat.S_ISLNK(mode):
                raise KitError(f"{name} is a link to another place")
        return open(at, "rb") if stat.S_ISREG(mode) else None

    def close(self):
        pass


class _Zip:
    def __init__(self, path):
        try:
            self.zip = zipfile.ZipFile(path)
            rows = self.zip.infolist()
        except (zipfile.BadZipFile, OSError, ValueError, NotImplementedError) as e:
            raise KitError(f"the zip cannot be read: {str(e)[:120]}") from None
        self.rows = {}
        if len(rows) > MAX_FILES:
            raise KitError(f"the zip holds more than {MAX_FILES} files")
        for r in rows:
            if r.is_dir():
                continue
            if not _safe(r.orig_filename):
                raise KitError(f"the zip holds a file that would land outside: {r.filename[:80]!r}")
            if stat.S_ISLNK(r.external_attr >> 16) or r.flag_bits & 1:
                raise KitError(f"the zip holds a link or a locked file: {r.filename[:80]}")
            if r.filename.lower() in (n.lower() for n in self.rows):
                raise KitError(f"the zip holds {r.filename[:80]} twice")
            if r.file_size > 1_000_000 and r.file_size > 200 * max(1, r.compress_size):
                raise KitError(f"{r.filename[:80]} in the zip would grow {r.file_size // max(1, r.compress_size)} times, which no picture or model does")
            self.rows[r.filename] = r
        tops = {n.split("/")[0] for n in self.rows}
        if "kit.json" not in self.rows and len(tops) == 1:  # the folder itself was zipped
            cut = len(next(iter(tops))) + 1
            self.rows = {n[cut:]: r for n, r in self.rows.items() if n[cut:]}

    def names(self):
        return list(self.rows)

    def open(self, name):
        r = self.rows.get(name)
        try:
            return self.zip.open(r) if r else None
        except (zipfile.BadZipFile, NotImplementedError, RuntimeError, OSError, ValueError) as e:
            raise KitError(f"{name} in the zip cannot be read: {str(e)[:120]}") from None

    def close(self):
        self.zip.close()


def _copy(src, name, to, most):
    """Copy one file and say how long it is and what its checksum is."""
    f = src.open(name)
    if f is None:
        return None
    h, n = hashlib.sha256(), 0
    try:
        os.makedirs(os.path.dirname(to), exist_ok=True)
        with f, open(to, "wb") as out:
            while True:
                b = f.read(1 << 20)
                if not b:
                    return n, h.hexdigest()
                n += len(b)
                if n > most:
                    raise KitError(f"{name} is larger than the {most:,} bytes a kit may hold")
                h.update(b)
                out.write(b)
    except (zipfile.BadZipFile, zlib.error, EOFError, OSError) as e:
        raise KitError(f"{name} cannot be read: {str(e)[:120]}") from None


# ---------------------------------------------------------------- is a file what it says

def picture(b):
    """Width and height of a picture in bytes. HDR and EXR files are only recognised; Blender opens them later."""
    if b[:8] == b"\x89PNG\r\n\x1a\n":
        at, size = 8, None
        while at + 12 <= len(b):
            n, kind = struct.unpack(">I4s", b[at:at + 8])
            end = at + 12 + n
            if end > len(b):
                break
            if zlib.crc32(b[at + 4:end - 4]) != struct.unpack(">I", b[end - 4:end])[0]:
                raise KitError("the picture is damaged")
            if size is None:
                if kind != b"IHDR" or n < 8:
                    raise KitError("the picture is damaged")
                size = struct.unpack(">II", b[at + 8:at + 16])
            if kind == b"IEND":
                return size
            at = end
        raise KitError("the picture is cut off")
    if b[:3] == b"\xff\xd8\xff":
        at = 2
        while at + 9 < len(b) and b[at] == 0xFF:
            kind, n = b[at + 1], struct.unpack(">H", b[at + 2:at + 4])[0]
            if 0xC0 <= kind <= 0xCF and kind not in (0xC4, 0xC8, 0xCC):
                if b.rfind(b"\xff\xd9") < at:
                    break
                h, w = struct.unpack(">HH", b[at + 5:at + 9])
                return w, h
            at += 2 + n
        raise KitError("the picture is cut off")
    if b[:4] == b"\x76\x2f\x31\x01" or b[:10] == b"#?RADIANCE" or b[:6] == b"#?RGBE":
        return None
    if b[:4] == b"RIFF" and b[8:12] == b"WEBP":
        if struct.unpack("<I", b[4:8])[0] + 8 > len(b):
            raise KitError("the picture is cut off")
        return None
    raise KitError("this is not a picture")


def _side(size):
    if size and not all(1 <= n <= MAX_SIDE for n in size):
        raise KitError(f"the picture is {size[0]} by {size[1]} pixels; at most {MAX_SIDE} on a side")
    return size


def model(path):
    """(what was measured, extensions Blender does not read) of a .glb that needs no other file."""
    with open(path, "rb") as f:
        b = f.read()
    try:
        kind, version, size, n, tag = struct.unpack("<4sIII4s", b[:20])
        if kind != b"glTF" or version != 2 or tag != b"JSON":
            raise KitError("this is not a .glb model")
        if size != len(b) or 20 + n > size:
            raise KitError("the model is cut off")
        doc = read_json(b[20:20 + n], "the model")
        blob = memoryview(b)[28 + n:]
        for x in [*doc.get("buffers", []), *doc.get("images", [])]:
            if "uri" in x:
                raise KitError("the model reaches for a file outside itself")
        cannot = sorted(set(doc.get("extensionsRequired", [])) - READS)
        if cannot:
            return None, cannot
        nodes = doc.get("nodes", [])
        seen = set()
        for i, node in enumerate(nodes):
            for c in node.get("children", []):
                if c in seen or not isinstance(c, int) or not 0 <= c < len(nodes):
                    raise KitError("the parts of the model go round in a circle or hang from two places")
                seen.add(c)
        todo = [r for i in range(len(nodes)) if i not in seen for r in [i]]
        for i in todo:
            todo.extend(nodes[i].get("children", []))
        if len(todo) != len(nodes):
            raise KitError("the parts of the model go round in a circle")
        for v in doc.get("bufferViews", []):
            if v.get("byteOffset", 0) < 0 or v["byteLength"] < 0 or v.get("byteOffset", 0) + v["byteLength"] > len(blob):
                raise KitError("the model is damaged: it points past its own end")
        for a in doc.get("accessors", []):
            if not 0 <= a["count"] <= len(b):
                raise KitError("the model is damaged: it claims more points than it holds")
        for x in doc.get("images", []):
            v = doc["bufferViews"][x["bufferView"]]
            _side(picture(bytes(blob[v.get("byteOffset", 0):v.get("byteOffset", 0) + v["byteLength"]])))
        got = gltf_measure.measure(path, doc)
        if not got["triangles"]:
            raise KitError("the model has no surface")
        if got["triangles"] > MAX_TRIANGLES:
            raise KitError(f"the model has {got['triangles']:,} triangles; at most {MAX_TRIANGLES:,}")
        lo, hi = got["bounds_min"], got["bounds_max"]
        size = [hi[0] - lo[0], hi[2] - lo[2], hi[1] - lo[1]]  # a .glb has y up
        if not all(math.isfinite(s) and s < 1e6 for s in size):
            raise KitError("the model is damaged: its size is not a number of metres")
        if max(size) <= 0:
            raise KitError("the model has no size")
        return {"size": [round(s, 4) for s in size], "triangles": int(got["triangles"])}, []
    except KitError:
        raise
    except (KeyError, IndexError, TypeError, ValueError, AttributeError, OverflowError, struct.error, RecursionError, MemoryError) as e:
        raise KitError(f"the model is damaged ({type(e).__name__})") from None


# ---------------------------------------------------------------- a world plan

def strangers(spec):
    """(what a plan names that is not in the plan or the kit, the ids of parts it uses)."""
    for k in M.LISTS:
        rows = spec.get(k) or []
        if not isinstance(rows, list) or not all(isinstance(x, dict) and isinstance(x.get("id"), str) for x in rows):
            raise KitError(f"{k} must be a list of things with an id each")
    ids = {x["id"] for k in M.LISTS for x in spec.get(k) or []}
    names, used = [], []

    def go(v):
        if isinstance(v, list):
            for x in v:
                go(x)
        if not isinstance(v, dict):
            return
        for k, x in v.items():
            if k in ("object", "surface") and isinstance(x, str):
                names.append(x)
            elif k == "objects" and isinstance(x, list):
                for n in x:
                    (used if isinstance(n, str) and n.startswith("@") else names).append(n[1:] if isinstance(n, str) and n.startswith("@") else str(n))
            elif k in ("on", "from", "to", "via"):
                names.extend(n for n in (x if isinstance(x, list) else [x]) if isinstance(n, str) and n not in ids)
            elif k in ("map", "survey") and x is not None:
                names.append(f"the file of {k}")
            else:
                go(x)
    go(spec)
    return names, used


# ---------------------------------------------------------------- the whole kit

class Kit:
    def __init__(self, folder):
        self.folder, self.manifest, self.parts = folder, {}, {}
        self.stops, self.notes = [], []

    def stop(self, ident, say, may=False):
        if not any(s["id"] == ident for s in self.stops):
            self.stops.append({"id": ident, "say": say, "you_may_accept": may})

    @property
    def id(self):
        return hashlib.sha256(M.canon(self.manifest).encode()).hexdigest()[:16]

    def usable(self, adapter, only=None):
        return [p for p in self.parts.values() if p["kind"] == adapter and p["usable"] and (only is None or p["id"] in only)]

    def file(self, p):
        return os.path.join(self.folder, *p["file"].split("/"))


def may_share(license):
    return bool(license) and not any(w in license.lower() for w in CLOSED)


def _head(kit, m):
    schema = m.get("schema")
    if schema != SCHEMA:
        if isinstance(schema, str) and schema.startswith("bgmcp.kit/") and schema[10:].isdigit():
            raise KitError(f"kit.json has the format {schema}, which is newer than this version of the add-on reads ({SCHEMA}). Update the add-on")
        raise KitError(f"kit.json must say \"schema\": \"{SCHEMA}\"")
    if not plain_name(m.get("name")):
        raise KitError("kit.json needs a name of lowercase letters, digits, _ or -")
    if isinstance(m.get("version"), bool) or not isinstance(m.get("version"), int) or not 1 <= m["version"] <= 9999:
        raise KitError("kit.json needs a version from 1 to 9999")
    if not isinstance(m.get("parts"), list) or not 1 <= len(m["parts"]) <= MAX_PARTS or not all(isinstance(p, dict) for p in m["parts"]):
        raise KitError(f"kit.json needs a list of 1 to {MAX_PARTS} parts")
    ids = [p.get("id") for p in m["parts"]]
    if not all(plain_id(i) for i in ids) or len({i.lower() for i in ids}) != len(ids):
        raise KitError("each part in kit.json needs an id of its own: letters, digits, _ or -")
    more = sorted(set(m) - FIELDS) + sorted({k for p in m["parts"] for k in p} - OF_PART)
    if more:
        kit.notes.append(f"kit.json has fields this version does not know, which do nothing: {', '.join(str(k)[:40] for k in more[:12])}")
    cost = m.get("cost")
    if cost is not None:
        amount = cost.get("amount") if isinstance(cost, dict) else None
        if isinstance(amount, bool) or not isinstance(amount, (int, float)) or not 0 <= amount < 1e9:
            raise KitError("kit.json: cost needs an amount and a currency")
        if amount:
            kit.stop("cost", f"the maker asks {amount:g} {text_of(cost.get('currency'), 12)}{' for ' + text_of(cost.get('for'), 80) if text_of(cost.get('for'), 80) else ''}. Nothing is paid from here; accept it once you have settled that", True)


def _look_in(kit, p, m):
    """Open one part and note what it is."""
    path, kind = kit.file(p), p["kind"]
    if kind == "model":
        got, cannot = model(path)
        if cannot:
            p.update(usable=False, why=f"needs {', '.join(str(c)[:60] for c in cannot[:4])}, which this version cannot read")
            return
        p.update(got)
        said = p["said"]
        if said is not None:
            if not isinstance(said, list) or len(said) != 3 or not all(isinstance(s, (int, float)) and not isinstance(s, bool) and 0 <= s < 1e6 for s in said):
                raise KitError("size must be three numbers in metres")
            a, b = max(got["size"]), max(said)
            times = max(a / b, b / a) if a and b else math.inf
            if times > 1.1:
                is_ = " by ".join(f"{s:g}" for s in got["size"])
                kit.stop(f"size:{p['id']}", f"{p['id']} is {is_} m, about {times:.3g} times {'smaller' if a < b else 'larger'} than the kit says it should be. It may be in another unit", True)
    elif kind == "image":
        with open(path, "rb") as f:
            b = f.read()
        size = _side(picture(b))
        if size:
            p["pixels"] = list(size)
    else:
        if p["bytes"] > MAX_TEXT:
            raise KitError("the file is too long")
        with open(path, "rb") as f:
            p["data"] = read_json(f.read(), "it")
        if kind == "world":
            names, used = strangers(p["data"])
            if names:
                raise KitError(f"the world plan names things that are not in the kit: {', '.join(sorted(set(names))[:5])}")
            models = {q["id"] for q in m["parts"]}
            gone = sorted(set(used) - models)
            if gone:
                raise KitError(f"the world plan uses parts that are not in the kit: {', '.join(gone[:5])}")


def read(path, stage, without=()):
    """Copy a kit to `stage` and check it there. A kit that cannot be read at all raises; everything else is in stops."""
    kit = Kit(stage)
    src = _Zip(path) if os.path.isfile(path) else _Folder(path)
    try:
        if _copy(src, "kit.json", os.path.join(stage, "kit.json"), MAX_TEXT) is None:
            raise KitError("there is no kit.json in it")
        with open(os.path.join(stage, "kit.json"), "rb") as f:
            m = kit.manifest = read_json(f.read(), "kit.json")
        _head(kit, m)
        left, one = MAX_BYTES, {}
        listed = {"kit.json"}
        for row in m["parts"]:
            ident, adapter = row["id"], row.get("adapter")
            kind, _, n = adapter.partition("/") if isinstance(adapter, str) else ("", "", "")
            p = kit.parts[ident] = {"id": ident, "kind": kind, "adapter": str(adapter)[:60], "usable": True, "said": row.get("size"), "file": row.get("file"),
                                    **{k: text_of(row.get(k), 240) or text_of(m.get(k), 240) for k in ("license", "author", "source")}}
            if row.get("fallback") in M.KINDS:
                p["fallback"] = row["fallback"]
            if isinstance(row.get("file"), str):
                listed.add(row["file"])
            if kind not in ADAPTERS or not n.isdigit() or n != str(int(n)) or not 1 <= int(n) <= ADAPTERS[kind]:
                p.update(usable=False, why=f"is of the kind {p['adapter']}, which this version does not know")
                continue
            if not _safe(row.get("file")) or not row["file"].lower().endswith(ENDS[kind]) or row["file"] == "kit.json":
                kit.stop(f"file:{ident}", f"the file of {ident} must be a path inside the kit that ends with {' or '.join(ENDS[kind])}")
                p["usable"] = False
                continue
            try:
                if kind in ("style", "world", "sketch") and one.setdefault(kind, ident) != ident:
                    raise KitError(f"a kit holds one {kind}")
                got = _copy(src, row["file"], kit.file(p), left)
                if got is None:
                    raise KitError("the file is missing")
                p["bytes"] = got[0]
                left -= got[0]
                if got != (row.get("bytes"), row.get("sha256")):
                    raise KitError("this is not the file the maker packed; it was changed or damaged on the way")
                if kind in without:
                    p.update(usable=False, why=f"was left out because you turned {kind} parts off")
                    continue
                _look_in(kit, p, m)
            except KitError as e:
                kit.stop(f"file:{ident}", f"{ident} ({row['file'][:80]}): {e}")
                p["usable"] = False
                continue
            if not may_share(p["license"]):
                kit.stop(f"license:{ident}", f"{ident} comes {'with the license ' + repr(p['license']) if p['license'] else 'without a license'}, so the maker may not be allowed to pass it on. Accept it only if you have the right to use it", True)
        extra = sorted(n for n in src.names() if n not in listed)
        if extra:
            kit.notes.append(f"{len(extra)} files are not named in kit.json and were left out: {', '.join(text_of(x, 60) for x in extra[:6])}")
        return kit
    finally:
        src.close()
