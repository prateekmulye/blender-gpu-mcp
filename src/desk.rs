//! Where requests come in: one call at a time works on the scene, and a long
//! one can be started as a job that the client asks about, stops, or finds
//! again after it was away.
//!
//! A job holds the scene until it ends. Every other call that needs the scene
//! is turned away at once with the job's progress, so two writers never mix.

use std::fs;
use std::path::PathBuf;
use std::sync::{Arc, Mutex, MutexGuard};
use std::thread;
use std::time::{Duration, Instant};

use serde_json::{json, Value};

use crate::mcp::{self, Notify};
use crate::session;
use crate::tools::{self, obj, Session, Tool};

/// How many jobs are remembered.
const KEPT: usize = 20;
/// The longest one `wait`: clients give up on a call after about a minute.
const MAX_WAIT: u64 = 50;

#[derive(Clone)]
struct Job {
    id: String,
    tool: String,
    args: Value,
    /// running, done, failed, stopped or interrupted.
    state: String,
    /// The last progress line from Blender.
    at: String,
    said: String,
    started: u64,
    ended: u64,
    /// What it did (session::receipt).
    receipt: Value,
    /// The caller's own name for this request, so asking twice does the work once.
    key: String,
    stopping: bool,
}

impl Job {
    fn to_json(&self) -> Value {
        json!({"id": self.id, "tool": self.tool, "args": self.args, "state": self.state, "at": self.at,
               "said": self.said, "started": self.started, "ended": self.ended,
               "receipt": self.receipt, "key": self.key, "version": tools::VERSION})
    }

    fn from_json(v: &Value) -> Option<Job> {
        let text = |k: &str| v[k].as_str().unwrap_or("").to_string();
        Some(Job {
            id: v["id"].as_str()?.into(),
            tool: v["tool"].as_str()?.into(),
            args: v["args"].clone(),
            state: text("state"),
            at: text("at"),
            said: text("said"),
            started: v["started"].as_u64()?,
            ended: v["ended"].as_u64().unwrap_or(0),
            receipt: v["receipt"].clone(),
            key: text("key"),
            stopping: false,
        })
    }

    fn running(&self) -> bool {
        self.state == "running"
    }

    /// What the client reads about it.
    fn told(&self) -> Value {
        let until = if self.running() {
            session::now()
        } else {
            self.ended
        };
        let mut v = json!({"job": self.id, "tool": self.tool, "state": self.state,
                           "seconds": until.saturating_sub(self.started)});
        if !self.at.is_empty() {
            v["at"] = json!(self.at);
        }
        if self.running() && self.stopping {
            v["stopping"] = json!("at the next safe point");
        }
        if !self.said.is_empty() {
            v["result"] = json!(self.said);
        }
        if !self.receipt.is_null() && !self.running() {
            v["receipt"] = self.receipt.clone();
        }
        v
    }
}

pub struct Desk {
    sess: Mutex<Session>,
    /// Answers what needs no scene (lists, guides) while a job holds the session.
    front: Mutex<Session>,
    jobs: Mutex<Vec<Job>>,
    /// The jobs file is ours to write: this session has the folder.
    owns: Mutex<bool>,
    halt: crate::bridge::Halt,
    /// The request that is running, so the client can take it back.
    running: Mutex<Value>,
    ws: PathBuf,
    structured: bool,
}

fn hold<T>(m: &Mutex<T>) -> MutexGuard<'_, T> {
    m.lock().unwrap_or_else(|e| e.into_inner())
}

impl Desk {
    pub fn new(sess: Session, structured: bool) -> Arc<Desk> {
        let desk = Desk {
            front: Mutex::new(sess.front()),
            halt: sess.bridge.halt.clone(),
            ws: sess.bridge.workspace().to_path_buf(),
            jobs: Mutex::new(Vec::new()),
            owns: Mutex::new(false),
            running: Mutex::new(Value::Null),
            sess: Mutex::new(sess),
            structured,
        };
        desk.settle(&hold(&desk.sess));
        Arc::new(desk)
    }

    fn file(&self) -> PathBuf {
        self.ws.join(".bgmcp").join("jobs.json")
    }

