use std::sync::Arc;
use std::time::Duration;

use nova_desktop_lib::lifecycle::{NoopSink, Supervisor, SupervisorState};
use nova_desktop_lib::process_manager::SidecarLaunchConfig;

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
    let config = SidecarLaunchConfig::discover_dev_default()
        .expect("Python intelligence venv should exist at apps/intelligence/.venv");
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
    assert_eq!(hs.protocol_version, "1.0");
    assert!(hs.methods.contains(&"agent.echo".to_string()));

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
    let config = SidecarLaunchConfig::discover_dev_default()
        .expect("Python intelligence venv should exist at apps/intelligence/.venv");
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

    let mut config =
        SidecarLaunchConfig::discover_dev_default().expect("Python intelligence venv should exist");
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
