//! True positions over any distance, exact to a nanometer.
//!
//! Blender keeps positions in single precision: at 8 km from its origin the
//! smallest step is about half a millimeter, at 1,000 km six centimeters. So
//! the true place of things is kept here, as whole nanometers in nested
//! places (system, planet, region, set, prop), and Blender only gets what is
//! left after the shot's origin has been taken off. Whole numbers add and
//! subtract without error, so an origin can move any number of times and come
//! back to the same bits. A length may reach 1.3e27 m, more than the width of
//! the observable universe. Turns are double precision; their error grows
//! with the distance to the nearest place two things share, not with the
//! distance to the root.

use std::collections::BTreeMap;

use serde_json::{json, Map, Value};

pub const ROOT: &str = "universe";
/// Largest length on one axis, in nanometers.
pub const MAX: i128 = 1 << 120;
const DEEP: usize = 48;
const ONE: i128 = 1 << 60;
const NM: f64 = 1e9;

pub type V3 = [i128; 3];

// ------------------------------------------------------------ lengths and times

/// Decimal text times a whole factor, rounded to the nearest whole number. No floating point.
fn decimal(text: &str, factor: i128) -> Option<i128> {
    let t = text.trim();
    let (neg, t) = match t.as_bytes().first()? {
        b'-' => (true, &t[1..]),
        b'+' => (false, &t[1..]),
        _ => (false, t),
    };
    let (body, exp) = match t.find(['e', 'E']) {
        Some(i) => (&t[..i], t[i + 1..].parse::<i32>().ok()?),
        None => (t, 0),
    };
    let (whole, part) = body.split_once('.').unwrap_or((body, ""));
    if whole.is_empty() && part.is_empty() || exp.abs() > 60 {
        return None;
    }
    let mut n: i128 = 0;
    for c in whole.chars().chain(part.chars()) {
        n = n
            .checked_mul(10)?
            .checked_add(i128::from(c.to_digit(10)?))?;
    }
    let mut shift = exp - part.len() as i32;
    // Take tens out of the factor first, so long decimals of large units still fit.
    let mut f = factor;
    while shift < 0 && f % 10 == 0 {
        f /= 10;
        shift += 1;
    }
    while shift < 0 && n % 10 == 0 && n != 0 {
        n /= 10;
        shift += 1;
    }
    n = n.checked_mul(f)?;
    if shift > 0 {
        n = n.checked_mul(10i128.checked_pow(shift as u32)?)?;
    } else if shift < 0 {
        n = match 10i128.checked_pow(shift.unsigned_abs()) {
            Some(d) => (n + d / 2) / d,
            None => 0,
        };
    }
    Some(if neg { -n } else { n })
}

/// Name, nanometers. A light year is the Julian one, a parsec 648000/pi au.
const LENGTHS: &[(&str, i128)] = &[
    ("nm", 1),
    ("um", 1_000),
    ("µm", 1_000),
    ("μm", 1_000),
    ("mm", 1_000_000),
    ("cm", 10_000_000),
    ("km", 1_000_000_000_000),
    ("m", 1_000_000_000),
    ("au", 149_597_870_700_000_000_000),
    ("ly", 9_460_730_472_580_800_000_000_000),
    ("pc", 30_856_775_814_913_673_000_000_000),
];
/// Name, nanoseconds.
const TIMES: &[(&str, i128)] = &[
    ("ms", 1_000_000),
    ("min", 60_000_000_000),
    ("s", 1_000_000_000),
    ("h", 3_600_000_000_000),
    ("d", 86_400_000_000_000),
    ("y", 31_557_600_000_000_000),
];

fn measured(v: &Value, what: &str, units: &[(&str, i128)], base: i128) -> Result<i128, String> {
    let names = || units.iter().map(|u| u.0).collect::<Vec<_>>().join(", ");
    let out = match v {
        Value::Number(n) => {
            let f = n.as_f64().unwrap_or(f64::NAN);
            // The text of the number is gone by now; past this size it may have lost its last digits.
            if n.is_f64() && f.fract() != 0.0 && f.abs() * base as f64 > 9e15 {
                return Err(format!("{what}: {f} has more digits than a plain number holds; write it as text, for example \"{f} m\""));
            }
            decimal(&n.to_string(), base)
        }
        Value::String(s) => {
            let t = s.trim();
            let cut = t
                .char_indices()
                .rev()
                .take_while(|(_, c)| c.is_alphabetic())
                .last()
                .map_or(t.len(), |(i, _)| i);
            // "1e5" ends in a digit, so an exponent is never taken for a unit.
            let unit = &t[cut..];
            let k = if unit.is_empty() {
                Some(base)
            } else {
                units.iter().find(|u| u.0 == unit).map(|u| u.1)
            };
            let k = k.ok_or_else(|| {
                format!("{what}: unknown unit {unit:?} in {s:?}; use {}", names())
            })?;
            decimal(&t[..cut].replace([' ', ',', '_'], ""), k)
        }
        _ => None,
    };
    out.filter(|n| n.abs() < MAX).ok_or_else(|| {
        format!(
            "{what} must be a number, or text such as \"384400 km\" (units: {}), below 1.3e27 m",
            names()
        )
    })
}

pub fn length(v: &Value, what: &str) -> Result<i128, String> {
    measured(v, what, LENGTHS, 1_000_000_000)
}

pub fn duration(v: &Value, what: &str) -> Result<i128, String> {
    measured(v, what, TIMES, 1_000_000_000)
}

pub fn vector(v: &Value, what: &str) -> Result<V3, String> {
    let a = v
        .as_array()
        .filter(|a| a.len() == 3)
        .ok_or_else(|| format!("{what} must be [x, y, z]"))?;
    Ok([
        length(&a[0], what)?,
        length(&a[1], what)?,
        length(&a[2], what)?,
    ])
}

/// Exact meters as text.
pub fn meters(n: i128) -> String {
    let (w, p) = (
        n.unsigned_abs() / 1_000_000_000,
        n.unsigned_abs() % 1_000_000_000,
    );
    let mut s = format!("{}{w}", if n < 0 { "-" } else { "" });
    if p > 0 {
        s.push_str(format!(".{p:09}").trim_end_matches('0'));
    }
    s
}

