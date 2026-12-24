//! What words mean, near enough to tell that "blurry" is about focus and a "sofa" is furniture.
//! It knows general English, not Blender: that "grainy" means noise has to come from says.txt.
//!
//! `sense.bin` holds one small vector for each piece of an English word, made by
//! scripts/sense.py from the open model potion-base-8M (Minish Lab, MIT license, see sense-license.txt). A
//! sentence is the average of its pieces. No network, no model to run, always the same answer.

use std::collections::HashMap;
use std::sync::OnceLock;

const TABLE: &[u8] = include_bytes!("sense.bin");

struct Words {
    index: HashMap<&'static str, usize>,
    width: usize,
    scales: &'static [u8],
    rows: &'static [u8],
}

fn number(at: usize) -> usize {
    u32::from_le_bytes(TABLE[at..at + 4].try_into().unwrap()) as usize
}

fn table() -> &'static Words {
    static WORDS: OnceLock<Words> = OnceLock::new();
    WORDS.get_or_init(|| {
        let (count, width, text) = (number(0), number(4), number(8));
        let names = std::str::from_utf8(&TABLE[12..12 + text]).unwrap();
        let (scales, rows) = TABLE[12 + text..].split_at(4 * count);
        Words {
            index: names.lines().enumerate().map(|(i, w)| (w, i)).collect(),
            width,
            scales,
            rows,
        }
    })
}

/// The longest known pieces of each word, as the model was trained: "grainy" is "grain" and "##y".
fn pieces(text: &str) -> Vec<usize> {
    let index = &table().index;
    let mut out = Vec::new();
    for word in text
        .to_lowercase()
        .split(|c: char| !c.is_ascii_alphanumeric())
        .filter(|w| !w.is_empty())
    {
        let (mut from, mut mine) = (0, Vec::new());
        while from < word.len() {
            let start = if from == 0 { "" } else { "##" };
            let hit = (from + 1..=word.len()).rev().find_map(|to| {
                let row = index.get(format!("{start}{}", &word[from..to]).as_str())?;
                Some((to, *row))
            });
            let Some((to, row)) = hit else {
                mine.clear();
                break;
            };
            mine.push(row);
            from = to;
        }
        out.extend(mine);
    }
    out
}

/// The direction a text points in, or nothing if it has no word in the table.
pub fn of(text: &str) -> Option<Vec<f32>> {
    let t = table();
    let mut sum = vec![0f32; t.width];
    for row in pieces(text) {
        let scale = f32::from_le_bytes(t.scales[4 * row..4 * row + 4].try_into().unwrap());
        for (s, b) in sum.iter_mut().zip(&t.rows[row * t.width..]) {
            *s += scale * f32::from(*b as i8);
        }
    }
    let long = sum.iter().map(|v| v * v).sum::<f32>().sqrt();
    (long > 0.0).then(|| sum.iter().map(|v| v / long).collect())
}

/// 1 for the same direction, 0 for nothing in common.
pub fn alike(a: &[f32], b: &[f32]) -> f32 {
    a.iter().zip(b).map(|(x, y)| x * y).sum()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn near_words_are_nearer() {
        let near = |a: &str, b: &str| alike(&of(a).unwrap(), &of(b).unwrap());
        for (word, close, far) in [
            ("blurry", "sharp focus", "bicycle"),
            ("sofa", "furniture", "thunder"),
            ("dawn", "early morning", "spreadsheet"),
            ("purple", "pink", "hammer"),
        ] {
            assert!(near(word, close) > near(word, far) + 0.1, "{word}");
        }
        assert!((near("a red car", "a red car") - 1.0).abs() < 1e-5);
        assert!(of("...").is_none() && of("été").is_some());
    }
}
