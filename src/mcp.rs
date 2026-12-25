//! MCP over stdio: newline-delimited JSON-RPC 2.0 on stdin/stdout.
//! Logs go to stderr only, so stdout stays a clean protocol channel.

use std::io::{self, BufRead, Write};
use std::sync::Arc;

use serde_json::{json, Value};

use crate::desk::Desk;
use crate::{guide, replies, tools};

const PROTOCOLS: &[&str] = &["2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05"];
const MAX_REQUEST: usize = 4 << 20;

const INSTRUCTIONS: &str = "Makes game assets in a local Blender. Start every job with find_tools and the request in plain words, because most tools are not listed: \
houses, towns, landscapes, trees, animals, people, cars and effects each have a tool that makes them whole. Never stack boxes to make one. \
Work in the workspace folder only (relative paths). \
Inspect the current scene first with blender_status and list_objects. Preserve existing work unless asked to replace it. \
Look at the scene before you ask the person anything: names, colors and places often settle it. If only one object fits their words, or they said all, do it without asking: a change or delete can be undone. If the words still fit more than one, ask before you change or delete any. \
For simple shapes use add_primitive / set_material / add_modifier, set_camera and add_light, render with return_image to look, \
then export_model (.glb for three.js, Bevy or Godot) or render_sprites (atlas for Phaser or Bevy). \
Each export writes <name>.asset.json with checksums, stats and a budget check; assets start as review: pending. \
The session survives restarts: call project (action get) first to read the brief, shots, characters, recent steps and restore points, \
and keep it current. The server autosaves after changes and brings the scene back by itself after a crash; \
use checkpoint before risky changes and batch with atomic for all-or-nothing edits. \
find_tools turns a plain sentence into the right tool and its arguments; guide has the know-how for each kind of job (film, camera, light, characters, effects, games) and, by a tool's name, when to pick it and an example.";

const COMPACT_INSTRUCTIONS: &str = "Makes 3D scenes, animation and renders in a local Blender. \
Work one step at a time: 1) find_tools with a plain sentence, 2) run_tool with the name and args it shows, 3) read the reply, then the next step. \
Sizes are meters, +Z is up, colors are 0..1. To stand something on the ground or on an object, pass on instead of working out the height. File paths are relative, for example renders/a.png. \
list_objects shows the scene and scene_check tells you in words what the picture looks like. guide has know-how pages. Keep existing objects unless asked to remove them. Look at the scene before you ask the person anything: names, colors and places often settle it. If only one object fits their words, or they said all, do it without asking: a change or delete can be undone. If the words still fit more than one, ask before you change or delete any.";

/// Where request-related notifications (progress) go: stdout for stdio, the
/// response stream for HTTP.
pub type Notify = Box<dyn FnMut(&Value) + Send>;

pub const PROTOCOL_VERSIONS: &[&str] = PROTOCOLS;