    fn read(&self) -> Vec<Job> {
        fs::read(self.file())
            .ok()
            .and_then(|b| serde_json::from_slice::<Value>(&b).ok())
            .and_then(|v| {
                v.as_array()
                    .map(|a| a.iter().filter_map(Job::from_json).collect())
            })
            .unwrap_or_default()
    }

    fn write(&self, jobs: &[Job]) {
        let rows: Vec<Value> = jobs.iter().map(Job::to_json).collect();
        let _ = session::write_atomic(&self.file(), Value::Array(rows).to_string().as_bytes());
    }

    /// Once the folder is ours, nothing that an earlier session started still runs.
    fn settle(&self, sess: &Session) {
        let mut owns = hold(&self.owns);
        if *owns || sess.wants_folder.is_some() {
            return;
        }
        *owns = true;
        let mut jobs = self.read();
        let mut any = false;
        for j in jobs.iter_mut().filter(|j| j.running()) {
            j.state = "interrupted".into();
            j.ended = session::now();
            any = true;
        }
        if any {
            self.write(&jobs);
        }
        *hold(&self.jobs) = jobs;
    }

    fn now_running(&self) -> Option<Job> {
        hold(&self.jobs).iter().find(|j| j.running()).cloned()
    }

    pub fn has_job(&self) -> bool {
        self.now_running().is_some()
    }

    /// Answer one message. `changed` tells that the list of tools is another one now.
    pub fn handle(
        self: &Arc<Self>,
        msg: &Value,
        changed: &mut bool,
        notify: Notify,
    ) -> Option<Value> {
        let method = msg["method"].as_str().unwrap_or("");
        if msg.get("id").is_none() {
            let which = &msg["params"]["requestId"];
            if method == "notifications/cancelled"
                && !which.is_null()
                && *which == *hold(&self.running)
            {
                self.halt.soon(&self.ws);
            }
            return None;
        }
        if method == "initialize" && *hold(&self.owns) {
            let app = msg["params"]["clientInfo"]["name"].as_str().unwrap_or("");
            crate::lock::note(&self.ws, app, false);
        }
        if method != "tools/call" {
            return mcp::handle(
                &mut hold(&self.front),
                msg,
                self.structured,
                changed,
                notify,
            );
        }
        let params = &msg["params"];
        if let Some(args) = job_args(params) {
            let res = self.job(&args);
            session::proof("job", &args, &res);
            return Some(mcp::reply(&msg["id"], res, self.structured));
        }
        if let Some(job) = self.now_running() {
            if matches!(params["name"].as_str(), Some("guide" | "find_tools")) {
                return mcp::handle(
                    &mut hold(&self.front),
                    msg,
                    self.structured,
                    changed,
                    notify,
                );
            }
            return Some(mcp::reply(&msg["id"], Err(busy(&job)), self.structured));
        }
        let mut sess = hold(&self.sess);
        // A job may have started while this call waited for the one before it.
        if let Some(job) = self.now_running() {
            return Some(mcp::reply(&msg["id"], Err(busy(&job)), self.structured));
        }
        *hold(&self.running) = msg["id"].clone();
        self.halt.clear(&self.ws);
        let out = mcp::handle(&mut sess, msg, self.structured, changed, notify);
        *hold(&self.running) = Value::Null;
        self.halt.clear(&self.ws);
        self.settle(&sess);
        hold(&self.front).enabled = sess.enabled.clone();
        out
    }

