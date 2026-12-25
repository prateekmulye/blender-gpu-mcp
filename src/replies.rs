//! What each tool's answer looks like, for programs that read `structuredContent`.
//!
//! replies.json is made by `scripts/catalog.py replies` from the answers of recorded
//! test runs, never by hand: the fields of each tool, their types, and which of them
//! were in every answer. With `--structured` the list of tools carries it as
//! `outputSchema`; the default list does not, because every model would pay for it.
//!
//! MCP clients may throw an answer away that breaks its schema. So a value of a
//! type nobody has seen yet is taken out of `structuredContent` and sent beside it
//! under `_meta`. The text of the answer always has everything.

use std::sync::OnceLock;

use serde_json::{json, Map, Value};

const REPLIES: &str = include_str!("replies.json");
/// Where a value goes that the schema does not allow.
pub const UNEXPECTED: &str = "blender-gpu-mcp/unexpected";
/// Items of a list that are looked at when an answer is recorded.
const LOOK: usize = 200;

fn all() -> &'static Value {
    static ALL: OnceLock<Value> = OnceLock::new();
    ALL.get_or_init(|| serde_json::from_str(REPLIES).unwrap_or_default())
}

/// The fields of a tool's answer and those that were always there.
pub fn of(tool: &str) -> &'static Value {
    &all()[tool]
}

pub fn schema(tool: &str) -> Value {
    let fields = &of(tool)["fields"];
    if fields.is_null() {
        json!({"type": "object"})
    } else {
        json!({"type": "object", "properties": fields})
    }
}

/// An answer as `structuredContent` sends it: always an object.
pub fn whole(v: Value) -> Value {
    if v.is_object() {
        v
    } else {
        json!({ "result": v })
    }
}

fn kind(v: &Value) -> &'static str {
    match v {
        Value::Null => "null",
        Value::Bool(_) => "boolean",
        Value::Number(_) => "number",
        Value::String(_) => "string",
        Value::Array(_) => "array",
        Value::Object(_) => "object",
    }
}

/// The type of a value, and of what is in it, as a JSON schema.
pub fn shape(v: &Value, depth: u32) -> Value {
    let mut out = json!({"type": kind(v)});
    if depth > 0 {
        if let Some(o) = v.as_object() {
            let fields: Map<String, Value> = o
                .iter()
                .map(|(k, v)| (k.clone(), shape(v, depth - 1)))
                .collect();
            out["properties"] = Value::Object(fields);
        } else if let Some(a) = v.as_array() {
            let mut kinds: Vec<Value> = Vec::new();
            for one in a.iter().take(LOOK).map(|v| shape(v, depth - 1)) {
                if !kinds.contains(&one) {
                    kinds.push(one);
                }
            }
            out["items"] = Value::Array(kinds);
        }
    }
    out
}

/// Does a value fit a schema from replies.json? They only use these four words.
pub fn fits(v: &Value, schema: &Value) -> bool {
    let typed = match &schema["type"] {
        Value::String(t) => t == kind(v),
        Value::Array(any) => any.iter().any(|t| t == kind(v)),
        _ => true,
    };
    typed
        && v.as_object().is_none_or(|o| {
            o.iter()
                .all(|(k, v)| schema["properties"].get(k).is_none_or(|s| fits(v, s)))
        })
        && v.as_array()
            .is_none_or(|a| a.iter().all(|v| fits(v, &schema["items"])))
}

/// Take out what the schema does not allow. Returns it, or null.
pub fn split(tool: &str, answer: &mut Value) -> Value {
    let fields = &of(tool)["fields"];
    let mut odd = Map::new();
    if let Some(o) = answer.as_object_mut() {
        let bad: Vec<String> = o
            .iter()
            .filter(|(k, v)| fields.get(*k).is_some_and(|s| !fits(v, s)))
            .map(|(k, _)| k.clone())
            .collect();
        for k in bad {
            let v = o.remove(&k).unwrap();
            odd.insert(k, v);
        }
    }
    if odd.is_empty() {
        Value::Null
    } else {
        Value::Object(odd)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_value_fits_only_its_own_type() {
        let s = json!({"type": "object", "properties": {
            "n": {"type": ["number", "null"]}, "l": {"type": "array", "items": {"type": "string"}}}});
        assert!(fits(&json!({"n": 1.5, "l": ["a"], "new": true}), &s));
        assert!(fits(&json!({"n": null, "l": []}), &s));
        assert!(!fits(&json!({"n": "1"}), &s));
        assert!(!fits(&json!({"l": ["a", 2]}), &s));
        assert!(!fits(&json!([]), &s));
    }

    /// "Base Color" or "Stone" come from one scene. A schema for them would refuse the same field of the next scene.
    #[test]
    fn no_schema_names_things_of_a_scene() {
        fn look(s: &Value, at: &str, odd: &mut Vec<String>) {
            for (k, v) in s["properties"].as_object().into_iter().flatten() {
                if !k.starts_with(|c: char| c.is_ascii_lowercase())
                    || !k
                        .chars()
                        .all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || c == '_')
                {
                    odd.push(format!("{at}.{k}"));
                }
                look(v, &format!("{at}.{k}"), odd);
            }
            if s["items"].is_object() {
                look(&s["items"], at, odd);
            }
        }
        let mut odd = Vec::new();
        for (tool, r) in all().as_object().unwrap() {
            for (k, s) in r["fields"].as_object().unwrap() {
                look(s, &format!("{tool}.{k}"), &mut odd);
            }
        }
        assert!(odd.is_empty(), "{odd:?}");
    }

    #[test]
    fn every_tool_has_a_schema_and_only_real_tools_do() {
        let names: Vec<&str> = crate::tools::tool_defs().iter().map(|t| t.name).collect();
        for (tool, r) in all().as_object().unwrap() {
            assert!(names.contains(&tool.as_str()), "{tool} is no tool");
            for k in r["always"].as_array().unwrap() {
                assert!(r["fields"].get(k.as_str().unwrap()).is_some(), "{tool} {k}");
            }
        }
        for t in names {
            assert_eq!(schema(t)["type"], "object", "{t}");
        }
    }
}
