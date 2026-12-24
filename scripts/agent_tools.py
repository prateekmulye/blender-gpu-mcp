#!/usr/bin/env python3
"""Write (or check) the `tools:` allowlist in every agents/*.md from one table.

Each agent gets the built-in tools it needs plus the blender-gpu-mcp tools of its
craft, under both names Claude Code can give them: the plugin name
(mcp__plugin_bgmcp_blender-gpu-mcp__<tool>) and the name of a server added by hand
(mcp__blender-gpu-mcp__<tool>). An entry that matches no tool is ignored, so one
file works both ways.

The allowlist narrows what each agent sees and reaches for. It is not the security
boundary: `batch` runs any tool of an enabled toolset, and the server's workspace
sandbox and toolsets are what limit Blender.

    python3 scripts/agent_tools.py          # rewrite the tools: blocks
    python3 scripts/agent_tools.py --check  # fail if any file is out of date
    python3 scripts/agent_tools.py --check --schemas tools.json  # also check tool names, and
        # with tools.toolsets.json beside it (tests/dump_schemas.py writes both) check that
        # skills/studio/SKILL.md enables every toolset an agent needs before it starts it
Standard library only.
"""
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AGENTS = os.path.join(ROOT, "agents")
PLUGIN, SERVER = "bgmcp", "blender-gpu-mcp"

READ = ["Read", "Glob", "Grep"]
WRITE = READ + ["Write", "Edit"]
WEB = ["WebSearch", "WebFetch"]
# Every Blender agent: status, toolsets (to enable its craft), batch, project state, checkpoints, look and save.
BASE = ["blender_status", "toolsets", "batch", "project", "checkpoint", "list_objects", "list_workspace",
        "describe", "render", "save_blend"]

