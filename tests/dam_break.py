"""The liquid solver against a real experiment: SPHERIC benchmark test 2, a dam break onto a box.

    pip install numpy xlrd
    BLENDER_PATH=... python3 tests/dam_break.py --picture docs/images/dam-break.svg

At MARIN, 0.55 m of water behind a door was let go in a tank 3.22 m long and 1 m wide with a box in its way,
and gauges wrote down how high the water stood (Kleefsman et al., Journal of Computational Physics 206, 2005).
The measurements are the free download at spheric-sph.org/tests/test-02, 2.6 MB, checked by SHA-256.

Set on 2026-12-23, before the first comparison with the measurements: 96 cells along the tank, the most the
tool's own help suggests for a final; and at every gauge an average miss over the 6 seconds of at most a tenth
of the 0.55 m the water started with. A gauge that misses is reported as a miss.

Found in that first comparison: the columns H1 and H3 of the published spreadsheet are the other way round from
the published drawing. The file shows it without any simulation. In the drawing H1 stands behind the box, and H3
nearest the door. In the file "H1" is wet before the water has even reached the front of the box, and "H3" is the
last to get wet. So the two are read swapped here. Read as they are labelled, both miss the limit, and that is
printed too. H2 and H4, the two that the paper itself compares, are not affected.
"""
# proof: --picture docs/images/dam-break.svg
import hashlib, io, json, os, subprocess, sys, tempfile, time, urllib.request, zipfile
from pathlib import Path

import numpy as np

SOURCE = "https://9449af45-2363-44f6-8b03-03b6b7c2aee5.usrfiles.com/archives/9449af_6ce73873d6d04315853e481c337dbfca.zip"
SHA256 = "a2ad06e367f61c70351f3d66a8dc5041b53972e3a3aecebde0e06efdd62bf6d1"
LONG, WIDE, HIGH = 3.22, 1.0, 1.0
WATER = (1.228, 1.0, 0.55)
BOX = (0.161, 0.403, 0.161)
BOX_AT = 0.744  # its middle, measured from the end wall the water runs to
GAUGES = {"H4": 2.638, "H3": 1.488, "H2": 0.992, "H1": 0.496}
FPS, SECONDS, CELLS, LIMIT = 50, 6, 96, 0.055


def simulate(resolution):
    """Meters of water at each gauge, 50 times a second. Runs inside Blender."""
    import bpy
    from mathutils.bvhtree import BVHTree

    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "addon"))
    from gpu_mcp_bridge import ops

    ops.WORKSPACE = tempfile.mkdtemp(prefix="bgmcp-dam-")
    do = lambda op, **args: ops.OPS[op](args)
    do("reset_scene")
    x = lambda v: v - LONG / 2  # the tank is centered on the scene's middle
    do("set_timeline", start=1, end=FPS * SECONDS + 1, fps=FPS)
    do("add_primitive", kind="cube", name="Reservoir", size=1, location=[x(LONG - WATER[0] / 2), 0, WATER[2] / 2], scale=list(WATER))
    do("add_primitive", kind="cube", name="Box", size=1, location=[x(BOX_AT), 0, BOX[2] / 2], scale=list(BOX))
    t = time.time()
    r = do("liquid_sim", name="Water", size=[LONG, WIDE, HIGH], resolution=resolution, frames=[1, FPS * SECONDS + 1], fill=["Reservoir"], solids=["Box"], liquid="water")
    print(f"resolution {resolution}: {time.time() - t:.0f} s", json.dumps(r)[:600], flush=True)
    water, rows = bpy.data.objects["Water"], []
    for f in range(1, FPS * SECONDS + 2):
        bpy.context.scene.frame_set(f)
        tree = BVHTree.FromObject(water, bpy.context.evaluated_depsgraph_get())
        rows.append([depth(tree, water.matrix_world, x(at)) for at in GAUGES.values()])
    return np.array(rows)


def depth(tree, place, x):
    """Meters of water on a vertical line at x, on the middle of the tank."""
    from mathutils import Vector

    to = place.inverted()
    at, total, inside = Vector((x, 0, HIGH + 0.5)), 0.0, None
    for _ in range(64):
        hit, normal, _, _ = tree.ray_cast(to @ at, to.to_3x3() @ Vector((0, 0, -1)))
        if hit is None:
            break
        hit = place @ hit
        if normal.z > 0:
            inside = hit.z if inside is None else inside
        elif inside is not None:
            total, inside = total + inside - hit.z, None
        at = hit - Vector((0, 0, 1e-5))
    return total + (inside or 0)


def measured():
    """The lab's columns by name, and its clock."""
    import xlrd

    path = Path.home() / ".cache" / "blender-gpu-mcp-tests" / "SPHERIC_Test2.zip"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(SOURCE, timeout=60) as r:
            path.write_bytes(r.read())
    raw = path.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == SHA256, f"{path} is not the published file; delete it"
    sheet = xlrd.open_workbook(file_contents=zipfile.ZipFile(io.BytesIO(raw)).read("test_case_2_exp_data.xls")).sheet_by_index(0)
    return {str(sheet.cell_value(0, c)).split(" ")[0]: np.array(sheet.col_values(c, 1), float) for c in range(sheet.ncols) if sheet.cell_value(0, c)}


