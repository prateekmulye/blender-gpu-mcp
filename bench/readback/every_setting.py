"""Write down every readable setting of every data-block in a .blend file, so that two files can be compared.

    blender -b --factory-startup --disable-autoexec FILE.blend -P every_setting.py -- OUT.json
    python3 every_setting.py BEFORE.json AFTER.json      # what differs

It walks Blender's own property lists and knows nothing about the tool being tested.
Left out: what is selected, window layouts, brushes, and values Blender works out from others (corner normals and the like).
"""
import array
import hashlib
import json
import sys

LEAVE_OUT = {
    "rna_type", "bl_rna", "original", "id_data", "users", "is_evaluated", "session_uid", "is_library_indirect", "tag", "preview",
    "filepath_raw", "library_weak_reference", "is_updated", "is_updated_data", "window_managers", "select", "is_dirty",
    "depsgraph", "internal_links", "links_from", "rna_ancestors", "loop_triangles", "corner_normals", "vertex_normals",
    "polygon_normals", "loop_triangle_polygons", "from_node", "to_node", "asset_data", "all_objects", "children_recursive",
}
BLOCKS_LEFT_OUT = {"window_managers", "screens", "workspaces", "brushes", "palettes", "all_ids"}
BY_NAME_ONLY = {"parent", "node", "from_socket", "to_socket", "group", "id", "layer", "edit_bone"}
MESH_LISTS = {"vertices", "edges", "loops", "polygons"}
LONG_LIST = 400


def plain(value):
    if isinstance(value, float):
        return repr(value)
    if isinstance(value, (int, str, bool, type(None))):
        return value
    if isinstance(value, (set, frozenset)):
        return sorted(value)
    if isinstance(value, bytes):
        return hashlib.md5(value).hexdigest()
    try:
        return [plain(v) for v in value]
    except TypeError:
        return str(type(value))


def digest_of_list(items):
    """One digest for a long list, or None when none of its fields can be read in bulk."""
    digest, read = hashlib.md5(), False
    for prop in items[0].bl_rna.properties:
        if prop.type not in ("FLOAT", "INT", "BOOLEAN") or prop.identifier in LEAVE_OUT or "select" in prop.identifier:
            continue
        width = max(1, prop.array_length) if prop.is_array else 1
        code, size = {"FLOAT": ("f", 4), "INT": ("i", 4), "BOOLEAN": ("b", 1)}[prop.type]
        values = array.array(code, bytes(len(items) * width * size))
        try:
            items.foreach_get(prop.identifier, values)
        except Exception:
            continue
        digest.update(prop.identifier.encode() + values.tobytes())
        read = True
    return digest.hexdigest() if read else None


def walk(struct, path, out, depth=0):
    if depth > 9:
        out[path] = "deeper than this reader goes"
        return
    for prop in struct.bl_rna.properties:
        name = prop.identifier
        if name in LEAVE_OUT:
            continue
        here = f"{path}.{name}"
        try:
            value = getattr(struct, name)
        except Exception:
            out[here] = "can't be read"
            continue
        if prop.type == "POINTER":
            if value is None:
                out[here] = None
            elif isinstance(value, bpy.types.ID) and not value.is_embedded_data:
                out[here] = f"-> {value.bl_rna.identifier} {value.name}"
            elif name in BY_NAME_ONLY or name.startswith("active"):
                out[here] = "-> " + str(getattr(value, "name", "") or getattr(value, "identifier", ""))
            else:
                walk(value, here, out, depth + 1)
        elif prop.type == "COLLECTION":
            try:
                count = len(value)
            except Exception:
                continue
            out[here + "#"] = count
            if count > LONG_LIST or (count and struct.bl_rna.identifier == "Mesh" and name in MESH_LISTS):
                digest = digest_of_list(value)
                if digest:
                    out[here] = digest
                    continue
            for i, item in enumerate(value):
                if isinstance(item, bpy.types.ID) and not item.is_embedded_data:
                    out[f"{here}[{i}]"] = "-> " + item.name
                else:
                    walk(item, f"{here}[{i}]", out, depth + 1)
        else:
            out[here] = plain(value)
    try:
        for key in struct.keys():
            value = struct[key]
            out[f'{path}["{key}"]'] = str(value.to_dict() if hasattr(value, "to_dict") else value)[:2000]
    except Exception:
        pass  # this kind of struct holds no custom properties


def write(path):
    found = {}
    for kind in bpy.data.bl_rna.properties:
        if kind.type != "COLLECTION" or kind.identifier in BLOCKS_LEFT_OUT:
            continue
        for block in getattr(bpy.data, kind.identifier):
            found[f"{kind.identifier}/{block.name}"] = values = {".users": block.users}
            walk(block, "", values)
    with open(path, "w") as f:
        json.dump(found, f)
    print("data-blocks", len(found), "values", sum(map(len, found.values())))


def compare(before, after):
    a, b = (json.load(open(p)) for p in (before, after))
    for key in sorted(a.keys() - b.keys()):
        print("gone", key)
    for key in sorted(b.keys() - a.keys()):
        print("new ", key)
    for key in sorted(a.keys() & b.keys()):
        for path in sorted(a[key].keys() | b[key].keys()):
            old, new = a[key].get(path, "not set"), b[key].get(path, "not set")
            if old != new and "address=0x" not in str(old):  # an address in memory is new every time
                print(f"{key}{path}: {str(old)[:110]} -> {str(new)[:110]}")


if __name__ == "__main__":
    if "--" in sys.argv:
        import bpy
        write(sys.argv[-1])
    else:
        compare(*sys.argv[1:3])
