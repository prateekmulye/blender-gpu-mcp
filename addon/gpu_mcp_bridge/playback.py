"""Play physics up to a frame.

A simulation only knows a frame after every frame before it has run. Blender
does not say so: jump to frame 100, render an animation without a window, or
export one, and whatever was never played or baked stands still where it began.
"""


def _has_simulation(tree, seen):
    if tree is None or tree in seen:
        return False
    seen.add(tree)
    return any(n.bl_idname == "GeometryNodeSimulationOutput" or _has_simulation(getattr(n, "node_tree", None), seen) for n in tree.nodes)


def _starts(sc):
    """The first frame of every simulation that is not baked."""
    world = sc.rigidbody_world
    caches = [world.point_cache] if world and world.enabled and world.collection and world.collection.objects else []
    for o in sc.objects:
        caches += [p.point_cache for p in o.particle_systems if p.settings.type != "HAIR" or p.use_hair_dynamics]
        for m in o.modifiers:
            if m.type in {"CLOTH", "SOFT_BODY"}:
                caches.append(m.point_cache)
            elif m.type == "FLUID" and m.fluid_type == "DOMAIN" and not m.domain_settings.has_cache_baked_data:
                yield m.domain_settings.cache_frame_start
            elif m.type == "DYNAMIC_PAINT" and m.canvas_settings:
                caches += [c.point_cache for c in m.canvas_settings.canvas_surfaces]
            elif m.type == "NODES" and _has_simulation(m.node_group, set()):
                yield sc.frame_start
    for c in caches:
        if not c.is_baked:
            yield c.frame_start


class Playback:
    def __init__(self, sc):
        self.sc, self.at = sc, None
        self.start = min(_starts(sc), default=None)

    def to(self, frame):
        """Leave the scene at this frame, with its physics played. Returns the frame it was played from, or None."""
        if self.start is None or frame <= self.start:
            if self.start is not None:
                self.sc.frame_set(frame)
            return None
        first = self.start if self.at is None or frame < self.at else self.at + 1
        for f in range(first, frame + 1):
            self.sc.frame_set(f)
        self.at = frame
        return self.start