pub fn handle(
    sess: &mut tools::Session,
    msg: &Value,
    structured: bool,
    changed: &mut bool,
    mut notify: Notify,
) -> Option<Value> {
    let id = msg.get("id").cloned();
    let method = msg.get("method").and_then(Value::as_str).unwrap_or("");
    let params = msg.get("params").cloned().unwrap_or(Value::Null);
    id.as_ref()?; // notifications get no answer
    let id = id.unwrap();
    let result = match method {
        "initialize" => {
            let asked = params
                .get("protocolVersion")
                .and_then(Value::as_str)
                .unwrap_or("");
            let version = if PROTOCOLS.contains(&asked) {
                asked
            } else {
                PROTOCOLS[0]
            };
            let fixed = sess.fixed_tools.is_some();
            let instructions = if sess.compact {
                COMPACT_INSTRUCTIONS
            } else if fixed {
                "Use only the listed tools and workspace-relative paths. Preserve existing work unless explicitly asked to change it, especially in live Blender sessions. Look at the scene before you ask the person anything: names, colors and places often settle it. If only one object fits their words, or they said all, do it without asking: a change or delete can be undone. If the words still fit more than one, ask before you change or delete any."
            } else {
                INSTRUCTIONS
            };
            let mut capabilities = json!({"tools": {"listChanged": !fixed && !sess.compact}});
            if !fixed {
                capabilities["prompts"] = json!({});
                capabilities["resources"] = json!({});
            }
            let instructions = if sess.reach_all {
                format!("{instructions} Every tool can be called, listed or not: run the ones you don't see with run_tool.")
            } else {
                instructions.to_string()
            };
            Ok(json!({
                "protocolVersion": version,
                "capabilities": capabilities,
                "serverInfo": {"name": "blender-gpu-mcp", "title": "Blender GPU MCP", "version": tools::VERSION},
                "instructions": instructions,
            }))
        }
        "ping" => Ok(json!({})),
        "prompts/list" => Ok(guide::prompts()),
        "prompts/get" => guide::prompt(&params),
        "resources/list" => Ok(guide::resources()),
        "resources/templates/list" => Ok(json!({"resourceTemplates": []})),
        "resources/read" => guide::resource(&params),
        "tools/list" => Ok(json!({"tools": sess.listed().into_iter().map(|t| {
            let mut one = json!({
                "name": t.name, "description": t.description, "inputSchema": t.schema,
                "annotations": {"readOnlyHint": t.read_only, "destructiveHint": !t.read_only, "openWorldHint": false},
            });
            if structured {
                one["outputSchema"] = replies::schema(t.name);
            }
            one
        }).collect::<Vec<_>>()})),
        "tools/call" => {
            let name = params.get("name").and_then(Value::as_str).unwrap_or("");
            let args = params.get("arguments").cloned().unwrap_or(Value::Null);
            if !tools::tool_defs().iter().any(|t| t.name == name) {
                Err((-32602, tools::unknown_tool(name)))
            } else {
                let before = sess.enabled.clone();
                // Progress: notifications/progress when the client asked for it
                // (each one also keeps the client's timeout from firing), and the
                // live status file either way.
                let token = params.pointer("/_meta/progressToken").cloned();
                let ws = sess.bridge.workspace().to_path_buf();
                let tool_name = name.to_string();
                let mut events = 0u64;
                crate::session::feed(&ws, name, "running", "", 0);
                let (fws, ftool) = (ws.clone(), tool_name.clone());
                sess.bridge.progress = Some(Box::new(move |msg: &str| {
                    events += 1;
                    crate::session::feed(&fws, &ftool, "running", msg, events);
                    if let Some(t) = token.as_ref() {
                        notify(
                            &json!({"jsonrpc": "2.0", "method": "notifications/progress",
                                       "params": {"progressToken": t, "progress": events, "message": msg}}),
                        );
                    }
                }));
                let res = tools::call(sess, name, args);
                sess.bridge.progress = None;
                let state = if res.is_ok() { "done" } else { "error" };
                crate::session::feed(&ws, &tool_name, state, "", 0);
                if sess.enabled != before {
                    *changed = true;
                }
                let mut out = reply(&id, res, structured);
                if structured {
                    // Clients that don't know these pass over them, and a model never pays for them.
                    out["result"]["_meta"] = json!({ RECEIPT: sess.receipt });
                    // A refusal has none, and must not get an empty one.
                    let answer = out["result"].get_mut("structuredContent");
                    let odd = answer.map_or(Value::Null, |a| replies::split(name, a));
                    if !odd.is_null() {
                        out["result"]["_meta"][replies::UNEXPECTED] = odd;
                    }
                }
                return Some(out);
            }
        }
        _ => Err((-32601, format!("method not found: {method}"))),
    };
    Some(match result {
        Ok(r) => json!({"jsonrpc": "2.0", "id": id, "result": r}),
        Err((code, message)) => {
            json!({"jsonrpc": "2.0", "id": id, "error": {"code": code, "message": message}})
        }
    })
}

/// Where a program finds what a call did (with --structured).
pub const RECEIPT: &str = "blender-gpu-mcp/receipt";

/// The answer to a tool call.
pub fn reply(id: &Value, res: Result<tools::Outcome, String>, structured: bool) -> Value {
    let result = match res {
        Ok(out) => {
            let mut content = vec![json!({"type": "text", "text": out.text})];
            if let Some(png) = out.image_png {
                content.push(tools::image_content(&png));
            }
            if structured {
                json!({"content": content, "structuredContent": replies::whole(out.structured), "isError": false})
            } else {
                // Text only by default: structuredContent may repeat the same data.
                json!({"content": content, "isError": false})
            }
        }
        Err(e) => json!({"content": [{"type": "text", "text": e}], "isError": true}),
    };
    json!({"jsonrpc": "2.0", "id": id, "result": result})
}

