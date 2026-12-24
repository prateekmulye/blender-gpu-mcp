//! blender-gpu-mcp: a local, sandboxed MCP server for Blender, made for game assets.
//!
//! No network beyond 127.0.0.1, no telemetry, no raw Python.

#![recursion_limit = "256"]

mod bridge;
mod card;
mod config;
mod desk;
mod find;
mod guide;
mod http;
mod lock;
mod mcp;
mod moving;
mod repair;
mod replies;
mod schema;
mod sense;
mod session;
mod space;
mod tools;
mod tools_anim;
mod tools_brush;
mod tools_building;
mod tools_crowd;
mod tools_destruct;
mod tools_dragon;
mod tools_editable;
mod tools_editorial;
mod tools_exact;
mod tools_fluids;
mod tools_gp;
mod tools_handoff;
mod tools_impossible;
mod tools_interchange;
mod tools_layout;
mod tools_matter;
mod tools_micro;
mod tools_model;
mod tools_motion;
mod tools_precise;
mod tools_render;
mod tools_rig;
mod tools_rna;
mod tools_sculpt;
mod tools_space;
mod tools_style;
mod tools_surface;
mod tools_track;
mod tools_vehicle;
mod tools_vfx;
mod tools_video;
mod tools_worlds;

use std::collections::BTreeSet;
use std::path::PathBuf;
use std::process::ExitCode;

const USAGE: &str = "blender-gpu-mcp: local Blender MCP server for game assets

USAGE:
  blender-gpu-mcp serve [--workspace DIR] [--blender PATH] [--headless] [--live [--port N]] [--http [--http-port N]]
      Speak MCP on stdin/stdout. The first tool call opens Blender, and every edit
      happens there in front of you. When Blender is already open on this
      workspace with the GPU MCP Bridge running, that one is used. Without a
      screen Blender runs in the background. --live connects to the GPU MCP Bridge
      add-on in an open Blender instead (default port 9876).
      --headless      no window, also on a computer with a screen (or set
                      BGMCP_HEADLESS=1).
      --toolsets a,b  start with these toolsets on (or all); default core only,
                      the model enables more with the toolsets tool.
      --tools a,b     list and allow only these tool names from any group.
                      Fixed for the session. No implicit core tools. Cannot
                      include toolsets or be combined with --toolsets.
      --compact       for models with little context: list 6 tools and reach all
                      the others through find_tools and run_tool. Cannot be
                      combined with --tools or --toolsets.
      --structured    also send structuredContent (may repeat result data).
      --http          serve MCP over Streamable HTTP at http://127.0.0.1:N/mcp
                      (default 9877) instead of stdio, so the Blender session
                      outlives client restarts and can be shared. Needs the
                      token file; clients send Authorization: Bearer <token>.
                      All toolsets are on unless --toolsets is given.
      --no-resume     start from an empty scene instead of the last autosave.
                      The session (journal, autosave, checkpoints, project
                      notes) lives in <workspace>/.bgmcp/.
  blender-gpu-mcp token        Create the live-mode token file (mode 600).
  blender-gpu-mcp doctor [--blender PATH]
                     Check Blender, version and GPU without starting MCP.
  blender-gpu-mcp bridge-path  Write the bridge add-on to the cache and print its folder.
  blender-gpu-mcp --version

ENV: BLENDER_PATH, BGMCP_WORKSPACE";

struct Opts {
    toolsets: Vec<String>,
    tools: Option<BTreeSet<String>>,
    structured: bool,
    compact: bool,
    workspace: Option<PathBuf>,
    blender: Option<String>,
    live: bool,
    headless: bool,
    port: u16,
    resume: bool,
    http: Option<u16>,
}

