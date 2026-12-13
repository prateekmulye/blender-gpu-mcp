//! blender-gpu-mcp: a local, sandboxed MCP server for Blender, made for game assets.
//!
//! No network beyond 127.0.0.1, no telemetry, no raw Python.

mod bridge;
mod config;
mod mcp;
mod schema;
mod tools;
mod tools_anim;
mod tools_gp;
mod tools_handoff;
mod tools_model;
mod tools_render;
mod tools_rna;
mod tools_sculpt;
mod tools_track;
mod tools_vfx;
mod tools_video;

use std::path::PathBuf;
use std::process::ExitCode;

const USAGE: &str = "blender-gpu-mcp: local Blender MCP server for game assets

USAGE:
  blender-gpu-mcp serve [--workspace DIR] [--blender PATH] [--live [--port N]]
      Speak MCP on stdin/stdout. Headless by default: starts Blender in the
      background on the first tool call. --live connects to the GPU MCP Bridge
      add-on in an open Blender instead (default port 9876).
      --toolsets a,b  start with these toolsets on (or all); default core only,
                      the model enables more with the toolsets tool.
      --structured    also send structuredContent (doubles result tokens).
  blender-gpu-mcp token        Create the live-mode token file (mode 600).
  blender-gpu-mcp doctor [--blender PATH]
                     Check Blender, version and GPU without starting MCP.
  blender-gpu-mcp bridge-path  Write the bridge add-on to the cache and print its folder.
  blender-gpu-mcp --version

ENV: BLENDER_PATH, BGMCP_WORKSPACE";

struct Opts {
    toolsets: Vec<String>,
    structured: bool,
    workspace: Option<PathBuf>,
    blender: Option<String>,
    live: bool,
    port: u16,
}

fn parse(args: &[String]) -> Result<Opts, String> {
    let mut o = Opts {
        workspace: None,
        blender: None,
        live: false,
        port: 9876,
        toolsets: vec![],
        structured: false,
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
            "--structured" => o.structured = true,
            "--toolsets" => {
                o.toolsets = next(i)?.split(',').map(|s| s.trim().to_string()).collect();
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
        "bridge-path" => {
            let p = bridge::install_bridge()?;
            println!("{}", p.parent().unwrap().display());
        }
        "doctor" => {
            let o = parse(rest)?;
            let b = config::find_blender(o.blender.as_deref())?;
            let (ma, mi, pa) = config::blender_version(&b)?;
            println!("Blender: {} ({ma}.{mi}.{pa})", b.display());
            if (ma, mi) < (4, 2) {
                return Err("Blender 4.2 or newer is required (5.3 recommended)".into());
            }
            let ws = workspace(&o)?;
            println!("Workspace: {}", ws.display());
            let mut br = bridge::Bridge::new(bridge::Mode::Headless { blender: b }, ws);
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
            println!("OK");
        }
        "serve" => {
            let o = parse(rest)?;
            let ws = workspace(&o)?;
            let mode = if o.live {
                bridge::Mode::Live { port: o.port }
            } else {
                let b = config::find_blender(o.blender.as_deref())?;
                let (ma, mi, _) = config::blender_version(&b)?;
                if (ma, mi) < (4, 2) {
                    return Err("Blender 4.2 or newer is required (5.3 recommended)".into());
                }
                bridge::Mode::Headless { blender: b }
            };
            eprintln!(
                "blender-gpu-mcp {}: workspace {}",
                tools::VERSION,
                ws.display()
            );
            let sess = tools::Session::new(bridge::Bridge::new(mode, ws), &o.toolsets);
            mcp::serve(sess, o.structured).map_err(|e| e.to_string())?;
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