/// Requests are answered in the order they came, by one worker. Reading goes on
/// meanwhile, so a client can ask for a sign of life, take a call back, or ask
/// about a job while Blender is busy.
pub fn serve(sess: tools::Session, structured: bool) -> io::Result<()> {
    let desk = Desk::new(sess, structured);
    let (queue, work) = std::sync::mpsc::channel::<Value>();
    let worker = {
        let desk = desk.clone();
        std::thread::spawn(move || {
            for msg in work {
                let run = || answer(&desk, &msg);
                if std::panic::catch_unwind(std::panic::AssertUnwindSafe(run)).is_err() {
                    std::process::exit(101); // a client that waits must see that nobody answers
                }
            }
        })
    };
    let mut asides = Vec::new();
    let mut reader = io::stdin().lock();
    let mut buf = Vec::new();
    loop {
        buf.clear();
        let n = (&mut reader)
            .take(MAX_REQUEST as u64 + 1)
            .read_until(b'\n', &mut buf)?;
        if n == 0 {
            break;
        }
        if buf.len() > MAX_REQUEST {
            // Skip the rest of an oversized line.
            let mut sink = Vec::new();
            if !buf.ends_with(b"\n") {
                reader.read_until(b'\n', &mut sink)?;
            }
            say(
                &json!({"jsonrpc":"2.0","id":null,"error":{"code":-32600,"message":"request too large"}}),
            );
            continue;
        }
        if buf.iter().all(u8::is_ascii_whitespace) {
            continue;
        }
        let Ok(msg) = serde_json::from_slice::<Value>(&buf) else {
            say(
                &json!({"jsonrpc":"2.0","id":null,"error":{"code":-32700,"message":"parse error"}}),
            );
            continue;
        };
        let aside = msg["method"] == "ping"
            || msg["method"] == "notifications/cancelled"
            || crate::desk::is_job(&msg);
        if aside {
            let desk = desk.clone();
            asides.retain(|t: &std::thread::JoinHandle<()>| !t.is_finished());
            asides.push(std::thread::spawn(move || answer(&desk, &msg)));
        } else {
            let _ = queue.send(msg);
        }
    }
    drop(queue);
    let _ = worker.join();
    for t in asides {
        let _ = t.join();
    }
    desk.leave();
    Ok(())
}

fn answer(desk: &Arc<Desk>, msg: &Value) {
    let mut changed = false;
    let reply = match msg {
        Value::Array(batch) => {
            let out: Vec<Value> = batch
                .iter()
                .filter_map(|m| desk.handle(m, &mut changed, stdout_notify()))
                .collect();
            (!out.is_empty()).then_some(Value::Array(out))
        }
        msg => desk.handle(msg, &mut changed, stdout_notify()),
    };
    if let Some(r) = reply {
        say(&r);
    }
    if changed {
        say(&json!({"jsonrpc": "2.0", "method": "notifications/tools/list_changed"}));
    }
}

/// One whole line at a time, whichever thread speaks.
fn say(v: &Value) {
    let _ = write_msg(&mut io::stdout().lock(), v);
}

fn stdout_notify() -> Notify {
    Box::new(say)
}

fn write_msg(out: &mut impl Write, v: &Value) -> io::Result<()> {
    let mut s = serde_json::to_vec(v)?;
    s.push(b'\n');
    out.write_all(&s)?;
    out.flush()
}

use std::io::Read as _;

#[cfg(test)]
mod tests {
    use super::*;
    use crate::bridge::{Bridge, Mode};

    fn live(method: &str) -> Value {
        let bridge = Bridge::new(Mode::Live { port: 0 }, std::env::temp_dir());
        let mut sess = tools::Session::new(bridge, &["all".into()], None);
        let msg = json!({"id": 1, "method": method});
        handle(&mut sess, &msg, false, &mut false, Box::new(|_| {})).unwrap()["result"].clone()
    }

    #[test]
    fn live_startup_inspects_the_open_scene() {
        let init = live("initialize");
        let text = init["instructions"].as_str().unwrap();
        assert!(
            text.contains("blender_status") && text.contains("list_objects"),
            "{text}"
        );
        assert!(!text.contains("reset_scene"), "{text}");
    }

    #[test]
    fn tool_hints_account_for_device_changes_and_destructive_steps() {
        let result = live("tools/list");
        let tools = result["tools"].as_array().unwrap();
        let reads = [
            "blender_status",
            "list_objects",
            "list_workspace",
            "describe",
            "mesh_info",
            "sculpt_probe",
            "uv_info",
            "gp_info",
            "physics_info",
            "track_info",
            "anim_info",
            "vse_info",
            "guide",
            "find_tools",
            "scene_check",
            "impossible_check",
            "terrain_query",
            "world_report",
            "usd_info",
            "color_info",
            "delivery_check",
            "micro_info",
            "precise_inspect",
            "style_info",
            "edit_check",
            "matter_info",
            "world_plan",
            "look_plan",
            "exact_find",
            "exact_plan",
            "asset_compare",
            "shot_list",
            "world_state",
            "scene_tree",
            "layout_check",
            "building_check",
            "water_check",
            "kit_check",
            "world_sketch",
        ];
        for name in reads
            .into_iter()
            .chain(["gpu_info", "reset_scene", "delete_object", "batch"])
        {
            assert!(tools.iter().any(|t| t["name"] == name), "{name} missing");
        }
        for t in tools {
            let name = t["name"].as_str().unwrap();
            // A new toolset's *_info tool only reads. gpu_info may switch the render device.
            let read = reads.contains(&name) || name.ends_with("_info") && name != "gpu_info";
            assert_eq!(t["annotations"]["readOnlyHint"], read, "{name}");
            assert_eq!(t["annotations"]["destructiveHint"], !read, "{name}");
        }
    }
}
