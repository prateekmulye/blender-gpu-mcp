//! A small JSON Schema subset validator. Every tool's input schema is checked
//! here before anything reaches Blender, so the schema the client sees is the
//! schema that is enforced.

use serde_json::Value;

/// The one type a value must have. A color may be sent as text, "#ff8800", which
/// repair.rs turns into the list of numbers that everything after it works with.
pub fn kind(schema: &Value) -> &str {
    match &schema["type"] {
        Value::String(t) => t,
        Value::Array(t) if t.len() == 2 && t[0] == "array" && t[1] == "string" => "array",
        _ => "any",
    }
}

pub fn validate(schema: &Value, value: &Value, path: &str) -> Result<(), String> {
    if let Some(choices) = schema.get("anyOf").and_then(Value::as_array) {
        let mut errors = Vec::new();
        for choice in choices {
            match validate(choice, value, path) {
                Ok(()) => break,
                Err(e) => errors.push(e),
            }
        }
        if errors.len() == choices.len() {
            return Err(errors.join(" or "));
        }
    }
    if let Some(options) = schema.get("enum").and_then(Value::as_array) {
        if !options.contains(value) {
            let list: Vec<String> = options.iter().map(|o| o.to_string()).collect();
            return Err(format!("{path} must be one of {}", list.join(", ")));
        }
    }
    let ty = kind(schema);
    match ty {
        "object" => {
            let obj = value
                .as_object()
                .ok_or_else(|| format!("{path} must be an object"))?;
            if let Some(min) = schema.get("minProperties").and_then(Value::as_u64) {
                if (obj.len() as u64) < min {
                    return Err(format!("{path} has too few properties (minimum {min})"));
                }
            }
            let props = schema.get("properties").and_then(Value::as_object);
            if let Some(req) = schema.get("required").and_then(Value::as_array) {
                for r in req.iter().filter_map(Value::as_str) {
                    if !obj.contains_key(r) {
                        return Err(format!("{path}.{r} is required"));
                    }
                }
            }
            for (k, v) in obj {
                match props
                    .and_then(|p| p.get(k))
                    .or_else(|| schema.get("additionalProperties"))
                {
                    Some(Value::Bool(false)) => {
                        let mut said = format!("{path}.{k} is not a known argument");
                        // At the top the caller adds the tool's whole list; further in, this is the only place that knows.
                        if let Some(p) = props.filter(|p| path != "arguments" && !p.is_empty()) {
                            let takes: Vec<&str> = p.keys().map(String::as_str).take(40).collect();
                            said += &format!(". It takes {}", takes.join(", "));
                        }
                        return Err(said);
                    }
                    Some(sub) => validate(sub, v, &format!("{path}.{k}"))?,
                    None => {}
                }
            }
        }
        "string" => {
            let s = value
                .as_str()
                .ok_or_else(|| format!("{path} must be a string"))?;
            let n = s.chars().count() as u64;
            if let Some(min) = schema.get("minLength").and_then(Value::as_u64) {
                if n < min {
                    return Err(format!("{path} must be at least {min} characters"));
                }
            }
            if let Some(max) = schema.get("maxLength").and_then(Value::as_u64) {
                if n > max {
                    return Err(format!("{path} must be at most {max} characters"));
                }
            }
            if s.contains('\0') {
                return Err(format!("{path} contains a NUL character"));
            }
        }
        "number" | "integer" => {
            let n = value
                .as_f64()
                .ok_or_else(|| format!("{path} must be a number"))?;
            if ty == "integer" && !(value.is_i64() || value.is_u64()) {
                return Err(format!("{path} must be a whole number"));
            }
            if !n.is_finite() {
                return Err(format!("{path} must be finite"));
            }
            if let Some(min) = schema.get("minimum").and_then(Value::as_f64) {
                if n < min {
                    return Err(format!("{path} must be at least {min}"));
                }
            }
            if let Some(max) = schema.get("maximum").and_then(Value::as_f64) {
                if n > max {
                    return Err(format!("{path} must be at most {max}"));
                }
            }
        }
        "boolean" => {
            if !value.is_boolean() {
                return Err(format!("{path} must be true or false"));
            }
        }
        "array" => {
            let arr = value
                .as_array()
                .ok_or_else(|| format!("{path} must be a list"))?;
            let n = arr.len() as u64;
            if let Some(min) = schema.get("minItems").and_then(Value::as_u64) {
                if n < min {
                    return Err(format!("{path} needs at least {min} items"));
                }
            }
            if let Some(max) = schema.get("maxItems").and_then(Value::as_u64) {
                if n > max {
                    return Err(format!("{path} allows at most {max} items"));
                }
            }
            if let Some(items) = schema.get("items") {
                for (i, v) in arr.iter().enumerate() {
                    validate(items, v, &format!("{path}[{i}]"))?;
                }
            }
            if schema.get("uniqueItems") == Some(&Value::Bool(true)) {
                // ponytail: at most 20 pass names. Use a set for larger unique lists.
                for (i, v) in arr.iter().enumerate() {
                    if arr[..i].contains(v) {
                        return Err(format!("{path}[{i}] duplicates an earlier item"));
                    }
                }
            }
        }
        _ => {}
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn tool_schema(name: &str) -> Value {
        crate::tools::all_tools()
            .into_iter()
            .find(|t| t.name == name)
            .unwrap()
            .schema
    }

    fn rejects(result: Result<(), String>, path: &str) {
        let err = result.expect_err(path);
        assert!(err.contains(path), "{err}");
    }

    #[test]
    fn camera_and_compositor_check_nested_alternatives() {
        let camera = tool_schema("camera_lens");
        for dof in [
            json!(false),
            json!({}),
            json!({"fstop":2.8}),
            json!({"distance":0,"fstop":0.1}),
            json!({"focus_object":"Crate","fstop":128}),
        ] {
            validate(&camera, &json!({"dof":dof}), "args").unwrap();
        }
        for (dof, path) in [
            (json!(true), "args.dof"),
            (json!("off"), "args.dof"),
            (json!({"fstop":"fast"}), "args.dof.fstop"),
            (json!({"fstop":0}), "args.dof.fstop"),
            (json!({"distance":100001}), "args.dof.distance"),
            (json!({"focus_object":false}), "args.dof.focus_object"),
            (json!({"f_stop":2.8}), "args.dof.f_stop"),
        ] {
            rejects(validate(&camera, &json!({"dof":dof}), "args"), path);
        }
        let compositor = tool_schema("compositor");
        let check = |src: Value| validate(&compositor, &json!({"effects":[],"source":src}), "args");
        check(json!("render")).unwrap();
        check(json!({"clip":"Shot"})).unwrap();
        for (src, path) in [
            (json!("other"), "args.source"),
            (json!({}), "args.source.clip"),
            (json!({"clip":""}), "args.source.clip"),
            (json!({"clip":1}), "args.source.clip"),
            (json!({"clip":"Shot","extra":0}), "args.source.extra"),
        ] {
            rejects(check(src), path);
        }
    }

    #[test]
    fn settings_and_goal_check_boolean_and_numeric_alternatives() {
        let settings = tool_schema("render_settings");
        for args in [
            json!({"motion_blur":true,"simplify":false}),
            json!({"motion_blur":false,"simplify":true}),
            json!({"motion_blur":0.01,"simplify":0}),
            json!({"motion_blur":2,"simplify":6}),
        ] {
            validate(&settings, &args, "args").unwrap();
        }
        for args in [
            json!({"motion_blur":"false"}),
            json!({"motion_blur":0}),
            json!({"motion_blur":2.1}),
            json!({"simplify":-1}),
            json!({"simplify":0.5}),
            json!({"simplify":7}),
        ] {
            assert!(validate(&settings, &args, "args").is_err(), "{args}");
        }
        let soft = tool_schema("soft_body");
        let check = |goal: Value| validate(&soft, &json!({"object":"Cube","goal":goal}), "args");
        for goal in [json!(false), json!(0), json!(0.5), json!(1)] {
            check(goal).unwrap();
        }
        for goal in [json!(true), json!(-0.1), json!(1.1), json!("0")] {
            rejects(check(goal), "args.goal");
        }
    }

    #[test]
    fn render_passes_must_be_unique() {
        let passes = tool_schema("render_passes");
        let check = |p: Value| validate(&passes, &json!({"output":"a.exr","passes":p}), "args");
        check(json!(["z", "normal"])).unwrap();
        rejects(check(json!(["z", "normal", "z"])), "args.passes[2]");
    }

    #[test]
    fn pose_keys_validate_each_named_bone() {
        let pose = tool_schema("pose_keys");
        let args = |bones: Value| json!({"armature":"Rig","keys":[{"frame":1,"bones":bones}]});
        let check = |bones| validate(&pose, &args(bones), "args");
        check(json!({"Hand":{"rotation_deg":[-36000,0,36000],"scale":[1,1,1000]}})).unwrap();
        rejects(check(json!({})), "args.keys[0].bones");
        rejects(check(json!({"Hand":{}})), "args.keys[0].bones.Hand");
        for (hand, path) in [
            (json!({"rotation_deg":[0,0,"bad"]}), "rotation_deg[2]"),
            (json!({"rotation_deg":[-36001,0,0]}), "rotation_deg[0]"),
            (json!({"scale":[1,1,1001]}), "scale[2]"),
            (json!({"typo":[0,0,0]}), "typo"),
        ] {
            rejects(
                check(json!({"Hand":hand})),
                &format!("args.keys[0].bones.Hand.{path}"),
            );
        }
    }

    #[test]
    fn checks_bounds_types_and_unknown_keys() {
        let s = json!({"type":"object","additionalProperties":false,"required":["a"],
            "properties":{"a":{"type":"integer","minimum":1,"maximum":3},
                          "b":{"type":"array","maxItems":2,"items":{"type":"number"}},
                          "c":{"type":"string","enum":["x","y"]}}});
        assert!(validate(&s, &json!({"a":2,"b":[1.5],"c":"x"}), "args").is_ok());
        assert!(validate(&s, &json!({"a":4}), "args").is_err());
        assert!(validate(&s, &json!({"a":1.5}), "args").is_err());
        assert!(validate(&s, &json!({}), "args").is_err());
        assert!(validate(&s, &json!({"a":1,"z":1}), "args").is_err());
        assert!(validate(&s, &json!({"a":1,"b":[1,2,3]}), "args").is_err());
        assert!(validate(&s, &json!({"a":1,"c":"q"}), "args").is_err());
    }

    #[test]
    fn a_road_starts_at_a_place_or_at_something_with_a_name() {
        let tools = crate::tools_editable::tools();
        let apply = &tools
            .iter()
            .find(|t| t.name == "world_apply")
            .unwrap()
            .schema;
        let check = |from: Value| {
            let args =
                json!({"world":"Vale","change":{"routes":[{"id":"road","from":from,"to":[1,2]}]}});
            validate(apply, &args, "args")
        };
        check(json!("house")).unwrap();
        check(json!([3, 4])).unwrap();
        assert!(check(json!([3])).is_err());
        assert!(check(json!("")).is_err());
    }
}