pub fn meters3(v: V3) -> Value {
    json!(v.map(meters))
}

/// A length a person can picture.
pub fn about(n: i128) -> String {
    let a = n.unsigned_abs() as f64;
    let (k, u) = match a {
        a if a >= 9.46e24 => (9.4607304725808e24, "ly"),
        a if a >= 1e19 => (1.495978707e20, "au"),
        a if a >= 1e13 => (1e12, "km"),
        a if a >= 1e9 => (1e9, "m"),
        a if a >= 1e6 => (1e6, "mm"),
        a if a >= 1e3 => (1e3, "um"),
        _ => (1.0, "nm"),
    };
    format!("{} {u}", (n as f64 / k * 1000.0).round() / 1000.0)
}

pub fn add(a: V3, b: V3) -> V3 {
    std::array::from_fn(|i| a[i] + b[i])
}
pub fn sub(a: V3, b: V3) -> V3 {
    std::array::from_fn(|i| a[i] - b[i])
}
/// In meters.
pub fn loose(v: V3) -> [f64; 3] {
    v.map(|n| n as f64 / NM)
}
pub fn from_meters(v: [f64; 3]) -> V3 {
    v.map(|x| (x * NM).round() as i128)
}
pub fn norm(v: [f64; 3]) -> f64 {
    (v[0] * v[0] + v[1] * v[1] + v[2] * v[2]).sqrt()
}
/// Length in nanometers, to the nearest one that double precision allows.
pub fn size(v: V3) -> i128 {
    let m = v.iter().map(|n| n.abs()).max().unwrap_or(0);
    if m < 1 << 62 {
        // Whole-number square root: exact.
        let s: u128 = v.iter().map(|n| n.unsigned_abs() * n.unsigned_abs()).sum();
        let mut r = (s as f64).sqrt() as u128;
        while r * r > s {
            r -= 1;
        }
        while (r + 1) * (r + 1) <= s {
            r += 1;
        }
        return r as i128;
    }
    norm(v.map(|n| n as f64)) as i128
}

// ------------------------------------------------------------ turns

#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Quat(pub [f64; 4]);

/// Sine and cosine that are exact at quarter turns.
fn sin_cos(deg: f64) -> (f64, f64) {
    match deg.rem_euclid(360.0) {
        0.0 => (0.0, 1.0),
        90.0 => (1.0, 0.0),
        180.0 => (0.0, -1.0),
        270.0 => (-1.0, 0.0),
        d => d.to_radians().sin_cos(),
    }
}

impl Quat {
    pub const ID: Quat = Quat([1.0, 0.0, 0.0, 0.0]);

    pub fn axis(a: [f64; 3], deg: f64) -> Quat {
        let n = norm(a).max(1e-300);
        let (s, c) = sin_cos(deg / 2.0);
        Quat([c, a[0] / n * s, a[1] / n * s, a[2] / n * s])
    }

    /// Blender's XYZ order: x first, then y, then z.
    pub fn euler(d: [f64; 3]) -> Quat {
        Quat::axis([0.0, 0.0, 1.0], d[2])
            .then(Quat::axis([0.0, 1.0, 0.0], d[1]))
            .then(Quat::axis([1.0, 0.0, 0.0], d[0]))
    }

    /// The turn whose x, y and z axes are these (a right-handed set of unit vectors).
    pub fn axes(x: [f64; 3], y: [f64; 3], z: [f64; 3]) -> Quat {
        let t = x[0] + y[1] + z[2];
        let q = if t > 0.0 {
            [1.0 + t, y[2] - z[1], z[0] - x[2], x[1] - y[0]]
        } else if x[0] >= y[1] && x[0] >= z[2] {
            [
                y[2] - z[1],
                1.0 + x[0] - y[1] - z[2],
                y[0] + x[1],
                z[0] + x[2],
            ]
        } else if y[1] >= z[2] {
            [
                z[0] - x[2],
                y[0] + x[1],
                1.0 - x[0] + y[1] - z[2],
                z[1] + y[2],
            ]
        } else {
            [
                x[1] - y[0],
                z[0] + x[2],
                z[1] + y[2],
                1.0 - x[0] - y[1] + z[2],
            ]
        };
        Quat(q).unit()
    }

    pub fn unit(self) -> Quat {
        let n = self.0.iter().map(|v| v * v).sum::<f64>().sqrt();
        if (n - 1.0).abs() < 1e-15 {
            return self;
        }
        if n > 0.0 && n.is_finite() {
            Quat(self.0.map(|v| v / n))
        } else {
            Quat::ID
        }
    }

    /// `other` first, then this.
    pub fn then(self, other: Quat) -> Quat {
        let ([a, b, c, d], [e, f, g, h]) = (self.0, other.0);
        Quat([
            a * e - b * f - c * g - d * h,
            a * f + b * e + c * h - d * g,
            a * g - b * h + c * e + d * f,
            a * h + b * g - c * f + d * e,
        ])
        .unit()
    }

    pub fn back(self) -> Quat {
        let [w, x, y, z] = self.0;
        Quat([w, -x, -y, -z])
    }

    pub fn rows(self) -> [[f64; 3]; 3] {
        let [w, x, y, z] = self.0;
        [
            [
                1.0 - 2.0 * (y * y + z * z),
                2.0 * (x * y - w * z),
                2.0 * (x * z + w * y),
            ],
            [
                2.0 * (x * y + w * z),
                1.0 - 2.0 * (x * x + z * z),
                2.0 * (y * z - w * x),
            ],
            [
                2.0 * (x * z - w * y),
                2.0 * (y * z + w * x),
                1.0 - 2.0 * (x * x + y * y),
            ],
        ]
    }

    pub fn turn(self, v: [f64; 3]) -> [f64; 3] {
        self.rows().map(|r| r[0] * v[0] + r[1] * v[1] + r[2] * v[2])
    }

    /// Turn whole nanometers. The sums are whole-number arithmetic, so two near
    /// things far from the middle keep their distance to a nanometer.
    pub fn turn_exact(self, v: V3) -> V3 {
        if self == Quat::ID {
            return v;
        }
        self.rows().map(|r| {
            let (mut high, mut low) = (0i128, 0i128);
            for k in 0..3 {
                let m = (r[k] * ONE as f64).round() as i128;
                high += v[k].div_euclid(ONE) * m;
                low += v[k].rem_euclid(ONE) * m;
            }
            high + (low + ONE / 2).div_euclid(ONE)
        })
    }

