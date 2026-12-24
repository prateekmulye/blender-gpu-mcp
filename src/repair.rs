//! Fixes the harmless slips models make in arguments ("2" for 2, a JSON list
//! sent as text, `position` for `location`), and explains the rest.
//!
//! Rules: only arguments the schema refuses are touched, a fix must keep the
//! meaning, the result must pass the same schema, and every fix is reported.
//! Anything that needs a guess (degrees or radians, a missing size) is an
//! error with the closest names instead.

use serde_json::{json, Map, Value};

use crate::schema::validate;

/// Same meaning, different word. Used only when the tool has the second name
/// and the caller did not also send it.
const ALIASES: &[(&str, &str)] = &[
    ("arguments", "args"),
    ("color", "base_color"),
    ("colour", "base_color"),
    ("colour", "color"),
    ("file", "output"),
    ("filename", "output"),
    ("file_path", "path"),
    ("filepath", "output"),
    ("filepath", "path"),
    ("focal_length", "lens_mm"),
    ("frame_rate", "fps"),
    ("look_at", "target"),
    ("name", "object"),
    ("name", "objects"),
    ("name", "tool"),
    ("names", "objects"),
    ("object", "name"),
    ("object", "objects"),
    ("object_name", "name"),
    ("object_name", "object"),
    ("output_path", "output"),
    ("objects", "names"),
    ("parameters", "args"),
    ("params", "args"),
    ("path", "output"),
    ("pos", "location"),
    ("position", "location"),
    ("primitive", "kind"),
    ("primitive_type", "kind"),
    ("res_x", "width"),
    ("res_y", "height"),
    ("rotation_degrees", "rotation_deg"),
    ("shape", "kind"),
    ("tool_name", "tool"),
    ("translation", "location"),
    ("type", "kind"),
    ("type", "tool"),
];

/// The same choice by an everyday name.
const CHOICES: &[(&str, &str)] = &[
    ("ball", "uv_sphere"),
    ("box", "cube"),
    ("sphere", "uv_sphere"),
];

/// `rotationDeg`, `Rotation-Deg` -> `rotation_deg`.
fn snake(s: &str) -> String {
    let mut out = String::new();
    let mut lower = false;
    for c in s.trim().chars() {
        if c.is_ascii_uppercase() {
            if lower {
                out.push('_');
            }
            out.push(c.to_ascii_lowercase());
            lower = false;
        } else {
            out.push(if matches!(c, ' ' | '-') { '_' } else { c });
            lower = c.is_ascii_lowercase() || c.is_ascii_digit();
        }
    }
    out
}

fn distance(a: &str, b: &str) -> usize {
    let b: Vec<char> = b.chars().collect();
    let mut row: Vec<usize> = (0..=b.len()).collect();
    for (i, ca) in a.chars().enumerate() {
        let mut prev = row[0];
        row[0] = i + 1;
        for (j, cb) in b.iter().enumerate() {
            let cost = (prev + usize::from(ca != *cb)).min(row[j].min(row[j + 1]) + 1);
            prev = row[j + 1];
            row[j + 1] = cost;
        }
    }
    row[b.len()]
}

/// Known names close to an unknown one: small typos, or one inside the other.
pub fn closest<'a>(word: &str, known: impl Iterator<Item = &'a str>) -> Vec<&'a str> {
    let word = snake(word);
    let mut near: Vec<(usize, &str)> = known
        .filter_map(|k| {
            let d = distance(&word, k);
            let inside = word.len() > 2 && (k.contains(&word) || word.contains(k)) && k.len() > 2;
            (d <= 1 + word.len() / 5 || inside).then_some((d, k))
        })
        .collect();
    near.sort();
    near.into_iter().map(|(_, k)| k).take(3).collect()
}

fn is_color(schema: &Value) -> bool {
    let item = &schema["items"];
    let n = schema["minItems"].as_u64();
    schema["maxItems"].as_u64() == n
        && matches!(n, Some(3 | 4))
        && item["minimum"].as_f64() == Some(0.0)
        && item["maximum"].as_f64() == Some(1.0)
}