fn parse(cmd: &str, args: &[String]) -> Result<Opts, String> {
    let mut o = Opts {
        workspace: None,
        blender: None,
        live: false,
        headless: false,
        port: 9876,
        toolsets: vec![],
        tools: None,
        structured: false,
        compact: false,
        resume: true,
        http: None,
    };
    let mut i = 0;
    while i < args.len() {
        let next = |i: usize| {
            args.get(i + 1)
                .cloned()
                .ok_or_else(|| format!("{} needs a value", args[i]))
        };
        match args[i].as_str() {
            "--workspace" => {
                o.workspace = Some(PathBuf::from(next(i)?));
                i += 1;
            }
            "--blender" => {
                o.blender = Some(next(i)?);
                i += 1;
            }
            "--live" => o.live = true,
            "--headless" => o.headless = true,
            "--structured" => o.structured = true,
            "--compact" => o.compact = true,
            "--no-resume" => o.resume = false,
            "--http" => o.http = Some(o.http.unwrap_or(9877)),
            "--http-port" => {
                o.http = Some(next(i)?.parse().map_err(|_| "bad --http-port")?);
                i += 1;
            }
            "--toolsets" => {
                o.toolsets = next(i)?.split(',').map(|s| s.trim().to_string()).collect();
                i += 1;
            }
            "--tools" if cmd == "serve" => {
                if o.tools.is_some() {
                    return Err("specify --tools only once".into());
                }
                let all = tools::all_tools();
                let mut names = BTreeSet::new();
                for name in next(i)?.split(',').map(str::trim) {
                    if name.is_empty() {
                        return Err("--tools needs non-empty tool names".into());
                    }
                    if name == "toolsets" {
                        return Err("--tools cannot include toolsets".into());
                    }
                    if !all.iter().any(|t| t.name == name) {
                        return Err(format!("unknown tool in --tools: {name}"));
                    }
                    names.insert(name.to_owned());
                }
                o.tools = Some(names);
                i += 1;
            }
            "--port" => {
                o.port = next(i)?.parse().map_err(|_| "bad --port")?;
                i += 1;
            }
            other => return Err(format!("unknown option {other}")),
        }
        i += 1;
    }
    if o.tools.is_some() && !o.toolsets.is_empty() {
        return Err("cannot combine --tools and --toolsets".into());
    }
    if o.compact && (o.tools.is_some() || !o.toolsets.is_empty()) {
        return Err("cannot combine --compact with --tools or --toolsets".into());
    }
    Ok(o)
}

fn workspace(o: &Opts) -> Result<PathBuf, String> {
    let ws = o
        .workspace
        .clone()
        .or_else(|| std::env::var_os("BGMCP_WORKSPACE").map(PathBuf::from))
        .unwrap_or_else(config::default_workspace);
    std::fs::create_dir_all(&ws)
        .map_err(|e| format!("cannot create workspace {}: {e}", ws.display()))?;
    ws.canonicalize().map_err(|e| e.to_string())
}

