//! A small JSON Schema subset validator. Every tool's input schema is checked
//! here before anything reaches Blender, so the schema the client sees is the
//! schema that is enforced.

use serde_json::Value;

pub fn validate(schema: &Value, value: &Value, path: &str) -> Result<(), String> {
    if let Some(options) = schema.get("enum").and_then(Value::as_array) {
        if !options.contains(value) {
            let list: Vec<String> = options.iter().map(|o| o.to_string()).collect();
            return Err(format!("{path} must be one of {}", list.join(", ")));
        }
    }
    let ty = schema.get("type").and_then(Value::as_str).unwrap_or("any");
    match ty {
        "object" => {
            let obj = value
                .as_object()
                .ok_or_else(|| format!("{path} must be an object"))?;
            let props = schema.get("properties").and_then(Value::as_object);
            if let Some(req) = schema.get("required").and_then(Value::as_array) {
                for r in req.iter().filter_map(Value::as_str) {
                    if !obj.contains_key(r) {
                        return Err(format!("{path}.{r} is required"));
                    }
                }
            }
            for (k, v) in obj {
                match props.and_then(|p| p.get(k)) {
                    Some(sub) => validate(sub, v, &format!("{path}.{k}"))?,
                    None => {
                        if schema.get("additionalProperties") == Some(&Value::Bool(false)) {
                            return Err(format!("{path}.{k} is not a known argument"));
                        }
                    }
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
        }
        _ => {}
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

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
}