AGENT_TOOLS = {
    # Story and direction: writing only, no Blender.
    "story-director": {"builtin": WRITE + WEB, "mcp": []},
    "screenwriter": {"builtin": WRITE + WEB, "mcp": []},
    "performance-director": {"builtin": WRITE + WEB, "mcp": BASE + ["anim_info"]},
    "action-director": {"builtin": WRITE + WEB, "mcp": BASE + [
        "add_primitive", "transform", "set_camera", "keyframe", "edit_keys", "animate", "anim_info", "pose_keys", "armature_new",
        "rig_bind", "constraint", "set_props", "storyboard", "scene_use", "render_animation", "camera_lens",
        "strike", "fracture", "destruct_info", "gait_cycle", "clip_use", "motion_info"]},
    # Layout, camera, boards.
    "layout-artist": {"builtin": WRITE, "mcp": BASE + [
        "add_primitive", "transform", "import_model", "set_camera", "set_timeline", "storyboard", "markers", "scene_use",
        "vse_info", "render_animation", "camera_lens", "constraint", "set_props", "animate", "anim_info", "asset_link"]},
    "cinematographer": {"builtin": WRITE, "mcp": BASE + [
        "set_camera", "camera_lens", "constraint", "set_props", "animate", "anim_info", "storyboard", "markers",
        "scene_use", "add_light", "light_rig", "world_sky", "set_world", "render_settings", "compositor",
        "node_graph", "add_primitive", "transform", "render_passes", "render_animation",
        "scene_check", "impossible_check", "micro_stage", "micro_zoom"]},
    "storyboard-artist": {"builtin": WRITE, "mcp": BASE + [
        "gp_new", "gp_draw", "gp_layer", "gp_material", "gp_frames", "gp_modifier", "gp_info", "set_camera",
        "camera_lens", "storyboard", "strip_add", "strip_edit", "scene_use", "vse_info", "render_animation"]},
    # Art departments, one per Blender workspace.
    "production-designer": {"builtin": WRITE + WEB, "mcp": BASE + [
        "add_primitive", "transform", "delete_object", "join_objects", "shade", "set_material", "add_modifier",
        "import_model", "mesh_edit", "mesh_from_data", "curve_new", "boolean", "convert", "mesh_info",
        "sculpt_detail", "particles", "particles_to_objects", "modifier", "node_graph", "set_props",
        "world_sky", "set_world", "asset_publish", "asset_link",
        "scene_check", "terrain_new", "terrain_erode", "terrain_shape", "terrain_query", "road_new", "city_new", "prop_new",
        "scatter", "scatter_to_objects", "lod_make", "world_report", "mountains_new", "mountains_peak", "mountains_cave", "plants_clear", "sun_glow", "impossible_object", "impossible_travel", "impossible_check",
        "ambiguous_object", "hyper_object", "hyper_slice", "surface_morph", "time_solid", "portal_pair", "portal_send",
        "micro_stage", "micro_info", "cell_new", "cell_divide", "tissue_new", "virus_new", "dna_new", "branch_new", "crystal_new",
        "crystal_lattice", "snowflake_new", "fibre_new", "pattern_grow", "micro_grow", "micro_swarm", "micro_zoom"]},
    "modeler": {"builtin": WRITE, "mcp": BASE + [
        "add_primitive", "transform", "delete_object", "join_objects", "shade", "add_modifier", "set_material",
        "mesh_edit", "mesh_from_data", "curve_new", "text_new", "boolean", "convert", "mesh_info", "modifier",
        "set_props", "uv_unwrap", "uv_info", "uv_checker", "export_model", "asset_publish",
        "precise_model", "precise_inspect", "precise_tx", "precise_export", "precise_place", "scene_check"]},
    "sculptor": {"builtin": WRITE, "mcp": BASE + [
        "add_primitive", "transform", "shade", "set_material", "sculpt_prepare", "sculpt_stroke", "sculpt_detail",
        "sculpt_lowpoly", "bake_normals", "mesh_info", "uv_unwrap", "uv_info", "export_model",
        "sculpt_probe", "sculpt_micro_edit",
        "brush_stroke", "brush_shape", "sculpt_filter", "brush_info"]},
    "lookdev-artist": {"builtin": WRITE, "mcp": BASE + [
        "set_material", "node_graph", "set_props", "uv_checker", "uv_info", "set_world", "world_sky", "light_rig",
        "render_settings", "turntable", "shade",
        "surface_material", "surface_bake", "surface_check", "color_manage", "color_info"]},
    "texture-artist": {"builtin": WRITE, "mcp": BASE + [
        "surface_material", "surface_bake", "surface_tile", "surface_views", "surface_project", "show_picture", "surface_check",
        "set_material", "node_graph", "set_props", "mesh_info", "uv_unwrap", "uv_info", "uv_checker", "shade",
        "turntable", "export_model",
        "brush_stroke", "brush_shape", "sculpt_filter", "paint_canvas", "udim_layout", "uv_brush", "brush_info"]},
    "rigger": {"builtin": WRITE, "mcp": BASE + [
        "armature_new", "rig_bind", "shape_key", "constraint", "set_props", "pose_keys", "anim_info", "mesh_info",
        "biped_new", "rig_map", "face_setup", "creature_new", "motion_info",
        "control_rig", "control_keys", "rig_switch", "rig_info", "rigify_rig", "driver", "custom_props", "pose_library"]},
    "character-animator": {"builtin": WRITE, "mcp": BASE + [
        "keyframe", "edit_keys", "animate", "sound_keys", "garment_new", "vehicle_rig", "vehicle_drive", "pose_keys", "shape_key", "nla_strip", "bake_anim", "anim_info", "turntable",
        "set_timeline", "set_props", "constraint", "render_animation", "render_settings", "gp_new", "gp_draw",
        "gp_frames", "gp_info",
        "biped_new", "rig_map", "motion_import", "clip_retarget", "gait_cycle", "foot_lock", "clip_edit", "clip_use",
        "motion_info", "face_setup", "face_keys", "lip_sync", "dragon_new", "dragon_act", "dragon_fire", "creature_new", "crowd_cast", "crowd_new", "crowd_info",
        "crowd_promote", "asset_override", "walk_path", "look_at", "control_keys", "rig_switch", "rig_transfer", "rig_info",
        "pose_library"]},
    "style-director": {"builtin": WRITE, "mcp": BASE + [
        "style_recipe", "style_apply", "style_measure", "style_match", "style_replay", "style_brief", "style_info",
        "render_settings", "render_passes"]},
    "stylization-artist": {"builtin": WRITE, "mcp": BASE + [
        "set_material", "node_graph", "set_props", "compositor", "render_settings", "render_animation", "gp_new",
        "gp_material", "gp_layer", "gp_modifier", "gp_info", "animate", "anim_info", "shade"]},
    "lighting-artist": {"builtin": WRITE, "mcp": BASE + [
        "add_light", "light_rig", "world_sky", "set_world", "set_props", "animate", "node_graph", "render_settings",
        "render_passes", "add_primitive", "transform", "set_material", "gpu_info",
        "scene_check", "view_layers", "layers_render", "fog", "caustics", "fluids_info"]},
    "compositor-colorist": {"builtin": WRITE, "mcp": BASE + [
        "picture_scopes", "compositor", "node_graph", "set_props", "render_settings", "render_passes", "render_animation", "mask",
        "clip_load",
        "cutout", "cutout_load", "view_layers", "layers_render", "color_manage", "color_info", "image_convert", "lut_export", "color_config"]},
    "physics-artist": {"builtin": WRITE, "mcp": BASE + [
        "garment_new", "matter", "forces", "matter_bake", "gyroscope", "matter_info", "mesh_info", "transform", "set_props", "set_timeline",
        "anim_info", "render_animation", "water_surface", "fluids_info"]},
    "vfx-supervisor": {"builtin": WRITE, "mcp": BASE + [
        "add_primitive", "transform", "set_material", "rigid_body", "rigid_connect", "particles",
        "particles_to_objects", "force_field", "cloth", "garment_new", "contact_marks", "vdb_import", "vehicle_rig", "vehicle_drive", "traffic_new", "soft_body", "collision", "fluid", "ocean", "bake_physics",
        "physics_info", "sim_to_keys", "node_graph", "set_props", "render_animation", "render_passes", "compositor",
        "fracture", "fracture_bond", "crumble", "strike", "destruct_bake", "impact_debris", "destruct_info",
        "water_surface", "liquid_sim", "gas_sim", "fog", "wet_surface", "caustics", "optic_material", "fluids_info"]},
    "matchmove-artist": {"builtin": WRITE, "mcp": BASE + [
        "clip_load", "track_features", "track_info", "clean_tracks", "solve_camera", "track_to_empty", "mask",
        "compositor", "plate_ingest", "continuity_check", "camera_lens", "set_props", "solve_object", "cutout", "cutout_load"]},
    "editor": {"builtin": WRITE, "mcp": BASE + [
        "scene_use", "strip_add", "strip_edit", "strip_split", "transition", "markers", "vse_info", "storyboard",
        "render_animation", "set_timeline", "set_props",
        "edit_export", "edit_import", "edit_info", "edit_check", "subtitles_import", "subtitles_export"]},
    "ai-video-supervisor": {"builtin": WRITE + WEB, "mcp": BASE + [
        "handoff_pack", "plate_ingest", "continuity_check", "render_passes", "camera_lens", "anim_info",
        "shot_publish", "asset_link",
        "impossible_check", "scene_check"]},
    # Games.
    "level-designer": {"builtin": WRITE, "mcp": BASE + [
        "add_primitive", "transform", "delete_object", "join_objects", "set_material", "set_props", "mesh_edit",
        "mesh_info", "boolean", "light_rig", "world_sky", "set_camera", "camera_lens", "export_model",
        "terrain_new", "terrain_erode", "terrain_shape", "terrain_query", "terrain_heightmap", "terrain_tiles", "road_new",
        "city_new", "prop_new", "scatter", "scatter_to_objects", "lod_make", "world_report"]},
    "technical-artist": {"builtin": WRITE, "mcp": BASE + [
        "import_model", "export_model", "render_sprites", "mesh_info", "uv_unwrap", "uv_info", "sculpt_lowpoly",
        "bake_normals", "bake_anim", "anim_info", "nla_strip", "sim_to_keys", "set_props", "convert", "join_objects",
        "asset_publish", "asset_link", "gpu_info",
        "surface_bake", "lod_make", "terrain_tiles", "terrain_heightmap", "usd_export", "usd_import", "usd_info",
        "usd_compose", "alembic_export", "alembic_import", "vdb_import", "exchange_check", "delivery_pack", "delivery_check", "scene_check"]},
    # Review.
    "shot-critic": {"builtin": READ, "mcp": []},
}


