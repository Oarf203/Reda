#![windows_subsystem = "windows"]
use std::{env, path::Path, process::Command};

#[tauri::command]
fn engine_ping(window: tauri::Window) -> Result<serde_json::Value, String> {
    let mut cmd = Command::new(env::var_os("REDA_PYTHON").unwrap_or_else(|| "python".into()));
    #[cfg(windows)] {
        use std::os::windows::process::CommandExt;
        cmd.creation_flags(0x08000000);
    }
    let output = cmd.args(["-B", "-m", "reda.engine", "--ping"])
        .current_dir(Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap())
        .output().map_err(|e| e.to_string())?;
    if !output.status.success() { return Err(String::from_utf8_lossy(&output.stderr).into_owned()); }
    let reply: serde_json::Value = serde_json::from_slice(&output.stdout).map_err(|e| e.to_string())?;
    if reply["ok"] != true { return Err(format!("Invalid reply: {reply}")); }
    window.set_title("Reda - engine online").map_err(|e| e.to_string())?;
    Ok(reply)
}

#[tauri::command]
async fn dashboard(action: String, project: String, stage: String, artifact: String) -> Result<serde_json::Value, String> {
    tauri::async_runtime::spawn_blocking(move || {
        let mut cmd = Command::new(env::var_os("REDA_PYTHON").unwrap_or_else(|| "python".into()));
        #[cfg(windows)] { use std::os::windows::process::CommandExt; cmd.creation_flags(0x08000000); }
        let output = cmd.args(["-B", "-m", "reda.engine.dashboard", &action, &project, &stage, &artifact])
            .current_dir(Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap()).output().map_err(|e| e.to_string())?;
        let reply = serde_json::from_slice(&output.stdout).map_err(|_| String::from_utf8_lossy(&output.stderr).into_owned())?;
        if output.status.success() { Ok(reply) } else { Err(format!("{reply}")) }
    }).await.map_err(|e| e.to_string())?
}

#[tauri::command]
async fn ask_stream(project: String, stage: String, artifact: String, updates: tauri::ipc::Channel<String>) -> Result<serde_json::Value,String> {
    use std::io::{BufRead, BufReader};
    use std::process::Stdio;
    tauri::async_runtime::spawn_blocking(move || {
        let mut cmd=Command::new(env::var_os("REDA_PYTHON").unwrap_or_else(|| "python".into()));
        #[cfg(windows)] { use std::os::windows::process::CommandExt; cmd.creation_flags(0x08000000); }
        let mut child=cmd.args(["-B","-u","-m","reda.engine.dashboard","ask",&project,&stage,&artifact])
            .env("REDA_STREAM_SCOPE",&stage).current_dir(Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap())
            .stdout(Stdio::piped()).spawn().map_err(|e|e.to_string())?;
        let mut result=serde_json::Value::Null;
        for line in BufReader::new(child.stdout.take().unwrap()).lines() {
            let value:serde_json::Value=serde_json::from_str(&line.map_err(|e|e.to_string())?).map_err(|e|e.to_string())?;
            if let Some(delta)=value.get("delta").and_then(|v|v.as_str()) {let _=updates.send(delta.to_string());} else {result=value;}
        }
        if child.wait().map_err(|e|e.to_string())?.success() && result.is_object(){Ok(result)}else{Err(result.to_string())}
    }).await.map_err(|e|e.to_string())?
}

fn main() {
    tauri::Builder::default().invoke_handler(tauri::generate_handler![engine_ping, dashboard, ask_stream])
        .run(tauri::generate_context!()).expect("Reda startup failed");
}