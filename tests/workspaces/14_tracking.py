W = "Motion Tracking"
E2E = "tests/e2e.py"

seen(W, "Load filmed footage", E2E, 'cl = data(tool("clip_load", path="footage/shot_0001.png", name="Shot"))', ["clip_load"])
seen(W, "Find and follow points in footage", E2E, 'tf["tracks"] >= 12 and tf["tracked_to_end"] >= 8', ["track_features", "track_info"])
seen(W, "Throw out bad tracks", E2E, 'data(tool("clean_tracks", clip="Shot", min_frames=10))', ["clean_tracks"])
seen(W, "Work out how the real camera moved", E2E, 'sol["solve_error_px"] < 3 and sol["cameras"] >= 20', ["solve_camera"])
seen(W, "Pin an object to a tracked point", E2E, 'assert emp["keys"] == 24, emp', ["track_to_empty"])


def footage():
    """Footage with a moving camera, drawn once: textured boxes at many depths."""
    if not (ws / "t/a_0001.png").exists():
        some = random.Random(3)
        for i in range(9):
            cube(f"C{i}", size=0.8, location=[some.uniform(-3, 3), some.uniform(2, 10), some.uniform(-1.5, 1.5)], rotation_deg=[some.uniform(0, 60) for _ in range(3)])
        T("uv_unwrap", objects=[f"C{i}" for i in range(9)], method="cube")
        T("uv_checker", objects=[f"C{i}" for i in range(9)])
        T("world_sky", kind="color", color=[1, 1, 1], strength=1)
        T("set_camera", location=[-1.2, -4, 0], target=[-1.2, 6, 0], lens_mm=35)
        T("keyframe", name="Camera", frame=1, location=[-1.2, -4, 0])
        T("keyframe", name="Camera", frame=24, location=[1.2, -4, 0.3])
        T("render_animation", frames="t/a_", format="png", start=1, end=24, engine="eevee", samples=1, width=480, height=270)
        T("reset_scene")
    T("clip_load", path="t/a_0001.png", name="Clip")
    return "movieclips/Clip"


@task(W, "Place, move and lock markers by hand")
def _():
    at = footage()
    T("track_features", clip="Clip", points=[[0.5, 0.5], [0.3, 0.5]], prefix="P")
    name = T("describe", target=f"{at}/tracking/tracks")["items"][0]
    put(f"{at}/tracking/tracks/{name}/markers/0", co=[0.4, 0.4])
    near(val(f"{at}/tracking/tracks/{name}/markers/0", "co"), [0.4, 0.4])
    put(f"{at}/tracking/tracks/{name}", lock=True)


@task(W, "Track a flat surface to replace a screen or sign")
def _():
    at = footage()
    T("track_features", clip="Clip", points=[[0.4, 0.4], [0.6, 0.4], [0.6, 0.6], [0.4, 0.6]], prefix="P")
    op("clip.select_all", data=at, action="SELECT")
    op("clip.create_plane_track", data=at)
    assert T("describe", target=f"{at}/tracking/plane_tracks")["n"] == 1


@task(W, "Fix lens distortion")
def _():
    at = footage()
    put(f"{at}/tracking/camera", distortion_model="POLYNOMIAL", k1=0.05)
    T("node_graph", tree="node_groups/U", create="compositor", nodes=[{"name": "Un", "type": "CompositorNodeMovieDistortion"}])
    near(val(f"{at}/tracking/camera", "k1"), 0.05)


@task(W, "Steady shaky footage")
def _():
    at = footage()
    T("track_features", clip="Clip", points=[[0.5, 0.5]], prefix="P")
    op("clip.select_all", data=at, action="SELECT")
    op("clip.stabilize_2d_add", data=at)
    put(f"{at}/tracking/stabilization", use_2d_stabilization=True)
    assert T("describe", target=f"{at}/tracking/stabilization/tracks")["n"] == 1


@task(W, "Match a scene to the camera: floor, scale and direction")
def _():
    at = footage()
    T("track_features", clip="Clip", count=80, min_correlation=0.75)
    T("solve_camera", clip="Clip", focal_mm=35, sensor_mm=36)
    op("clip.select_all", data=at, action="DESELECT")
    name = T("describe", target=f"{at}/tracking/tracks")["items"][0]
    put(f"{at}/tracking/tracks/{name}", select=True)
    before = val("objects/Camera", "matrix_world")
    op("clip.set_origin", data=at)
    assert val("objects/Camera", "matrix_world") != before


seen(W, "Follow a moving object's position and turning in footage", "tests/footage.py", 'assert got["fit_px"] < 0.3 and off < 2 and turn < 1.5', ["track_features", "solve_object"])
seen(W, "Follow a moving object while the camera moves too", "tests/footage.py", 'assert got["fit_px"] < 0.5 and turn < 2 and path < 0.15', ["track_features", "solve_camera", "solve_object"])
seen(W, "Bring in the motion of filmed people from a capture file (BVH or FBX)", "tests/motion_blender.py", 'self.assertLess(np.abs(seen - truth[::5]).max(), 2e-3)  # every fifth of 120 per second', ["motion_import"])
