use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use nova_desktop_lib::error::NovaError;
use nova_desktop_lib::ipc::{
    AgentSubmitResponse, AgentTaskDetailResponse, CancelConversationResponse,
    ConversationDetailResponse, EmergencyStopResponse, EventEnvelope, SettingsResponse,
    SubmitConversationResponse, ToolsListResponse, VoiceAudioTestResponse, VoiceDevicesResponse,
    VoiceStatusResponse,
};
use nova_desktop_lib::lifecycle::{
    NoopSink, ServiceSnapshot, Supervisor, SupervisorSink, SupervisorState,
};
use nova_desktop_lib::process_manager::SidecarLaunchConfig;

struct TempDataGuard(PathBuf);

impl TempDataGuard {
    fn new(name: &str) -> Self {
        let dir = std::env::temp_dir().join(format!(
            "nova_test_{name}_{}",
            uuid::Uuid::new_v4().simple()
        ));
        std::fs::create_dir_all(&dir).expect("create temp data dir");
        Self(dir)
    }

    fn path(&self) -> &PathBuf {
        &self.0
    }
}

impl Drop for TempDataGuard {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.0);
    }
}

fn test_config_with_data(data_dir: &Path) -> SidecarLaunchConfig {
    let mut cfg = SidecarLaunchConfig::discover_dev_default()
        .expect("Python intelligence venv should exist at apps/intelligence/.venv");
    cfg.env.push((
        "NOVA_DATA_DIR".to_string(),
        data_dir.to_string_lossy().to_string(),
    ));
    cfg
}

fn is_pid_alive(pid: u32) -> bool {
    #[cfg(windows)]
    {
        let output = std::process::Command::new("tasklist")
            .args(["/FI", &format!("PID eq {pid}"), "/NH"])
            .output();
        if let Ok(out) = output {
            let stdout = String::from_utf8_lossy(&out.stdout);
            return stdout.contains(&pid.to_string());
        }
        false
    }
    #[cfg(not(windows))]
    {
        let _ = pid;
        false
    }
}

fn kill_pid(pid: u32) {
    #[cfg(windows)]
    {
        let _ = std::process::Command::new("taskkill")
            .args(["/F", "/PID", &pid.to_string()])
            .output();
    }
    #[cfg(not(windows))]
    {
        let _ = std::process::Command::new("kill")
            .args(["-9", &pid.to_string()])
            .output();
    }
}

#[tokio::test]
async fn python_sidecar_handshake_echo_health_and_clean_shutdown() {
    let data = TempDataGuard::new("hs");
    let config = test_config_with_data(data.path());
    let supervisor = Supervisor::new(config, Arc::new(NoopSink));

    let snapshot = supervisor
        .start()
        .await
        .expect("Supervisor should start Python and complete handshake");
    assert!(
        matches!(
            snapshot.state,
            SupervisorState::Ready | SupervisorState::Degraded
        ),
        "Unexpected state after start: {:?}",
        snapshot.state
    );
    let pid = snapshot.pid.expect("Python PID should be present");
    assert!(is_pid_alive(pid), "Python PID {pid} should be running");

    let hs = snapshot
        .handshake
        .expect("Handshake result should be cached");
    assert_eq!(hs.protocol_version, "1.1");
    assert!(hs.methods.contains(&"agent.echo".to_string()));
    assert!(hs.methods.contains(&"conversation.submit".to_string()));

    let echo = supervisor
        .send_echo("M1 cross-process integration".to_string())
        .await
        .expect("agent.echo round-trip should succeed");
    assert_eq!(echo.echo, "M1 cross-process integration");
    assert_eq!(echo.pid, pid);

    let health = supervisor
        .check_health()
        .await
        .expect("system.health should succeed");
    assert_eq!(health.ollama.target_model, "qwen3.5:9b");

    supervisor.shutdown().await;
    let after = supervisor.snapshot();
    assert_eq!(after.state, SupervisorState::Stopped);
    assert!(after.pid.is_none());

    // Give OS a brief moment to reap the exited process.
    tokio::time::sleep(Duration::from_millis(150)).await;
    assert!(
        !is_pid_alive(pid),
        "Orphan Python process {pid} still alive after shutdown"
    );
}

