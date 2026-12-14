//! Real MCP stdio. These requests only need local tools and schema validation,
//! so --live never has to connect to Blender.
use std::io::Write;
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicUsize, Ordering};

use serde_json::{json, Value};

fn server(flags: &[&str]) -> Command {
    static NEXT: AtomicUsize = AtomicUsize::new(0);
    let workspace = std::env::temp_dir().join(format!(
        "bgmcp-catalog-{}-{}-{}",
        std::process::id(),
        std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .unwrap()
            .as_nanos(),
        NEXT.fetch_add(1, Ordering::Relaxed)
    ));
    std::fs::create_dir(&workspace).unwrap();
    std::fs::write(workspace.join("main.rs"), "fixture").unwrap();
    let mut cmd = Command::new(env!("CARGO_BIN_EXE_blender-gpu-mcp"));
    cmd.args(["serve", "--live", "--workspace"])
        .arg(workspace)
        .args(flags);
    cmd
}

fn call(name: &str, args: Value) -> (&'static str, Value) {
    ("tools/call", json!({"name":name, "arguments":args}))
}

fn exchange(flags: &[&str], requests: &[(&str, Value)]) -> Vec<Value> {
    let mut child = server(flags)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .unwrap();
    for (id, (method, params)) in requests.iter().enumerate() {
        let request = json!({"jsonrpc":"2.0", "id":id, "method":method, "params":params});
        writeln!(child.stdin.as_mut().unwrap(), "{request}").unwrap();
    }
    let output = child.wait_with_output().unwrap();
    assert!(
        output.status.success(),
        "{}",
        String::from_utf8_lossy(&output.stderr)
    );
    String::from_utf8(output.stdout)
        .unwrap()
        .lines()
        .map(|line| serde_json::from_str(line).unwrap())
        .collect()
}

fn names(reply: &Value) -> Vec<&str> {
    reply["result"]["tools"]
        .as_array()
        .unwrap()
        .iter()
        .map(|t| t["name"].as_str().unwrap())
        .collect()
}

fn text(reply: &Value) -> &str {
    reply["result"]["content"][0]["text"].as_str().unwrap()
}

#[test]
fn fixed_catalog_rejects_invalid_flags() {
    for flags in [
        &["--tools"][..],
        &["--tools", ""],
        &["--tools", "list_workspace, "],
        &["--tools", "list_workspace,missing"],
        &["--tools", "toolsets"],
        &["--tools", "list_workspace", "--tools", "gp_new"],
        &["--tools", "gp_new", "--toolsets", "all"],
        &["--toolsets", "all", "--tools", "gp_new"],
    ] {
        let output = server(flags).output().unwrap();
        assert!(!output.status.success(), "{flags:?}");
        let error = String::from_utf8(output.stderr).unwrap();
        assert!(
            error.contains("--tools") && !error.contains("unknown option"),
            "{error}"
        );
    }
}

#[test]
fn fixed_catalog_limits_both_direct_and_batch_calls() {
    let enable = json!({"enable":["sculpt"]});
    let replies = exchange(
        &["--tools", "batch, gp_new"],
        &[
            ("initialize", json!({})),
            ("tools/list", json!({})),
            call("gp_new", json!({})),
            call("gp_info", json!({})),
            call("list_workspace", json!({})),
            call("toolsets", enable.clone()),
            call("batch", json!({"steps":[{"tool":"list_workspace"}]})),
            call(
                "batch",
                json!({"steps":[{"tool":"toolsets","args":enable}]}),
            ),
            ("tools/list", json!({})),
        ],
    );
    let init = &replies[0]["result"];
    assert_eq!(init["capabilities"]["tools"]["listChanged"], false);
    let instructions = init["instructions"].as_str().unwrap();
    assert!(instructions.contains("workspace") && instructions.contains("Preserve"));
    assert!(!instructions.contains("reset_scene"));
    assert_eq!(names(&replies[1]), ["gp_new", "batch"]);
    assert_eq!(text(&replies[2]), "arguments.name is required");
    for reply in &replies[3..8] {
        assert_eq!(reply["result"]["isError"], true, "{reply}");
        assert!(
            text(reply).contains("--tools") && !text(reply).contains("Enable"),
            "{reply}"
        );
    }
    assert_eq!(replies.len(), 9); // No list change notification.
    assert_eq!(names(&replies[8]), ["gp_new", "batch"]);
}

#[test]
fn fixed_catalog_runs_selected_tools() {
    let single = exchange(&["--tools", "gp_new"], &[("tools/list", json!({}))]);
    assert_eq!(names(&single[0]), ["gp_new"]);
    let replies = exchange(
        &["--tools", "list_workspace,batch"],
        &[
            call("list_workspace", json!({})),
            call("batch", json!({"steps":[{"tool":"list_workspace"}]})),
        ],
    );
    assert_eq!(replies[0]["result"]["isError"], false);
    assert!(text(&replies[0]).contains("main.rs"));
    assert_eq!(replies[1]["result"]["isError"], false);
    assert!(text(&replies[1]).contains("ok list_workspace"));
}

#[test]
fn dynamic_toolsets_still_expand_the_catalog() {
    let replies = exchange(
        &[],
        &[
            ("initialize", json!({})),
            ("tools/list", json!({})),
            call("toolsets", json!({"enable":["grease_pencil"]})),
            ("tools/list", json!({})),
        ],
    );
    assert_eq!(
        replies[0]["result"]["capabilities"]["tools"]["listChanged"],
        true
    );
    assert!(names(&replies[1]).contains(&"toolsets"));
    assert!(!names(&replies[1]).contains(&"gp_new"));
    assert_eq!(replies[2]["result"]["isError"], false);
    assert_eq!(replies[3]["method"], "notifications/tools/list_changed");
    assert!(names(&replies[4]).contains(&"gp_new"));
    let initial = exchange(
        &["--toolsets", "grease_pencil"],
        &[("tools/list", json!({}))],
    );
    assert!(names(&initial[0]).contains(&"gp_new"));
}
