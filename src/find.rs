//! Plain-language search over every tool and guide page, so a model with a
//! small context can start from a sentence instead of 100 schemas. A BM25-style
//! score over names, descriptions and arguments, plus says.txt: the words
//! artists use for things the tools call something else.

use std::collections::{HashMap, HashSet};
use std::sync::OnceLock;

use serde_json::{json, Value};

use crate::guide::{first_sentence, Page};
use crate::tools::{all_tools, obj, Outcome, Session, Tool};

/// What artists say for each tool: `name: words`.
const SAYS: &str = include_str!("says.txt");

/// The same thing in other words, for any tool.
const SAME: &[(&str, &str)] = &[
    ("colour", "color"),
    ("clone", "copy"),
    ("creature", "character"),
    ("dim", "dimmer"),
    ("duplicate", "copy"),
    ("erase", "delete"),
    ("film", "video"),
    ("gone", "missing"),
    ("identical", "copy"),
    ("lamp", "light"),
    ("lost", "missing"),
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
    "when", "with", "you", "your", "already", "there", "exist", "existing",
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

/// Limits an artist puts on a change. What follows is about what must not
/// happen, so it says little about which tool does the work.
const KEEPS: &[&str] = &[
    "keep", "keeping", "without", "not", "don", "never", "leave", "leaving", "preserve", "except",
    "but",
];

/// Numbers and units: they say how much, not what.
const COUNTS: &[&str] = &[
    "half",
    "millimeter",
    "centimeter",
    "meter",
    "kilometer",
    "mm",
    "cm",
    "km",
    "two",
    "three",
    "four",
    "five",
    "six",
    "seven",
    "eight",
    "nine",
    "ten",
    "hundred",
    "thousand",
    "million",
    "twice",
];

/// A request that starts with one of these is about something that exists.
const EDITS: &[&str] = &[
    "adjust",
    "bend",
    "change",
    "delete",
    "dim",
    "edit",
    "fix",
    "lower",
    "move",
    "nudge",
    "pull",
    "push",
    "raise",
    "remove",
    "rename",
    "replace",
    "rotate",
    "shift",
    "shorten",
    "slow",
    "speed",
    "straighten",
    "tweak",
];

/// Tools that only make a new thing. They come after the others for such a request.
fn creates(tool: &str) -> bool {
    // This one also changes a light that exists.
    tool != "add_light" && tool.starts_with("add_")
        || tool.ends_with("_new")
        || tool.ends_with("_make")
}

/// Every three words in a row, common ones too: "what is in my scene".
fn phrases(text: &str) -> HashSet<String> {
    let all: Vec<String> = text
        .to_lowercase()
        .split(|c: char| !c.is_alphanumeric())
        .filter(|w| !w.is_empty())
        .map(american)
        .collect();
    all.windows(3)
        .filter(|w| w.iter().any(|x| !STOP.contains(&x.as_str())))
        .map(|w| w.join(" "))
        .collect()
}

/// British spellings, so that both find the same tools.
fn american(w: &str) -> String {
    let w = w.replace("metre", "meter").replace("grey", "gray");
    match w.as_str() {
        "colour" | "colours" | "coloured" => w.replace("colour", "color"),
        "centre" | "centred" => "center".into(),
        _ => w,
    }
}

fn put(q: &mut Vec<(String, f64)>, term: String, weight: f64) {
    match q.iter_mut().find(|(t, _)| *t == term) {
        Some((_, old)) => *old = old.max(weight),
        None => q.push((term, weight)),
    }
}

/// Query terms with weights: the words themselves, then their other names.
fn query(text: &str) -> Vec<(String, f64)> {
    let mut q: Vec<(String, f64)> = Vec::new();
    let lower = text.to_lowercase();
    for part in lower.split(['.', ',', ';', '!', '?', '\n']) {
        let mut weight = 1.0;
        for w in part
            .split(|c: char| !c.is_alphanumeric())
            .filter(|w| !w.is_empty())
        {
            if KEEPS.contains(&w) {
                weight = 0.3;
                continue;
            }
            if STOP.contains(&w) {
                continue;
            }
            let w = american(w);
            let small = COUNTS.contains(&stem(&w).as_str())
                || COUNTS.contains(&w.as_str())
                || w.chars().all(|c| c.is_ascii_digit());
            let weight = if small { weight * 0.2 } else { weight };
            let base = stem(&w);
            for (say, means) in SAME {
                if *say == w || stem(say) == base {
                    for m in words(means) {
                        put(&mut q, stem(&m), 0.6 * weight);
                    }
                }
            }
            put(&mut q, base, weight);
        }
    }
    if q.is_empty() {
        for w in words(text) {
            put(&mut q, stem(&w), 1.0);
        }
    }
    q
}

/// The parts of a tool's help, how much a word in each counts, and how much a
/// long text there is held against it.
const FIELDS: [(f64, f64); 5] = [
    (4.0, 0.2), // name
    (3.0, 0.3), // says.txt
    (2.0, 0.5), // first sentence
    (1.0, 0.7), // the rest of the description
    (0.5, 0.9), // arguments
];
/// Below this share of a request, what was found is only the nearest thing.
const WEAK: f64 = 0.25;
const NAME: usize = 0;
const SAID: usize = 1;
const FIRST: usize = 2;
const REST: usize = 3;
const ARGS: usize = 4;

#[derive(Default)]
struct Doc {
    fields: [HashMap<String, f64>; 5],
    len: [f64; 5],
    /// Two words in a row, from everything but the arguments.
    pairs: HashSet<(String, String)>,
}

impl Doc {
    fn add(&mut self, field: usize, text: &str) {
        let list: Vec<String> = words(text).iter().map(|w| stem(&american(w))).collect();
        if field != ARGS {
            self.pairs
                .extend(list.windows(2).map(|w| (w[0].clone(), w[1].clone())));
        }
        self.len[field] += list.len() as f64;
        for w in list {
            *self.fields[field].entry(w).or_insert(0.0) += 1.0;
        }
    }

    fn has(&self, term: &str) -> bool {
        self.fields.iter().any(|f| f.contains_key(term))
    }

    /// Whether the word is in what the tool says it is for, not only in an argument.
    fn is_about(&self, term: &str) -> bool {
        self.fields[..ARGS].iter().any(|f| f.contains_key(term))
    }
}

struct Index {
    docs: Vec<Doc>,
    mean: [f64; 5],
}

impl Index {
    fn new(docs: Vec<Doc>) -> Self {
        let n = docs.len().max(1) as f64;
        let mean =
            std::array::from_fn(|f| (docs.iter().map(|d| d.len[f]).sum::<f64>() / n).max(1.0));
        Index { docs, mean }
    }

    fn rarity(&self, term: &str) -> f64 {
        let n = self.docs.len() as f64;
        let df = self.docs.iter().filter(|d| d.has(term)).count() as f64;
        (1.0 + (n - df + 0.5) / (df + 0.5)).ln()
    }

    fn rank(&self, q: &[(String, f64)]) -> Vec<(usize, f64)> {
        let terms: Vec<(&String, f64)> = q.iter().map(|(t, w)| (t, w * self.rarity(t))).collect();
        let mut out: Vec<(usize, f64)> = self
            .docs
            .iter()
            .enumerate()
            .map(|(i, d)| {
                let mut score = 0.0;
                for (term, value) in &terms {
                    let tf: f64 = (0..FIELDS.len())
                        .filter_map(|f| {
                            let (weight, length) = FIELDS[f];
                            let n = d.fields[f].get(*term)?;
                            Some(weight * n / (1.0 - length + length * d.len[f] / self.mean[f]))
                        })
                        .sum();
                    score += value * tf / (tf + 1.5);
                }
                for w in terms.windows(2) {
                    if d.pairs.contains(&(w[0].0.clone(), w[1].0.clone())) {
                        score += 0.5 * w[0].1.min(w[1].1);
                    }
                }
                (i, score)
            })
            .filter(|(_, s)| *s > 0.0)
            .collect();
        // Ties keep catalog order, so results never change between runs.
        out.sort_by(|a, b| b.1.total_cmp(&a.1).then(a.0.cmp(&b.0)));
        out
    }
}

fn add_schema(doc: &mut Doc, schema: &Value) {
    if let Some(d) = schema.get("description").and_then(Value::as_str) {
        doc.add(ARGS, d);
    }
    for e in schema
        .get("enum")
        .and_then(Value::as_array)
        .into_iter()
        .flatten()
    {
        doc.add(ARGS, e.as_str().unwrap_or(""));
    }
    for (k, v) in schema
        .get("properties")
        .and_then(Value::as_object)
        .into_iter()
        .flatten()
    {
        doc.add(ARGS, k);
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

fn searchable() -> Vec<Tool> {
    all_tools()
        .into_iter()
        .filter(|t| !matches!(t.name, "find_tools" | "run_tool" | "guide"))
        .collect()
}

fn tool_index() -> &'static Index {
    static INDEX: OnceLock<Index> = OnceLock::new();
    INDEX.get_or_init(|| {
        let all = searchable();
        let docs = all.iter().map(|t| {
            let mut d = Doc::default();
            let first: String = first_sentence(t.description).into();
            d.add(NAME, t.name);
            d.add(SAID, says(t.name));
            d.add(FIRST, &first);
            d.add(
                REST,
                t.description
                    .strip_prefix(first.as_str())
                    .unwrap_or(t.description),
            );
            add_schema(&mut d, &t.schema);
            d
        });
        Index::new(docs.collect())
    })
}

/// Where each tool points in meaning: its name, what it says and what artists call it.
fn tool_senses() -> &'static [Vec<f32>] {
    static SENSES: OnceLock<Vec<Vec<f32>>> = OnceLock::new();
    SENSES.get_or_init(|| {
        let text = |t: &Tool| {
            format!(
                "{}. {} {}",
                t.name.replace('_', " "),
                t.description,
                says(t.name)
            )
        };
        searchable()
            .iter()
            .map(|t| crate::sense::of(&text(t)).unwrap_or_default())
            .collect()
    })
}

/// The tools nearest in meaning, best first, with how near.
fn by_sense(text: &str) -> Vec<(usize, f32)> {
    let Some(asked) = crate::sense::of(text) else {
        return Vec::new();
    };
    let mut near: Vec<(usize, f32)> = tool_senses()
        .iter()
        .enumerate()
        .map(|(i, t)| (i, crate::sense::alike(&asked, t)))
        .collect();
    near.sort_by(|a, b| b.1.total_cmp(&a.1).then(a.0.cmp(&b.0)));
    near
}

/// After the best five, this many more by name only: cheap to read, and one of them is often the one.
const ALSO: usize = 7;

/// How many of each list count.
const PLACES: usize = 40;

/// Tools for a request, best first. Never lists the finder itself. Two lists are added
/// up, each from 0 to 1: the tools that share words with the request, and those that mean
/// something like it. A clear match of words stays on top that way.
pub fn tools(text: &str, limit: usize) -> Vec<Tool> {
    let all = searchable();
    let mut order = tool_index().rank(&query(text));
    let edits = text
        .split_whitespace()
        .next()
        .is_some_and(|w| EDITS.contains(&w.to_lowercase().as_str()));
    let asked = phrases(text);
    for (i, score) in &mut order {
        let name = all[*i].name;
        *score += 2.0 * phrases(says(name)).intersection(&asked).count() as f64;
        if edits && creates(name) {
            *score *= 0.5;
        }
    }
    order.sort_by(|a, b| b.1.total_cmp(&a.1).then(a.0.cmp(&b.0)));
    let mut both: HashMap<usize, f64> = HashMap::new();
    let most = order.first().map_or(1.0, |o| o.1).max(1e-9);
    for (i, score) in order.iter().take(PLACES) {
        *both.entry(*i).or_default() += score / most;
    }
    let near = by_sense(text);
    let most = near.first().map_or(1.0, |n| f64::from(n.1));
    let least = near.get(PLACES).map_or(0.0, |n| f64::from(n.1));
    for (i, like) in near.iter().take(PLACES) {
        *both.entry(*i).or_default() += (f64::from(*like) - least) / (most - least).max(1e-9);
    }
    let mut order: Vec<(usize, f64)> = both.into_iter().collect();
    if edits {
        for (i, score) in &mut order {
            if creates(all[*i].name) {
                *score *= 0.5;
            }
        }
    }
    order.sort_by(|a, b| b.1.total_cmp(&a.1).then(a.0.cmp(&b.0)));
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

/// How much of a request the best of these tools is about, from 0 to 1, and
/// the words that none of them is about.
fn covered(text: &str, found: &[Tool]) -> (f64, Vec<String>) {
    let index = tool_index();
    let names = searchable();
    let q = query(text);
    let own: Vec<(String, String, f64)> = text
        .to_lowercase()
        .split(|c: char| !c.is_alphanumeric())
        .filter(|w| !w.is_empty())
        .filter_map(|w| {
            let term = stem(&american(w));
            let weight = q.iter().find(|(t, _)| *t == term)?.1;
            Some((w.to_string(), term.clone(), weight * index.rarity(&term)))
        })
        .collect();
    let all: f64 = own.iter().map(|w| w.2).sum();
    let near: Vec<&Doc> = names
        .iter()
        .zip(&index.docs)
        .filter(|(t, _)| found.iter().any(|f| f.name == t.name))
        .map(|(_, d)| d)
        .collect();
    let about = |d: &Doc, term: &str| {
        d.is_about(term)
            || SAME.iter().any(|(say, means)| {
                stem(say) == *term && words(means).iter().any(|m| d.is_about(&stem(m)))
            })
    };
    let best = near
        .iter()
        .map(|d| {
            own.iter()
                .filter(|w| about(d, &w.1))
                .map(|w| w.2)
                .sum::<f64>()
        })
        .fold(0.0, f64::max);
    let mut lost: Vec<String> = Vec::new();
    for (w, term, value) in &own {
        if *value > 2.0 && !near.iter().any(|d| about(d, term)) && !lost.contains(w) {
            lost.push(w.clone());
        }
    }
    (best / all.max(1e-9), lost)
}

pub fn pages(text: &str, limit: usize) -> Vec<Page> {
    let all = crate::guide::pages();
    let docs = all.iter().map(|p| {
        let mut d = Doc::default();
        d.add(NAME, &p.name);
        d.add(FIRST, &p.about);
        d
    });
    let order = Index::new(docs.collect()).rank(&query(text));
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
    if s["type"].is_array() && crate::schema::kind(s) == "array" {
        return "\"#rrggbb\" or [4 x number 0..1]".into(); // a color
    }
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
        // Any name may be a key, such as a bone's: say what goes under it.
        "object" if depth < 3 && s.get("additionalProperties").is_some_and(Value::is_object) => {
            format!("{{NAME: {}}}", kind(&s["additionalProperties"], depth))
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

/// The start of a description, cut at a word.
fn glance(text: &str) -> String {
    let first = first_sentence(text).trim_end_matches(['.', ':']);
    let mut out = String::new();
    for w in first.split_whitespace() {
        if out.len() + w.len() > 56 {
            return out.trim_end_matches([',', ':', '(']).to_string() + "...";
        }
        if !out.is_empty() {
            out.push(' ');
        }
        out.push_str(w);
    }
    out
}

pub fn run(sess: &Session, args: &Value) -> Result<Outcome, String> {
    let task = args["task"].as_str().unwrap_or("");
    let limit = args.get("limit").and_then(Value::as_u64).unwrap_or(5) as usize;
    let mut found = tools(task, limit + ALSO);
    let also = found.split_off(limit.min(found.len()));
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
    let (share, lost) = covered(task, &found);
    let weak = share < WEAK && lost.len() > 1;
    if weak {
        text.insert_str(
            0,
            &format!(
                "No close match. None of these is about: {}. Read what they do before using one, and if none fits, tell the artist this isn't built in.\n",
                lost.join(", ")
            ),
        );
    }
    if !also.is_empty() {
        let short: Vec<String> = also
            .iter()
            .map(|t| format!("{} ({})", t.name, glance(t.description)))
            .collect();
        text.push_str(&format!("Or one of these: {}\n", short.join("; ")));
    }
    let also: Vec<&str> = also.iter().map(|t| t.name).collect();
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
        structured: json!({"tools": list, "also": also, "guides": guides, "close_match": !weak}),
        image_png: None,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Share of requests whose tool is in the first five.
    fn recall(set: &str, shown: usize) -> (f64, Vec<String>) {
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
            let got: Vec<&str> = tools(ask, shown).iter().map(|t| t.name).collect();
            if !want.iter().any(|w| got.contains(w)) {
                missed.push(format!("{ask:?} wants {want:?}, got {got:?}"));
            }
        }
        let share = 1.0 - missed.len() as f64 / list.len() as f64;
        println!(
            "{set}: {:.0}% of {} in the first {shown}",
            share * 100.0,
            list.len()
        );
        (share, missed)
    }

    #[test]
    fn plain_requests_find_their_tool() {
        // Floors, so a change can't quietly make search worse. The held-out
        // number is the honest one; docs/PROOF.md has what it measures now.
        for (set, least) in [("tune", 0.9), ("held_out", 0.75)] {
            let (share, missed) = recall(set, 5);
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

    /// Someone who describes what looks wrong, or what they wish for, uses none of a
    /// tool's words. The right one is then among the names shown.
    #[test]
    fn a_problem_in_plain_words_finds_a_tool() {
        let (first, _) = recall("problems", 5);
        let (share, missed) = recall("problems", 5 + ALSO);
        println!(
            "measured: {:.0}% in the first five, {:.0}% among all names shown",
            first * 100.0,
            share * 100.0
        );
        assert!(share >= 0.75, "{share:.2}\n{}", missed.join("\n"));
        assert_eq!(glance("Aim it, then go. More."), "Aim it, then go");
    }

    /// An edit of something that exists finds the tool that edits it, however
    /// it is said, and never a tool that makes a new thing first.
    #[test]
    fn edits_find_the_tool_that_edits() {
        for (ask, want) in [
            (
                "Move the middle control point of the engine cable one millimetre left.",
                "set_props",
            ),
            (
                "nudge the second handle of the rope curve up by 2 cm",
                "set_props",
            ),
            (
                "shift the end point of the power line a little to the right",
                "set_props",
            ),
            (
                "pull the third bezier point of the hose toward the camera",
                "set_props",
            ),
            (
                "Render only frames 5 to 7 of the shot again at the same settings.",
                "render_animation",
            ),
            (
                "redo frames 20-30, keep the rest of the shot",
                "render_animation",
            ),
            (
                "What is the evaluated instance count, including my own Geometry Nodes?",
                "world_report",
            ),
            (
                "Build a ring of one million shared asteroids, not separate meshes.",
                "scatter",
            ),
            (
                "Move this one vertex by a millimetre without changing its neighbors.",
                "sculpt_micro_edit",
            ),
        ] {
            let got: Vec<&str> = tools(ask, 5).iter().map(|t| t.name).collect();
            assert!(got.contains(&want), "{ask}: {got:?}");
            assert!(want == "scatter" || !creates(got[0]), "{ask}: {got:?}");
        }
    }

    /// A request nothing here can do says so. Real requests, those never used
    /// for tuning included, are very rarely told the same by mistake.
    #[test]
    fn a_request_nothing_fits_is_said() {
        let weak = |ask: &str| {
            let (share, lost) = covered(ask, &tools(ask, 5));
            share < WEAK && lost.len() > 1
        };
        for ask in [
            "Curve the starlight behind a rotating black hole using relativistic ray tracing.",
            "order a pizza for the crew",
            "book a flight to Tokyo",
            "train a neural network on my photos",
            "translate the script into French",
        ] {
            assert!(weak(ask), "{ask}");
        }
        let file: Value = serde_json::from_str(include_str!("../tests/find_queries.json")).unwrap();
        for set in ["tune", "held_out"] {
            let rows = file[set].as_array().unwrap();
            let wrong = rows.iter().filter(|r| weak(r[0].as_str().unwrap())).count();
            println!(
                "told that nothing fits by mistake, {set}: {wrong} of {}",
                rows.len()
            );
            assert!(wrong * 50 <= rows.len());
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