/// `#ff8800` (sRGB, as designers write it) to the linear values Blender uses.
fn hex_color(s: &str, len: usize) -> Option<Value> {
    let h = s.trim().strip_prefix('#')?;
    if !h.is_ascii() || !matches!(h.len(), 6 | 8) {
        return None;
    }
    let mut out = Vec::new();
    for i in 0..h.len() / 2 {
        let c = f64::from(u8::from_str_radix(&h[2 * i..2 * i + 2], 16).ok()?) / 255.0;
        let linear = if i == 3 {
            c
        } else if c <= 0.04045 {
            c / 12.92
        } else {
            ((c + 0.055) / 1.055).powf(2.4)
        };
        out.push(json!((linear * 1e5).round() / 1e5));
    }
    if out.len() == 3 && len == 4 {
        out.push(json!(1.0));
    }
    (out.len() == len).then_some(Value::Array(out))
}

fn fix(schema: &Value, value: Value, path: &str, notes: &mut Vec<String>) -> Value {
    if validate(schema, &value, path).is_ok() {
        return value;
    }
    if let Some(choices) = schema.get("anyOf").and_then(Value::as_array) {
        for choice in choices {
            let mut tried = Vec::new();
            let v = fix(choice, value.clone(), path, &mut tried);
            if validate(schema, &v, path).is_ok() {
                notes.extend(tried);
                return v;
            }
        }
        return value;
    }
    // A choice written another way: "UV Sphere" for "uv_sphere".
    if let (Some(options), Some(s)) = (schema.get("enum").and_then(Value::as_array), value.as_str())
    {
        let plain = snake(s);
        let other = CHOICES.iter().find(|(from, _)| *from == plain);
        let same: Vec<&Value> = options
            .iter()
            .filter(|o| {
                o.as_str()
                    .is_some_and(|o| snake(o) == plain || other.is_some_and(|(_, to)| *to == o))
            })
            .collect();
        if let [one] = same[..] {
            notes.push(format!("{path}: {one}"));
            return one.clone();
        }
    }
    let ty = crate::schema::kind(schema);
    // Lists, objects, numbers and booleans sent as text.
    if let Some(s) = value.as_str().filter(|_| ty != "string") {
        if ty == "array" && is_color(schema) {
            if let Some(c) = hex_color(s, schema["minItems"].as_u64().unwrap_or(0) as usize) {
                if schema["type"] == "array" {
                    notes.push(format!("{path}: {s} is {c} in linear colour"));
                } // else its description offers text, and nothing was corrected
                return c;
            }
        }
        let parsed = serde_json::from_str::<Value>(&s.trim().to_ascii_lowercase())
            .ok()
            .filter(|v| v.is_number() || v.is_boolean())
            .or_else(|| serde_json::from_str::<Value>(s).ok())
            .filter(|v| match ty {
                "number" | "integer" => v.is_number(),
                "boolean" => v.is_boolean(),
                "array" => v.is_array(),
                "object" => v.is_object(),
                _ => false,
            });
        if let Some(v) = parsed {
            notes.push(format!("{path}: sent as text"));
            return fix(schema, v, path, notes);
        }
    }
    match (ty, value) {
        ("integer", Value::Number(n)) => {
            let f = n.as_f64().unwrap_or(0.5);
            if n.is_f64() && f.fract() == 0.0 && f.abs() < 1e15 {
                return json!(f as i64); // 24.0 is 24; not worth a note
            }
            Value::Number(n)
        }
        ("array", Value::Array(list)) => {
            let mut list: Vec<Value> = match schema.get("items") {
                Some(item) => list
                    .into_iter()
                    .enumerate()
                    .map(|(i, v)| fix(item, v, &format!("{path}[{i}]"), notes))
                    .collect(),
                None => list,
            };
            if is_color(schema) && list.len() == 3 && schema["minItems"] == 4 {
                list.push(json!(1.0));
                notes.push(format!("{path}: added alpha 1"));
            }
            Value::Array(list)
        }
        ("array", Value::Object(o)) => {
            let keys: &[&str] = if is_color(schema) {
                &["r", "g", "b", "a"]
            } else {
                &["x", "y", "z"]
            };
            let n = schema["minItems"].as_u64().unwrap_or(0) as usize;
            let list: Vec<Value> = keys
                .iter()
                .filter_map(|k| o.get(*k).or_else(|| o.get(&k.to_uppercase())))
                .cloned()
                .collect();
            if o.len() == list.len() && list.len() >= 3 && schema["maxItems"] == json!(n) {
                notes.push(format!("{path}: a list, not named axes"));
                return fix(schema, Value::Array(list), path, notes);
            }
            Value::Object(o)
        }
        ("array", Value::String(s)) if schema["items"]["type"] == "string" => {
            notes.push(format!("{path}: one item, sent as a list"));
            json!([s])
        }
        ("array", Value::Number(n))
            if path.ends_with(".scale") && schema["minItems"] == 3 && schema["maxItems"] == 3 =>
        {
            notes.push(format!("{path}: same on every axis"));
            json!([n, n, n])
        }
        ("object", Value::Object(o)) => fix_object(schema, o, path, notes),
        (_, v) => v,
    }
}

