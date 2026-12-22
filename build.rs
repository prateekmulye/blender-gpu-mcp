//! Embeds every skill and agent page, so any MCP client can read them from the
//! binary (the `guide` tool, prompts and resources). New folders are picked up
//! without touching this file.
use std::fmt::Write as _;
use std::path::{Path, PathBuf};

fn pages(dir: &Path, out: &mut Vec<PathBuf>) {
    let Ok(read) = std::fs::read_dir(dir) else {
        return;
    };
    for path in read.flatten().map(|e| e.path()) {
        if path.is_dir() {
            pages(&path, out);
        } else if path.extension().is_some_and(|e| e == "md") {
            out.push(path);
        }
    }
}

fn main() {
    let root = PathBuf::from(std::env::var_os("CARGO_MANIFEST_DIR").unwrap());
    let mut found = Vec::new();
    for dir in ["skills", "agents"] {
        println!("cargo:rerun-if-changed={dir}");
        pages(&root.join(dir), &mut found);
    }
    found.sort();
    let mut code = String::from("pub static PAGES: &[(&str, &str)] = &[\n");
    for path in &found {
        let rel = path.strip_prefix(&root).unwrap();
        let rel = rel.to_string_lossy().replace('\\', "/");
        let abs = path.to_string_lossy();
        writeln!(code, "    ({rel:?}, include_str!({abs:?})),").unwrap();
    }
    code.push_str("];\n");
    let out = PathBuf::from(std::env::var_os("OUT_DIR").unwrap()).join("pages.rs");
    std::fs::write(out, code).unwrap();
}