    fn slerp(self, to: Quat, t: f64) -> Quat {
        let mut b = to.0;
        let mut dot: f64 = (0..4).map(|i| self.0[i] * b[i]).sum();
        if dot < 0.0 {
            b = b.map(|v| -v);
            dot = -dot;
        }
        let (p, q) = if dot > 0.999_999_9 {
            (1.0 - t, t)
        } else {
            let a = dot.acos();
            (((1.0 - t) * a).sin() / a.sin(), (t * a).sin() / a.sin())
        };
        Quat(std::array::from_fn(|i| p * self.0[i] + q * b[i])).unit()
    }
}

// ------------------------------------------------------------ places

#[derive(Clone, Debug, PartialEq)]
pub struct Orbit {
    pub radius: i128,
    pub period: i128,
    pub eccentricity: f64,
    pub phase: f64,
    pub tilt: f64,
    pub node: f64,
}

#[derive(Clone, Debug, PartialEq)]
pub struct Spin {
    pub period: i128,
    pub axis: [f64; 3],
    pub phase: f64,
}

#[derive(Clone, Debug, PartialEq)]
pub struct Stop {
    pub frame: f64,
    pub place: String,
    pub at: V3,
    pub turn: Quat,
}

#[derive(Clone, Debug, PartialEq)]
pub struct Path {
    pub stops: Vec<Stop>,
    pub ease: String,
    /// Look at this point: the place's -Z axis, as a camera looks.
    pub aim: Option<(String, V3)>,
    /// "Up" while aiming is this place's Z.
    pub up: String,
    /// Closest scale that matters for an approach, in nanometers.
    pub near: i128,
}

#[derive(Clone, Debug, PartialEq)]
pub struct Place {
    pub parent: String,
    pub at: V3,
    pub turn: Quat,
    pub scale: [f64; 3],
    /// Has an Empty in Blender that carries its objects.
    pub shown: bool,
    /// Of a round body, in nanometers; 0 for anything else.
    pub radius: i128,
    pub orbit: Option<Orbit>,
    pub spin: Option<Spin>,
    pub path: Option<Path>,
}

impl Place {
    pub fn new(parent: &str) -> Place {
        Place {
            parent: parent.into(),
            at: [0; 3],
            turn: Quat::ID,
            scale: [1.0; 3],
            shown: true,
            radius: 0,
            orbit: None,
            spin: None,
            path: None,
        }
    }

    fn moves(&self) -> bool {
        self.orbit.is_some() || self.spin.is_some() || self.path.is_some()
    }
}

#[derive(Clone, Debug, PartialEq)]
pub struct Cut {
    pub frame: i64,
    pub place: String,
    pub at: V3,
}

#[derive(Clone, Debug, PartialEq)]
pub struct Clock {
    pub fps: f64,
    pub frame0: f64,
    pub start: i128,
    pub speed: f64,
}

#[derive(Clone, Debug, PartialEq)]
pub struct Space {
    pub revision: u64,
    pub places: BTreeMap<String, Place>,
    /// Origins of the shot. The first holds from the beginning; each later one from its frame.
    pub origins: Vec<Cut>,
    /// Blender's axes are this place's axes, for the whole shot.
    pub axes: String,
    pub clock: Clock,
    /// Frames that Blender has keys for, and where between two frames an origin changes.
    pub span: (i64, i64),
    pub gap: f64,
}

pub type Pose = (V3, Quat);

#[derive(Clone, Debug, PartialEq)]
pub struct Row {
    pub rest: Pose,
    /// Frame, pose, and whether it holds until the next key.
    pub keys: Vec<(f64, Pose, bool)>,
}

impl Default for Space {
    fn default() -> Self {
        Space {
            revision: 0,
            places: BTreeMap::new(),
            origins: vec![Cut {
                frame: i64::MIN,
                place: ROOT.into(),
                at: [0; 3],
            }],
            axes: ROOT.into(),
            clock: Clock {
                fps: 24.0,
                frame0: 1.0,
                start: 0,
                speed: 1.0,
            },
            span: (1, 250),
            gap: 0.5,
        }
    }
}

impl Space {
    pub fn has(&self, id: &str) -> bool {
        id == ROOT || self.places.contains_key(id)
    }

    pub fn known(&self, id: &str) -> Result<(), String> {
        if self.has(id) {
            return Ok(());
        }
        let mut names: Vec<&str> = self.places.keys().map(String::as_str).take(12).collect();
        names.insert(0, ROOT);
        Err(format!(
            "no place named {id:?}; there are: {}",
            names.join(", ")
        ))
    }

    fn parent(&self, id: &str) -> Option<&str> {
        self.places.get(id).map(|p| p.parent.as_str())
    }

    /// The place itself, then what it is in, up to the universe.
    fn line<'a>(&'a self, id: &'a str) -> Vec<&'a str> {
        let mut v = vec![id];
        while let Some(p) = self.parent(v[v.len() - 1]) {
            v.push(p);
            if v.len() > DEEP {
                break;
            }
        }
        v
    }

    pub fn inside(&self, id: &str, of: &str) -> bool {
        self.line(id).contains(&of)
    }

