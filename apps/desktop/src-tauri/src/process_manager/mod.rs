use std::collections::HashMap;
use std::io::{BufRead, BufReader, BufWriter, Write};
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdin, Command, ExitStatus, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use serde_json::Value;
use tokio::sync::oneshot;
use uuid::Uuid;

use crate::error::NovaError;
use crate::ipc::{
    parse_incoming_line, ErrorDetail, EventEnvelope, IncomingMessage, RequestEnvelope,
};
use crate::platform::{configure_hidden_window, ProcessGuard};

#[derive(Debug, Clone)]
pub struct SidecarLaunchConfig {
    pub program: PathBuf,
    pub args: Vec<String>,
    pub working_dir: PathBuf,
    pub env: Vec<(String, String)>,
}

impl SidecarLaunchConfig {
    pub fn discover_dev_default() -> Result<Self, NovaError> {
        if let Ok(explicit_python) = std::env::var("NOVA_PYTHON_PATH") {
            let py_path = PathBuf::from(&explicit_python);
            let work_dir = std::env::var("NOVA_INTELLIGENCE_DIR")
                .map(PathBuf::from)
                .unwrap_or_else(|_| {
                    py_path
                        .parent()
                        .and_then(|p| p.parent())
                        .and_then(|p| p.parent())
                        .unwrap_or_else(|| Path::new("."))
                        .to_path_buf()
                });
            if py_path.exists() {
                return Ok(Self {
                    program: py_path,
                    args: vec!["-m".to_string(), "nova".to_string()],
                    working_dir: work_dir,
                    env: vec![("PYTHONUNBUFFERED".to_string(), "1".to_string())],
                });
            }
        }

        let mut search_roots = Vec::new();
        if let Ok(cwd) = std::env::current_dir() {
            search_roots.push(cwd);
        }
        if let Ok(exe) = std::env::current_exe() {
            if let Some(dir) = exe.parent() {
                search_roots.push(dir.to_path_buf());
            }
        }
        search_roots.push(PathBuf::from(env!("CARGO_MANIFEST_DIR")));

        let rel_python = if cfg!(windows) {
            Path::new("apps/intelligence/.venv/Scripts/python.exe")
        } else {
            Path::new("apps/intelligence/.venv/bin/python")
        };

        for root in search_roots {
            for ancestor in root.ancestors() {
                let candidate = ancestor.join(rel_python);
                if candidate.exists() {
                    let work_dir = ancestor.join("apps/intelligence");
                    return Ok(Self {
                        program: candidate,
                        args: vec!["-m".to_string(), "nova".to_string()],
                        working_dir: work_dir,
                        env: vec![("PYTHONUNBUFFERED".to_string(), "1".to_string())],
                    });
                }
            }
        }

        Err(NovaError::Process {
            message: "Could not locate Python intelligence virtual environment (apps/intelligence/.venv). Set NOVA_PYTHON_PATH or create the venv."
                .to_string(),
        })
    }
}

type PendingResult = Result<Value, ErrorDetail>;
type PendingMap = Arc<Mutex<HashMap<String, oneshot::Sender<PendingResult>>>>;

pub struct ProcessCallbacks {
    pub on_event: Arc<dyn Fn(EventEnvelope) + Send + Sync>,
    pub on_stderr: Arc<dyn Fn(String) + Send + Sync>,
    pub on_exit: Arc<dyn Fn(Option<i32>) + Send + Sync>,
}

pub struct PythonProcessHandle {
    pid: u32,
    stdin: Mutex<Option<BufWriter<ChildStdin>>>,
    child: Mutex<Option<Child>>,
    _guard: Mutex<Option<ProcessGuard>>,
    pending: PendingMap,
    exited: AtomicBool,
}

impl PythonProcessHandle {
    pub fn spawn(
        config: &SidecarLaunchConfig,
        callbacks: ProcessCallbacks,
    ) -> Result<Arc<Self>, NovaError> {
        let mut cmd = Command::new(&config.program);
        cmd.args(&config.args)
            .current_dir(&config.working_dir)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped());