fn fix_object(
    schema: &Value,
    given: Map<String, Value>,
    path: &str,
    notes: &mut Vec<String>,
) -> Value {
    let empty = Map::new();
    let props = schema
        .get("properties")
        .and_then(Value::as_object)
        .unwrap_or(&empty);
    let closed = schema.get("additionalProperties") == Some(&Value::Bool(false));
    let mut out = Map::new();
    for (k, v) in &given {
        let mut key = k.clone();
        if closed && !props.contains_key(k) {
            let plain = snake(k);
            let free = |n: &str| props.contains_key(n) && !given.contains_key(n);
            let name = if free(&plain) {
                Some(plain)
            } else {
                ALIASES
                    .iter()
                    .find(|(from, to)| *from == plain && free(to))
                    .map(|(_, to)| to.to_string())
            };
            if let Some(name) = name.filter(|n| !out.contains_key(n)) {
                notes.push(format!("{path}.{k}: named {name}"));
                key = name;
            }
        }
        let sub = props
            .get(&key)
            .or_else(|| schema.get("additionalProperties"))
            .filter(|s| s.is_object());
        // null means "not set" for an optional argument.
        let required = schema["required"]
            .as_array()
            .is_some_and(|r| r.iter().any(|r| r == key.as_str()));
        if v.is_null() && sub.is_some() && !required {
            continue;
        }
        let v = match sub {
            Some(s) => fix(s, v.clone(), &format!("{path}.{key}"), notes),
            None => v.clone(),
        };
        out.insert(key, v);
    }
    Value::Object(out)
}

/// Every top-level problem, not only the first.
fn problems(schema: &Value, args: &Value) -> String {
    let (Some(props), Some(given)) = (schema["properties"].as_object(), args.as_object()) else {
        return String::new();
    };
    let required = schema["required"].as_array().into_iter().flatten();
    let missing = required
        .filter_map(Value::as_str)
        .filter(|r| !given.contains_key(*r))
        .map(|r| format!("arguments.{r} is required"));
    let wrong = given.iter().filter_map(|(k, v)| match props.get(k) {
        Some(sub) => validate(sub, v, &format!("arguments.{k}")).err(),
        None => (schema["additionalProperties"] == Value::Bool(false))
            .then(|| format!("arguments.{k} is not a known argument")),
    });
    let all: Vec<String> = missing.chain(wrong).take(8).collect();
    all.join("\n")
}

/// `{"transform": {...}}` as a batch step says the same as `{"tool": "transform", "args": {...}}`,
/// and so does `{"action": "transform", ...}`.
fn named_steps(mut args: Value, notes: &mut Vec<String>) -> Value {
    for (i, step) in args["steps"]
        .as_array_mut()
        .into_iter()
        .flatten()
        .enumerate()
    {
        let acts = step["action"].as_str().unwrap_or("").to_string();
        if step["tool"].is_null() && crate::tools::all_tools().iter().any(|t| t.name == acts) {
            if let Some(o) = step.as_object_mut() {
                o.remove("action");
                let inner = match o.get("args").or(o.get("arguments")).or(o.get("params")) {
                    Some(inner) if o.len() == 1 => inner.clone(),
                    _ => Value::Object(std::mem::take(o)),
                };
                notes.push(format!(
                    "steps[{i}]: the tool goes in tool, the rest in args"
                ));
                *step = json!({"tool": acts, "args": inner});
            }
            continue;
        }
        let Some((name, inner)) = step
            .as_object()
            .filter(|o| o.len() == 1)
            .and_then(|o| o.iter().next())
        else {
            continue;
        };
        if inner.is_object() && crate::tools::all_tools().iter().any(|t| t.name == name) {
            notes.push(format!(
                "steps[{i}]: the tool goes in tool, the rest in args"
            ));
            *step = json!({"tool": name, "args": inner});
        }
    }
    args
}

