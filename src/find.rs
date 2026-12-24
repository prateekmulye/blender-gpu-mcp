//! Plain-language search over every tool and guide page, so a model with a
//! small context can start from a sentence instead of 100 schemas. A BM25-style
//! score over names, descriptions and arguments, plus says.txt: the words
//! artists use for things the tools call something else.

use std::collections::{HashMap, HashSet};

use serde_json::{json, Value};

use crate::guide::{first_sentence, Page};
use crate::tools::{all_tools, obj, Outcome, Session, Tool};

/// What artists say for each tool: `name: words`.
const SAYS: &str = include_str!("says.txt");

/// The same thing in other words, for any tool.
const SAME: &[(&str, &str)] = &[
    ("colour", "color"),
    ("creature", "character"),
    ("erase", "delete"),
    ("film", "video"),
    ("movie", "video"),
    ("photo", "image"),
    ("picture", "image"),
    ("remove", "delete"),
    ("sound", "audio"),
];

pub fn says(tool: &str) -> &'static str {
    SAYS.lines()
        .filter_map(|l| l.split_once(": "))
        .find(|(name, _)| *name == tool)
        .map_or("", |(_, words)| words)
}

const STOP: &[&str] = &[
    "a", "an", "and", "are", "as", "at", "be", "by", "can", "do", "does", "for", "from", "get",
    "give", "has", "how", "i", "in", "into", "is", "it", "its", "like", "look", "looks", "make",
    "me", "my", "need", "of", "on", "one", "or", "out", "please", "so", "some", "that", "the",
    "them", "then", "these", "they", "this", "to", "up", "use", "using", "want", "was", "what",
    "when", "with", "you", "your",
];

/// Light stemming: enough to match "waves" with "wave" and "tracking" with "track".
fn stem(w: &str) -> String {
    let mut s = w.to_string();
    for end in ["ing", "ed", "es", "s"] {
        if s.len() > end.len() + 2 && s.ends_with(end) && !s.ends_with("ss") {
            s.truncate(s.len() - end.len());
            let b = s.as_bytes();
            if end.len() > 1 && b.len() > 3 && b[b.len() - 1] == b[b.len() - 2] {
                s.pop();
            }
            break;
        }
    }
    if s.len() > 3 && s.ends_with('e') {
        s.pop();
    }
    s
}

/// Common words are left out, unless there is nothing else: look_at is a tool.
fn words(text: &str) -> Vec<String> {
    let mut all: Vec<String> = text
        .to_lowercase()
        .split(|c: char| !c.is_alphanumeric())
        .filter(|w| !w.is_empty())
        .map(str::to_string)
        .collect();
    if all.iter().any(|w| !STOP.contains(&w.as_str())) {
        all.retain(|w| !STOP.contains(&w.as_str()));
    }
    all
}

/// Query terms with weights: the words themselves, then their other names.
fn query(text: &str) -> HashMap<String, f64> {
    let mut q: HashMap<String, f64> = HashMap::new();
    for w in words(text) {
        let base = stem(&w);
        for (say, means) in SAME {
            if *say == w || stem(say) == base {
                for m in words(means) {
                    let e = q.entry(stem(&m)).or_insert(0.0);
                    *e = e.max(0.6);
                }
            }
        }
        q.insert(base, 1.0);
    }
    q
}

#[derive(Default)]
struct Doc {
    /// Term -> weighted count.
    terms: HashMap<String, f64>,
    len: f64,
}

impl Doc {
    fn add(&mut self, text: &str, weight: f64) {
        for w in words(text) {
            *self.terms.entry(stem(&w)).or_insert(0.0) += weight;
            self.len += weight;
        }
    }
}

fn rank(docs: &[Doc], q: &HashMap<String, f64>) -> Vec<(usize, f64)> {
    let n = docs.len() as f64;
    let mean = docs.iter().map(|d| d.len).sum::<f64>() / n.max(1.0);
    let mut out: Vec<(usize, f64)> = docs
        .iter()
        .enumerate()
        .map(|(i, d)| {
            let mut score = 0.0;
            for (term, weight) in q {
                let Some(tf) = d.terms.get(term) else {
                    continue;
                };
                let df = docs.iter().filter(|d| d.terms.contains_key(term)).count() as f64;
                let idf = (1.0 + (n - df + 0.5) / (df + 0.5)).ln();
                score += weight * idf * tf * 2.2 / (tf + 1.2 * (0.4 + 0.6 * d.len / mean));
            }
            (i, score)
        })
        .filter(|(_, s)| *s > 0.0)
        .collect();
    // Ties keep catalog order, so results never change between runs.
    out.sort_by(|a, b| b.1.total_cmp(&a.1).then(a.0.cmp(&b.0)));
    out
}

