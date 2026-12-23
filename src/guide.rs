//! The skills and agent roles, served by the server itself: as the `guide`
//! tool for any model, and as MCP prompts and resources for clients that show
//! those. Nothing here reads the disk; the pages are compiled in.

use serde_json::{json, Value};

use crate::tools::{obj, Outcome, Tool};

include!(concat!(env!("OUT_DIR"), "/pages.rs"));

const PAGE_CHARS: usize = 12_000;
const NOTE: &str = "(Any AI model can follow this page. Where it says to load a skill, run a /bgmcp: command or start an agent, call guide with that name instead and do that part yourself.)";

#[derive(Clone, Copy, PartialEq, Debug)]
pub enum Kind {
    /// Craft knowledge.
    Skill,
    /// A workflow the person starts, with a request.
    Workflow,
    /// A specialist to act as.
    Role,
    /// A longer page that belongs to a skill.
    Reference,
}

impl Kind {
    fn label(self) -> &'static str {
        match self {
            Kind::Skill => "skill",
            Kind::Workflow => "workflow",
            Kind::Role => "role",
            Kind::Reference => "reference",
        }
    }
}

pub struct Page {
    /// `cinematography`, `shot-critic` or `film-pipeline/reference`.
    pub name: String,
    pub kind: Kind,
    pub about: String,
    pub hint: String,
    pub body: &'static str,
}

/// Split `---` front matter from the page and read one-line keys from it.
fn front(text: &'static str) -> (Vec<(&'static str, &'static str)>, &'static str) {
    let Some((head, body)) = text
        .strip_prefix("---\n")
        .and_then(|rest| rest.split_once("\n---\n"))
    else {
        return (vec![], text);
    };
    let keys = head
        .lines()
        .filter(|l| !l.starts_with(' '))
        .filter_map(|l| l.split_once(':'))
        .map(|(k, v)| (k.trim(), v.trim().trim_matches('"')))
        .collect();
    (keys, body.trim_start())
}

pub fn pages() -> Vec<Page> {
    PAGES
        .iter()
        .map(|(path, text)| {
            let (keys, body) = front(text);
            let key = |k: &str| {
                keys.iter()
                    .find(|(name, _)| *name == k)
                    .map_or("", |(_, v)| *v)
            };
            let stem = path.trim_end_matches(".md");
            let (kind, name) = if let Some(role) = stem.strip_prefix("agents/") {
                (Kind::Role, role)
            } else {
                let name = stem.trim_start_matches("skills/");
                match name.strip_suffix("/SKILL") {
                    Some(n) if key("disable-model-invocation") == "true" => (Kind::Workflow, n),
                    Some(n) => (Kind::Skill, n),
                    None => (Kind::Reference, name),
                }
            };
            let about = match key("description") {
                "" => body
                    .lines()
                    .find(|l| !l.trim().is_empty())
                    .unwrap_or("")
                    .trim_start_matches('#')
                    .trim(),
                d => d,
            };
            Page {
                name: name.to_string(),
                kind,
                about: about.to_string(),
                hint: key("argument-hint").to_string(),
                body,
            }
        })
        .collect()
}

/// Accepts the names used inside the pages too: `bgmcp:film`, `/bgmcp:film`,
/// `reference.md` paths.
fn find(topic: &str) -> Option<Page> {
    let want = topic
        .trim()
        .trim_start_matches('/')
        .trim_start_matches("bgmcp:")
        .trim_start_matches("skills/")
        .trim_start_matches("agents/")
        .trim_end_matches(".md")
        .trim_end_matches("/SKILL")
        .to_ascii_lowercase()
        .replace([' ', '_'], "-");
    pages().into_iter().find(|p| p.name == want)
}