#[tokio::test]
async fn python_unexpected_crash_triggers_bounded_restart_and_halt() {
    let data = TempDataGuard::new("crash");
    let config = test_config_with_data(data.path());
    let supervisor = Supervisor::new(config, Arc::new(NoopSink));

    let initial = supervisor
        .start()
        .await
        .expect("Initial start should succeed");
    let first_pid = initial.pid.expect("First PID should exist");

    // Kill the Python child unexpectedly; supervisor should restart it automatically (attempt 1/3).
    kill_pid(first_pid);

    let mut restarted_pid = None;
    for _ in 0..40 {
        tokio::time::sleep(Duration::from_millis(150)).await;
        let snap = supervisor.snapshot();
        if matches!(
            snap.state,
            SupervisorState::Ready | SupervisorState::Degraded
        ) {
            if let Some(pid) = snap.pid {
                if pid != first_pid {
                    restarted_pid = Some(pid);
                    break;
                }
            }
        }
    }
    let second_pid = restarted_pid.expect("Supervisor should restart crashed Python process");
    assert_ne!(first_pid, second_pid);

    // Exhaust remaining restart budget (attempts 2 and 3, then 4th crash hits limit).
    let mut last_killed_pid = second_pid;
    kill_pid(last_killed_pid);

    for _ in 0..3 {
        let mut next_pid = None;
        for _ in 0..60 {
            let snap = supervisor.snapshot();
            if snap.state == SupervisorState::Failed {
                break;
            }
            if matches!(
                snap.state,
                SupervisorState::Ready | SupervisorState::Degraded
            ) {
                if let Some(p) = snap.pid {
                    if p != last_killed_pid {
                        next_pid = Some(p);
                        break;
                    }
                }
            }
            tokio::time::sleep(Duration::from_millis(150)).await;
        }
        if let Some(p) = next_pid {
            last_killed_pid = p;
            kill_pid(p);
        } else {
            break;
        }
    }

    let mut reached_failed = false;
    for _ in 0..40 {
        tokio::time::sleep(Duration::from_millis(150)).await;
        let snap = supervisor.snapshot();
        if snap.state == SupervisorState::Failed {
            reached_failed = true;
            assert!(snap.last_error.is_some());
            break;
        }
    }
    assert!(
        reached_failed,
        "Supervisor should halt in Failed state after exceeding bounded restart budget"
    );

    // Verify manual recovery via restart() restores service and does not spawn a duplicate child.
    let recovered = supervisor
        .restart()
        .await
        .expect("Manual restart after Failed should recover service");
    assert!(matches!(
        recovered.state,
        SupervisorState::Ready | SupervisorState::Degraded
    ));
    let recovered_pid = recovered.pid.expect("Recovered PID should exist");
    assert_eq!(recovered.restart_count, 0);

    // Wait past the 500ms crash-backoff window and verify no spurious second restart replaced the PID.
    tokio::time::sleep(Duration::from_millis(800)).await;
    let settled = supervisor.snapshot();
    assert_eq!(settled.pid, Some(recovered_pid));
    assert_eq!(settled.restart_count, 0);

    let echo_after_recovery = supervisor
        .send_echo("recovered".to_string())
        .await
        .expect("Echo should succeed after recovery");
    assert_eq!(echo_after_recovery.echo, "recovered");
    assert_eq!(echo_after_recovery.pid, recovered_pid);

    supervisor.shutdown().await;
    tokio::time::sleep(Duration::from_millis(150)).await;
    assert!(!is_pid_alive(recovered_pid));
}