fn add_schema(doc: &mut Doc, schema: &Value) {
    if let Some(d) = schema.get("description").and_then(Value::as_str) {
        doc.add(d, 0.7);
    }
    for e in schema
        .get("enum")
        .and_then(Value::as_array)
        .into_iter()
        .flatten()
    {
        doc.add(e.as_str().unwrap_or(""), 0.8);
    }
    for (k, v) in schema
        .get("properties")
        .and_then(Value::as_object)
        .into_iter()
        .flatten()
    {
        doc.add(k, 0.7);
        add_schema(doc, v);
    }
    for key in ["items", "additionalProperties"] {
        if let Some(v) = schema.get(key).filter(|v| v.is_object()) {
            add_schema(doc, v);
        }
    }
    for v in schema
        .get("anyOf")
        .and_then(Value::as_array)
        .into_iter()
        .flatten()
    {
        add_schema(doc, v);
    }
}

/// Steps of one job: look first, then do it, or compare versions. In a list of
/// five they would take three places, so the best one stands for all of them and
/// names the others.
const JOBS: &[&[&str]] = &[
    &["world_apply", "world_plan", "world_options"],
    &["look_apply", "look_plan", "look_options"],
    &[
        "exact_apply",
        "exact_plan",
        "exact_find",
        "exact_options",
        "exact_mark",
    ],
];

fn job(tool: &str) -> Option<&'static [&'static str]> {
    JOBS.iter().find(|j| j.contains(&tool)).copied()
}

/// Tools for a request, best first. Never lists the finder itself.
pub fn tools(text: &str, limit: usize) -> Vec<Tool> {
    let all: Vec<Tool> = all_tools()
        .into_iter()
        .filter(|t| !matches!(t.name, "find_tools" | "run_tool" | "guide"))
        .collect();
    let docs: Vec<Doc> = all
        .iter()
        .map(|t| {
            let mut d = Doc::default();
            d.add(t.name, 4.0);
            d.add(first_sentence(t.description), 2.0);
            d.add(t.description, 0.25);
            d.add(says(t.name), 4.0);
            add_schema(&mut d, &t.schema);
            d
        })
        .collect();
    let mut order = rank(&docs, &query(text));
    // A tool asked for by its own name comes first, whatever else mentions it.
    let asked = text.trim().to_lowercase().replace([' ', '-'], "_");
    order.sort_by_key(|(i, _)| all[*i].name != asked);
    let mut slots: Vec<Option<Tool>> = all.into_iter().map(Some).collect();
    let mut done: Vec<&[&str]> = Vec::new();
    order.retain(|(i, _)| {
        let Some(j) = slots[*i].as_ref().and_then(|t| job(t.name)) else {
            return true;
        };
        let new = !done.contains(&j);
        done.push(j);
        new
    });
    order
        .into_iter()
        .take(limit)
        .filter_map(|(i, _)| slots[i].take())
        .collect()
}

pub fn pages(text: &str, limit: usize) -> Vec<Page> {
    let all = crate::guide::pages();
    let docs: Vec<Doc> = all
        .iter()
        .map(|p| {
            let mut d = Doc::default();
            d.add(&p.name, 4.0);
            d.add(&p.about, 1.5);
            d
        })
        .collect();
    let order = rank(&docs, &query(text));
    let mut slots: Vec<Option<Page>> = all.into_iter().map(Some).collect();
    order
        .into_iter()
        .take(limit)
        .filter_map(|(i, _)| slots[i].take())
        .collect()
}

/// One argument in a few words: `number 0.001..1000`, `cube|cone`.
pub fn one(schema: &Value) -> String {
    kind(schema, 0)
}

/// A schema in a few words: `name* text, size 0.001..1000, kind* cube|cone`.
pub fn signature(schema: &Value) -> String {
    fields(schema, 0)
}

