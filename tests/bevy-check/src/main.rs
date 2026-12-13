use bevy::app::{AppExit, ScheduleRunnerPlugin};
use bevy::asset::LoadState;
use bevy::gltf::{Gltf, GltfMaterial, GltfNode};
use bevy::prelude::*;
use bevy::render::{settings::WgpuSettings, RenderPlugin};
use std::time::Duration;

#[derive(Resource)]
struct Check {
    gltf: Handle<Gltf>,
    image: Handle<Image>,
    sprite: serde_json::Value,
    frames: u32,
}

fn main() -> AppExit {
    let args: Vec<String> = std::env::args().collect();
    let (root, model, sprite_manifest) = (&args[1], &args[2], &args[3]);
    let sprite: serde_json::Value =
        serde_json::from_str(&std::fs::read_to_string(format!("{root}/{sprite_manifest}")).unwrap()).unwrap();
    let image_path = sprite["files"]["image"]["path"].as_str().unwrap().to_string();
    let model = model.clone();
    App::new()
        .add_plugins(
            DefaultPlugins
                .set(RenderPlugin { render_creation: WgpuSettings { backends: None, ..default() }.into(), ..default() })
                .set(AssetPlugin { file_path: root.clone(), ..default() }),
        )
        .add_plugins(ScheduleRunnerPlugin::run_loop(Duration::from_millis(10)))
        .add_systems(Startup, move |mut commands: Commands, server: Res<AssetServer>| {
            commands.insert_resource(Check {
                gltf: server.load(model.clone()),
                image: server.load(image_path.clone()),
                sprite: sprite.clone(),
                frames: 0,
            });
        })
        .add_systems(Update, check)
        .run()
}

fn check(
    mut c: ResMut<Check>,
    server: Res<AssetServer>,
    gltfs: Res<Assets<Gltf>>,
    nodes: Res<Assets<GltfNode>>,
    images: Res<Assets<Image>>,
    mats: Res<Assets<GltfMaterial>>,
    mut exit: MessageWriter<AppExit>,
) {
    c.frames += 1;
    for (what, id) in [("model", c.gltf.id().untyped()), ("image", c.image.id().untyped())] {
        if let Some(LoadState::Failed(e)) = server.get_load_state(id) {
            eprintln!("BEVY FAIL: {what} did not load: {e}");
            exit.write(AppExit::error());
            return;
        }
    }
    // Bound every wait, including materials and textures that outlive the root load.
    if c.frames > 3000 {
        eprintln!("BEVY FAIL: timed out waiting for assets");
        exit.write(AppExit::error());
        return;
    }
    let (Some(g), Some(img)) = (gltfs.get(&c.gltf), images.get(&c.image)) else {
        return;
    };
    let (mut normal_maps, mut color_maps) = (0, 0);
    for m in &g.materials {
        let Some(mat) = mats.get(m) else { return };
        for (kind, texture, count) in [
            ("normal map", &mat.normal_map_texture, &mut normal_maps),
            ("base color map", &mat.base_color_texture, &mut color_maps),
        ] {
            let Some(tex) = texture else { continue };
            if let Some(LoadState::Failed(e)) = server.get_load_state(tex.id()) {
                eprintln!("BEVY FAIL: {kind} did not load: {e}");
                exit.write(AppExit::error());
                return;
            }
            let Some(image) = images.get(tex) else { return };
            if let Err(e) = image.get_color_at(0, 0) {
                eprintln!("BEVY FAIL: cannot read {kind} pixel: {e}");
                exit.write(AppExit::error());
                return;
            }
            *count += 1;
        }
    }
    let mut extras = Vec::new();
    for n in &g.nodes {
        let Some(node) = nodes.get(n) else { return };
        if let Some(x) = &node.extras {
            extras.push(format!("{}: {}", node.name, x.value));
        }
    }
    let s = &c.sprite["sprite"];
    let size = s["frame_size"].as_u64().unwrap() as u32;
    let cols = s["columns"].as_u64().unwrap() as u32;
    let rows = s["rows"].as_u64().unwrap() as u32;
    let layout = TextureAtlasLayout::from_grid(UVec2::splat(size), cols, rows, None, None);
    assert_eq!(img.width(), size * cols, "atlas width");
    assert_eq!(img.height(), size * rows, "atlas height");
    let last = s["animations"].as_object().unwrap().values().map(|a| a["grid_last"].as_u64().unwrap()).max().unwrap();
    assert!((last as usize) < layout.textures.len(), "animation index outside the atlas");
    println!(
        "BEVY OK: {} scenes, {} animations, {} skins, {} meshes, {} materials ({} normal maps, {} color maps), {} nodes; extras [{}]; atlas {}x{} = {} frames",
        g.scenes.len(), g.animations.len(), g.skins.len(), g.meshes.len(), g.materials.len(), normal_maps, color_maps, g.nodes.len(), extras.join("; "),
        img.width(), img.height(), layout.textures.len()
    );
    exit.write(AppExit::Success);
}