    fn job(self: &Arc<Self>, args: &Value) -> Result<tools::Outcome, String> {
        let (args, _) = crate::repair::repair("job", &definition().schema, args.clone())?;
        let args = &args;
        if hold(&self.front)
            .fixed_tools
            .as_ref()
            .is_some_and(|f| !f.contains("job"))
        {
            return Err("job is outside this session's fixed --tools list".into());
        }
        let action = args["action"].as_str().unwrap_or("");
        let owns = *hold(&self.owns);
        if !owns {
            let mut sess = hold(&self.sess);
            match session::claim(&mut sess) {
                Ok(()) => self.settle(&sess),
                // Another session has the folder: say what it is doing.
                Err(_) if matches!(action, "status" | "wait" | "list") => {
                    drop(sess);
                    return look(&|| self.read(), args);
                }
                Err(e) => return Err(e),
            }
        }
        match action {
            "start" => {
                let tool = args["tool"].as_str().ok_or("start needs tool and args")?;
                let key = args["key"].as_str().unwrap_or("");
                self.start(tool, args["args"].clone(), args["minutes"].as_u64(), key)
            }
            "continue" => {
                let job = self.pick(args)?;
                if job.running() {
                    return Ok(tools::simple(job.told()));
                }
                self.run(&job.tool, job.args, args["minutes"].as_u64(), &job.key)
            }
            "stop" => {
                let job = self.pick(args)?;
                if !job.running() {
                    return Err(format!("{} is not running: it is {}", job.id, job.state));
                }
                self.stop(&job, args["now"] == true)
            }
            _ => look(&|| hold(&self.jobs).clone(), args),
        }
    }

    fn pick(&self, args: &Value) -> Result<Job, String> {
        pick(&hold(&self.jobs), args)
    }

    fn start(
        self: &Arc<Self>,
        tool: &str,
        args: Value,
        minutes: Option<u64>,
        key: &str,
    ) -> Result<tools::Outcome, String> {
        if !key.is_empty() {
            let jobs = hold(&self.jobs).clone();
            if let Some(job) = jobs.iter().rev().find(|j| j.key == key) {
                if job.tool != tool || job.args != args {
                    return Err(format!(
                        "Nothing was done: the key {key} already belongs to {} ({}), which asked for something else. Give a new request a new key",
                        job.id, job.tool
                    ));
                }
                let mut v = job.told();
                v["again"] = json!("this key was used before, so nothing was started twice");
                return Ok(tools::simple(v));
            }
        }
        self.run(tool, args, minutes, key)
    }

    fn run(
        self: &Arc<Self>,
        tool: &str,
        args: Value,
        minutes: Option<u64>,
        key: &str,
    ) -> Result<tools::Outcome, String> {
        if let Some(job) = self.now_running() {
            // Asked twice, for example because the first answer got lost: the same job.
            if job.tool == tool && job.args == args {
                return Ok(tools::simple(job.told()));
            }
            return Err(busy(&job));
        }
        let mut sess = hold(&self.sess);
        session::claim(&mut sess)?;
        self.settle(&sess);
        let (tool, fixed, _) = tools::prepare(&sess, tool, args.clone())?;
        let def = tools::validate_call(&sess, &tool, &fixed)?;
        if tool == "job" || !session::works_long(def) {
            return Err(format!("{tool} is quick: call it directly"));
        }
        let mut jobs = hold(&self.jobs);
        if let Some(job) = jobs.iter().find(|j| j.running()) {
            return Err(busy(job));
        }
        let last = jobs
            .iter()
            .filter_map(|j| j.id.strip_prefix("job-")?.parse::<u64>().ok())
            .max();
        let job = Job {
            id: format!("job-{}", last.unwrap_or(0) + 1),
            tool,
            args,
            state: "running".into(),
            at: String::new(),
            said: String::new(),
            started: session::now(),
            ended: 0,
            receipt: Value::Null,
            key: key.into(),
            stopping: false,
        };
        jobs.push(job.clone());
        let extra = jobs.len().saturating_sub(KEPT);
        jobs.drain(..extra);
        self.write(&jobs);
        drop(jobs);
        self.halt.clear(&self.ws);
        drop(sess);
        let (desk, mine) = (self.clone(), job.clone());
        thread::spawn(move || desk.work(mine));
        if let Some(m) = minutes {
            let (desk, id) = (self.clone(), job.id.clone());
            thread::spawn(move || {
                let end = Instant::now() + Duration::from_secs(m * 60);
                while Instant::now() < end {
                    thread::sleep(Duration::from_millis(500));
                    if desk.now_running().is_none_or(|j| j.id != id) {
                        return;
                    }
                }
                if let Some(job) = desk.now_running().filter(|j| j.id == id) {
                    let _ = desk.stop(&job, false);
                }
            });
        }
        let mut v = job.told();
        v["next"] = json!("job wait or status tells how far it is; until it ends, other tools that need the scene are turned away");
        Ok(tools::simple(v))
    }