fn kind(s: &Value, depth: u32) -> String {
    if let Some(e) = s.get("enum").and_then(Value::as_array) {
        let list: Vec<String> = e
            .iter()
            .map(|v| v.as_str().map_or_else(|| v.to_string(), str::to_string))
            .collect();
        return list.join("|");
    }
    if let Some(any) = s.get("anyOf").and_then(Value::as_array) {
        let list: Vec<String> = any.iter().map(|v| kind(v, depth)).collect();
        return list.join(" or ");
    }
    let range = || match (s.get("minimum"), s.get("maximum")) {
        (Some(a), Some(b)) => format!(" {a}..{b}"),
        _ => String::new(),
    };
    match s.get("type").and_then(Value::as_str).unwrap_or("any") {
        "string" => "text".into(),
        "boolean" => "true|false".into(),
        "integer" => format!("whole number{}", range()),
        "number" => format!("number{}", range()),
        "array" => {
            let item = s
                .get("items")
                .map_or("any".to_string(), |i| kind(i, depth + 1));
            match (s.get("minItems"), s.get("maxItems")) {
                (Some(a), Some(b)) if a == b => format!("[{a} x {item}]"),
                _ => format!("[{item}, ...]"),
            }
        }
        "object" if depth < 3 && s.get("properties").is_some() => {
            format!("{{{}}}", fields(s, depth + 1))
        }
        other => other.to_string(),
    }
}
fn fields(s: &Value, depth: u32) -> String {
    let required: HashSet<&str> = s
        .get("required")
        .and_then(Value::as_array)
        .into_iter()
        .flatten()
        .filter_map(Value::as_str)
        .collect();
    let props = s.get("properties").and_then(Value::as_object);
    let mut list: Vec<(&String, &Value)> = props.into_iter().flatten().collect();
    list.sort_by_key(|(k, _)| !required.contains(k.as_str()));
    list.iter()
        .map(|(k, v)| {
            let star = if required.contains(k.as_str()) {
                "*"
            } else {
                ""
            };
            format!("{k}{star}: {}", kind(v, depth))
        })
        .collect::<Vec<_>>()
        .join(", ")
}

pub fn tool() -> Tool {
    Tool::new("core", "find_tools", "Find the right tool from a plain sentence, for example \"make the flag wave in the wind\". Searches every toolset, on or off, and returns each tool's arguments (* means required) and guide pages worth reading.",
        obj(json!({"task":{"type":"string","minLength":2,"maxLength":400,"description":"One thing you want to do, in plain words."},
                   "limit":{"type":"integer","minimum":1,"maximum":12,"description":"Default 5."}}), &["task"]))
        .op("")
        .read_only()
}