fn run() -> Result<(), String> {
    let argv: Vec<String> = std::env::args().skip(1).collect();
    let cmd = argv.first().map(String::as_str).unwrap_or("");
    let rest = if argv.is_empty() { &[][..] } else { &argv[1..] };
    match cmd {
        "--version" | "-V" => println!("blender-gpu-mcp {}", tools::VERSION),
        "token" => {
            let p = config::write_token().map_err(|e| e.to_string())?;
            println!("Token written to {}", p.display());
        }
        "effects" => println!(
            "{}",
            serde_json::to_string(&session::effects()).unwrap_or_default()
        ),
        "catalog" => println!(
            "{}",
            serde_json::to_string(&card::all()).unwrap_or_default()
        ),
        "bridge-path" => {
            let p = bridge::install_bridge()?;
            println!("{}", p.parent().unwrap().display());
        }
        "doctor" => {
            let o = parse(cmd, rest)?;
            let b = config::find_blender(o.blender.as_deref())?;
            let (ma, mi, pa) = config::blender_version(&b)?;
            println!("Blender: {} ({ma}.{mi}.{pa})", b.display());
            if (ma, mi) < (4, 2) {
                return Err("Blender 4.2 or newer is required (5.3 recommended)".into());
            }
            // A check should not make a folder in someone's home, so it borrows a temporary one.
            let named = o.workspace.is_some() || std::env::var_os("BGMCP_WORKSPACE").is_some();
            let default = config::default_workspace();
            let borrowed = (!named && !default.exists()).then(|| {
                std::env::temp_dir().join(format!("bgmcp-doctor-{}", config::random_token()))
            });
            let ws = match &borrowed {
                Some(tmp) => {
                    std::fs::create_dir(tmp).map_err(|e| e.to_string())?;
                    println!("Workspace: {} (made on first use)", default.display());
                    tmp.canonicalize().map_err(|e| e.to_string())?
                }
                None => {
                    let ws = workspace(&o)?;
                    println!("Workspace: {}", ws.display());
                    ws
                }
            };
            let mut br = bridge::Bridge::new(
                bridge::Mode::Headless {
                    blender: b,
                    window: false,
                },
                ws,
            );
            let st = br.call(
                "status",
                serde_json::json!({}),
                std::time::Duration::from_secs(180),
            )?;
            println!("Features: {}", st["features"]);
            let gpu = br.call(
                "gpu_info",
                serde_json::json!({}),
                std::time::Duration::from_secs(120),
            )?;
            println!("Render device: {gpu}");
            br.close();
            if let Some(tmp) = borrowed {
                let _ = std::fs::remove_dir_all(tmp);
            }
            println!("OK");
        }
        "serve" => {
            let o = parse(cmd, rest)?;
            let ws = workspace(&o)?;
            let mode = if o.live {
                bridge::Mode::Live { port: o.port }
            } else {
                let b = config::find_blender(o.blender.as_deref())?;
                let (ma, mi, _) = config::blender_version(&b)?;
                if (ma, mi) < (4, 2) {
                    return Err("Blender 4.2 or newer is required (5.3 recommended)".into());
                }
                bridge::Mode::Headless {
                    blender: b,
                    window: !o.headless && config::has_screen(),
                }
            };
            eprintln!(
                "blender-gpu-mcp {}: workspace {}",
                tools::VERSION,
                ws.display()
            );
            let live = o.live;
            let lock = lock::take(&ws, std::time::Duration::from_secs(3)).ok();
            let durable = lock
                .is_some()
                .then(|| session::Durable::open(&ws, o.resume));
            let mut toolsets = o.toolsets.clone();
            // Over HTTP the client may not hear tools/list_changed. Listing all of them
            // would cost it about 100,000 tokens, so it gets the default list plus run_tool,
            // and may call every other tool by name.
            let reach_all = o.http.is_some() && toolsets.is_empty() && !o.compact;
            if reach_all {
                toolsets.push("compact".into());
            }
            toolsets.extend(durable.iter().flat_map(|d| d.toolsets().iter().cloned()));
            let mut br = bridge::Bridge::new(mode, ws);
            br.resumes = !live;
            let mut sess = tools::Session::new(br, &toolsets, o.tools);
            sess.compact = o.compact;
            sess.reach_all = reach_all && sess.fixed_tools.is_none();
            sess.wants_folder = lock.is_none().then_some(o.resume);
            sess.lock = lock;
            sess.durable = durable;
            match o.http {
                Some(port) => {
                    let token = config::read_token()?;
                    let listener = std::net::TcpListener::bind(("127.0.0.1", port))
                        .map_err(|e| format!("cannot listen on 127.0.0.1:{port}: {e}"))?;
                    eprintln!("MCP endpoint: http://127.0.0.1:{port}/mcp (bearer token from the token file)");
                    http::serve(listener, sess, token, o.structured).map_err(|e| e.to_string())?;
                }
                None => mcp::serve(sess, o.structured).map_err(|e| e.to_string())?,
            }
        }
        "" | "help" | "--help" | "-h" => println!("{USAGE}"),
        other => return Err(format!("unknown command {other}\n\n{USAGE}")),
    }
    Ok(())
}

fn main() -> ExitCode {
    match run() {
        Ok(()) => ExitCode::SUCCESS,
        Err(e) => {
            eprintln!("blender-gpu-mcp: {e}");
            ExitCode::FAILURE
        }
    }
}
