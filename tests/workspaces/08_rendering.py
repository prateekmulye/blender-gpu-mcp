W = "Rendering"


def shot():
    cube()
    T("set_camera", location=[4, -6, 3], target=[0, 0, 0])
    T("light_rig", preset="three_point", target="Cube")


@task(W, "Render a still with each engine")
def _():
    shot()
    for engine in ("cycles", "eevee", "workbench"):
        T("render", output=f"{engine}.png", width=64, height=48, engine=engine, samples=2)
        assert (ws / f"{engine}.png").stat().st_size > 500


@task(W, "Render an animation to pictures and to video")
def _():
    slide()
    shot_camera()
    T("render_animation", frames="r/a_", format="png", start=1, end=3, engine="workbench", width=64, height=48)
    T("render_animation", video="r/a.mp4", start=1, end=3, engine="workbench", width=64, height=48)
    assert len(list((ws / "r").glob("a_*.png"))) == 3 and (ws / "r/a.mp4").exists()


def shot_camera():
    T("set_camera", location=[4, -12, 3], target=[2, 0, 0])


@task(W, "Render passes for a compositor (EXR, cryptomatte)")
def _():
    shot()
    T("render_passes", output="p.exr", passes=["z", "normal", "cryptomatte_object"], width=48, height=32, samples=1, engine="cycles")
    assert (ws / "p.exr").exists()


@task(W, "Aim cameras: lens, depth of field, shift, orthographic, panorama")
def _():
    shot()
    T("camera_lens", lens_mm=85, dof={"focus_object": "Cube", "fstop": 1.4}, shift=[0.1, 0])
    for kind in ("orthographic", "panoramic", "perspective"):
        T("camera_lens", type=kind)
        assert val("cameras/Camera", "type") == {"orthographic": "ORTHO", "panoramic": "PANO", "perspective": "PERSP"}[kind]
    near(val("cameras/Camera", "lens"), 85)
    assert val("cameras/Camera/dof", "use_dof")


@task(W, "Set quality: samples, bounces, denoise, motion blur, exposure and view")
def _():
    shot()
    T("render_settings", bounces=4, exposure=0.5, contrast="high", motion_blur=True)
    put("scene/cycles", samples=16, use_adaptive_sampling=True, use_denoising=True)
    near(val("scene/view_settings", "exposure"), 0.5)


@task(W, "Render only part of the frame, or with a see-through background")
def _():
    shot()
    put("scene/render", use_border=True, border_min_x=0.25, border_max_x=0.75, film_transparent=True)
    T("render", output="part.png", width=64, height=48, engine="eevee", samples=1, transparent=True)
    assert pixels("part.png")[2][2][3] == 0


@task(W, "Draw outlines on a render (Freestyle and Line Art)")
def _():
    shot()
    T("gp_new", name="Lines")
    T("gp_modifier", object="Lines", kind="line_art", source="Cube")
    put("scene/render", use_freestyle=True)
    T("render", output="lines.png", width=64, height=48, engine="workbench")
    assert T("gp_info", object="Lines")["modifiers"], T("gp_info", object="Lines")


@task(W, "Split a scene into view layers")
def _():
    shot()
    op("scene.view_layer_add", type="NEW")
    assert T("describe", target="scene/view_layers")["n"] == 2


@task(W, "Hide things from the camera, shadows or reflections")
def _():
    shot()
    put("objects/Cube", visible_shadow=False, visible_glossy=False, is_shadow_catcher=True)
    assert val("objects/Cube", "is_shadow_catcher")


@task(W, "Turntable of a model")
def _():
    shot()
    T("turntable", target="Cube", frames=24)
    first = val("objects/Camera", "matrix_world")
    put("scene", frame_current=13)
    assert val("objects/Camera", "matrix_world") != first


@task(W, "Two-eye (stereo) rendering")
def _():
    shot()
    put("scene/render", use_multiview=True)
    put("cameras/Camera/stereo", interocular_distance=0.065)
    T("render", output="eyes.png", width=64, height=48, engine="workbench")
    assert len(list(ws.glob("eyes*.png"))) >= 1


gap(W, "Send a render to a farm or another computer", "The tool has no network code on purpose.")
seen(W, "Render view layers for compositing in one call", "tests/interchange.py", 'assert s["mean"] < 0.001 and min(s["each"].values()) > 0.01, s', ["layers_render"])
seen(W, "Studio colour: ACES, OCIO and lookup tables", "tests/interchange.py", 'assert witness("aces", path=at("ramp.exr"), to=[at(f"conv/{space}.exr"), space])["relative"] < 0.002', ["color_manage", "lut_export"])
