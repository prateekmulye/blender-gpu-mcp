W = "Compositing"


def shot():
    cube()
    T("set_camera", location=[4, -6, 3], target=[0, 0, 0])
    T("light_rig", preset="three_point", target="Cube")


@task(W, "Finish a picture: glow, colour, vignette, lens, blur, sharpen, denoise")
def _():
    shot()
    T("compositor", effects=[{"effect": e} for e in ("glare", "exposure", "contrast", "hue_sat", "color_balance", "vignette", "lens", "blur", "sharpen", "denoise", "tint")])
    T("render", output="c.png", width=64, height=48, engine="eevee", samples=1)
    assert (ws / "c.png").exists()


@task(W, "Build a compositing graph node by node")
def _():
    shot()
    plain = pixels(still())
    T("compositor", effects=[{"effect": "blur", "size": 8}])
    T("node_graph", tree="compositor", nodes=[{"name": "Flip", "type": "CompositorNodeFlip"}, {"name": "Mix", "type": "CompositorNodeAlphaOver"}])
    T("render", output="d.png", width=64, height=48, engine="eevee", samples=1)
    assert [r[:] for r in pixels("d.png")] != plain


@task(W, "Group compositing nodes and reuse them")
def _():
    T("node_graph", tree="node_groups/Grade", create="compositor", interface=[{"name": "Image", "in_out": "INPUT", "socket_type": "NodeSocketColor"}],
      nodes=[{"name": "Bright", "type": "CompositorNodeBrightContrast"}])
    assert T("describe", target="node_groups/Grade/nodes")["n"] >= 1


seen(W, "Key a green screen", "tests/e2e.py", 'effects=[{"effect": "keying", "color": [0, 1, 0]}]', ["compositor"])
seen(W, "Put a render over filmed footage", "tests/e2e.py", '{"effect": "over_clip", "clip": "Shot"}', ["compositor", "clip_load"])
seen(W, "Cut out with a mask", "tests/e2e.py", '"mask alpha wrong"', ["compositor", "mask"])
seen(W, "Put together separate render layers and passes", "tests/interchange.py", 'assert o["mean"] < 0.01 and 0.02 < o["front_covers"] < 0.5, o', ["layers_render"])
gap(W, "Write files from inside a compositing graph", "Off on purpose: the render tools write the files, and only inside the project folder.")
