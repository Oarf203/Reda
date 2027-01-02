#![windows_subsystem = "windows"]
use std::{env, path::Path, process::Command};
use std::sync::{Mutex,OnceLock};

static CANVAS_LOCK: Mutex<()> = Mutex::new(());
static CANVAS_OWNER: OnceLock<String> = OnceLock::new();

struct Launcher {
    version: String,
    exe: String,
}

#[tauri::command]
fn build_info(app: tauri::AppHandle, launcher: tauri::State<'_, Option<Launcher>>) -> serde_json::Value {
    match launcher.inner() {
        Some(info) => serde_json::json!({"version": info.version, "exe": info.exe, "portable": true}),
        None => serde_json::json!({"version": app.package_info().version.to_string(), "exe": env::current_exe().ok(), "portable": false}),
    }
}

fn canvas_owner() -> &'static String {
    CANVAS_OWNER.get_or_init(|| {
        let stamp = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap_or_default();
        format!("{}-{}", std::process::id(), stamp.as_nanos())
    })
}

fn release_views() {
    let _guard = CANVAS_LOCK.lock().unwrap_or_else(|e| e.into_inner());
    if let Some(owner) = CANVAS_OWNER.get() {
        let mut cmd = Command::new(env::var_os("REDA_PYTHON").unwrap_or_else(|| "python".into()));
        #[cfg(windows)] { use std::os::windows::process::CommandExt; cmd.creation_flags(0x08000000); }
        let _ = cmd.env_remove("REDA_GATEWAY_TOKEN").args(["-B", "-m", "reda.ops.canvas_bridge"])
            .env("REDA_VIEW_OWNER",owner).current_dir(engine_root()).output();
    }
}

fn engine_root() -> std::path::PathBuf {
    env::var_os("REDA_ENGINE_ROOT").map(std::path::PathBuf::from)
        .unwrap_or_else(|| {
            // Portable builds ship the engine beside the shell, not at the build host's path.
            if option_env!("REDA_PORTABLE_BUILD").is_some() {
                env::current_exe().expect("shell location").parent().unwrap().to_owned()
            } else {
                Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap().to_owned()
            }
        })
}

#[tauri::command]
fn engine_ping(window: tauri::Window) -> Result<serde_json::Value, String> {
    let mut cmd = Command::new(env::var_os("REDA_PYTHON").unwrap_or_else(|| "python".into()));
    #[cfg(windows)] {
        use std::os::windows::process::CommandExt;
        cmd.creation_flags(0x08000000);
    }
    let output = cmd.env_remove("REDA_GATEWAY_TOKEN").args(["-B", "-m", "reda.engine", "--ping"])
        .current_dir(engine_root())
        .output().map_err(|e| e.to_string())?;
    if !output.status.success() { return Err(String::from_utf8_lossy(&output.stderr).into_owned()); }
    let reply: serde_json::Value = serde_json::from_slice(&output.stdout).map_err(|e| e.to_string())?;
    if reply["ok"] != true { return Err(format!("Invalid reply: {reply}")); }
    window.set_title("Reda Workspace").map_err(|e| e.to_string())?;
    Ok(reply)
}