#[tokio::test]
async fn ipc_sequential_invalid_unavailable_timeout_and_ollama_degraded() {
    use nova_desktop_lib::error::NovaError;
    use nova_desktop_lib::process_manager::{ProcessCallbacks, PythonProcessHandle};
    use serde_json::json;

    let data = TempDataGuard::new("seq");
    let mut config = test_config_with_data(data.path());
    // Point Ollama to an unused localhost port so we also verify graceful Ollama-unavailable handling.
    config.env.push((
        "NOVA_OLLAMA_BASE_URL".to_string(),
        "http://127.0.0.1:19999".to_string(),
    ));

    let supervisor = Supervisor::new(config.clone(), Arc::new(NoopSink));

    // Calling send_echo before start must report ServiceUnavailable cleanly.
    let unavail_err = supervisor
        .send_echo("offline".to_string())
        .await
        .unwrap_err();
    assert!(matches!(unavail_err, NovaError::ServiceUnavailable { .. }));

    let snap = supervisor
        .start()
        .await
        .expect("Should start even when Ollama is down");
    assert_eq!(snap.state, SupervisorState::Degraded);
    let health = snap.health.expect("Health should be populated");
    assert_eq!(health.status, "degraded");
    assert!(!health.ollama.reachable);
    assert!(health.ollama.error.is_some());

    // Multiple sequential requests with distinct correlation IDs.
    let mut seen_ids = std::collections::HashSet::new();
    for i in 0..5 {
        let msg = format!("seq-msg-{i}");
        let res = supervisor
            .send_echo(msg.clone())
            .await
            .expect("Sequential echo should succeed");
        assert_eq!(res.echo, msg);
        assert!(seen_ids.insert(res.correlation_id));
    }

    // Invalid params (empty message) must return INVALID_PARAMS without breaking the IPC loop.
    let invalid_err = supervisor.send_echo(String::new()).await.unwrap_err();
    assert!(matches!(
        invalid_err,
        NovaError::IpcProtocol { ref code, .. } if code == "INVALID_PARAMS"
    ));

    // Confirm subsequent valid echo still succeeds and stderr captured structured logs.
    let post_err = supervisor
        .send_echo("still-alive".to_string())
        .await
        .expect("IPC loop must stay healthy after validation error");
    assert_eq!(post_err.echo, "still-alive");
    let snap_after = supervisor.snapshot();
    assert!(
        !snap_after.recent_logs.is_empty(),
        "Expected structured logs on stderr"
    );

    supervisor.shutdown().await;

    // Request timeout test against a sleeping Python process.
    let timeout_cfg = SidecarLaunchConfig {
        program: config.program,
        args: vec![
            "-c".to_string(),
            "import sys, time; sys.stdin.readline(); time.sleep(2)".to_string(),
        ],
        working_dir: config.working_dir,
        env: vec![],
    };
    let handle = PythonProcessHandle::spawn(
        &timeout_cfg,
        ProcessCallbacks {
            on_event: Arc::new(|_| {}),
            on_stderr: Arc::new(|_| {}),
            on_exit: Arc::new(|_| {}),
        },
    )
    .expect("Should spawn timeout test child");

    let timeout_err = handle
        .send_request("agent.echo", json!({"message": "slow"}), 150)
        .await
        .unwrap_err();
    assert!(matches!(
        timeout_err,
        NovaError::Timeout { timeout_ms: 150 }
    ));
    handle.kill_and_wait();
}

struct RecordingSink {
    events: Mutex<Vec<EventEnvelope>>,
}

impl RecordingSink {
    fn new() -> Self {
        Self {
            events: Mutex::new(Vec::new()),
        }
    }
}

impl SupervisorSink for RecordingSink {
    fn on_snapshot(&self, _snapshot: ServiceSnapshot) {}

    fn on_event(&self, event: EventEnvelope) {
        self.events.lock().expect("events lock").push(event);
    }
}

