//! One card per tool: what it is for, when another tool fits better, what it
//! needs, what it changes, a real example, how to check it and what to do when
//! it fails. `guide` shows a card, `blender-gpu-mcp catalog` prints them all, and
//! scripts/catalog.py turns them into docs/CATALOG.md and contract tests.
//!
//! Nothing here is written twice. The words come from the tool's own definition,
//! says.txt (what people ask for), notes.txt (when to pick it), the effects list
//! in session.rs, and cards.json: examples from recorded runs and the tasks each
//! tool is proven for, which scripts/catalog.py collects.

use serde_json::{json, Map, Value};

use crate::tools::{self, Tool};

const NOTES: &str = include_str!("notes.txt");
const RUNS: &str = include_str!("cards.json");

struct Note {
    instead: Vec<(String, String)>,
    needs: String,
    check: Vec<String>,
    limit: String,
}

fn note(tool: &str) -> Option<Note> {
    let line = NOTES
        .lines()
        .find(|l| l.split_once(" | ").is_some_and(|(n, _)| n == tool))?;
    let cell: Vec<&str> = line.split(" | ").map(str::trim).collect();
    let said = |i: usize| cell.get(i).copied().filter(|s| *s != "-").unwrap_or("");
    Some(Note {
        instead: said(1)
            .split("; ")
            .filter_map(|p| p.split_once(": "))
            .map(|(t, why)| (t.to_string(), why.to_string()))
            .collect(),
        needs: said(2).to_string(),
        check: said(3)
            .split(", ")
            .filter(|s| !s.is_empty())
            .map(str::to_string)
            .collect(),
        limit: said(4).to_string(),
    })
}

fn build(t: &Tool, runs: &Value, effects: &Value) -> Value {
    let n = note(t.name).unwrap_or(Note {
        instead: Vec::new(),
        needs: String::new(),
        check: Vec::new(),
        limit: String::new(),
    });
    let seen = &runs[t.name];
    let required: Vec<&str> = t.schema["required"]
        .as_array()
        .into_iter()
        .flatten()
        .filter_map(Value::as_str)
        .collect();
    let args: Map<String, Value> = t.schema["properties"]
        .as_object()
        .into_iter()
        .flatten()
        .map(|(k, v)| {
            let mut one =
                json!({"is": crate::find::one(v), "required": required.contains(&k.as_str())});
            if let Some(d) = v.get("description") {
                one["about"] = d.clone();
            }
            (k.clone(), one)
        })
        .collect();
    let files: Vec<Value> = t
        .paths
        .iter()
        .map(|p| json!({"argument": p.key, "types": p.exts, "writes": p.output}))
        .collect();
    json!({
        "tool": t.name,
        "owner": t.toolset,
        "purpose": t.description,
        "asked_as": crate::find::says(t.name),
        "instead": n.instead.iter().map(|(t, w)| json!({"tool": t, "when": w})).collect::<Vec<_>>(),
        "needs": n.needs,
        "args": args,
        "files": files,
        "changes_scene": effects["scene"] == "yes",
        "writes_files": effects["files"],
        "after_crash": effects["after_crash"],
        "time_limit_s": t.timeout_s,
        "example": seen["example"],
        "gives": seen["gives"],
        "check": n.check,
        "limit": n.limit,
        "tasks": seen["tasks"],
        "suites": seen["suites"],
    })
}

/// Every card, in catalog order.
pub fn all() -> Value {
    let runs: Value = serde_json::from_str(RUNS).unwrap_or_default();
    let effects = crate::session::effects();
    tools::tool_defs()
        .iter()
        .map(|t| {
            let e = effects
                .as_array()
                .and_then(|l| l.iter().find(|e| e["tool"] == t.name));
            build(t, &runs, e.unwrap_or(&Value::Null))
        })
        .collect()
}

pub fn card(name: &str) -> Option<Value> {
    let want = name.trim().to_ascii_lowercase().replace([' ', '-'], "_");
    all()
        .as_array()?
        .iter()
        .find(|c| c["tool"] == want.as_str())
        .cloned()
}