pub fn tool() -> Tool {
    Tool::new("core", "guide", "Know-how for artists' jobs: film, camera, light, characters, animation, effects, games, AI video. No topic lists every page; topic reads one. Read the page for a job before starting it. A tool's name gives its card: when to pick it, what it needs, an example, limits.",
        obj(json!({"topic":{"type":"string","minLength":1,"maxLength":120,"description":"Page name from the list, or a tool's name."},
                   "offset":{"type":"integer","minimum":0,"maximum":1000000,"description":"Continue a long page from next_offset."}}), &[]))
        .op("")
        .read_only()
}

/// First sentence, for lists.
pub fn first_sentence(s: &str) -> &str {
    s.find(". ").map_or(s, |i| &s[..=i])
}

pub fn run(args: &Value) -> Result<Outcome, String> {
    let Some(topic) = args.get("topic").and_then(Value::as_str) else {
        let list = pages();
        let mut text = String::from("Call guide with a topic to read a page.\n");
        for (kind, title) in [
            (Kind::Workflow, "Workflows (whole jobs, step by step)"),
            (Kind::Skill, "Skills (craft and exact calls)"),
            (Kind::Role, "Roles (work or review as this specialist)"),
            (Kind::Reference, "References"),
        ] {
            text.push_str(&format!("\n{title}:\n"));
            for p in list.iter().filter(|p| p.kind == kind) {
                text.push_str(&format!("- {}: {}\n", p.name, first_sentence(&p.about)));
            }
        }
        let names: Vec<Value> = list
            .iter()
            .map(|p| json!({"name": p.name, "kind": p.kind.label()}))
            .collect();
        return Ok(Outcome {
            text,
            structured: json!({"pages": names}),
            image_png: None,
        });
    };
    let page = find(topic);
    if page.is_none() {
        if let Some(c) = crate::card::card(topic) {
            return Ok(Outcome {
                text: crate::card::text(&c),
                structured: c,
                image_png: None,
            });
        }
    }
    let page = page.ok_or_else(|| {
        let near: Vec<String> = crate::find::pages(topic, 4)
            .into_iter()
            .map(|p| p.name)
            .collect();
        if near.is_empty() {
            format!("no guide page {topic:?}. Call guide without a topic to list them")
        } else {
            format!("no guide page {topic:?}. Closest: {}", near.join(", "))
        }
    })?;
    let offset = args.get("offset").and_then(Value::as_u64).unwrap_or(0) as usize;
    let chars: Vec<char> = page.body.chars().skip(offset).collect();
    if offset > 0 && chars.is_empty() {
        return Err(format!("offset {offset} is past the end of {}", page.name));
    }
    let mut text: String = chars.iter().take(PAGE_CHARS).collect();
    let mut structured = json!({"page": page.name, "kind": page.kind.label()});
    if offset == 0 {
        text = format!("{NOTE}\n\n{text}");
    }
    if chars.len() > PAGE_CHARS {
        let next = offset + PAGE_CHARS;
        structured["next_offset"] = json!(next);
        text.push_str(&format!(
            "\n\n(continues: guide {{\"topic\":\"{}\",\"offset\":{next}}})",
            page.name
        ));
    }
    structured["text"] = json!(text);
    Ok(Outcome {
        text,
        structured,
        image_png: None,
    })
}

// ------------------------------------------------------------- MCP prompts

/// Workflows and roles are things a person picks, so they are prompts.
pub fn prompts() -> Value {
    let list: Vec<Value> = pages()
        .into_iter()
        .filter(|p| matches!(p.kind, Kind::Workflow | Kind::Role))
        .map(|p| {
            let about = if p.hint.is_empty() {
                "What you want".to_string()
            } else {
                p.hint.clone()
            };
            json!({"name": p.name, "description": p.about,
                   "arguments": [{"name": "request", "description": about, "required": false}]})
        })
        .collect();
    json!({"prompts": list})
}