    fn work(self: &Arc<Self>, job: Job) {
        let mut sess = hold(&self.sess);
        let (desk, id) = (self.clone(), job.id.clone());
        let (ws, tool) = (self.ws.clone(), job.tool.clone());
        let (mut events, mut wrote) = (0u64, Instant::now());
        sess.bridge.progress = Some(Box::new(move |msg: &str| {
            events += 1;
            session::feed(&ws, &tool, "running", msg, events);
            let mut jobs = hold(&desk.jobs);
            if let Some(j) = jobs.iter_mut().find(|j| j.id == id) {
                j.at = msg.to_string();
            }
            if wrote.elapsed() > Duration::from_secs(1) {
                wrote = Instant::now();
                desk.write(&jobs);
            }
        }));
        sess.receipt = Value::Null;
        sess.bridge.stopped = false;
        // A job that breaks must not leave the scene taken for good.
        let run = || tools::call(&mut sess, &job.tool, job.args.clone());
        let res =
            std::panic::catch_unwind(std::panic::AssertUnwindSafe(run)).unwrap_or_else(|_| {
                sess.depth = 0;
                Err("the server hit an internal error in this job".into())
            });
        sess.bridge.progress = None;
        let halted = self.halt.asked();
        self.halt.clear(&self.ws);
        let state = match &res {
            Ok(_) => "done",
            Err(_) if halted || sess.bridge.stopped => "stopped",
            Err(_) => "failed",
        };
        session::feed(
            &self.ws,
            &job.tool,
            if res.is_ok() { "done" } else { "error" },
            "",
            0,
        );
        let mut jobs = hold(&self.jobs);
        if let Some(j) = jobs.iter_mut().find(|j| j.id == job.id) {
            j.state = state.into();
            j.ended = session::now();
            j.receipt = sess.receipt.clone();
            j.said = match res {
                Ok(o) => o.text,
                Err(e) => e,
            };
        }
        self.write(&jobs);
    }

    fn stop(&self, job: &Job, now: bool) -> Result<tools::Outcome, String> {
        if let Some(j) = hold(&self.jobs).iter_mut().find(|j| j.id == job.id) {
            j.stopping = true;
        }
        let steps = session::stops_between_steps(&job.tool, &job.args);
        if now {
            self.halt.now()?;
        } else {
            self.halt.soon(&self.ws);
        }
        let end = Instant::now() + Duration::from_secs(20);
        while Instant::now() < end && self.now_running().is_some_and(|j| j.id == job.id) {
            thread::sleep(Duration::from_millis(100));
        }
        let job = self.pick(&json!({"job": job.id}))?;
        let mut v = job.told();
        if job.running() {
            v["note"] = json!(if steps {
                "it stops as soon as the picture it is on is finished"
            } else {
                "Blender cannot pause this work half way, so it runs to its end. stop with now:true closes Blender instead; the scene then comes back as it was before the job"
            });
        }
        Ok(tools::simple(v))
    }

    /// The client is gone. A job that runs is finished anyway, unless a new session
    /// asks for the folder: then it stops where it can be continued.
    pub fn leave(self: &Arc<Self>) {
        if self.has_job() {
            crate::lock::note(&self.ws, "", true);
        }
        let mut asked = false;
        while self.has_job() {
            if !asked && crate::lock::wanted(&self.ws) {
                asked = true;
                self.halt.soon(&self.ws);
            }
            thread::sleep(Duration::from_millis(100));
        }
        let mut sess = hold(&self.sess);
        crate::session::finish(&mut sess);
        sess.bridge.close();
    }
}

fn busy(job: &Job) -> String {
    let at = if job.at.is_empty() {
        String::new()
    } else {
        format!(", {}", job.at)
    };
    format!(
        "Nothing was done: {} is still working on this scene ({}{at}). Use job {{\"action\":\"wait\"}} until it ends, or job {{\"action\":\"stop\"}}",
        job.id, job.tool
    )
}