    pub fn shared<'a>(&'a self, a: &'a str, b: &'a str) -> &'a str {
        let other = self.line(b);
        self.line(a)
            .into_iter()
            .find(|x| other.contains(x))
            .unwrap_or(ROOT)
    }

    /// Every rule a record must meet before anything is worked out from it.
    pub fn check(&self) -> Result<(), String> {
        for (id, p) in &self.places {
            self.known(&p.parent)?;
            let line = self.line(id);
            if line.len() > DEEP || line.last() != Some(&ROOT) {
                return Err(format!(
                    "{id:?} would end up inside itself, or more than {DEEP} places deep"
                ));
            }
            if let Some(path) = &p.path {
                for to in path
                    .stops
                    .iter()
                    .map(|s| &s.place)
                    .chain(path.aim.as_ref().map(|a| &a.0))
                    .chain([&path.up])
                {
                    self.known(to)?;
                    self.waits(to, id, 0)?;
                }
            }
        }
        self.known(&self.axes)?;
        self.origins.iter().try_for_each(|c| self.known(&c.place))
    }

    /// Refuse a path that needs, however indirectly, the place that flies it.
    fn waits(&self, from: &str, on: &str, depth: usize) -> Result<(), String> {
        for x in self.line(from) {
            if x == on || depth > DEEP {
                return Err(format!(
                    "the path of {on:?} depends on {from:?}, which moves with it"
                ));
            }
            if let Some(p) = self.places.get(x).and_then(|p| p.path.as_ref()) {
                for s in &p.stops {
                    self.waits(&s.place, on, depth + 1)?;
                }
                if let Some(a) = &p.aim {
                    self.waits(&a.0, on, depth + 1)?;
                }
            }
        }
        Ok(())
    }

    pub fn time(&self, frame: f64) -> i128 {
        let c = &self.clock;
        c.start + ((frame - c.frame0) / c.fps * c.speed * 1e9).round() as i128
    }

    fn spin_of(s: &Spin, t: i128) -> Quat {
        // Whole periods are taken off first, so a million turns later it is as exact as now.
        let part = t.rem_euclid(s.period) as f64 / s.period as f64;
        Quat::axis(s.axis, 360.0 * part + s.phase)
    }

    fn orbit_of(o: &Orbit, t: i128) -> V3 {
        let part = t.rem_euclid(o.period) as f64 / o.period as f64;
        let m = std::f64::consts::TAU * part + o.phase.to_radians();
        // Kepler's equation, by Newton's method.
        let (e, mut a) = (o.eccentricity, m);
        if e > 0.0 {
            a = m + e * m.sin();
            for _ in 0..50 {
                let d = (a - e * a.sin() - m) / (1.0 - e * a.cos());
                a -= d;
                if d.abs() < 1e-15 {
                    break;
                }
            }
        }
        let r = o.radius as f64;
        let flat = [r * (a.cos() - e), r * (1.0 - e * e).sqrt() * a.sin(), 0.0];
        Quat::axis([0.0, 0.0, 1.0], o.node)
            .then(Quat::axis([1.0, 0.0, 0.0], o.tilt))
            .turn(flat)
            .map(|v| v.round() as i128)
    }

    /// Where a place is inside its parent at a frame.
    pub fn local(&self, id: &str, frame: f64) -> Pose {
        let Some(p) = self.places.get(id) else {
            return ([0; 3], Quat::ID);
        };
        if let Some(path) = &p.path {
            return self.fly(path, &p.parent, frame);
        }
        if p.orbit.is_none() && p.spin.is_none() {
            return (p.at, p.turn);
        }
        let t = self.time(frame);
        let at = p
            .orbit
            .as_ref()
            .map_or(p.at, |o| add(p.at, Self::orbit_of(o, t)));
        let turn = p
            .spin
            .as_ref()
            .map_or(p.turn, |s| p.turn.then(Self::spin_of(s, t)));
        (at, turn)
    }

    /// A point and turn given inside `id`, seen from `top`, which `id` is in.
    fn lift(&self, id: &str, top: &str, mut pose: Pose, frame: f64) -> Pose {
        let mut x = id;
        while x != top {
            let (at, turn) = self.local(x, frame);
            pose = (add(at, turn.turn_exact(pose.0)), turn.then(pose.1));
            match self.parent(x) {
                Some(p) => x = p,
                None => break,
            }
        }
        pose
    }

    /// A point and turn given inside `from`, as `to` sees them. Only what lies
    /// between the two and the nearest place they share is ever worked out.
    pub fn seen(&self, from: &str, pose: Pose, to: &str, frame: f64) -> Pose {
        let top = self.shared(from, to);
        let a = self.lift(from, top, pose, frame);
        let b = self.lift(to, top, ([0; 3], Quat::ID), frame);
        let back = b.1.back();
        (back.turn_exact(sub(a.0, b.0)), back.then(a.1))
    }

    /// The same, in Blender's axes with `cut` as the origin.
    pub fn shown(&self, from: &str, pose: Pose, cut: &Cut, frame: f64) -> Pose {
        let top = self.shared(from, &cut.place);
        let a = self.lift(from, top, pose, frame);
        let b = self.lift(&cut.place, top, (cut.at, Quat::ID), frame);
        let r = self.seen(top, ([0; 3], Quat::ID), &self.axes, frame).1;
        (r.turn_exact(sub(a.0, b.0)), r.then(a.1))
    }

    /// Whether what Blender is given for a place changes over the shot, apart from cuts.
    pub fn alive(&self, id: &str, cut: &Cut) -> bool {
        let moving = |a: &str, b: &str| {
            let top = self.shared(a, b);
            [a, b].iter().any(|x| {
                self.line(x)
                    .into_iter()
                    .take_while(|y| *y != top)
                    .any(|y| self.places.get(y).is_some_and(Place::moves))
            })
        };
        moving(id, &cut.place) || moving(id, &self.axes) || moving(&cut.place, &self.axes)
    }

    fn fly(&self, path: &Path, parent: &str, frame: f64) -> Pose {
        let s = &path.stops;
        let i = s.iter().rposition(|x| x.frame <= frame).unwrap_or(0);
        let a = &s[i];
        let b = s.get(i + 1).unwrap_or(a);
        let from = self.seen(&a.place, (a.at, a.turn), parent, frame);
        let to = self.seen(&b.place, (b.at, b.turn), parent, frame);
        let t = if b.frame > a.frame {
            ((frame - a.frame) / (b.frame - a.frame)).clamp(0.0, 1.0)
        } else {
            1.0
        };
        let way = sub(to.0, from.0);
        let far = norm(way.map(|v| v as f64));
        let soft = t * t * t * (t * (6.0 * t - 15.0) + 10.0);
        // What is left of the way: kept as itself, not as one minus the rest, so the end is exact.
        let near = path.near as f64;
        let left = match path.ease.as_str() {
            _ if t <= 0.0 => 1.0,
            "linear" => 1.0 - t,
            "approach" if far > near => shrink(far, near, soft),
            "leave" if far > near => 1.0 - shrink(far, near, 1.0 - soft),
            _ => {
                let u = 1.0 - t;
                u * u * u * (u * (6.0 * u - 15.0) + 10.0)
            }
        };
        let at = sub(to.0, way.map(|v| (v as f64 * left).round() as i128));
        let turn = match &path.aim {
            None => from.1.slerp(to.1, soft),
            Some((place, point)) => {
                let goal = self.seen(place, (*point, Quat::ID), parent, frame).0;
                let up = self
                    .seen(&path.up, ([0; 3], Quat::ID), parent, frame)
                    .1
                    .turn([0.0, 0.0, 1.0]);
                look(sub(goal, at).map(|v| v as f64), up).unwrap_or(from.1)
            }
        };
        (at, turn)
    }

    /// The origin in force at a frame.
    pub fn cut(&self, frame: f64) -> &Cut {
        let at = |c: &&Cut| c.frame == i64::MIN || c.frame as f64 - 1.0 + self.gap <= frame;
        self.origins
            .iter()
            .rev()
            .find(at)
            .unwrap_or(&self.origins[0])
    }

    /// What Blender gets for a place: one pose, or keys over the shot.
    pub fn row(&self, id: &str) -> Row {
        let here = ([0; 3], Quat::ID);
        let alive = self.origins.iter().any(|c| self.alive(id, c));
        let first = self.shown(id, here, &self.origins[0], self.span.0 as f64);
        let steady = |c: &Cut| self.shown(id, here, c, self.span.0 as f64) == first;
        if !alive && self.origins.iter().all(steady) {
            return Row {
                rest: first,
                keys: Vec::new(),
            };
        }
        let mut keys = Vec::new();
        for f in self.span.0 - 1..=self.span.1 + 1 {
            if self.origins.iter().any(|c| c.frame == f) {
                // In the gap where no shutter is open. Blender merges keys closer than 0.01 frames.
                let t = f as f64 - 1.0 + self.gap;
                for (t, hold) in [(t - 0.02, true), (t + 0.02, false)] {
                    keys.push((t, self.shown(id, here, self.cut(t), t), hold));
                }
            }
            if alive || keys.is_empty() || f == self.span.1 + 1 {
                let t = f as f64;
                keys.push((t, self.shown(id, here, self.cut(t), t), false));
            }
        }
        // Neighbouring quaternions on the same side, so the way between them is the short one.
        for i in 1..keys.len() {
            let (a, b) = (keys[i - 1].1 .1 .0, keys[i].1 .1 .0);
            if (0..4).map(|k| a[k] * b[k]).sum::<f64>() < 0.0 {
                keys[i].1 .1 = Quat(b.map(|v| -v));
            }
        }
        Row {
            rest: keys[0].1,
            keys,
        }
    }

    // -------------------------------------------------------- as JSON, kept in the .blend

    pub fn save(&self) -> Value {
        // Everything as text: numbers read from JSON may come back one bit off.
        let v = |a: V3| json!(a.map(|n| n.to_string()));
        let f = |x: f64| x.to_string();
        let places: Map<String, Value> = self
            .places
            .iter()
            .map(|(id, p)| {
                let mut o = json!({"in": p.parent, "at_nm": v(p.at), "turn": p.turn.0.map(f), "scale": p.scale.map(f), "shown": p.shown, "radius_nm": p.radius.to_string()});
                if let Some(r) = &p.orbit {
                    o["orbit"] = json!({"radius_nm": r.radius.to_string(), "period_ns": r.period.to_string(), "eccentricity": f(r.eccentricity),
                                        "phase_deg": f(r.phase), "tilt_deg": f(r.tilt), "node_deg": f(r.node)});
                }
                if let Some(s) = &p.spin {
                    o["spin"] = json!({"period_ns": s.period.to_string(), "axis": s.axis.map(f), "phase_deg": f(s.phase)});
                }
                if let Some(w) = &p.path {
                    o["path"] = json!({"ease": w.ease, "near_nm": w.near.to_string(), "up": w.up,
                        "aim": w.aim.as_ref().map(|(p, a)| json!({"place": p, "at_nm": v(*a)})),
                        "stops": w.stops.iter().map(|s| json!({"frame": f(s.frame), "place": s.place, "at_nm": v(s.at), "turn": s.turn.0.map(f)})).collect::<Vec<_>>()});
                }
                (id.clone(), o)
            })
            .collect();
        let c = &self.clock;
        json!({"version": 1, "revision": self.revision, "places": places, "axes": self.axes,
               "origins": self.origins.iter().map(|c| json!({"frame": if c.frame == i64::MIN { Value::Null } else { json!(c.frame) }, "place": c.place, "at_nm": v(c.at)})).collect::<Vec<_>>(),
               "span": [self.span.0, self.span.1], "gap": f(self.gap), "clock": {"fps": f(c.fps), "frame0": f(c.frame0), "start_ns": c.start.to_string(), "speed": f(c.speed)}})
    }

    /// Read a record. Anything unexpected is an error: a damaged record must not turn into zeros.
    pub fn load(v: &Value) -> Result<Space, String> {
        let bad = |what: &str| {
            format!("the record of true positions in this file is damaged ({what}); restore a checkpoint or an earlier save")
        };
        let whole = |v: &Value, w: &str| {
            v.as_str()
                .and_then(|s| s.parse::<i128>().ok())
                .filter(|n| n.abs() < MAX)
                .ok_or_else(|| bad(w))
        };
        let three = |v: &Value, w: &str| -> Result<V3, String> {
            Ok([whole(&v[0], w)?, whole(&v[1], w)?, whole(&v[2], w)?])
        };
        let real = |v: &Value, w: &str| {
            v.as_str()
                .and_then(|s| s.parse::<f64>().ok())
                .filter(|x| x.is_finite())
                .ok_or_else(|| bad(w))
        };
        let turn = |v: &Value| -> Result<Quat, String> {
            Ok(Quat([
                real(&v[0], "turn")?,
                real(&v[1], "turn")?,
                real(&v[2], "turn")?,
                real(&v[3], "turn")?,
            ]))
        };
        let xyz = |v: &Value, w: &str| -> Result<[f64; 3], String> {
            Ok([real(&v[0], w)?, real(&v[1], w)?, real(&v[2], w)?])
        };
        let text = |v: &Value, w: &str| v.as_str().map(str::to_string).ok_or_else(|| bad(w));
        if v["version"] != 1 {
            return Err(bad("it is from another version"));
        }
        let mut out = Space {
            revision: v["revision"].as_u64().ok_or_else(|| bad("revision"))?,
            axes: text(&v["axes"], "axes")?,
            origins: Vec::new(),
            span: (
                v["span"][0].as_i64().ok_or_else(|| bad("span"))?,
                v["span"][1].as_i64().ok_or_else(|| bad("span"))?,
            ),
            gap: real(&v["gap"], "gap")?,
            ..Space::default()
        };
        out.clock = Clock {
            fps: real(&v["clock"]["fps"], "clock")?,
            frame0: real(&v["clock"]["frame0"], "clock")?,
            start: whole(&v["clock"]["start_ns"], "clock")?,
            speed: real(&v["clock"]["speed"], "clock")?,
        };
        for c in v["origins"].as_array().ok_or_else(|| bad("origins"))? {
            out.origins.push(Cut {
                frame: if c["frame"].is_null() {
                    i64::MIN
                } else {
                    c["frame"].as_i64().ok_or_else(|| bad("origins"))?
                },
                place: text(&c["place"], "origins")?,
                at: three(&c["at_nm"], "origins")?,
            });
        }
        if out.origins.first().map(|c| c.frame) != Some(i64::MIN) {
            return Err(bad("origins"));
        }
        for (id, p) in v["places"].as_object().ok_or_else(|| bad("places"))? {
            let mut q = Place::new(&text(&p["in"], id)?);
            q.at = three(&p["at_nm"], id)?;
            q.turn = turn(&p["turn"])?;
            q.scale = xyz(&p["scale"], id)?;
            q.radius = whole(&p["radius_nm"], id)?;
            q.shown = p["shown"].as_bool().ok_or_else(|| bad(id))?;
            if let Some(o) = p.get("orbit") {
                q.orbit = Some(Orbit {
                    radius: whole(&o["radius_nm"], id)?,
                    period: whole(&o["period_ns"], id)?.max(1),
                    eccentricity: real(&o["eccentricity"], id)?,
                    phase: real(&o["phase_deg"], id)?,
                    tilt: real(&o["tilt_deg"], id)?,
                    node: real(&o["node_deg"], id)?,
                });
            }
            if let Some(s) = p.get("spin") {
                q.spin = Some(Spin {
                    period: whole(&s["period_ns"], id)?,
                    axis: xyz(&s["axis"], id)?,
                    phase: real(&s["phase_deg"], id)?,
                });
            }
            if let Some(f) = p.get("path") {
                let mut stops = Vec::new();
                for s in f["stops"].as_array().ok_or_else(|| bad(id))? {
                    stops.push(Stop {
                        frame: real(&s["frame"], id)?,
                        place: text(&s["place"], id)?,
                        at: three(&s["at_nm"], id)?,
                        turn: turn(&s["turn"])?,
                    });
                }
                if stops.is_empty() {
                    return Err(bad(id));
                }
                q.path = Some(Path {
                    stops,
                    ease: text(&f["ease"], id)?,
                    aim: if f["aim"].is_null() {
                        None
                    } else {
                        Some((
                            text(&f["aim"]["place"], id)?,
                            three(&f["aim"]["at_nm"], id)?,
                        ))
                    },
                    up: text(&f["up"], id)?,
                    near: whole(&f["near_nm"], id)?,
                });
            }
            if q.spin.as_ref().is_some_and(|s| s.period == 0) {
                return Err(bad(id));
            }
            out.places.insert(id.clone(), q);
        }
        out.check()?;
        Ok(out)
    }
}