        for (k, v) in &config.env {
            cmd.env(k, v);
        }
        configure_hidden_window(&mut cmd);

        let mut child = cmd.spawn().map_err(|e| NovaError::Process {
            message: format!(
                "Failed to spawn Python intelligence process ({}): {e}",
                config.program.display()
            ),
        })?;

        let pid = child.id();
        let guard = ProcessGuard::attach(&child).map_err(|e| NovaError::Process {
            message: format!("Failed to attach Windows process guard: {e}"),
        })?;

        let stdin = child.stdin.take().ok_or_else(|| NovaError::Process {
            message: "Failed to capture Python child stdin".to_string(),
        })?;
        let stdout = child.stdout.take().ok_or_else(|| NovaError::Process {
            message: "Failed to capture Python child stdout".to_string(),
        })?;
        let stderr = child.stderr.take().ok_or_else(|| NovaError::Process {
            message: "Failed to capture Python child stderr".to_string(),
        })?;

        let handle = Arc::new(Self {
            pid,
            stdin: Mutex::new(Some(BufWriter::new(stdin))),
            child: Mutex::new(Some(child)),
            _guard: Mutex::new(Some(guard)),
            pending: Arc::new(Mutex::new(HashMap::new())),
            exited: AtomicBool::new(false),
        });

        Self::spawn_stderr_reader(stderr, callbacks.on_stderr);
        Self::spawn_stdout_reader(
            Arc::clone(&handle),
            stdout,
            callbacks.on_event,
            callbacks.on_exit,
        );

