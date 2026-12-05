use std::collections::VecDeque;
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use serde::de::DeserializeOwned;
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};

use crate::error::NovaError;
use crate::ipc::{
    EchoResult, EventEnvelope, HandshakeResult, HealthResult, ShutdownResult, PROTOCOL_VERSION,
};
use crate::process_manager::{ProcessCallbacks, PythonProcessHandle, SidecarLaunchConfig};
use crate::security::{BrokerDecision, PendingApproval, PermissionBroker};

const DEFAULT_IPC_TIMEOUT_MS: u64 = 10_000;
const HEALTH_POLL_INTERVAL: Duration = Duration::from_secs(15);
const SHUTDOWN_GRACE_MS: u64 = 3_000;
const MAX_RESTARTS_IN_WINDOW: usize = 3;
const RESTART_WINDOW: Duration = Duration::from_secs(60);
const BASE_BACKOFF_MS: u64 = 500;
const MAX_RECENT_LOGS: usize = 50;
const MAX_RECENT_EVENTS: usize = 30;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum SupervisorState {
    Starting,
    Handshaking,
    Ready,
    Degraded,
    Restarting,
    Stopped,
    Failed,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ServiceSnapshot {
    pub state: SupervisorState,
    pub pid: Option<u32>,
    pub protocol_version: String,
    pub handshake: Option<HandshakeResult>,
    pub health: Option<HealthResult>,
    pub restart_count: usize,
    pub max_restarts: usize,
    pub last_error: Option<String>,
    pub recent_logs: Vec<String>,
    pub recent_events: Vec<EventEnvelope>,
}

pub trait SupervisorSink: Send + Sync {
    fn on_snapshot(&self, snapshot: ServiceSnapshot);
    fn on_event(&self, event: EventEnvelope);
}

#[derive(Default)]
pub struct NoopSink;

impl SupervisorSink for NoopSink {
    fn on_snapshot(&self, _snapshot: ServiceSnapshot) {}
    fn on_event(&self, _event: EventEnvelope) {}
}

struct Inner {
    config: SidecarLaunchConfig,
    state: Mutex<SupervisorState>,
    handle: Mutex<Option<Arc<PythonProcessHandle>>>,
    generation: AtomicU64,
    monitor_generation: AtomicU64,
    shutting_down: AtomicBool,
    restart_timestamps: Mutex<VecDeque<Instant>>,
    handshake: Mutex<Option<HandshakeResult>>,
    health: Mutex<Option<HealthResult>>,
    last_error: Mutex<Option<String>>,
    recent_logs: Mutex<VecDeque<String>>,
    recent_events: Mutex<VecDeque<EventEnvelope>>,
    runtime: Mutex<Option<tokio::runtime::Handle>>,
    sink: Arc<dyn SupervisorSink>,
    broker: Arc<PermissionBroker>,
}

#[derive(Clone)]
pub struct Supervisor {
    inner: Arc<Inner>,
}

impl Supervisor {
    pub fn new(config: SidecarLaunchConfig, sink: Arc<dyn SupervisorSink>) -> Self {
        let broker =
            if let Some((_, data_dir)) = config.env.iter().find(|(k, _)| k == "NOVA_DATA_DIR") {
                Arc::new(PermissionBroker::new(
                    std::path::PathBuf::from(data_dir).join("approved_roots.json"),
                ))
            } else {
                Arc::new(PermissionBroker::load_default())
            };
        Self::with_broker(config, sink, broker)
    }

    pub fn with_broker(
        config: SidecarLaunchConfig,
        sink: Arc<dyn SupervisorSink>,
        broker: Arc<PermissionBroker>,
    ) -> Self {
        Self {
            inner: Arc::new(Inner {
                config,
                state: Mutex::new(SupervisorState::Stopped),
                handle: Mutex::new(None),
                generation: AtomicU64::new(0),
                monitor_generation: AtomicU64::new(0),
                shutting_down: AtomicBool::new(false),
                restart_timestamps: Mutex::new(VecDeque::new()),
                handshake: Mutex::new(None),
                health: Mutex::new(None),
                last_error: Mutex::new(None),
                recent_logs: Mutex::new(VecDeque::with_capacity(MAX_RECENT_LOGS)),
                recent_events: Mutex::new(VecDeque::with_capacity(MAX_RECENT_EVENTS)),
                runtime: Mutex::new(None),
                sink,
                broker,
            }),
        }
    }

    pub fn broker(&self) -> &Arc<PermissionBroker> {
        &self.inner.broker
    }

    pub fn snapshot(&self) -> ServiceSnapshot {
        let state = *self.inner.state.lock().expect("state lock poisoned");
        let handshake = self
            .inner
            .handshake
            .lock()
            .expect("handshake lock poisoned")
            .clone();
        let child_pid = self
            .inner
            .handle
            .lock()
            .expect("handle lock poisoned")
            .as_ref()
            .filter(|h| !h.is_exited())
            .map(|h| h.pid());
        let pid = child_pid.map(|fallback| handshake.as_ref().map(|hs| hs.pid).unwrap_or(fallback));
        let health = self
            .inner
            .health
            .lock()
            .expect("health lock poisoned")
            .clone();
        let last_error = self
            .inner
            .last_error
            .lock()
            .expect("error lock poisoned")
            .clone();
        let recent_logs = self
            .inner
            .recent_logs
            .lock()
            .expect("logs lock poisoned")
            .iter()
            .cloned()
            .collect();
        let recent_events = self
            .inner
            .recent_events
            .lock()
            .expect("events lock poisoned")
            .iter()
            .cloned()
            .collect();
        let restart_count = self.active_window_restarts();

        ServiceSnapshot {
            state,
            pid,
            protocol_version: PROTOCOL_VERSION.to_string(),
            handshake,
            health,
            restart_count,
            max_restarts: MAX_RESTARTS_IN_WINDOW,
            last_error,
            recent_logs,
            recent_events,
        }
    }

    pub async fn start(&self) -> Result<ServiceSnapshot, NovaError> {
        *self.inner.runtime.lock().expect("runtime lock poisoned") =
            Some(tokio::runtime::Handle::current());
        self.inner.shutting_down.store(false, Ordering::SeqCst);
        self.spawn_and_handshake().await?;
        let monitor_gen = self.inner.monitor_generation.fetch_add(1, Ordering::SeqCst) + 1;
        self.spawn_health_monitor(monitor_gen);
        Ok(self.snapshot())
    }

    pub async fn restart(&self) -> Result<ServiceSnapshot, NovaError> {
        *self.inner.runtime.lock().expect("runtime lock poisoned") =
            Some(tokio::runtime::Handle::current());
        // Advance generation before stopping so the intentional exit does not trigger crash-recovery.
        self.inner.generation.fetch_add(1, Ordering::SeqCst);
        self.stop_current_process().await;
        self.inner
            .restart_timestamps
            .lock()
            .expect("restart lock poisoned")
            .clear();
        *self.inner.last_error.lock().expect("error lock poisoned") = None;
        self.inner.shutting_down.store(false, Ordering::SeqCst);
        self.spawn_and_handshake().await?;
        Ok(self.snapshot())
    }

    pub async fn check_health(&self) -> Result<HealthResult, NovaError> {
        let handle = self.active_handle()?;
        let val = handle
            .send_request("system.health", json!({}), DEFAULT_IPC_TIMEOUT_MS)
            .await?;
        let health: HealthResult =
            serde_json::from_value(val).map_err(|e| NovaError::IpcProtocol {
                code: "INVALID_RESPONSE".to_string(),
                message: format!("Invalid health payload: {e}"),
                retryable: false,
            })?;

        *self.inner.health.lock().expect("health lock poisoned") = Some(health.clone());
        let next_state = if health.status == "healthy" {
            SupervisorState::Ready
        } else {
            SupervisorState::Degraded
        };
        self.set_state(next_state);
        Ok(health)
    }

    pub async fn call_ipc<T: DeserializeOwned>(
        &self,
        method: &str,
        params: Value,
    ) -> Result<T, NovaError> {
        let handle = self.active_handle()?;
        let val = handle
            .send_request(method, params, DEFAULT_IPC_TIMEOUT_MS)
            .await?;
        serde_json::from_value(val).map_err(|e| NovaError::IpcProtocol {
            code: "INVALID_RESPONSE".to_string(),
            message: format!("Invalid payload for '{method}': {e}"),
            retryable: false,
        })
    }

    pub async fn send_echo(&self, message: String) -> Result<EchoResult, NovaError> {
        self.call_ipc(
            "agent.echo",
            json!({ "message": message, "emit_event": true }),
        )
        .await
    }

    pub async fn shutdown(&self) {
        self.inner.shutting_down.store(true, Ordering::SeqCst);
        self.inner.generation.fetch_add(1, Ordering::SeqCst);
        self.inner.monitor_generation.fetch_add(1, Ordering::SeqCst);
        self.stop_current_process().await;
        self.set_state(SupervisorState::Stopped);
    }

    async fn stop_current_process(&self) {
        let handle = {
            self.inner
                .handle
                .lock()
                .expect("handle lock poisoned")
                .take()
        };
        if let Some(handle) = handle {
            if !handle.is_exited() {
                let res = handle
                    .send_request(
                        "system.shutdown",
                        json!({ "reason": "host_shutdown" }),
                        SHUTDOWN_GRACE_MS,
                    )
                    .await;
                if let Ok(val) = res {
                    let _parsed: Result<ShutdownResult, _> = serde_json::from_value(val);
                }
                // Wait briefly for clean exit before forceful kill.
                for _ in 0..20 {
                    if handle.is_exited() || handle.try_wait().is_some() {
                        break;
                    }
                    tokio::time::sleep(Duration::from_millis(50)).await;
                }
                if !handle.is_exited() {
                    handle.kill_and_wait();
                }
            }
        }
    }

    async fn spawn_and_handshake(&self) -> Result<(), NovaError> {
        self.set_state(SupervisorState::Starting);
        *self
            .inner
            .handshake
            .lock()
            .expect("handshake lock poisoned") = None;
        let generation = self.inner.generation.fetch_add(1, Ordering::SeqCst) + 1;

        let inner_evt = Arc::clone(&self.inner);
        let inner_log = Arc::clone(&self.inner);
        let supervisor_for_exit = self.clone();
        let supervisor_for_auth = self.clone();

        let callbacks = ProcessCallbacks {
            on_event: Arc::new(move |evt| {
                if evt.event == "agent.authorization_requested" {
                    supervisor_for_auth.handle_authorization_event(&evt);
                } else if evt.event == "task.approval_resolved" {
                    if let Some(inv_id) = evt.payload.get("invocation_id").and_then(Value::as_str) {
                        let _ = supervisor_for_auth.inner.broker.take_pending(inv_id);
                    }
                } else if matches!(
                    evt.event.as_str(),
                    "task.completed" | "task.failed" | "task.cancelled"
                ) {
                    if let Some(tid) = evt.payload.get("task_id").and_then(Value::as_str) {
                        supervisor_for_auth.inner.broker.clear_task_pending(tid);
                    }
                }
                if evt.event != "conversation.delta" {
                    let mut events = inner_evt
                        .recent_events
                        .lock()
                        .expect("events lock poisoned");
                    if events.len() >= MAX_RECENT_EVENTS {
                        events.pop_front();
                    }
                    events.push_back(evt.clone());
                }
                inner_evt.sink.on_event(evt);
            }),
            on_stderr: Arc::new(move |line| {
                let mut logs = inner_log.recent_logs.lock().expect("logs lock poisoned");
                if logs.len() >= MAX_RECENT_LOGS {
                    logs.pop_front();
                }
                logs.push_back(line);
                drop(logs);
            }),
            on_exit: Arc::new(move |code| {
                supervisor_for_exit.handle_process_exit(generation, code);
            }),
        };

        let handle = match PythonProcessHandle::spawn(&self.inner.config, callbacks) {
            Ok(h) => h,
            Err(err) => {
                *self.inner.last_error.lock().expect("error lock poisoned") = Some(err.to_string());
                self.set_state(SupervisorState::Failed);
                return Err(err);
            }
        };

        {
            let mut h_guard = self.inner.handle.lock().expect("handle lock poisoned");
            *h_guard = Some(Arc::clone(&handle));
        }

        self.set_state(SupervisorState::Handshaking);
        let hs_val = match handle
            .send_request(
                "system.handshake",
                json!({
                    "client_name": "nova-desktop",
                    "client_version": "0.1.0",
                    "supported_versions": [PROTOCOL_VERSION]
                }),
                DEFAULT_IPC_TIMEOUT_MS,
            )
            .await
        {
            Ok(v) => v,
            Err(err) => {
                *self.inner.last_error.lock().expect("error lock poisoned") = Some(err.to_string());
                self.set_state(SupervisorState::Failed);
                handle.kill_and_wait();
                return Err(err);
            }
        };

        let hs: HandshakeResult =
            serde_json::from_value(hs_val).map_err(|e| NovaError::IpcProtocol {
                code: "INVALID_RESPONSE".to_string(),
                message: format!("Invalid handshake response: {e}"),
                retryable: false,
            })?;
        *self
            .inner
            .handshake
            .lock()
            .expect("handshake lock poisoned") = Some(hs);
        *self.inner.last_error.lock().expect("error lock poisoned") = None;

        if let Err(err) = self.check_health().await {
            *self.inner.last_error.lock().expect("error lock poisoned") = Some(err.to_string());
            self.set_state(SupervisorState::Degraded);
        }

        let _ = self.sync_workspace_roots().await;
        if self.inner.broker.is_emergency_stopped() {
            let _ = self
                .call_ipc::<Value>(
                    "agent.emergency_stop",
                    json!({ "active": true, "reason": "host_broker_active" }),
                )
                .await;
        }

        Ok(())
    }

    pub async fn sync_workspace_roots(&self) -> Result<Vec<String>, NovaError> {
        let roots = self.inner.broker.list_roots();
        let val: crate::ipc::WorkspaceRootsResponse = self
            .call_ipc("workspace.sync_roots", json!({ "roots": roots }))
            .await?;
        Ok(val.roots)
    }

    fn handle_authorization_event(&self, evt: &EventEnvelope) {
        let task_id = evt
            .payload
            .get("task_id")
            .and_then(Value::as_str)
            .unwrap_or_default()
            .to_string();
        let invocation_id = evt
            .payload
            .get("invocation_id")
            .and_then(Value::as_str)
            .unwrap_or_default()
            .to_string();
        let tool_name = evt
            .payload
            .get("tool_name")
            .and_then(Value::as_str)
            .unwrap_or_default()
            .to_string();
        let risk_level = evt
            .payload
            .get("risk_level")
            .and_then(Value::as_str)
            .unwrap_or("high")
            .to_string();

        if task_id.is_empty() || invocation_id.is_empty() {
            return;
        }

        match self
            .inner
            .broker
            .evaluate_authorization_request(&evt.payload)
        {
            BrokerDecision::Allow { reason } => {
                self.dispatch_authorize_async(
                    task_id,
                    invocation_id,
                    "allow".to_string(),
                    reason,
                    "rust_broker".to_string(),
                );
            }
            BrokerDecision::Deny { reason } => {
                self.dispatch_authorize_async(
                    task_id.clone(),
                    invocation_id.clone(),
                    "deny".to_string(),
                    reason.clone(),
                    "rust_broker".to_string(),
                );
                self.inner.sink.on_event(EventEnvelope {
                    protocol_version: PROTOCOL_VERSION.to_string(),
                    event: "agent.permission_denied".to_string(),
                    sequence: evt.sequence,
                    correlation_id: evt.correlation_id.clone(),
                    payload: json!({
                        "task_id": task_id,
                        "invocation_id": invocation_id,
                        "tool_name": tool_name,
                        "reason": reason,
                    }),
                });
            }
            BrokerDecision::RequireApproval {
                reason,
                target_resource,
                reversible,
                execution_details,
            } => {
                self.inner.broker.record_pending(PendingApproval {
                    task_id: task_id.clone(),
                    invocation_id: invocation_id.clone(),
                    tool_name: tool_name.clone(),
                    target_resource: target_resource.clone(),
                    reason: reason.clone(),
                    risk_level: risk_level.clone(),
                    reversible,
                    execution_details: execution_details.clone(),
                });
                self.inner.sink.on_event(EventEnvelope {
                    protocol_version: PROTOCOL_VERSION.to_string(),
                    event: "task.awaiting_approval".to_string(),
                    sequence: evt.sequence,
                    correlation_id: evt.correlation_id.clone(),
                    payload: json!({
                        "task_id": task_id,
                        "invocation_id": invocation_id,
                        "tool_name": tool_name,
                        "target_resource": target_resource,
                        "reason": reason,
                        "risk_level": risk_level,
                        "reversible": reversible,
                        "execution_details": execution_details,
                    }),
                });
            }
        }
    }

    fn dispatch_authorize_async(
        &self,
        task_id: String,
        invocation_id: String,
        decision: String,
        reason: String,
        decided_by: String,
    ) {
        let sup = self.clone();
        let rt_opt = self
            .inner
            .runtime
            .lock()
            .expect("runtime lock poisoned")
            .clone();
        if let Some(rt) = rt_opt {
            rt.spawn(async move {
                let _ = sup
                    .call_ipc::<Value>(
                        "agent.authorize",
                        json!({
                            "task_id": task_id,
                            "invocation_id": invocation_id,
                            "decision": decision,
                            "reason": reason,
                            "decided_by": decided_by
                        }),
                    )
                    .await;
            });
        }
    }

    fn handle_process_exit(&self, generation: u64, exit_code: Option<i32>) {
        if self.inner.shutting_down.load(Ordering::SeqCst) {
            return;
        }
        if self.inner.generation.load(Ordering::SeqCst) != generation {
            return;
        }

        let msg = format!(
            "Python intelligence process exited unexpectedly (code: {})",
            exit_code
                .map(|c| c.to_string())
                .unwrap_or_else(|| "terminated".to_string())
        );
        *self.inner.last_error.lock().expect("error lock poisoned") = Some(msg);
        *self.inner.handle.lock().expect("handle lock poisoned") = None;

        let attempt = self.record_restart_attempt();
        if let Some(attempt_num) = attempt {
            self.set_state(SupervisorState::Restarting);
            let backoff_ms = BASE_BACKOFF_MS * (1u64 << (attempt_num - 1));
            let sup = self.clone();
            let rt_opt = self
                .inner
                .runtime
                .lock()
                .expect("runtime lock poisoned")
                .clone();
            if let Some(rt) = rt_opt {
                rt.spawn(async move {
                    tokio::time::sleep(Duration::from_millis(backoff_ms)).await;
                    if sup.inner.shutting_down.load(Ordering::SeqCst) {
                        return;
                    }
                    if let Err(err) = sup.spawn_and_handshake().await {
                        *sup.inner.last_error.lock().expect("error lock poisoned") =
                            Some(format!("Restart attempt {attempt_num} failed: {err}"));
                    }
                });
            } else {
                *self.inner.last_error.lock().expect("error lock poisoned") =
                    Some("No Tokio runtime available for supervisor restart".to_string());
                self.set_state(SupervisorState::Failed);
            }
        } else {
            *self.inner.last_error.lock().expect("error lock poisoned") = Some(format!(
                "Python service crashed more than {MAX_RESTARTS_IN_WINDOW} times within {}s; automatic restart halted.",
                RESTART_WINDOW.as_secs()
            ));
            self.set_state(SupervisorState::Failed);
        }
    }

    fn active_window_restarts(&self) -> usize {
        let mut guard = self
            .inner
            .restart_timestamps
            .lock()
            .expect("restart lock poisoned");
        let now = Instant::now();
        while let Some(front) = guard.front() {
            if now.duration_since(*front) > RESTART_WINDOW {
                guard.pop_front();
            } else {
                break;
            }
        }
        guard.len()
    }

    fn record_restart_attempt(&self) -> Option<usize> {
        let mut guard = self
            .inner
            .restart_timestamps
            .lock()
            .expect("restart lock poisoned");
        let now = Instant::now();
        while let Some(front) = guard.front() {
            if now.duration_since(*front) > RESTART_WINDOW {
                guard.pop_front();
            } else {
                break;
            }
        }
        if guard.len() >= MAX_RESTARTS_IN_WINDOW {
            return None;
        }
        guard.push_back(now);
        Some(guard.len())
    }

    fn active_handle(&self) -> Result<Arc<PythonProcessHandle>, NovaError> {
        let guard = self.inner.handle.lock().expect("handle lock poisoned");
        match guard.as_ref() {
            Some(h) if !h.is_exited() => Ok(Arc::clone(h)),
            _ => Err(NovaError::ServiceUnavailable {
                message: "Python intelligence service is not running".to_string(),
            }),
        }
    }

    fn set_state(&self, next: SupervisorState) {
        *self.inner.state.lock().expect("state lock poisoned") = next;
        self.inner.sink.on_snapshot(self.snapshot());
    }

    fn spawn_health_monitor(&self, monitor_gen: u64) {
        let sup = self.clone();
        tokio::spawn(async move {
            loop {
                tokio::time::sleep(HEALTH_POLL_INTERVAL).await;
                if sup.inner.shutting_down.load(Ordering::SeqCst) {
                    break;
                }
                if sup.inner.monitor_generation.load(Ordering::SeqCst) != monitor_gen {
                    break;
                }
                let state = *sup.inner.state.lock().expect("state lock poisoned");
                if matches!(state, SupervisorState::Ready | SupervisorState::Degraded) {
                    let _ = sup.check_health().await;
                }
            }
        });
    }
}