/// The job that is meant: by its id, or else the running or latest one.
fn pick(jobs: &[Job], args: &Value) -> Result<Job, String> {
    let found = match args["job"].as_str() {
        Some(id) => jobs.iter().find(|j| j.id == id),
        None => jobs.iter().find(|j| j.running()).or(jobs.last()),
    };
    found.cloned().ok_or_else(|| {
        let ids: Vec<&str> = jobs.iter().map(|j| j.id.as_str()).collect();
        match args["job"].as_str() {
            Some(id) if !ids.is_empty() => {
                format!("no job {id}. There are: {}", ids.join(", "))
            }
            _ => "no job was started in this folder yet: job {\"action\":\"start\",\"tool\":…,\"args\":…}".into(),
        }
    })
}

fn look(jobs: &dyn Fn() -> Vec<Job>, args: &Value) -> Result<tools::Outcome, String> {
    if args["action"] == "list" {
        let rows: Vec<Value> = jobs()
            .iter()
            .rev()
            .map(|j| {
                let mut v = j.told();
                let row = v.as_object_mut().unwrap();
                row.remove("result");
                row.remove("receipt");
                v
            })
            .collect();
        return Ok(tools::simple(json!({"jobs": rows})));
    }
    let mut job = pick(&jobs(), args)?;
    if args["action"] == "wait" {
        let end = Instant::now()
            + Duration::from_secs(args["seconds"].as_u64().unwrap_or(25).min(MAX_WAIT));
        while job.running() && Instant::now() < end {
            thread::sleep(Duration::from_millis(100));
            job = pick(&jobs(), &json!({"job": job.id}))?;
        }
    }
    let mut v = job.told();
    if matches!(job.state.as_str(), "interrupted" | "stopped") {
        let how = if session::continues(&job.tool, &job.args) {
            "continue renders only the pictures that are missing, as long as the scene is still the same. In an open window it renders all of them again: to make only the others, go on as the error says"
        } else {
            "continue runs it again from its start"
        };
        // The add-on ends its reply with this when it was the artist who stopped the render.
        let theirs = job.said.contains("Ask the artist before you render again");
        v["next"] = json!(if theirs {
            format!("ask the artist first. Then {how}")
        } else {
            how.to_string()
        });
    }
    Ok(tools::simple(v))
}

pub fn is_job(msg: &Value) -> bool {
    msg["method"] == "tools/call" && job_args(&msg["params"]).is_some()
}

/// The arguments when a call is for the job tool, straight or through run_tool.
fn job_args(params: &Value) -> Option<Value> {
    let args = params["arguments"].clone();
    match params["name"].as_str()? {
        "job" => Some(args),
        "run_tool" if args["tool"] == "job" => Some(args["args"].clone()),
        _ => None,
    }
}

pub fn definition() -> Tool {
    Tool::new("render", "job", "Run a long call (rendering, baking, simulating) in the background. start {tool, args} answers at once with a job id. status or wait (up to 50 seconds) tells how far it is and gives the result; stop ends it at the next safe point; continue picks up one that was stopped or interrupted, also in a later session, and a picture sequence then renders only what is missing (in an open window all of it). minutes stops it when the time is up.",
        obj(json!({
            "action": {"type":"string","enum":["start","status","wait","stop","continue","list"]},
            "tool": {"type":"string","minLength":1,"maxLength":60,"description":"The tool to run, for start."},
            "args": {"type":"object","description":"Its arguments, as in a direct call."},
            "job": {"type":"string","minLength":1,"maxLength":20,"description":"Job id. Without it: the running or latest one."},
            "seconds": {"type":"integer","minimum":1,"maximum":MAX_WAIT,"description":"How long wait waits at most (25)."},
            "minutes": {"type":"integer","minimum":1,"maximum":10080,"description":"Stop the job when it has run this long."},
            "key": {"type":"string","minLength":1,"maxLength":80,"description":"start: your own name for this request. Asked again with the same key, it gives that job and starts nothing twice."},
            "now": {"type":"boolean","description":"stop: close Blender at once. The scene comes back as it was before the job."},
        }), &["action"])).op("")
}