def picture(path, times, lab, ours, miss):
    """Four small charts, one per gauge, as a still picture for the docs."""
    W, H, PW, PH = 960, 620, 400, 190
    where = {"H4": "in the reservoir", "H3": "nearest the door", "H2": "in front of the box", "H1": "behind the box"}
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" font-family="system-ui, sans-serif" role="img" aria-label="Water height at four gauges, simulation and experiment">',
           f'<rect width="{W}" height="{H}" fill="#ffffff"/>',
           '<text x="50" y="34" font-size="20" font-weight="600" fill="#191919">Dam break: water height at four gauges, in centimeters</text>',
           '<path d="M50 56h24" stroke="#257de0" stroke-width="2"/><text x="82" y="61" font-size="14" fill="#666666">Lab measurement (MARIN)</text>',
           '<path d="M280 56h24" stroke="#f47230" stroke-width="2"/><text x="312" y="61" font-size="14" fill="#666666">liquid_sim, 96 cells</text>']
    for n, g in enumerate(GAUGES):
        left, top = 50 + n % 2 * 460, 110 + n // 2 * 265
        X, Y = lambda t: left + t / SECONDS * PW, lambda v: top + PH - v / 0.6 * PH
        out.append(f'<text x="{left}" y="{top - 14}" font-size="15" font-weight="600" fill="#191919">{g}, {where[g]}<tspan font-weight="400" fill="#666666">  average miss {100 * miss[g]:.1f} cm</tspan></text>')
        for v in (0, 0.2, 0.4, 0.6):
            out.append(f'<path d="M{left} {Y(v):.1f}h{PW}" stroke="{"#e7e7e7" if v else "#c2c2c2"}"/><text x="{left - 8}" y="{Y(v) + 4:.1f}" font-size="12" text-anchor="end" fill="#666666">{100 * v:.0f}</text>')
        for t in range(0, SECONDS + 1, 2):
            out.append(f'<text x="{X(t):.1f}" y="{top + PH + 18}" font-size="12" text-anchor="middle" fill="#666666">{t} s</text>')
        for curve, color in ((lab[g], "#257de0"), (ours[g], "#f47230")):
            line = " ".join(f"{X(t):.1f},{Y(v):.1f}" for t, v in zip(times, curve))
            out.append(f'<polyline points="{line}" fill="none" stroke="{color}" stroke-width="2" stroke-linejoin="round"/>')
    Path(path).write_text("\n".join(out + ["</svg>"]) + "\n")


def main():
    lab = measured()
    clock = lab["Time"]
    # which way round the file's gauges run, from the lab's own numbers
    wet = {g: clock[np.argmax(lab[g] > 0.02)] for g in ("H1", "H2", "H3")}
    box_hit = clock[np.argmax(lab["P1"] > 500)]
    print("in the file, over 2 cm of water first at", {g: round(float(t), 2) for g, t in wet.items()}, f"s; the front of the box is hit at {box_hit:.2f} s")
    assert wet["H1"] < box_hit < wet["H3"], ("the file's H1 can't be the gauge behind the box", wet, box_hit)

    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "depths.npy"
        subprocess.run([os.environ.get("BLENDER_PATH", "blender"), "-b", "--factory-startup", "--python-exit-code", "1", "-P", str(Path(__file__).resolve()), "--", str(out)], check=True)
        depths = np.load(out)
    times = np.arange(len(depths)) / FPS
    ours = {g: depths[:, i] for i, g in enumerate(GAUGES)}
    column = {g: np.interp(times, clock, lab[g]) for g in GAUGES}
    drawn = {"H4": column["H4"], "H3": column["H1"], "H2": column["H2"], "H1": column["H3"]}
    miss = {g: float(abs(ours[g] - drawn[g]).mean()) for g in GAUGES}
    for g in GAUGES:
        print(f"{g}: off by {1000 * miss[g]:.1f} mm on average, {1000 * abs(ours[g] - drawn[g]).max():.0f} mm at worst for a moment, limit {1000 * LIMIT:.0f} mm on average"
              + (f"; read as the file labels it, {1000 * abs(ours[g] - column[g]).mean():.1f} mm" if g in ("H1", "H3") else ""), flush=True)
    if "--picture" in sys.argv:
        picture(sys.argv[sys.argv.index("--picture") + 1], times, drawn, ours, miss)
    for g in GAUGES:
        assert miss[g] <= LIMIT, (g, miss)
    print("DAM BREAK PASS: all four gauges within the limit set before the first comparison")


if __name__ == "__main__":
    if "bpy" in sys.modules:
        np.save(sys.argv[-1], simulate(CELLS))
    else:
        main()