fn joined(list: &Value) -> String {
    let words: Vec<&str> = list
        .as_array()
        .into_iter()
        .flatten()
        .filter_map(Value::as_str)
        .collect();
    words.join(", ")
}

/// A card as an agent reads it.
pub fn text(c: &Value) -> String {
    let s = |k: &str| c[k].as_str().unwrap_or("").to_string();
    let mut out = format!("{} ({} toolset)\n{}\n", s("tool"), s("owner"), s("purpose"));
    let mut line = |label: &str, what: String| {
        if !what.is_empty() {
            out.push_str(&format!("{label}: {what}\n"));
        }
    };
    let instead: Vec<String> = c["instead"]
        .as_array()
        .into_iter()
        .flatten()
        .map(|i| {
            format!(
                "{} ({})",
                i["tool"].as_str().unwrap_or(""),
                i["when"].as_str().unwrap_or("")
            )
        })
        .collect();
    line("Nearby jobs", instead.join("; "));
    line("Needs first", s("needs"));
    let args: Vec<String> = c["args"]
        .as_object()
        .into_iter()
        .flatten()
        .map(|(k, v)| {
            format!(
                "\n  {k}{}: {}{}",
                if v["required"] == true { "*" } else { "" },
                v["is"].as_str().unwrap_or(""),
                v["about"]
                    .as_str()
                    .map_or(String::new(), |a| format!(". {a}"))
            )
        })
        .collect();
    line("Arguments (* means required)", args.concat());
    line(
        "Changes",
        match (c["changes_scene"] == true, c["writes_files"] == true) {
            (false, false) => "nothing in the scene".into(),
            (false, true) => "files only, not the scene".into(),
            (true, false) => "the scene".into(),
            (true, true) => "the scene, and writes files".into(),
        },
    );
    if c["example"].is_object() {
        line("Example that ran", c["example"].to_string());
    }
    line("Replies with", joined(&c["gives"]));
    line("Limits", s("limit"));
    line("Check with", joined(&c["check"]));
    if c["changes_scene"] == true {
        let how = joined(&c["check"]);
        line(
            "If you don't know whether it ran",
            format!(
                "look first{}, then repeat only what is missing",
                if how.is_empty() {
                    String::new()
                } else {
                    format!(" ({how})")
                }
            ),
        );
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn every_tool_has_one_note_and_every_name_in_it_exists() {
        let all: Vec<&str> = tools::tool_defs().iter().map(|t| t.name).collect();
        let lines: Vec<Vec<&str>> = NOTES
            .lines()
            .filter(|l| !l.starts_with('#'))
            .map(|l| l.split(" | ").collect())
            .collect();
        for l in &lines {
            assert_eq!(l.len(), 5, "{l:?}");
            assert!(all.contains(&l[0]), "{} is not a tool", l[0]);
        }
        for t in &all {
            assert_eq!(
                lines.iter().filter(|l| l[0] == *t).count(),
                1,
                "{t} in src/notes.txt"
            );
            let n = note(t).unwrap();
            for name in n.instead.iter().map(|i| &i.0).chain(&n.check) {
                assert!(all.contains(&name.as_str()), "{t} names {name}");
                assert!(name != t, "{t} names itself");
            }
        }
    }

    #[test]
    fn a_card_answers_the_questions_an_agent_has() {
        let c = card("edit keys").unwrap();
        let t = text(&c);
        for part in [
            "animate (new values)",
            "Needs first: keys",
            "do*: move|stretch|copy|delete",
            "Check with: anim_info",
            "Changes: the scene",
        ] {
            assert!(t.contains(part), "{part}\n{t}");
        }
        assert!(card("no_such_tool").is_none());
        for c in all().as_array().unwrap() {
            assert!(text(c).len() < 24_000, "{} is too long", c["tool"]);
        }
    }
}