/// Arguments that pass the schema, with what was changed, or an error that
/// says how to call the tool.
pub fn repair(tool: &str, schema: &Value, args: Value) -> Result<(Value, Vec<String>), String> {
    let Err(first) = validate(schema, &args, "arguments") else {
        return Ok((args, vec![]));
    };
    let mut notes = Vec::new();
    let args = if tool == "batch" {
        named_steps(args, &mut notes)
    } else {
        args
    };
    let fixed = fix(schema, args, "arguments", &mut notes);
    if validate(schema, &fixed, "arguments").is_ok() {
        return Ok((fixed, notes));
    }
    // Report everything still wrong after the easy fixes, so one retry is enough.
    let mut text = problems(schema, &fixed);
    if text.is_empty() {
        text = first;
    }
    if let (Some(props), Some(given)) = (schema["properties"].as_object(), fixed.as_object()) {
        for k in given.keys().filter(|k| !props.contains_key(*k)) {
            let near = closest(k, props.keys().map(String::as_str));
            if !near.is_empty() {
                text.push_str(&format!("\n{k}: did you mean {}?", near.join(" or ")));
            }
        }
    }
    text.push_str(&format!(
        "\n{tool} takes: {}",
        crate::find::signature(schema)
    ));
    if tool == "batch" {
        text.push_str(
            "\nfor example: {\"steps\":[{\"tool\":\"transform\",\"args\":{\"name\":\"Cube\",\"move_by\":[0,0,1]}}]}",
        );
    }
    Err(text)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn schema(tool: &str) -> Value {
        crate::tools::all_tools()
            .into_iter()
            .find(|t| t.name == tool)
            .unwrap()
            .schema
    }
    fn good(tool: &str, args: Value) -> Value {
        let (v, notes) = repair(tool, &schema(tool), args).unwrap();
        assert!(!notes.is_empty(), "{tool}: silent change to {v}");
        v
    }
    fn bad(tool: &str, args: Value) -> String {
        repair(tool, &schema(tool), args).unwrap_err()
    }

    #[test]
    fn valid_arguments_are_never_touched() {
        for (tool, args) in [
            (
                "add_primitive",
                json!({"kind":"cube","name":"[1,2]","size":2}),
            ),
            ("transform", json!({"name":"5","location":[0,0,1.0]})),
        ] {
            let (v, notes) = repair(tool, &schema(tool), args.clone()).unwrap();
            assert_eq!((v, notes.len()), (args, 0));
        }
    }

    #[test]
    fn common_slips_are_fixed_and_reported() {
        assert_eq!(
            good(
                "add_primitive",
                json!({"type":"UV Sphere","name":"Ball","size":"1.5","location":"[0, 0, 1]","segments":null})
            ),
            json!({"kind":"uv_sphere","name":"Ball","size":1.5,"location":[0,0,1]})
        );
        assert_eq!(
            good(
                "transform",
                json!({"object":"Ball","position":{"x":1,"y":2,"z":3},"scale":2,"apply":"True"})
            ),
            json!({"name":"Ball","location":[1,2,3],"scale":[2,2,2],"apply":true})
        );
        assert_eq!(
            good("set_material", json!({"name":"Ball","baseColor":[1,0,0]})),
            json!({"name":"Ball","base_color":[1,0,0,1.0]})
        );
        assert_eq!(
            good("set_material", json!({"name":"Ball","color":"#ff0000"})),
            json!({"name":"Ball","base_color":[1.0,0.0,0.0,1.0]})
        );
        assert_eq!(
            good(
                "batch",
                json!({"steps":[{"name":"list_objects","arguments":{}}]})
            ),
            json!({"steps":[{"tool":"list_objects","args":{}}]})
        );
        let agent = json!({"steps":[{"type":"keyframe","params":{"name":"A","frame":5}}]});
        assert_eq!(
            good("batch", agent),
            json!({"steps":[{"tool":"keyframe","args":{"name":"A","frame":5}}]})
        );
        let short = json!({"steps":[{"keyframe":{"name":"A","frame":5}}]});
        assert_eq!(
            good("batch", short),
            json!({"steps":[{"tool":"keyframe","args":{"name":"A","frame":5}}]})
        );
        for step in [
            json!({"action":"keyframe","name":"A","frame":5}),
            json!({"action":"keyframe","params":{"name":"A","frame":5}}),
        ] {
            assert_eq!(
                good("batch", json!({"steps":[step]})),
                json!({"steps":[{"tool":"keyframe","args":{"name":"A","frame":5}}]})
            );
        }
        bad("batch", json!({"steps":[{"no_such_tool":{"a":1}}]}));
        let said = bad("batch", json!({"steps":[{"name":"A","move_by":[0,0,0.1]}]}));
        assert!(said.contains("{\"tool\":\"transform\",\"args\""), "{said}");
        let whole = repair("set_timeline", &schema("set_timeline"), json!({"fps":24.0})).unwrap();
        assert_eq!(whole.0, json!({"fps":24}));
    }

    #[test]
    fn one_reply_names_every_problem() {
        let e = bad(
            "add_primitive",
            json!({"kind":"dodecahedron","size":"wide","depth":1}),
        );
        for part in [
            "arguments.name is required",
            "arguments.kind must be one of",
            "arguments.size must be a number",
            "arguments.depth is not a known argument",
        ] {
            assert!(e.contains(part), "{part} missing from {e}");
        }
        let v = good("collision", json!({"object":"Floor"}));
        assert_eq!(v["objects"], json!(["Floor"]));
        let v = good("add_primitive", json!({"kind":"box","name":"A"}));
        assert_eq!(v["kind"], "cube");
    }

    #[test]
    fn guesses_are_refused_with_directions() {
        // Radians or degrees? Say so instead of choosing.
        let e = bad("transform", json!({"name":"A","rotation":[0,0,1.57]}));
        assert!(e.contains("rotation_deg") && e.contains("takes:"), "{e}");
        let e = bad("add_primitive", json!({"kind":"pyramid","name":"A"}));
        assert!(e.contains("must be one of") && e.contains("cone"), "{e}");
        let e = bad("add_primitive", json!({"kind":"cube","name":"A","size":-1}));
        assert!(e.contains("at least"), "{e}");
        let e = bad("set_timeline", json!({"fps":23.976}));
        assert!(e.contains("whole number"), "{e}");
        // Both names sent: which one wins is a guess.
        assert!(repair(
            "transform",
            &schema("transform"),
            json!({"name":"A","location":[0,0,0],"position":[1,1,1]})
        )
        .is_err());
        let e = bad("add_primitive", json!({"kind":"cube"}));
        assert!(e.contains("arguments.name is required"), "{e}");
    }

    #[test]
    fn repaired_arguments_always_pass_the_schema() {
        // Throw odd values at every argument of every tool.
        let odd = [
            json!(null),
            json!("true"),
            json!("3"),
            json!("[1,2,3]"),
            json!("{}"),
            json!(1.0),
            json!(-7),
            json!([1, 2, 3]),
            json!(["a"]),
            json!({"x":1,"y":2,"z":3}),
            json!("#0f0f0f"),
            json!("Some Name"),
            json!([[]]),
            json!(true),
        ];
        let mut fixed = 0;
        for t in crate::tools::all_tools() {
            for key in t.schema["properties"].as_object().unwrap().keys() {
                for v in &odd {
                    if let Ok((out, notes)) = repair(t.name, &t.schema, json!({key.as_str(): v})) {
                        validate(&t.schema, &out, "arguments").unwrap();
                        fixed += usize::from(!notes.is_empty());
                    }
                }
            }
        }
        assert!(fixed > 50, "{fixed}");
    }
}