pub fn run(sess: &Session, args: &Value) -> Result<Outcome, String> {
    let task = args["task"].as_str().unwrap_or("");
    let limit = args.get("limit").and_then(Value::as_u64).unwrap_or(5) as usize;
    let found = tools(task, limit);
    if found.is_empty() {
        return Err("nothing matches. Describe one action in other words, or call guide for a list of topics".into());
    }
    let mut text = String::new();
    let mut list = Vec::new();
    for t in &found {
        let args = signature(&t.schema);
        let on = sess.allows(t);
        text.push_str(&format!(
            "{}: {}\n  args: {}\n",
            t.name,
            t.description,
            if args.is_empty() { "none" } else { &args }
        ));
        let with: Vec<&str> = job(t.name)
            .into_iter()
            .flatten()
            .filter(|n| **n != t.name)
            .copied()
            .collect();
        if !with.is_empty() {
            text.push_str(&format!("  goes with: {}\n", with.join(", ")));
        }
        if !on {
            text.push_str(&if sess.fixed_tools.is_some() {
                "  (not in this session's fixed tool list)\n".to_string()
            } else {
                format!("  (off: toolsets {{\"enable\":[\"{}\"]}} first)\n", t.name)
            });
        }
        list.push(json!({"tool": t.name, "toolset": t.toolset, "enabled": on, "args": args, "goes_with": with}));
    }
    let guides: Vec<String> = pages(task, 2).into_iter().map(|p| p.name).collect();
    if !guides.is_empty() {
        text.push_str(&format!("Guide pages: {}\n", guides.join(", ")));
    }
    text.push_str("More on one tool, with an example: guide {\"topic\":NAME}\n");
    if sess.compact || sess.reach_all {
        text.push_str("Call one with run_tool {\"tool\":NAME,\"args\":{...}}\n");
    }
    Ok(Outcome {
        text,
        structured: json!({"tools": list, "guides": guides}),
        image_png: None,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Share of requests whose tool is in the first five.
    fn recall(set: &str) -> (f64, Vec<String>) {
        let file: Value = serde_json::from_str(include_str!("../tests/find_queries.json")).unwrap();
        let list = file[set].as_array().unwrap();
        let mut missed = Vec::new();
        for row in list {
            let ask = row[0].as_str().unwrap();
            let want: Vec<&str> = row[1]
                .as_array()
                .unwrap()
                .iter()
                .map(|v| v.as_str().unwrap())
                .collect();
            let got: Vec<&str> = tools(ask, 5).iter().map(|t| t.name).collect();
            if !want.iter().any(|w| got.contains(w)) {
                missed.push(format!("{ask:?} wants {want:?}, got {got:?}"));
            }
        }
        let share = 1.0 - missed.len() as f64 / list.len() as f64;
        println!("{set}: {:.0}% of {}", share * 100.0, list.len());
        (share, missed)
    }

    #[test]
    fn plain_requests_find_their_tool() {
        // Floors, so a change can't quietly make search worse. The held-out
        // number is the honest one; docs/PROOF.md has what it measures now.
        for (set, least) in [("tune", 0.9), ("held_out", 0.75)] {
            let (share, missed) = recall(set);
            for m in &missed {
                println!("  missed {m}");
            }
            println!(
                "measured: {:.0}% of the {} (floor {:.0}%)",
                share * 100.0,
                if set == "tune" {
                    "requests it was tuned on"
                } else {
                    "unseen requests"
                },
                least * 100.0
            );
            assert!(share >= least, "{set}: {share:.2}\n{}", missed.join("\n"));
        }
    }

    #[test]
    fn steps_of_one_job_take_one_place() {
        for ask in [
            "show me two versions of the bridge before I choose",
            "two finishes of my shader",
        ] {
            let got = tools(ask, 12);
            for j in JOBS {
                assert!(
                    got.iter().filter(|t| j.contains(&t.name)).count() <= 1,
                    "{ask}"
                );
            }
        }
        assert!(JOBS
            .iter()
            .flat_map(|j| *j)
            .all(|n| all_tools().iter().any(|t| t.name == *n)));
    }

    #[test]
    fn every_tool_is_found_by_its_own_name() {
        for t in all_tools() {
            if matches!(t.name, "find_tools" | "run_tool" | "guide") {
                continue;
            }
            let got: Vec<&str> = tools(&t.name.replace('_', " "), 5)
                .iter()
                .map(|t| t.name)
                .collect();
            assert!(got.contains(&t.name), "{}: {got:?}", t.name);
        }
    }

    #[test]
    fn says_has_one_line_for_every_tool_and_no_others() {
        let all: Vec<&str> = all_tools().iter().map(|t| t.name).collect();
        let lines: Vec<&str> = SAYS
            .lines()
            .filter(|l| !l.starts_with('#'))
            .filter_map(|l| l.split_once(": ").map(|(n, _)| n))
            .collect();
        for t in &all {
            let n = lines.iter().filter(|l| *l == t).count();
            let own = matches!(*t, "find_tools" | "run_tool" | "guide");
            assert_eq!(n, usize::from(!own), "{t} in src/says.txt");
        }
        assert!(lines.iter().all(|l| all.contains(l)));
    }

    #[test]
    fn signatures_are_short_and_name_every_argument() {
        for t in all_tools() {
            let s = signature(&t.schema);
            for k in t.schema["properties"].as_object().unwrap().keys() {
                assert!(s.contains(k.as_str()), "{} {k}: {s}", t.name);
            }
        }
        let s = signature(&obj(
            json!({"a":{"type":"integer","minimum":1,"maximum":3},"b":{"type":"string","enum":["x","y"]}}),
            &["b"],
        ));
        assert_eq!(s, "b*: x|y, a: whole number 1..3");
    }
}
