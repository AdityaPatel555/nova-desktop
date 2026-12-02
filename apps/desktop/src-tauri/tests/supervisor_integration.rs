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

    supervisor.shutdown().await;
}
