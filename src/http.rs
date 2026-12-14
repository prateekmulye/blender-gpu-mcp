//! Optional MCP over Streamable HTTP, for a server that outlives the client.
//!
//! `serve --http` keeps one Blender session (and its `.bgmcp/` journal,
//! autosave and project notes) alive across Claude Code restarts, and lets
//! several clients share it; calls are serialized. stdio stays the default.
//!
//! Shape: Streamable HTTP as in MCP 2025-11-25, without the optional parts
//! that 2026-07-28 removed (no `Mcp-Session-Id`, no GET stream, no
//! resumability). One endpoint, `POST /mcp`, one request per connection.
//! A `tools/call` from a client that accepts `text/event-stream` gets an SSE
//! response carrying its progress notifications, then the result.
//!
//! Safety: binds 127.0.0.1 only; checks Host and Origin (DNS rebinding);
//! requires `Authorization: Bearer <token>` from the 0600 token file;
//! bounded headers and bodies; at most 16 connections at once.

use std::io::{self, BufRead, BufReader, Read, Write};
use std::net::{TcpListener, TcpStream};
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::{Arc, Mutex};
use std::thread;
use std::time::Duration;

use serde_json::{json, Value};

use crate::mcp;
use crate::tools::Session;

const MAX_HEADERS: usize = 16 << 10;
const MAX_BODY: usize = 4 << 20;
const MAX_CONNS: usize = 16;

struct Request {
    method: String,
    path: String,
    headers: Vec<(String, String)>,
    body: Vec<u8>,
}

impl Request {
    fn header(&self, name: &str) -> Option<&str> {
        self.headers
            .iter()
            .find(|(k, _)| k.eq_ignore_ascii_case(name))
            .map(|(_, v)| v.as_str())
    }
}

fn read_request(stream: &TcpStream) -> Result<Request, (u16, &'static str)> {
    let mut r = BufReader::new(stream);
    let mut head = Vec::new();
    loop {
        let mut line = Vec::new();
        let n = (&mut r)
            .take((MAX_HEADERS - head.len().min(MAX_HEADERS)) as u64 + 1)
            .read_until(b'\n', &mut line)
            .map_err(|_| (400, "bad request"))?;
        if n == 0 {
            return Err((400, "bad request"));
        }
        head.extend_from_slice(&line);
        if head.len() > MAX_HEADERS {
            return Err((431, "headers too large"));
        }
        if line == b"\r\n" || line == b"\n" {
            break;
        }
    }
    let text = String::from_utf8(head).map_err(|_| (400, "bad request"))?;
    let mut lines = text.lines();
    let mut first = lines.next().unwrap_or("").split(' ');
    let method = first.next().unwrap_or("").to_string();
    let path = first.next().unwrap_or("").to_string();
    let headers: Vec<(String, String)> = lines
        .filter_map(|l| l.split_once(':'))
        .map(|(k, v)| (k.trim().to_string(), v.trim().to_string()))
        .collect();
    let mut req = Request {
        method,
        path,
        headers,
        body: Vec::new(),
    };
    if req.header("transfer-encoding").is_some() {
        return Err((411, "send Content-Length"));
    }
    let len: usize = match req.header("content-length") {
        Some(v) => v.parse().map_err(|_| (400, "bad Content-Length"))?,
        None => 0,
    };
    if len > MAX_BODY {
        return Err((413, "request too large"));
    }
    req.body = vec![0; len];
    r.read_exact(&mut req.body)
        .map_err(|_| (400, "short body"))?;
    Ok(req)
}

fn eq_ct(a: &[u8], b: &[u8]) -> bool {
    if a.len() != b.len() {
        return false;
    }
    a.iter().zip(b).fold(0u8, |acc, (x, y)| acc | (x ^ y)) == 0
}