/// Share of the way left when the distance to go falls by the same factor in equal times.
fn shrink(far: f64, near: f64, s: f64) -> f64 {
    near * ((1.0 - s) * (far / near).ln_1p()).exp_m1() / far
}

/// The turn of a camera (looks along -Z, +Y up) that looks this way.
pub fn look(way: [f64; 3], up: [f64; 3]) -> Option<Quat> {
    let n = norm(way);
    if n == 0.0 {
        return None;
    }
    let z = way.map(|v| -v / n);
    let cross = |a: [f64; 3], b: [f64; 3]| {
        [
            a[1] * b[2] - a[2] * b[1],
            a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0],
        ]
    };
    let mut x = cross(up, z);
    if norm(x) < 1e-6 {
        // Straight up or down: keep north at the top of the picture.
        x = cross([0.0, 1.0, 0.0], z);
        if norm(x) < 1e-6 {
            x = cross([1.0, 0.0, 0.0], z);
        }
    }
    let n = norm(x);
    let x = x.map(|v| v / n);
    Some(Quat::axes(x, cross(z, x), z))
}

/// Gap between a single-precision number and the next, at this size in meters.
pub fn step32(m: f64) -> f64 {
    let a = (m.abs() as f32).max(f32::MIN_POSITIVE);
    f64::from(f32::from_bits(a.to_bits() + 1)) - f64::from(a)
}