#[tauri::command]
async fn dashboard(action: String, project: String, stage: String, artifact: String) -> Result<serde_json::Value, String> {
    tauri::async_runtime::spawn_blocking(move || {
        let _guard = if matches!(action.as_str(),"gateway"|"canvas_connect"|"canvas_disconnect"|"canvas_sync"|"canvas_locate"|"canvas_3d") {
            Some(CANVAS_LOCK.lock().map_err(|e|e.to_string())?)
        } else {None};
        let mut cmd = Command::new(env::var_os("REDA_PYTHON").unwrap_or_else(|| "python".into()));
        if action != "gateway" {
            cmd.env_remove("REDA_GATEWAY_TOKEN");
        }
        if matches!(action.as_str(),"canvas_connect"|"canvas_sessions") {
            cmd.env("REDA_VIEW_OWNER",canvas_owner());
        }
        #[cfg(windows)] { use std::os::windows::process::CommandExt; cmd.creation_flags(0x08000000); }
        cmd.args(["-B", "-m", "reda.engine.dashboard", &action, &project, &stage])
            .current_dir(engine_root());
        // Keep credentials and private engineering inputs off the process command line.
        let output = if action.starts_with("module_") || action.starts_with("reuse_")
            || matches!(action.as_str(), "synthesis_plan" | "synthesis_publish" | "gateway" | "understand" | "engineering_decide" | "engineering_session" | "engineering_apply_candidate" | "sim_plan" | "sim_run" | "sim_import_model" | "save_profile" | "configure" | "archify_preview" | "archify_export" | "security_grant" | "review_submit" | "chat_respond") {
            use std::{io::Write, process::Stdio};
            if artifact.len() > 524288 {
                return Err("请求输入超过 512 KiB，请缩小范围".into());
            }
            let mut child = cmd.arg("--stdin").stdin(Stdio::piped())
                .stdout(Stdio::piped()).stderr(Stdio::piped()).spawn().map_err(|e| e.to_string())?;
            let sent = child.stdin.take().ok_or("无法传递请求输入")?.write_all(artifact.as_bytes());
            let reply = child.wait_with_output().map_err(|e| e.to_string())?;
            sent.map_err(|e| e.to_string())?;
            reply
        } else {
            cmd.arg(&artifact).output().map_err(|e| e.to_string())?
        };
        let reply = serde_json::from_slice(&output.stdout).map_err(|_| String::from_utf8_lossy(&output.stderr).into_owned())?;
        if output.status.success() { Ok(reply) } else { Err(format!("{reply}")) }
    }).await.map_err(|e| e.to_string())?
}

#[tauri::command]
async fn ask_stream(project: String, stage: String, artifact: String, action: Option<String>, updates: tauri::ipc::Channel<serde_json::Value>) -> Result<serde_json::Value,String> {
    use std::io::{BufRead, BufReader, Write};
    use std::process::Stdio;
    tauri::async_runtime::spawn_blocking(move || {
        let mut cmd=Command::new(env::var_os("REDA_PYTHON").unwrap_or_else(|| "python".into()));
        #[cfg(windows)] { use std::os::windows::process::CommandExt; cmd.creation_flags(0x08000000); }
        let operation = match action.as_deref() {
            None | Some("ask") => "ask",
            Some("chat_respond") => "chat_respond",
            Some("continue_run") => "continue_run",
            _ => return Err("无效的对话操作".into()),
        };
        if artifact.len() > 524288 {
            return Err("对话输入超过 512 KiB".into());
        }
        let mut child=cmd.env_remove("REDA_GATEWAY_TOKEN").args(["-B","-u","-m","reda.engine.dashboard",operation,&project,&stage,"--stdin"])
            .env("REDA_STREAM_SCOPE",&stage).env("REDA_TOOL_PROGRESS","1").current_dir(engine_root())
            .stdin(Stdio::piped()).stdout(Stdio::piped()).spawn().map_err(|e|e.to_string())?;
        let sent = child.stdin.take().ok_or("无法传递对话输入")?.write_all(artifact.as_bytes());
        let mut result=serde_json::Value::Null;
        for line in BufReader::new(child.stdout.take().unwrap()).lines() {
            let value:serde_json::Value=serde_json::from_str(&line.map_err(|e|e.to_string())?).map_err(|e|e.to_string())?;
            if value["delta"].is_string() || value["tool_progress"].is_object() {
                let _ = updates.send(value);
            } else {
                result = value;
            }
        }
        let status = child.wait().map_err(|e|e.to_string())?;
        sent.map_err(|e|e.to_string())?;
        if status.success() && result.is_object(){Ok(result)}else{Err(result.to_string())}
    }).await.map_err(|e|e.to_string())?
}

fn main() {
    // Consume launcher metadata before starting WebView or engine subprocesses.
    let launcher = if option_env!("REDA_PORTABLE_BUILD").is_some() {
        env::var("REDA_LAUNCHER_VERSION").ok().zip(env::var("REDA_LAUNCHER_EXE").ok())
            .map(|(version, exe)| Launcher { version, exe })
    } else { None };
    env::remove_var("REDA_LAUNCHER_VERSION");
    env::remove_var("REDA_LAUNCHER_EXE");
    tauri::Builder::default().manage(launcher)
        .invoke_handler(tauri::generate_handler![build_info, engine_ping, dashboard, ask_stream])
        .on_window_event(|_,event| {
            if matches!(event,tauri::WindowEvent::Destroyed) {release_views();}
        })
        .run(tauri::generate_context!()).expect("Reda startup failed");
}