/// Host and Origin must name this loopback server (blocks DNS rebinding),
/// and the bearer token must match.
fn check(req: &Request, port: u16, token: &str) -> Result<(), (u16, &'static str)> {
    let local = [
        format!("127.0.0.1:{port}"),
        format!("localhost:{port}"),
        format!("[::1]:{port}"),
    ];
    match req.header("host") {
        Some(h) if local.iter().any(|l| l.eq_ignore_ascii_case(h)) => {}
        _ => return Err((403, "forbidden host")),
    }
    if let Some(o) = req.header("origin") {
        if !local
            .iter()
            .any(|l| o.eq_ignore_ascii_case(&format!("http://{l}")))
        {
            return Err((403, "forbidden origin"));
        }
    }
    let given = req
        .header("authorization")
        .and_then(|a| a.strip_prefix("Bearer "))
        .unwrap_or("");
    if !eq_ct(given.as_bytes(), token.as_bytes()) {
        return Err((401, "missing or wrong bearer token"));
    }
    if req.path != "/mcp" {
        return Err((404, "not found; the MCP endpoint is /mcp"));
    }
    if req.method != "POST" {
        return Err((405, "POST only"));
    }
    if let Some(v) = req.header("mcp-protocol-version") {
        if !mcp::PROTOCOL_VERSIONS.contains(&v) {
            return Err((400, "unsupported MCP-Protocol-Version"));
        }
    }
    Ok(())
}

fn status_text(code: u16) -> &'static str {
    match code {
        200 => "OK",
        202 => "Accepted",
        400 => "Bad Request",
        401 => "Unauthorized",
        403 => "Forbidden",
        404 => "Not Found",
        405 => "Method Not Allowed",
        411 => "Length Required",
        413 => "Payload Too Large",
        431 => "Request Header Fields Too Large",
        _ => "Service Unavailable",
    }
}

fn respond(stream: &mut TcpStream, code: u16, ctype: &str, body: &[u8]) -> io::Result<()> {
    let mut head = format!(
        "HTTP/1.1 {code} {}\r\nContent-Length: {}\r\nConnection: close\r\nCache-Control: no-store\r\n",
        status_text(code),
        body.len()
    );
    if !ctype.is_empty() {
        head.push_str(&format!("Content-Type: {ctype}\r\n"));
    }
    match code {
        401 => head.push_str("WWW-Authenticate: Bearer\r\n"),
        405 => head.push_str("Allow: POST\r\n"),
        _ => {}
    }
    head.push_str("\r\n");
    stream.write_all(head.as_bytes())?;
    stream.write_all(body)?;
    stream.flush()
}

fn error_body(msg: &str) -> Vec<u8> {
    json!({"jsonrpc":"2.0","id":null,"error":{"code":-32600,"message":msg}})
        .to_string()
        .into_bytes()
}

fn sse(stream: &mut TcpStream, v: &Value) -> io::Result<()> {
    stream.write_all(format!("event: message\ndata: {v}\n\n").as_bytes())?;
    stream.flush()
}

fn serve_one(
    mut stream: TcpStream,
    sess: &Mutex<Session>,
    port: u16,
    token: &str,
    structured: bool,
) -> io::Result<()> {
    stream.set_read_timeout(Some(Duration::from_secs(30)))?;
    let req = match read_request(&stream) {
        Ok(r) => r,
        Err((code, msg)) => {
            return respond(&mut stream, code, "application/json", &error_body(msg))
        }
    };
    if let Err((code, msg)) = check(&req, port, token) {
        return respond(&mut stream, code, "application/json", &error_body(msg));
    }
    let msg: Value = match serde_json::from_slice(&req.body) {
        Ok(v @ Value::Object(_)) => v,
        _ => {
            return respond(
                &mut stream,
                400,
                "application/json",
                &error_body("body must be one JSON-RPC message"),
            )
        }
    };
    if msg.get("id").is_none() {
        return respond(&mut stream, 202, "", b""); // a notification
    }
    let wants_sse = req
        .header("accept")
        .is_some_and(|a| a.contains("text/event-stream"))
        && msg["method"] == "tools/call";
    let mut s = sess.lock().unwrap_or_else(|e| e.into_inner());
    let mut changed = false;
    if wants_sse {
        stream.write_all(
            b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nCache-Control: no-store\r\nX-Accel-Buffering: no\r\nConnection: close\r\n\r\n",
        )?;
        let mut out = stream.try_clone()?;
        let notify: mcp::Notify = Box::new(move |v: &Value| {
            let _ = sse(&mut out, v);
        });
        if let Some(r) = mcp::handle(&mut s, &msg, structured, &mut changed, notify) {
            sse(&mut stream, &r)?;
        }
        Ok(())
    } else {
        let r = mcp::handle(
            &mut s,
            &msg,
            structured,
            &mut changed,
            Box::new(|_: &Value| {}),
        );
        drop(s);
        let body = r.map(|v| v.to_string()).unwrap_or_default();
        respond(&mut stream, 200, "application/json", body.as_bytes())
    }
}