#[tokio::test]
async fn m2_rust_python_ollama_streaming_persistence_and_cancel() {
    use serde_json::json;

    let data = TempDataGuard::new("m2_e2e");
    let config = test_config_with_data(data.path());

    let sink = Arc::new(RecordingSink::new());
    let supervisor = Supervisor::new(config.clone(), sink.clone());
    let snap = supervisor.start().await.expect("Supervisor should start");

    let health = snap.health.expect("Health check must populate");
    if !health.ollama.reachable || !health.ollama.target_model_installed {
        supervisor.shutdown().await;
        eprintln!("Skipping real Ollama Rust integration check because qwen3.5:9b is offline.");
        return;
    }

    let settings_res: SettingsResponse = supervisor
        .call_ipc("settings.get", json!({}))
        .await
        .expect("settings.get should succeed");
    assert_eq!(settings_res.settings.model, "qwen3.5:9b");
    assert_eq!(settings_res.settings.context_length, 4096);

    // 1. Submit real Qwen prompt and observe progressive streaming events through Rust SupervisorSink
    let submit_res: SubmitConversationResponse = supervisor
        .call_ipc(
            "conversation.submit",
            json!({
                "content": "Reply with the exact token NOVA_RUST_PY_OK.",
                "thinking_enabled": false
            }),
        )
        .await
        .expect("conversation.submit should succeed");
    assert!(submit_res.accepted);
    let conv_id = submit_res.conversation_id.clone();

    let mut completed_content = None;
    for _ in 0..240 {
        {
            let evts = sink.events.lock().expect("events lock");
            if let Some(done) = evts.iter().find(|e| {
                e.event == "conversation.completed"
                    && e.payload.get("session_id").and_then(|v| v.as_str())
                        == Some(submit_res.session_id.as_str())
            }) {
                completed_content = done
                    .payload
                    .get("content")
                    .and_then(|v| v.as_str())
                    .map(str::to_string);
                break;
            }
            if let Some(failed) = evts.iter().find(|e| e.event == "conversation.failed") {
                panic!("Real Qwen generation failed: {:?}", failed.payload);
            }
        }
        tokio::time::sleep(Duration::from_millis(100)).await;
    }
    let reply = completed_content.expect("Should receive conversation.completed from Python->Rust");
    assert!(
        reply.contains("NOVA_RUST_PY_OK"),
        "Unexpected Qwen reply: {reply}"
    );
    assert!(
        sink.events
            .lock()
            .expect("events lock")
            .iter()
            .any(|e| e.event == "conversation.delta"),
        "Expected incremental conversation.delta events"
    );

    // 2. Test active cancellation forwarding through Rust -> Python
    let long_sub: SubmitConversationResponse = supervisor
        .call_ipc(
            "conversation.submit",
            json!({
                "conversation_id": conv_id,
                "content": "Write a 400-word essay about operating systems.",
                "thinking_enabled": false
            }),
        )
        .await
        .expect("Second submit should succeed");

    // Wait briefly until conversation.started or first delta arrives, then cancel
    for _ in 0..50 {
        let has_started = sink.events.lock().expect("events lock").iter().any(|e| {
            (e.event == "conversation.started" || e.event == "conversation.delta")
                && e.payload.get("session_id").and_then(|v| v.as_str())
                    == Some(long_sub.session_id.as_str())
        });
        if has_started {
            break;
        }
        tokio::time::sleep(Duration::from_millis(40)).await;
    }

    let cancel_res: CancelConversationResponse = supervisor
        .call_ipc(
            "conversation.cancel",
            json!({ "session_id": long_sub.session_id }),
        )
        .await
        .expect("conversation.cancel should return cleanly");
    assert_eq!(
        cancel_res.session_id.as_deref(),
        Some(long_sub.session_id.as_str())
    );

    // Wait for cancelled (or completed if Ollama finished instantly) event
    let mut settled = false;
    for _ in 0..80 {
        if sink.events.lock().expect("events lock").iter().any(|e| {
            (e.event == "conversation.cancelled" || e.event == "conversation.completed")
                && e.payload.get("session_id").and_then(|v| v.as_str())
                    == Some(long_sub.session_id.as_str())
        }) {
            settled = true;
            break;
        }
        tokio::time::sleep(Duration::from_millis(50)).await;
    }
    assert!(settled, "Cancelled generation must settle cleanly");

    // 3. Restart supervisor completely and confirm conversation persisted in encrypted SQLCipher DB
    supervisor.shutdown().await;

    let supervisor2 = Supervisor::new(config, Arc::new(NoopSink));
    supervisor2
        .start()
        .await
        .expect("Second supervisor start should succeed");
    let detail: ConversationDetailResponse = supervisor2
        .call_ipc("conversation.get", json!({ "conversation_id": conv_id }))
        .await
        .expect("Persisted conversation should load after restart");
    assert!(detail.messages.len() >= 2);
    assert!(detail.messages[1].content.contains("NOVA_RUST_PY_OK"));
    supervisor2.shutdown().await;
}