pub fn prompt(params: &Value) -> Result<Value, (i64, String)> {
    let name = params.get("name").and_then(Value::as_str).unwrap_or("");
    let page = find(name)
        .filter(|p| matches!(p.kind, Kind::Workflow | Kind::Role))
        .ok_or_else(|| (-32602, format!("unknown prompt {name}")))?;
    let request = params
        .pointer("/arguments/request")
        .and_then(Value::as_str)
        .unwrap_or("");
    let mut text = page.body.replace("$ARGUMENTS", request);
    if !page.body.contains("$ARGUMENTS") && !request.is_empty() {
        text.push_str(&format!("\n\nRequest: {request}"));
    }
    Ok(json!({"description": page.about, "messages": [
        {"role": "user", "content": {"type": "text", "text": format!("{NOTE}\n\n{text}")}}]}))
}

// ----------------------------------------------------------- MCP resources

fn uri(p: &Page) -> String {
    format!("bgmcp://guide/{}", p.name)
}

pub fn resources() -> Value {
    let list: Vec<Value> = pages()
        .iter()
        .map(|p| {
            json!({"uri": uri(p), "name": p.name, "description": p.about,
                   "mimeType": "text/markdown", "size": p.body.len()})
        })
        .collect();
    json!({"resources": list})
}

pub fn resource(params: &Value) -> Result<Value, (i64, String)> {
    let want = params.get("uri").and_then(Value::as_str).unwrap_or("");
    let page = pages()
        .into_iter()
        .find(|p| uri(p) == want)
        .ok_or_else(|| (-32002, format!("resource not found: {want}")))?;
    Ok(json!({"contents": [{"uri": want, "mimeType": "text/markdown", "text": page.body}]}))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn every_page_on_disk_is_served_with_a_name_and_a_description() {
        let list = pages();
        let root = std::path::Path::new(env!("CARGO_MANIFEST_DIR"));
        let skills = std::fs::read_dir(root.join("skills")).unwrap().count();
        let roles = std::fs::read_dir(root.join("agents")).unwrap().count();
        let count = |k: Kind| list.iter().filter(|p| p.kind == k).count();
        assert_eq!(count(Kind::Skill) + count(Kind::Workflow), skills);
        assert_eq!(count(Kind::Role), roles);
        for p in &list {
            assert!(!p.name.is_empty() && !p.about.is_empty(), "{}", p.name);
            assert!(!p.body.starts_with("---"), "{}", p.name);
            assert!(find(&p.name).is_some(), "{}", p.name);
        }
    }

    #[test]
    fn long_pages_can_be_read_to_the_end() {
        for p in pages() {
            let mut offset = 0u64;
            let mut read = String::new();
            loop {
                let out = run(&json!({"topic": p.name, "offset": offset})).unwrap();
                let text = out.text.replace(&format!("{NOTE}\n\n"), "");
                read.push_str(text.split("\n\n(continues: guide").next().unwrap());
                match out.structured["next_offset"].as_u64() {
                    Some(n) => offset = n,
                    None => break,
                }
            }
            assert_eq!(read, p.body, "{}", p.name);
        }
    }

    #[test]
    fn names_used_inside_the_pages_resolve() {
        for name in [
            "/bgmcp:film",
            "bgmcp:cinematography",
            "Film Pipeline",
            "film-pipeline/reference.md",
        ] {
            assert!(find(name).is_some(), "{name}");
        }
        let err = run(&json!({"topic": "camera angles and lenses"}))
            .err()
            .unwrap();
        assert!(err.contains("cinematography"), "{err}");
    }

    #[test]
    fn prompts_carry_the_request() {
        let p = prompt(&json!({"name":"film","arguments":{"request":"a lost kite"}})).unwrap();
        let text = p["messages"][0]["content"]["text"].as_str().unwrap();
        assert!(text.contains("a lost kite") && !text.contains("$ARGUMENTS"));
        assert!(prompt(&json!({"name":"cinematography"})).is_err());
        assert!(resource(&json!({"uri":"bgmcp://guide/../../etc/passwd"})).is_err());
    }
}
