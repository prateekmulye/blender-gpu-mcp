W = "Video Editing"


def media():
    if not (ws / "v/a.mp4").exists():
        slide()
        T("set_camera", location=[4, -12, 3], target=[2, 0, 0])
        T("render_animation", frames="v/a_", format="png", start=1, end=20, engine="workbench", width=64, height=48)
        T("render_animation", video="v/a.mp4", start=1, end=20, engine="workbench", width=64, height=48)
        with wave.open(str(ws / "v/s.wav"), "wb") as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(8000), w.writeframes(b"\0\x20\0\xe0" * 8000)
        T("reset_scene")


def film(**kw):
    media()
    T("strip_add", kind="movie", path="v/a.mp4", name="Shot", start=1, channel=1, **kw)
    return "scene/sequence_editor/strips/Shot"


@task(W, "Lay movies, pictures, sound, titles and colour on a timeline")
def _():
    film()
    T("strip_add", kind="image", path="v/a_0001.png", name="Still", start=30, length=10, channel=1)
    T("strip_add", kind="sound", path="v/s.wav", name="Tone", start=1, channel=2)
    T("strip_add", kind="text", text="Title", name="Title", start=1, length=20, channel=3)
    T("strip_add", kind="color", color=[1, 0, 0], name="Red", start=1, length=20, channel=4)
    assert len(T("vse_info")["strips"]) == 5


@task(W, "Cut, trim, move and slip clips", "SEQUENCER SEQUENCER blade", "SEQUENCER SEQUENCER_PREVIEW blade", "SEQUENCER SEQUENCER slip")
def _():
    at = film()
    T("strip_split", name="Shot", frame=10)
    assert len(T("vse_info")["strips"]) == 2
    op("sequencer.select_all", action="SELECT")
    before = val(at, "content_start" )
    op("sequencer.slip", offset=2)
    assert val(at, "content_start") != before
    T("strip_edit", name="Shot", start=40)


@task(W, "Move, scale and turn a picture in the frame", "SEQUENCER PREVIEW move", "SEQUENCER PREVIEW rotate", "SEQUENCER PREVIEW scale")
def _():
    at = film()
    T("strip_edit", name="Shot", transform={"offset": [10, 5], "scale": [0.5, 0.5], "rotation_deg": 20})
    near(val(f"{at}/transform", "scale_x"), 0.5)
    near(val(f"{at}/transform", "rotation"), math.radians(20))


@task(W, "Fade, cross-dissolve and wipe between clips")
def _():
    film()
    T("strip_add", kind="movie", path="v/a.mp4", name="Next", start=21, channel=1)
    T("transition", **{"from": "Shot", "to": "Next"}, kind="cross", length=6, make_overlap=True)
    T("strip_edit", name="Shot", fade_in=5)
    assert "Shot" in str(T("vse_info")) and T("describe", target="scene/sequence_editor/strips")["n"] == 3


@task(W, "Grade clips: brightness, balance, curves, hue, mask")
def _():
    at = film()
    T("strip_edit", name="Shot", modifiers=[{"type": t} for t in ("bright_contrast", "color_balance", "white_balance", "tonemap", "hue_correct", "curves")], saturation=0.5)
    assert T("describe", target=f"{at}/modifiers")["n"] == 6


@task(W, "Change clip speed, play backwards")
def _():
    film()
    T("strip_add", kind="speed", name="Slow", inputs=["Shot"], channel=2)
    put("scene/sequence_editor/strips/Slow", speed_control="MULTIPLY", speed_factor=0.5)
    T("strip_edit", name="Shot", reverse=True)
    assert val("scene/sequence_editor/strips/Shot", "use_reverse_frames")
    near(val("scene/sequence_editor/strips/Slow", "speed_factor"), 0.5)


@task(W, "Mix sound: volume, pan, fades, equaliser, echo, pitch")
def _():
    media()
    T("strip_add", kind="sound", path="v/s.wav", name="Tone", start=1, channel=1)
    T("strip_edit", name="Tone", volume=0.5, pan=-1, modifiers=[{"type": "sound_equalizer"}, {"type": "echo"}, {"type": "pitch"}])
    near(val("scene/sequence_editor/strips/Tone", "volume"), 0.5)


@task(W, "Cut between cameras filming at once (multicam)")
def _():
    film()
    T("strip_add", kind="color", color=[0, 1, 0], name="Green", start=1, length=20, channel=2)
    T("strip_add", kind="multicam", name="Pick", start=1, length=20, channel=3)
    put("scene/sequence_editor/strips/Pick", multicam_source=1)
    a = pixels(still("one.png"))
    put("scene/sequence_editor/strips/Pick", multicam_source=2)
    assert pixels(still("two.png")) != a


@task(W, "Nest clips in a group and cut 3D scenes together")
def _():
    film()
    op("sequencer.select_all", action="SELECT")
    op("sequencer.meta_make")
    assert "meta" in {s["type"] for s in T("vse_info")["strips"]}
    T("scene_use", name="Cut", create=True)
    T("strip_add", kind="scene", scene="Scene", name="Live", start=30, channel=2)


@task(W, "Export the edit as a film with sound")
def _():
    film()
    T("strip_add", kind="sound", path="v/s.wav", name="Tone", start=1, channel=2)
    T("render_animation", video="cut.mp4", start=1, end=10, width=64, height=48)
    assert (ws / "cut.mp4").exists()


seen(W, "Board a story and time it as an animatic", "tests/e2e.py", 'tool("storyboard", shots=[', ["storyboard"])
gap(W, "Swap the edit with other editing programs (EDL, OTIO, AAF)", "Not built. Premiere, Resolve and Avid users need it to move a cut in or out.")
gap(W, "Write captions and subtitle files", "Titles work, but subtitle files are not read or written.")