/// Accept connections until the process ends. Calls run one at a time.
pub fn serve(
    listener: TcpListener,
    sess: Session,
    token: String,
    structured: bool,
) -> io::Result<()> {
    let port = listener.local_addr()?.port();
    let sess = Arc::new(Mutex::new(sess));
    let token = Arc::new(token);
    let active = Arc::new(AtomicUsize::new(0));
    for stream in listener.incoming() {
        let Ok(mut stream) = stream else { continue };
        if active.load(Ordering::SeqCst) >= MAX_CONNS {
            let _ = respond(&mut stream, 503, "application/json", &error_body("busy"));
            continue;
        }
        active.fetch_add(1, Ordering::SeqCst);
        let (sess, token, active) = (sess.clone(), token.clone(), active.clone());
        thread::spawn(move || {
            let _ = serve_one(stream, &sess, port, &token, structured);
            active.fetch_sub(1, Ordering::SeqCst);
        });
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::bridge::{Bridge, Mode};

    fn start() -> u16 {
        let ws = std::env::temp_dir().join(format!("bgmcp-http-{}", std::process::id()));
        std::fs::create_dir_all(&ws).unwrap();
        let mut s = Session::new(
            Bridge::new(Mode::Live { port: 0 }, ws.clone()),
            &["all".into()],
            None,
        );
        s.durable = Some(crate::session::Durable::open(&ws, true));
        let l = TcpListener::bind(("127.0.0.1", 0)).unwrap();
        let port = l.local_addr().unwrap().port();
        thread::spawn(move || serve(l, s, "t".repeat(64), false));
        port
    }

    fn post(port: u16, headers: &str, body: &str) -> (u16, String) {
        let mut c = TcpStream::connect(("127.0.0.1", port)).unwrap();
        write!(
            c,
            "POST /mcp HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nContent-Length: {}\r\n{headers}\r\n{body}",
            body.len()
        )
        .unwrap();
        let mut out = String::new();
        c.read_to_string(&mut out).unwrap();
        let code = out[9..12].parse().unwrap();
        (code, out)
    }

    #[test]
    fn auth_origin_and_streaming() {
        let port = start();
        let auth = format!("Authorization: Bearer {}\r\n", "t".repeat(64));
        let list = r#"{"jsonrpc":"2.0","id":1,"method":"tools/list"}"#;
        assert_eq!(post(port, "", list).0, 401);
        assert_eq!(post(port, "Authorization: Bearer nope\r\n", list).0, 401);
        let evil = format!("{auth}Origin: http://evil.example\r\n");
        assert_eq!(post(port, &evil, list).0, 403);
        let (code, out) = post(port, &auth, list);
        assert_eq!(code, 200, "{out}");
        assert!(out.contains("\"checkpoint\"") && out.contains("application/json"));
        let note = r#"{"jsonrpc":"2.0","method":"notifications/initialized"}"#;
        assert_eq!(post(port, &auth, note).0, 202);
        assert_eq!(post(port, &auth, "[1,2]").0, 400);
        // A batch of Rust-only steps streams its progress over SSE, then the result.
        let call = r#"{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"batch","_meta":{"progressToken":7},"arguments":{"steps":[{"tool":"project","args":{"action":"get"}}]}}}"#;
        let sse_h = format!("{auth}Accept: application/json, text/event-stream\r\n");
        let (code, out) = post(port, &sse_h, call);
        assert_eq!(code, 200);
        assert!(out.contains("text/event-stream"), "{out}");
        let p = out.find("notifications/progress").expect("progress event");
        let r = out.find("\"id\":2").expect("result event");
        assert!(p < r, "progress must come before the result");
        // Wrong host (DNS rebinding) is refused even with the token.
        let mut c = TcpStream::connect(("127.0.0.1", port)).unwrap();
        write!(
            c,
            "POST /mcp HTTP/1.1\r\nHost: evil.example\r\n{auth}Content-Length: 2\r\n\r\n{{}}"
        )
        .unwrap();
        let mut o = String::new();
        c.read_to_string(&mut o).unwrap();
        assert!(o.starts_with("HTTP/1.1 403"), "{o}");
    }
}