        Ok(handle)
    }

    pub fn pid(&self) -> u32 {
        self.pid
    }

    pub fn is_exited(&self) -> bool {
        self.exited.load(Ordering::SeqCst)
    }

    pub async fn send_request(
        &self,
        method: &str,
        params: Value,
        timeout_ms: u64,
    ) -> Result<Value, NovaError> {
        if self.is_exited() {
            return Err(NovaError::ServiceUnavailable {
                message: "Python process has already exited".to_string(),
            });
        }

        let req_id = format!("req_{}", Uuid::new_v4().simple());
        let request = RequestEnvelope::new(&req_id, method, params);
        let ndjson_line = request.to_ndjson_line()?;

        let (tx, rx) = oneshot::channel::<PendingResult>();
        {
            let mut guard = self.pending.lock().expect("pending lock poisoned");
            guard.insert(req_id.clone(), tx);
        }

        let write_result = {
            let mut stdin_guard = self.stdin.lock().expect("stdin lock poisoned");
            match stdin_guard.as_mut() {
                Some(writer) => writer
                    .write_all(ndjson_line.as_bytes())
                    .and_then(|()| writer.flush()),
                None => Err(std::io::Error::new(
                    std::io::ErrorKind::BrokenPipe,
                    "stdin closed",
                )),
            }
        };

        if let Err(err) = write_result {
            self.pending
                .lock()
                .expect("pending lock poisoned")
                .remove(&req_id);
            return Err(NovaError::Transport {
                message: format!("Failed writing IPC request to Python stdin: {err}"),
            });
        }

        match tokio::time::timeout(Duration::from_millis(timeout_ms), rx).await {
            Ok(Ok(Ok(val))) => Ok(val),
            Ok(Ok(Err(err_detail))) => Err(NovaError::IpcProtocol {
                code: err_detail.code,
                message: err_detail.message,
                retryable: err_detail.retryable,
            }),
            Ok(Err(_closed)) => Err(NovaError::ServiceUnavailable {
                message: "Python process closed before responding".to_string(),
            }),
            Err(_elapsed) => {
                self.pending
                    .lock()
                    .expect("pending lock poisoned")
                    .remove(&req_id);
                Err(NovaError::Timeout { timeout_ms })
            }
        }
    }

    pub fn close_stdin(&self) {
        let mut guard = self.stdin.lock().expect("stdin lock poisoned");
        *guard = None;
    }

    pub fn kill_and_wait(&self) -> Option<ExitStatus> {
        self.close_stdin();
        let mut child_guard = self.child.lock().expect("child lock poisoned");
        if let Some(mut child) = child_guard.take() {
            let _ = child.kill();
            let status = child.wait().ok();
            self.exited.store(true, Ordering::SeqCst);
            let mut guard_holder = self._guard.lock().expect("process guard lock poisoned");
            *guard_holder = None;
            return status;
        }
        None
    }

    pub fn try_wait(&self) -> Option<ExitStatus> {
        let mut child_guard = self.child.lock().expect("child lock poisoned");
        if let Some(child) = child_guard.as_mut() {
            if let Ok(Some(status)) = child.try_wait() {
                self.exited.store(true, Ordering::SeqCst);
                return Some(status);
            }
        }
        None
    }

    fn fail_all_pending(&self) {
        let mut guard = self.pending.lock().expect("pending lock poisoned");
        guard.clear();
    }

    fn spawn_stderr_reader(
        stderr: std::process::ChildStderr,
        on_stderr: Arc<dyn Fn(String) + Send + Sync>,
    ) {
        std::thread::Builder::new()
            .name("nova-py-stderr".to_string())
            .spawn(move || {
                let reader = BufReader::new(stderr);
                for line in reader.lines().map_while(Result::ok) {
                    if !line.trim().is_empty() {
                        on_stderr(line);
                    }
                }
            })
            .ok();
    }

    fn spawn_stdout_reader(
        handle: Arc<Self>,
        stdout: std::process::ChildStdout,
        on_event: Arc<dyn Fn(EventEnvelope) + Send + Sync>,
        on_exit: Arc<dyn Fn(Option<i32>) + Send + Sync>,
    ) {
        std::thread::Builder::new()
            .name("nova-py-stdout".to_string())
            .spawn(move || {
                let mut reader = BufReader::new(stdout);
                let mut line = String::new();
                loop {
                    line.clear();
                    match reader.read_line(&mut line) {
                        Ok(0) => break, // EOF
                        Ok(_) => {
                            if line.trim().is_empty() {
                                continue;
                            }
                            match parse_incoming_line(&line) {
                                Ok(IncomingMessage::Response(res)) => {
                                    let sender = handle
                                        .pending
                                        .lock()
                                        .expect("pending lock poisoned")
                                        .remove(&res.id);
                                    if let Some(tx) = sender {
                                        let _ = tx.send(Ok(res.result));
                                    }
                                }
                                Ok(IncomingMessage::Error(err_env)) => {
                                    if let Some(id) = err_env.id {
                                        let sender = handle
                                            .pending
                                            .lock()
                                            .expect("pending lock poisoned")
                                            .remove(&id);
                                        if let Some(tx) = sender {
                                            let _ = tx.send(Err(err_env.error));
                                        }
                                    } else {
                                        eprintln!(
                                            "[nova-host] Uncorrelated Python IPC error [{}]: {}",
                                            err_env.error.code, err_env.error.message
                                        );
                                    }
                                }
                                Ok(IncomingMessage::Event(evt)) => {
                                    on_event(evt);
                                }
                                Err(err) => {
                                    eprintln!("[nova-host] Failed to parse Python stdout: {err}");
                                }
                            }
                        }
                        Err(err) => {
                            eprintln!("[nova-host] Error reading Python stdout: {err}");
                            break;
                        }
                    }
                }

                handle.exited.store(true, Ordering::SeqCst);
                handle.fail_all_pending();

                let exit_code = {
                    let mut child_guard = handle.child.lock().expect("child lock poisoned");
                    child_guard
                        .take()
                        .and_then(|mut c| c.wait().ok())
                        .and_then(|s| s.code())
                };
                on_exit(exit_code);
            })
            .ok();
    }
}