#[cfg(test)]
mod tests {
    use super::*;

    const KM: i128 = 1_000_000_000_000;
    const AU: i128 = 149_597_870_700_000_000_000;

    fn pose(at: V3) -> Pose {
        (at, Quat::ID)
    }

    /// Repeatable numbers without a crate.
    struct Rng(u64);
    impl Rng {
        fn next(&mut self) -> f64 {
            self.0 ^= self.0 << 13;
            self.0 ^= self.0 >> 7;
            self.0 ^= self.0 << 17;
            (self.0 >> 11) as f64 / (1u64 << 53) as f64
        }
        fn turn(&mut self) -> Quat {
            Quat(std::array::from_fn(|_| self.next() - 0.5)).unit()
        }
        fn at(&mut self, m: f64) -> V3 {
            from_meters(std::array::from_fn(|_| (self.next() - 0.5) * m))
        }
    }

    /// Sun, planet on an orbit and turning, a region on the ground, a port and a ship.
    fn system() -> Space {
        let mut s = Space::default();
        let mut add = |id: &str, parent: &str, at: V3, turn: Quat| {
            let mut p = Place::new(parent);
            (p.at, p.turn) = (at, turn);
            s.places.insert(id.into(), p);
        };
        add(
            "system",
            ROOT,
            [3 * AU * 63241, 7, -5],
            Quat::euler([10.0, 20.0, 30.0]),
        );
        add("planet", "system", [0; 3], Quat::euler([23.4, 0.0, 0.0]));
        add(
            "region",
            "planet",
            [6371 * KM, 1, 2],
            Quat::euler([0.0, 90.0, 13.0]),
        );
        add(
            "port",
            "region",
            [1_234_567_891_234, -98_765_432_109, 5],
            Quat::euler([0.0, 0.0, 41.0]),
        );
        add(
            "ship",
            "port",
            [12_345_678_901, 2, 3],
            Quat::euler([3.0, 4.0, 5.0]),
        );
        let p = s.places.get_mut("planet").unwrap();
        p.orbit = Some(Orbit {
            radius: AU,
            period: 31_557_600_000_000_000,
            eccentricity: 0.0167,
            phase: 40.0,
            tilt: 7.0,
            node: 11.0,
        });
        p.spin = Some(Spin {
            period: 86_164_000_000_000,
            axis: [0.0, 0.0, 1.0],
            phase: 0.0,
        });
        s
    }