def tool_lines(spec):
    names = list(dict.fromkeys(spec["builtin"]))
    for t in dict.fromkeys(spec["mcp"]):
        names += [f"mcp__plugin_{PLUGIN}_{SERVER}__{t}", f"mcp__{SERVER}__{t}"]
    return "tools:\n" + "".join(f"  - {n}\n" for n in names)


FM = re.compile(r"\A---\n(.*?)\n---\n", re.S)
TOOLS = re.compile(r"^tools:.*?(?=^\S|\Z)", re.S | re.M)


def render(text, spec):
    m = FM.match(text)
    if not m:
        raise SystemExit("no frontmatter")
    fm = m.group(1) + "\n"
    block = tool_lines(spec)
    if TOOLS.search(fm):
        fm = TOOLS.sub(lambda _m: block, fm, count=1)
    else:  # put tools right after description
        fm = re.sub(r"(^description:.*\n)", lambda d: d.group(1) + block, fm, count=1, flags=re.M)
    return "---\n" + fm.rstrip("\n") + "\n---\n" + text[m.end():]


STUDIO = os.path.join(ROOT, "skills", "studio", "SKILL.md")


def studio_rows():
    """{agent: set of toolsets} from the route table in skills/studio/SKILL.md."""
    rows = {}
    text = open(STUDIO, encoding="utf-8").read()
    for line in text.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) != 4 or cells[1] in ("Agent", "---"):
            continue
        sets = set() if cells[2] == "none" else {t.strip() for t in cells[2].split(",")}
        for agent in re.split(r",\s*", cells[1]):
            rows.setdefault(agent, set()).update(sets)
    return rows


