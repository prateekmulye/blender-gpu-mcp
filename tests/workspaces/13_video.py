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


def cut_with_dissolve():
    """20 frames of Shot, dissolving over 6 into media frames 4 to 19 of Next."""
    film(with_sound=False)
    T("strip_add", kind="movie", path="v/a.mp4", name="Next", start=11, channel=2, with_sound=False)
    T("strip_edit", name="Next", trim=[15, 31])
    T("transition", **{"from": "Shot", "to": "Next"}, kind="cross", length=6)
    T("markers", add=[{"name": "Beat", "frame": 9}])


def there_and_back(name):
    """Out to a file and back into a new scene; the two edits are then rendered and compared picture by picture."""
    cut_with_dissolve()
    out = T("edit_export", output=name)
    assert out["read_back"] == {"frames_compared": 30, "frames_different": 0} and "left_out" not in out, out
    T("render_animation", frames=f"v/{name}_a_", format="png", start=1, end=30, width=64, height=48)
    T("edit_import", path=name, scene=f"Back {name}")
    T("render_animation", frames=f"v/{name}_b_", format="png", start=1, end=30, width=64, height=48)
    for f in range(1, 31):
        near([c for row in pixels(f"v/{name}_a_{f:04d}.png") for p in row for c in p[:3]], [c for row in pixels(f"v/{name}_b_{f:04d}.png") for p in row for c in p[:3]], 0.02)
    assert len(T("vse_info")["strips"]) == 3 and T("vse_info")["markers"][0]["frame"] == 9


@task(W, "Move a cut to and from other editing programs as OpenTimelineIO")
def _():
    there_and_back("cut.otio")
    clip = json.loads((ws / "cut.otio").read_text())["tracks"]["children"][0]["children"]
    assert [c["OTIO_SCHEMA"] for c in clip] == ["Clip.2", "Transition.1", "Clip.2"] and clip[2]["source_range"]["start_time"]["value"] == 7


@task(W, "Move a cut to and from other editing programs as an EDL")
def _():
    put("scene/view_settings", view_transform="Standard")  # an EDL cannot say which view the edit used
    there_and_back("cut.edl")
    lines = [x.split() for x in (ws / "cut.edl").read_text().splitlines() if x[:3].isdigit()]
    assert lines[-1][3:6] == ["D", "006", "00:00:00:04"] and lines[-1][-1] == "01:00:01:06", lines


@task(W, "Find out what changed between the edit and a timeline file")
def _():
    cut_with_dissolve()
    T("edit_export", output="v1.otio")
    assert T("edit_check", path="v1.otio")["verdict"] == "pass"
    T("strip_edit", name="Next", trim=[15, 30])
    late = T("edit_check", path="v1.otio")
    assert late["verdict"] == "fail" and late["different_at"] == [[29, 29]], late
    assert T("edit_info", path="v1.otio")["frames"] == 30


@task(W, "Write captions and subtitle files")
def _():
    (ws / "in.srt").write_text("1\n00:00:01,000 --> 00:00:02,000\nHello\n\n2\n00:00:02,500 --> 00:00:04,000\n<i>Two\nlines</i>\n")
    T("subtitles_import", path="in.srt")
    assert [s["frames"] for s in T("vse_info")["strips"]] == [[25, 49], [61, 97]]
    T("subtitles_export", output="out.srt")
    T("subtitles_export", output="out.vtt")
    assert (ws / "out.srt").read_text() == (ws / "in.srt").read_text()
    assert (ws / "out.vtt").read_text().startswith("WEBVTT\n\n1\n00:00:01.000 --> 00:00:02.000\nHello\n")


gap(W, "Swap the edit with other editing programs as AAF", "Not built. AAF is a closed binary format that Blender has no reader for. Avid also takes the OTIO and EDL files.", partly=["edit_export", "edit_import"])