#[tokio::test]
async fn m3_rust_python_agent_broker_approval_and_real_qwen_e2e() {
    use serde_json::json;

    let data = TempDataGuard::new("m3_e2e");
    let ws = data.path().join("workspace");
    std::fs::create_dir_all(&ws).expect("create workspace");
    let repo_readme = PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .parent()
        .and_then(|p| p.parent())
        .and_then(|p| p.parent())
        .expect("repo root")
        .join("README.md");
    std::fs::copy(&repo_readme, ws.join("README.md")).expect("copy README");
    std::fs::write(ws.join(".env"), "SECRET=DO_NOT_LEAK_ENV").expect("write .env");

    let config = test_config_with_data(data.path());
    let sink = Arc::new(RecordingSink::new());
    let supervisor = Supervisor::new(config.clone(), sink.clone());
    let snap = supervisor.start().await.expect("Supervisor should start");

    // 1. Verify M3 tool registry exposed through Rust -> Python IPC
    let tools_res: ToolsListResponse = supervisor
        .call_ipc("tools.list", json!({}))
        .await
        .expect("tools.list should succeed");
    assert!(tools_res.tools.len() >= 15);
    assert!(tools_res.tools.iter().any(|t| t.name == "file.read"));

    // 2. Register approved root in Rust PermissionBroker and sync to Python
    let roots = supervisor
        .broker()
        .add_root(&ws.to_string_lossy())
        .expect("add_root should succeed");
    assert_eq!(roots.len(), 1);
    let synced = supervisor
        .sync_workspace_roots()
        .await
        .expect("sync_workspace_roots should succeed");
    assert_eq!(synced.len(), 1);

    // 3. Emergency stop in Rust blocks tasks and forwards to Python
    supervisor.broker().set_emergency_stop(true);
    let estop_on: EmergencyStopResponse = supervisor
        .call_ipc(
            "agent.emergency_stop",
            json!({ "active": true, "reason": "test_gate" }),
        )
        .await
        .expect("agent.emergency_stop on");
    assert!(estop_on.active);
    let blocked_submit = supervisor
        .call_ipc::<AgentSubmitResponse>("agent.submit", json!({ "objective": "Blocked task" }))
        .await;
    assert!(blocked_submit.is_err());

    supervisor.broker().set_emergency_stop(false);
    let estop_off: EmergencyStopResponse = supervisor
        .call_ipc(
            "agent.emergency_stop",
            json!({ "active": false, "reason": "resume" }),
        )
        .await
        .expect("agent.emergency_stop off");
    assert!(!estop_off.active);

    let health = snap.health.expect("health populated");
    if !health.ollama.reachable || !health.ollama.target_model_installed {
        supervisor.shutdown().await;
        eprintln!("Skipping real Qwen M3 Rust integration check because qwen3.5:9b is offline.");
        return;
    }

    // 4. Real Qwen multi-tool workspace task through Rust PermissionBroker
    let sub: AgentSubmitResponse = supervisor
        .call_ipc(
            "agent.submit",
            json!({
                "objective": "Find the README in my approved NOVA workspace, read it and summarise its project architecture.",
                "thinking_enabled": false,
                "budget": { "max_steps": 6, "max_tool_calls": 8, "max_runtime_sec": 120.0 }
            }),
        )
        .await
        .expect("agent.submit should succeed");
    let task_id = sub.task.id.clone();

    let mut completed = false;
    for _ in 0..1200 {
        {
            let evts = sink.events.lock().expect("events lock");
            if evts.iter().any(|e| {
                e.event == "task.completed"
                    && e.payload.get("task_id").and_then(|v| v.as_str()) == Some(task_id.as_str())
            }) {
                completed = true;
                break;
            }
            if let Some(fail_evt) = evts.iter().find(|e| {
                e.event == "task.failed"
                    && e.payload.get("task_id").and_then(|v| v.as_str()) == Some(task_id.as_str())
            }) {
                panic!(
                    "Real Qwen M3 task failed unexpectedly: {:?}",
                    fail_evt.payload
                );
            }
        }
        tokio::time::sleep(Duration::from_millis(100)).await;
    }
    assert!(
        completed,
        "Timed out waiting for real Qwen M3 task completion"
    );

    // 5. Real Qwen approval-gated file_write -> Rust PermissionBroker intercepts & pauses for approval!
    let sub_write: AgentSubmitResponse = supervisor
        .call_ipc(
            "agent.submit",
            json!({
                "objective": "Call file_write with path 'approved_note.txt' and content 'M3_BROKER_OK'.",
                "thinking_enabled": false,
                "budget": { "max_steps": 4, "max_tool_calls": 4, "max_runtime_sec": 90.0 }
            }),
        )
        .await
        .expect("write task submit");
    let write_tid = sub_write.task.id.clone();

    let mut awaiting_inv: Option<String> = None;
    for _ in 0..600 {
        {
            let evts = sink.events.lock().expect("events lock");
            if let Some(evt) = evts.iter().find(|e| {
                e.event == "task.awaiting_approval"
                    && e.payload.get("task_id").and_then(|v| v.as_str()) == Some(write_tid.as_str())
            }) {
                awaiting_inv = evt
                    .payload
                    .get("invocation_id")
                    .and_then(|v| v.as_str())
                    .map(str::to_string);
                break;
            }
            if let Some(fail_evt) = evts.iter().find(|e| {
                e.event == "task.failed"
                    && e.payload.get("task_id").and_then(|v| v.as_str()) == Some(write_tid.as_str())
            }) {
                panic!("Write task failed before approval: {:?}", fail_evt.payload);
            }
        }
        tokio::time::sleep(Duration::from_millis(100)).await;
    }
    let inv_id = awaiting_inv.expect("Rust PermissionBroker should emit task.awaiting_approval");
    let pending = supervisor
        .broker()
        .take_pending(&inv_id)
        .expect("Pending approval should be registered in Rust broker");
    assert_eq!(pending.task_id, write_tid);

    supervisor
        .call_ipc::<serde_json::Value>(
            "agent.authorize",
            json!({
                "task_id": write_tid,
                "invocation_id": inv_id,
                "decision": "allow",
                "reason": "Approved in integration test",
                "decided_by": "user_ui"
            }),
        )
        .await
        .expect("agent.authorize should succeed");

    let mut write_done = false;
    for _ in 0..600 {
        {
            let evts = sink.events.lock().expect("events lock");
            if evts.iter().any(|e| {
                e.event == "task.completed"
                    && e.payload.get("task_id").and_then(|v| v.as_str()) == Some(write_tid.as_str())
            }) {
                write_done = true;
                break;
            }
        }
        tokio::time::sleep(Duration::from_millis(100)).await;
    }
    assert!(write_done, "Approved write task should complete cleanly");
    assert_eq!(
        std::fs::read_to_string(ws.join("approved_note.txt")).expect("written file exists"),
        "M3_BROKER_OK"
    );

    // 6. Restart supervisor and confirm both M3 tasks and ledgers persisted in SQLCipher
    supervisor.shutdown().await;
    let supervisor2 = Supervisor::new(config, Arc::new(NoopSink));
    supervisor2.start().await.expect("second start ok");
    let detail_read: AgentTaskDetailResponse = supervisor2
        .call_ipc("agent.get", json!({ "task_id": task_id }))
        .await
        .expect("task 1 persisted");
    assert_eq!(detail_read.task.status, "completed");
    assert!(!detail_read.invocations.is_empty());

    let detail_write: AgentTaskDetailResponse = supervisor2
        .call_ipc("agent.get", json!({ "task_id": write_tid }))
        .await
        .expect("task 2 persisted");
    assert_eq!(detail_write.task.approval_required_count, 1);
    assert_eq!(detail_write.approvals.len(), 1);
    assert_eq!(detail_write.approvals[0].status, "approved");

    supervisor2.shutdown().await;
}

