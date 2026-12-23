W = "Masking"
seen(W, "Draw circles, boxes and free shapes, add and subtract", "tests/e2e.py", 'fm = data(tool("mask", name="Follow"', ["mask"])
seen(W, "Make a mask follow a tracked point", "tests/footage.py", '"mask in the wrong place"', ["mask", "track_features"])


def shape():
    T("mask", name="M", shapes=[{"kind": "polygon", "points": [[0.2, 0.2], [0.8, 0.2], [0.8, 0.7]]}])
    layer = T("describe", target="masks/M/layers")["items"][0]
    return f"masks/M/layers/{layer}"


@task(W, "Move, turn and scale mask points", "IMAGE MASK move", "IMAGE MASK rotate", "IMAGE MASK scale")
def _():
    at = shape() + "/splines/0/points/0"
    op("mask.select_all", data="masks/M", action="SELECT")
    for step, args in (("translate", {"value": [0.1, 0, 0]}), ("rotate", {"value": 0.5}), ("resize", {"value": [0.5, 0.5, 0.5]})):
        before = val(at, "co")
        op(f"transform.{step}", data="masks/M", **args)
        assert val(at, "co") != before, step


@task(W, "Soften edges and set how curves bend")
def _():
    at = shape()
    put(f"{at}/splines/0", weight_interpolation="EASE", offset_mode="SMOOTH")
    put(f"{at}/splines/0/points/0", weight=0.3)
    near(val(f"{at}/splines/0/points/0", "weight"), 0.3)
    op("mask.select_all", data="masks/M", action="SELECT")
    op("mask.handle_type_set", data="masks/M", type="VECTOR")


@task(W, "Animate a mask's shape over time")
def _():
    at = shape() + "/splines/0/points/0"
    op("mask.select_all", data="masks/M", action="SELECT")
    op("mask.shape_key_insert", data="masks/M")
    first = val(at, "co")
    put("scene", frame_current=11)
    op("transform.translate", data="masks/M", value=[0.4, 0, 0])
    op("mask.shape_key_insert", data="masks/M")
    last = val(at, "co")
    put("scene", frame_current=6)
    assert first[0] < val(at, "co")[0] < last[0], (first, val(at, "co"), last)


@task(W, "Order, blend and hide mask layers")
def _():
    at = shape()
    put(at, blend="SUBTRACT", alpha=0.5, invert=True)
    near(val(at, "alpha"), 0.5)


# The model runs beside the server, so its part is measured by the benchmark and the tools' part by the footage suite.
seen(W, "Cut a subject out of footage by itself (AI roto)", "bench/cutouts.py", "if same[worst] < least:", ["cutout", "cutout_load"])
seen(W, "Turn a cut-out into an outline that can be edited by hand", "tests/footage.py", "assert min(fits.values()) > 0.97, fits", ["cutout_load", "compositor"])
seen(W, "Put CG behind a filmed subject", "tests/footage.py", "assert len(on) > 5000 and max(on) <= 2 and max(off) <= 2", ["cutout_load", "compositor"])