def needed_toolsets(spec, owner):
    return {owner[t] for t in spec["mcp"] if owner.get(t, "core") != "core"}


def main(argv):
    check = "--check" in argv
    schemas = argv[argv.index("--schemas") + 1] if "--schemas" in argv else None
    problems = []
    files = sorted(f[:-3] for f in os.listdir(AGENTS) if f.endswith(".md"))
    for name in sorted(set(files) - set(AGENT_TOOLS)):
        problems.append(f"agents/{name}.md has no entry in scripts/agent_tools.py")
    for name in sorted(set(AGENT_TOOLS) - set(files)):
        problems.append(f"scripts/agent_tools.py names {name} but agents/{name}.md is missing")
    if schemas:
        known = {t["name"] for t in json.load(open(schemas))}
        for name, spec in AGENT_TOOLS.items():
            for t in spec["mcp"]:
                if t not in known:
                    problems.append(f"{name}: unknown blender-gpu-mcp tool {t}")
        side = schemas[:-5] + ".toolsets.json" if schemas.endswith(".json") else schemas + ".toolsets.json"
        if os.path.exists(side):
            owner = json.load(open(side))
            rows = studio_rows()
            for name, spec in AGENT_TOOLS.items():
                need = needed_toolsets(spec, owner)
                if need and name not in rows:
                    problems.append(f"skills/studio/SKILL.md: no route row for {name} (needs {', '.join(sorted(need))})")
                elif need - rows.get(name, set()):
                    problems.append(f"skills/studio/SKILL.md: {name}'s row must enable {', '.join(sorted(need - rows[name]))}"
                                    " (subagents don't see toolsets enabled after they start)")
    for name in sorted(set(files) & set(AGENT_TOOLS)):
        path = os.path.join(AGENTS, name + ".md")
        old = open(path, encoding="utf-8").read()
        new = render(old, AGENT_TOOLS[name])
        if old != new:
            if check:
                problems.append(f"agents/{name}.md tools: is out of date (run scripts/agent_tools.py)")
            else:
                open(path, "w", encoding="utf-8").write(new)
                print("wrote", path)
    if problems:
        print("\n".join(problems))
        return 1
    if check:
        print(f"agent tools check passed ({len(files)} agents)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