    #[test]
    fn lengths_are_read_without_rounding() {
        for (text, want) in [
            ("1 mm", 1_000_000),
            ("0.001", 1_000_000),
            ("-2.5 km", -2_500_000_000_000),
            ("149597870700.000000001 m", AU + 1),
            ("1 au", AU),
            ("1.000000000001 ly", 9_460_730_472_590_260_730_472_581),
            ("1.5e11 m", 150_000_000_000_000_000_000),
            ("384,400 km", 384_400 * KM),
            ("250 um", 250_000),
        ] {
            assert_eq!(length(&json!(text), "x"), Ok(want), "{text}");
        }
        assert_eq!(length(&json!(6371000), "x"), Ok(6371 * KM));
        assert_eq!(length(&json!(0.1), "x"), Ok(100_000_000));
        // A plain number that has already lost digits is refused, not trusted.
        assert!(length(&json!(149597870700.0015), "x").is_err());
        for bad in [
            "",
            "km",
            "1 parsnip",
            "--1",
            "1e99",
            "nan",
            "1.2.3",
            "2e27 m",
        ] {
            assert!(length(&json!(bad), "x").is_err(), "{bad}");
        }
        assert_eq!(duration(&json!("23.9 h"), "x"), Ok(86_040_000_000_000));
        assert_eq!(meters(AU + 1), "149597870700.000000001");
        assert_eq!(meters(-1_500_000), "-0.0015");
    }

    #[test]
    fn a_millimeter_is_a_millimeter_at_any_distance() {
        // The addendum's distances, then the Moon, the Sun, and three light years.
        for far in [
            0,
            8_192_000_000_000,
            1000 * KM,
            384_400 * KM,
            AU,
            3 * AU * 63241,
        ] {
            let mut s = Space::default();
            let mut p = Place::new(ROOT);
            p.at = [far, 0, 0];
            p.turn = Quat::euler([17.0, 31.0, 53.0]);
            s.places.insert("set".into(), p);
            let mut q = Place::new("set");
            q.at = [5_000_000_000, 0, 0];
            s.places.insert("ship".into(), q);
            s.origins[0] = Cut {
                frame: i64::MIN,
                place: "set".into(),
                at: [0; 3],
            };
            s.axes = "set".into();
            let before = s.shown("ship", pose([0; 3]), &s.origins[0], 1.0).0;
            s.places.get_mut("ship").unwrap().at[0] += 1_000_000;
            let after = s.shown("ship", pose([0; 3]), &s.origins[0], 1.0).0;
            assert_eq!(sub(after, before), [1_000_000, 0, 0], "at {far} nm");
            // What Blender then stores, in single precision.
            let stored = |v: V3| (loose(v)[0] as f32) as f64;
            assert!((stored(after) - stored(before) - 0.001).abs() < 1e-6);
        }
    }

    #[test]
    fn moving_the_origin_there_and_back_changes_no_bit() {
        let s = system();
        let mut rng = Rng(42);
        let home = Cut {
            frame: 0,
            place: "region".into(),
            at: [0; 3],
        };
        let start = s.shown("ship", pose([0; 3]), &home, 7.0);
        for _ in 0..200 {
            // Wherever the origin goes, everything shifts by the same amount.
            let away = Cut {
                at: rng.at(1e12),
                ..home.clone()
            };
            let shift = |id: &str| {
                let p = pose([0; 3]);
                sub(s.shown(id, p, &home, 7.0).0, s.shown(id, p, &away, 7.0).0)
            };
            let (one, two) = (shift("ship"), shift("port"));
            assert!(
                (0..3).all(|k| (one[k] - two[k]).abs() <= 2),
                "{one:?} {two:?}"
            );
            assert_eq!(s.shown("ship", pose([0; 3]), &home, 7.0), start);
        }
        assert_eq!(
            Space::load(&serde_json::from_str(&s.save().to_string()).unwrap()).unwrap(),
            s
        );
    }

    #[test]
    fn near_things_keep_their_distance_however_far_the_middle_is() {
        let s = system();
        let mut rng = Rng(7);
        let cut = Cut {
            frame: 0,
            place: "port".into(),
            at: [0; 3],
        };
        for i in 0..300 {
            let f = i as f64 * 977.0;
            let (a, b) = (rng.at(200.0), rng.at(200.0));
            let true_gap = size(sub(a, b));
            let pa = s.shown("ship", (a, Quat::ID), &cut, f).0;
            let pb = s.shown("ship", (b, Quat::ID), &cut, f).0;
            assert!((size(sub(pa, pb)) - true_gap).abs() <= 2);
            // Seen from the star, 1 au away, the same two points.
            let pa = s.seen("ship", (a, Quat::ID), "system", f).0;
            let pb = s.seen("ship", (b, Quat::ID), "system", f).0;
            assert!(
                (size(sub(pa, pb)) - true_gap).abs() <= 3,
                "{}",
                size(sub(pa, pb)) - true_gap
            );
        }
    }