#[tokio::test]
async fn m4_voice_ipc_privacy_persistence_and_audio_test() {
    use serde_json::json;

    let data = TempDataGuard::new("m4_voice");
    let config = test_config_with_data(data.path());
    let sink = Arc::new(RecordingSink::new());
    let supervisor = Supervisor::new(config.clone(), sink.clone());

    let snapshot = supervisor
        .start()
        .await
        .expect("Supervisor should start with M4 voice support");
    let pid = snapshot.pid.expect("Python PID should exist");
    let hs = snapshot.handshake.expect("Handshake should succeed");
    assert!(
        hs.capabilities.contains(&"voice-local-stt-tts".to_string()),
        "Handshake capabilities should advertise M4 voice: {:?}",
        hs.capabilities
    );
    assert!(hs.methods.contains(&"voice.status.get".to_string()));
    assert!(hs.methods.contains(&"voice.recording.start".to_string()));
    assert!(hs.methods.contains(&"voice.speech.speak".to_string()));

    // 1. Default privacy: microphone disabled and wake-word disabled
    let status: VoiceStatusResponse = supervisor
        .call_ipc("voice.status.get", json!({}))
        .await
        .expect("voice.status.get should succeed");
    assert!(!status.preferences.microphone_enabled);
    assert!(!status.preferences.wake_word_enabled);
    assert_eq!(status.state, "idle");
    assert_eq!(status.microphone_status, "off");

    let rec_err = supervisor
        .call_ipc::<serde_json::Value>("voice.recording.start", json!({ "mode": "push_to_talk" }))
        .await
        .expect_err("Recording must fail closed while microphone_enabled is false");
    assert!(matches!(
        rec_err,
        NovaError::IpcProtocol { code, .. } if code == "MICROPHONE_DISABLED"
    ));

    // 2. Device enumeration
    let devices: VoiceDevicesResponse = supervisor
        .call_ipc("voice.devices.list", json!({}))
        .await
        .expect("voice.devices.list should succeed");
    assert!(!devices.outputs.is_empty(), "Expected local audio outputs");

    // 3. Configure voice preferences, verify honest wake-word availability rejection, and test speaker output
    let updated: VoiceStatusResponse = supervisor
        .call_ipc(
            "voice.input.configure",
            json!({ "microphone_enabled": true, "stt_model": "base.en" }),
        )
        .await
        .expect("voice.input.configure should succeed");
    assert!(updated.preferences.microphone_enabled);
    assert_eq!(updated.preferences.stt_model, "base.en");

    let ww_err = supervisor
        .call_ipc::<serde_json::Value>("voice.wake_word.configure", json!({ "enabled": true }))
        .await
        .expect_err("Wake-word enable without verified model must return explicit error");
    assert!(matches!(
        ww_err,
        NovaError::IpcProtocol { code, .. } if code == "WAKE_WORD_UNAVAILABLE"
    ));

    let spk_test: VoiceAudioTestResponse = supervisor
        .call_ipc(
            "voice.audio.test",
            json!({ "action": "speaker_test", "text": "Check.", "duration_ms": 250 }),
        )
        .await
        .expect("voice.audio.test speaker_test should succeed");
    assert!(spk_test.passed);
    assert_eq!(spk_test.action, "speaker_test");

    // 4. Restart supervisor and confirm SQLCipher persisted voice preferences across restart
    supervisor.shutdown().await;
    tokio::time::sleep(Duration::from_millis(150)).await;
    assert!(!is_pid_alive(pid), "Python PID should exit cleanly");

    let supervisor2 = Supervisor::new(config, Arc::new(NoopSink));
    supervisor2.start().await.expect("second start ok");
    let status2: VoiceStatusResponse = supervisor2
        .call_ipc("voice.status.get", json!({}))
        .await
        .expect("persisted voice status");
    assert!(status2.preferences.microphone_enabled);
    assert_eq!(status2.preferences.stt_model, "base.en");
    let pid2 = supervisor2.snapshot().pid.expect("second PID");
    supervisor2.shutdown().await;
    tokio::time::sleep(Duration::from_millis(150)).await;
    assert!(!is_pid_alive(pid2), "Second Python PID should exit cleanly");
}