    #[test]
    fn a_ship_at_the_port_does_not_tremble_while_the_planet_flies() {
        let mut s = system();
        s.axes = "port".into();
        let cut = Cut {
            frame: 0,
            place: "port".into(),
            at: [0; 3],
        };
        let first = s.shown("ship", pose([0; 3]), &cut, 1.0);
        assert!(!s.alive("ship", &cut), "no keys are needed for it");
        assert!(s.alive("system", &cut), "the star moves");
        for f in [2.0, 1000.5, 1e6, 1e9] {
            assert_eq!(s.shown("ship", pose([0; 3]), &cut, f), first);
        }
    }

    #[test]
    fn there_and_back_through_many_turns() {
        let s = system();
        let mut rng = Rng(99);
        for i in 0..200 {
            let a = (rng.at(1000.0), rng.turn());
            let f = i as f64 * 31.0;
            let up = s.seen("ship", a, "region", f);
            let down = s.seen("region", up, "ship", f);
            assert!(size(sub(down.0, a.0)) <= 4, "{:?}", sub(down.0, a.0));
        }
    }

    #[test]
    fn orbits_close_and_follow_kepler() {
        let o = Orbit {
            radius: AU,
            period: 31_557_600_000_000_000,
            eccentricity: 0.6,
            phase: 0.0,
            tilt: 30.0,
            node: 45.0,
        };
        let at = |t| Space::orbit_of(&o, t);
        assert_eq!(
            at(0),
            at(o.period * 1_000_000),
            "a million years later it is in the same place"
        );
        assert!(
            (size(at(0)) as f64 / AU as f64 - 0.4).abs() < 1e-12,
            "closest point"
        );
        assert!(
            (size(at(o.period / 2)) as f64 / AU as f64 - 1.6).abs() < 1e-12,
            "farthest point"
        );
        // Equal areas in equal times.
        let area = |t: i128| {
            let (a, b) = (loose(at(t)), loose(at(t + o.period / 100_000)));
            norm([
                a[1] * b[2] - a[2] * b[1],
                a[2] * b[0] - a[0] * b[2],
                a[0] * b[1] - a[1] * b[0],
            ])
        };
        let first = area(0);
        for i in 1..20 {
            assert!((area(o.period / 20 * i) / first - 1.0).abs() < 1e-6);
        }
    }

    #[test]
    fn a_path_ends_exactly_where_it_was_told() {
        let mut s = system();
        let stop = |frame: f64, place: &str, at: V3| Stop {
            frame,
            place: place.into(),
            at,
            turn: Quat::ID,
        };
        let end = [3, -4_000_000_001, 1_700_000_000];
        for ease in ["smooth", "linear", "approach", "leave"] {
            let mut p = Place::new(ROOT);
            p.path = Some(Path {
                stops: vec![
                    stop(1.0, "planet", [0, 0, 20_000 * KM]),
                    stop(240.0, "ship", end),
                ],
                ease: ease.into(),
                aim: Some(("ship".into(), [0; 3])),
                up: "port".into(),
                near: 10_000_000_000,
            });
            // In the universe, three light years off, the turns above the ship cost some digits.
            p.parent = "port".into();
            s.places.insert("rig".into(), p);
            s.check().unwrap();
            let gap = |s: &Space, f: f64| size(sub(s.seen("rig", pose([0; 3]), "ship", f).0, end));
            assert!(gap(&s, 240.0) <= 4, "{ease}: {} nm", gap(&s, 240.0));
            assert!(gap(&s, 500.0) <= 4);
            let mut last = i128::MAX;
            for f in 1..=240 {
                let g = gap(&s, f as f64);
                assert!(
                    g <= last.saturating_add(10),
                    "{ease} turns back at frame {f}"
                );
                last = g;
            }
            // It looks at the ship all the way.
            for f in [1.0, 100.0, 239.0] {
                let (at, turn) = s.seen("ship", pose([0; 3]), "rig", f);
                let _ = turn;
                let d = loose(at);
                assert!(
                    d[0].hypot(d[1]) < 1e-6 * norm(d) && d[2] < 0.0,
                    "{ease} {f} {d:?}"
                );
            }
        }
        // A path that waits for itself is refused.
        let mut p = s.places["rig"].clone();
        p.path.as_mut().unwrap().stops[0].place = "rig".into();
        s.places.insert("rig".into(), p);
        assert!(s.check().is_err());
    }

    #[test]
    fn a_change_of_origin_sits_between_two_frames() {
        let mut s = system();
        s.axes = "port".into();
        s.origins = vec![
            Cut {
                frame: i64::MIN,
                place: "planet".into(),
                at: [0; 3],
            },
            Cut {
                frame: 10,
                place: "ship".into(),
                at: [0; 3],
            },
        ];
        s.span = (1, 20);
        let r = s.row("ship");
        let times: Vec<f64> = r.keys.iter().map(|k| k.0).collect();
        assert_eq!(
            times,
            [0.0, 9.48, 9.52, 21.0],
            "a place at rest gets no more keys than it needs"
        );
        assert!(r.keys[1].2 && size(r.keys[1].1 .0) > 6000 * KM && r.keys[2].1 .0 == [0; 3]);
        // Everything jumps by the same amount, so nothing moves in the picture.
        let q = s.row("region");
        let jump = |r: &Row| sub(r.keys[2].1 .0, r.keys[1].1 .0);
        assert!((0..3).all(|k| (jump(&r)[k] - jump(&q)[k]).abs() <= 2));
        assert_eq!(
            s.row("system").keys.len(),
            24,
            "the star moves, seen from here"
        );
    }

    #[test]
    fn damaged_records_are_refused() {
        let good = system().save();
        for (path, bad) in [
            ("/places/ship/at_nm/0", json!("12x")),
            ("/places/ship/at_nm/1", json!(5)),
            ("/places/ship/in", json!("nowhere")),
            ("/places/system/in", json!("ship")),
            ("/version", json!(2)),
            ("/origins/0/frame", json!(4)),
            ("/clock/start_ns", Value::Null),
        ] {
            let mut v = good.clone();
            *v.pointer_mut(path).unwrap() = bad;
            assert!(Space::load(&v).is_err(), "{path}");
        }
    }

    #[test]
    fn single_precision_steps() {
        assert_eq!(step32(8192.0), 0.0009765625);
        assert_eq!(step32(1e6), 0.0625);
    }
}
