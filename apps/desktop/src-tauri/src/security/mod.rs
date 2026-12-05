use std::collections::HashMap;
use std::fs;
use std::path::{Path, PathBuf};
use std::sync::Mutex;

use serde::{Deserialize, Serialize};
use serde_json::Value;

#[cfg(windows)]
use std::os::windows::fs::MetadataExt;

#[cfg(windows)]
const FILE_ATTRIBUTE_REPARSE_POINT: u32 = 0x0400;

const SENSITIVE_FILENAMES: &[&str] = &[
    ".env",
    ".npmrc",
    ".pypirc",
    "id_rsa",
    "id_ed25519",
    "id_ecdsa",
    "credentials.json",
    "secrets.json",
    "nova.key.dpapi",
    "nova.db",
];

const SAFE_ENV_EXAMPLES: &[&str] = &[".env.example", ".env.sample", ".env.template"];

const SENSITIVE_EXTENSIONS: &[&str] = &[
    ".pem",
    ".key",
    ".dpapi",
    ".pfx",
    ".p12",
    ".kdbx",
    ".ovpn",
    ".db",
    ".sqlite",
    ".sqlite3",
    ".db-wal",
    ".db-shm",
    ".db-journal",
];

const FORBIDDEN_APPS: &[&str] = &[
    "cmd",
    "cmd.exe",
    "powershell",
    "powershell.exe",
    "pwsh",
    "pwsh.exe",
    "bash",
    "sh",
    "zsh",
    "wsl",
    "wsl.exe",
    "reg",
    "reg.exe",
    "regedit",
    "regedit.exe",
];

const ALLOWED_APPS: &[&str] = &["notepad", "calc", "explorer"];
const ALLOWED_TEST_PROFILES: &[&str] = &["pytest", "vitest", "cargo_test"];

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct PendingApproval {
    pub task_id: String,
    pub invocation_id: String,
    pub tool_name: String,
    pub target_resource: String,
    pub reason: String,
    pub risk_level: String,
    pub reversible: bool,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub execution_details: Option<Value>,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum BrokerDecision {
    Allow {
        reason: String,
    },
    RequireApproval {
        reason: String,
        target_resource: String,
        reversible: bool,
        execution_details: Option<Value>,
    },
    Deny {
        reason: String,
    },
}

#[derive(Debug, Clone, Serialize, Deserialize)]
struct RootsPersistence {
    roots: Vec<String>,
}

pub struct PermissionBroker {
    roots_file: PathBuf,
    approved_roots: Mutex<Vec<PathBuf>>,
    emergency_stop: Mutex<bool>,
    pending_approvals: Mutex<HashMap<String, PendingApproval>>,
}

impl PermissionBroker {
    pub fn load_default() -> Self {
        let data_dir = std::env::var_os("NOVA_DATA_DIR")
            .map(PathBuf::from)
            .unwrap_or_else(|| {
                std::env::var_os("LOCALAPPDATA")
                    .map(PathBuf::from)
                    .unwrap_or_else(|| PathBuf::from("."))
                    .join("NOVA")
                    .join("data")
            });
        Self::new(data_dir.join("approved_roots.json"))
    }

    pub fn new(roots_file: PathBuf) -> Self {
        let loaded = Self::read_roots_file(&roots_file);
        Self {
            roots_file,
            approved_roots: Mutex::new(loaded),
            emergency_stop: Mutex::new(false),
            pending_approvals: Mutex::new(HashMap::new()),
        }
    }

    fn read_roots_file(path: &Path) -> Vec<PathBuf> {
        let Ok(raw) = fs::read_to_string(path) else {
            return Vec::new();
        };
        let Ok(parsed) = serde_json::from_str::<RootsPersistence>(&raw) else {
            return Vec::new();
        };
        parsed
            .roots
            .into_iter()
            .filter_map(|r| canonicalize_existing_dir(Path::new(&r)).ok())
            .collect()
    }

    fn save_roots_locked(&self, roots: &[PathBuf]) -> Result<(), String> {
        if let Some(parent) = self.roots_file.parent() {
            fs::create_dir_all(parent).map_err(|e| e.to_string())?;
        }
        let payload = RootsPersistence {
            roots: roots
                .iter()
                .map(|p| p.to_string_lossy().into_owned())
                .collect(),
        };
        let json = serde_json::to_string_pretty(&payload).map_err(|e| e.to_string())?;
        fs::write(&self.roots_file, json).map_err(|e| e.to_string())
    }

    pub fn list_roots(&self) -> Vec<String> {
        self.approved_roots
            .lock()
            .expect("roots lock poisoned")
            .iter()
            .map(|p| p.to_string_lossy().into_owned())
            .collect()
    }

    pub fn add_root(&self, raw_path: &str) -> Result<Vec<String>, String> {
        validate_path_syntax(raw_path)?;
        let canon = canonicalize_existing_dir(Path::new(raw_path.trim()))?;
        let mut guard = self.approved_roots.lock().expect("roots lock poisoned");
        if !guard.iter().any(|existing| existing == &canon) {
            guard.push(canon);
            self.save_roots_locked(&guard)?;
        }
        Ok(guard
            .iter()
            .map(|p| p.to_string_lossy().into_owned())
            .collect())
    }

    pub fn remove_root(&self, raw_path: &str) -> Result<Vec<String>, String> {
        let target_norm = canonicalize_clean(Path::new(raw_path.trim()))
            .unwrap_or_else(|_| PathBuf::from(raw_path.trim()));
        let mut guard = self.approved_roots.lock().expect("roots lock poisoned");
        guard.retain(|p| p != &target_norm && p.to_string_lossy() != raw_path.trim());
        self.save_roots_locked(&guard)?;
        Ok(guard
            .iter()
            .map(|p| p.to_string_lossy().into_owned())
            .collect())
    }

    pub fn is_emergency_stopped(&self) -> bool {
        *self.emergency_stop.lock().expect("emergency lock poisoned")
    }

    pub fn set_emergency_stop(&self, active: bool) {
        *self.emergency_stop.lock().expect("emergency lock poisoned") = active;
        if active {
            self.pending_approvals
                .lock()
                .expect("approvals lock poisoned")
                .clear();
        }
    }

    pub fn record_pending(&self, req: PendingApproval) {
        self.pending_approvals
            .lock()
            .expect("approvals lock poisoned")
            .insert(req.invocation_id.clone(), req);
    }

    pub fn take_pending(&self, invocation_id: &str) -> Option<PendingApproval> {
        self.pending_approvals
            .lock()
            .expect("approvals lock poisoned")
            .remove(invocation_id)
    }

    pub fn take_pending_for_task(
        &self,
        invocation_id: &str,
        task_id: &str,
    ) -> Result<PendingApproval, String> {
        let mut guard = self
            .pending_approvals
            .lock()
            .expect("approvals lock poisoned");
        let Some(existing) = guard.get(invocation_id) else {
            return Err(format!(
                "No pending host approval found for invocation '{invocation_id}'."
            ));
        };
        if existing.task_id != task_id {
            return Err("Approval invocation does not match target task.".to_string());
        }
        Ok(guard
            .remove(invocation_id)
            .expect("verified key must exist"))
    }

    pub fn clear_task_pending(&self, task_id: &str) {
        self.pending_approvals
            .lock()
            .expect("approvals lock poisoned")
            .retain(|_, v| v.task_id != task_id);
    }

    pub fn evaluate_authorization_request(&self, payload: &Value) -> BrokerDecision {
        if self.is_emergency_stopped() {
            return BrokerDecision::Deny {
                reason: "Emergency stop is active in Rust PermissionBroker.".to_string(),
            };
        }

        let Some(tool_name) = payload.get("tool_name").and_then(Value::as_str) else {
            return BrokerDecision::Deny {
                reason: "Missing tool_name in authorization request.".to_string(),
            };
        };
        let category = payload
            .get("category")
            .and_then(Value::as_str)
            .unwrap_or("sensitive");
        let reversible = payload
            .get("reversible")
            .and_then(Value::as_bool)
            .unwrap_or(false);
        let args = payload.get("sanitized_args").and_then(Value::as_object);
        let target_resource = payload
            .get("target_resource")
            .and_then(Value::as_str)
            .unwrap_or(tool_name)
            .to_string();

        // Allowlist known canonical tools only
        let known_tool = matches!(
            tool_name,
            "workspace.list_files"
                | "workspace.search_files"
                | "workspace.get_file_metadata"
                | "file.read"
                | "file.create"
                | "file.write"
                | "file.rename"
                | "git.status"
                | "git.diff"
                | "git.log"
                | "project.detect"
                | "project.run_tests"
                | "system.get_stats"
                | "system.get_processes"
                | "system.open_application"
        );
        if !known_tool {
            return BrokerDecision::Deny {
                reason: format!("Tool '{tool_name}' is not authorized by host allowlist."),
            };
        }

        if tool_name == "system.open_application" {
            let app = args
                .and_then(|m| m.get("app_name"))
                .and_then(Value::as_str)
                .unwrap_or("")
                .trim()
                .to_ascii_lowercase();
            if FORBIDDEN_APPS.contains(&app.as_str()) || !ALLOWED_APPS.contains(&app.as_str()) {
                return BrokerDecision::Deny {
                    reason: format!("Application '{app}' blocked by host allowlist."),
                };
            }
            if let Some(tp_val) = args
                .and_then(|m| m.get("target_path"))
                .filter(|v| !v.is_null())
            {
                let Some(raw_tp) = tp_val.as_str() else {
                    return BrokerDecision::Deny {
                        reason: "Application target_path must be a valid string.".to_string(),
                    };
                };
                if !raw_tp.trim().is_empty() {
                    if app == "calc" {
                        return BrokerDecision::Deny {
                            reason: "Application 'calc' does not accept target_path arguments."
                                .to_string(),
                        };
                    }
                    let roots = self
                        .approved_roots
                        .lock()
                        .expect("roots lock poisoned")
                        .clone();
                    if roots.is_empty() {
                        return BrokerDecision::Deny {
                            reason:
                                "Host PermissionBroker has no approved workspace roots configured."
                                    .to_string(),
                        };
                    }
                    if let Err(err) = verify_path_in_roots(raw_tp, &roots, false) {
                        return BrokerDecision::Deny { reason: err };
                    }
                }
            }
        }

        let execution_details = payload
            .get("execution_details")
            .filter(|v| v.is_object())
            .cloned();

        let mut approval_reason =
            format!("Host broker requires explicit user approval for '{tool_name}'.");

        if tool_name == "project.run_tests" {
            let profile = args
                .and_then(|m| m.get("profile"))
                .and_then(Value::as_str)
                .unwrap_or("")
                .trim()
                .to_ascii_lowercase();
            if !ALLOWED_TEST_PROFILES.contains(&profile.as_str()) {
                return BrokerDecision::Deny {
                    reason: format!("Test profile '{profile}' blocked by host allowlist."),
                };
            }
            let Some(details) = execution_details.as_ref().and_then(Value::as_object) else {
                return BrokerDecision::Deny {
                    reason: "Missing resolved execution_details for project.run_tests.".to_string(),
                };
            };
            let details_profile = details
                .get("profile")
                .and_then(Value::as_str)
                .unwrap_or("")
                .trim()
                .to_ascii_lowercase();
            if details_profile != profile {
                return BrokerDecision::Deny {
                    reason: "Test execution_details profile mismatch rejected by host broker."
                        .to_string(),
                };
            }
            let exe_str = details
                .get("executable")
                .and_then(Value::as_str)
                .unwrap_or("")
                .trim();
            let exe_lower = exe_str.to_ascii_lowercase();
            let origin = details
                .get("executable_origin")
                .and_then(Value::as_str)
                .unwrap_or("");
            if exe_str.is_empty()
                || exe_lower.ends_with(".cmd")
                || exe_lower.ends_with(".bat")
                || exe_lower.ends_with(".ps1")
                || exe_lower.contains("\\.venv\\scripts\\pytest")
                || exe_lower.contains("/.venv/bin/pytest")
                || exe_lower.contains("\\node_modules\\")
                || exe_lower.contains("/node_modules/")
                || origin == "project_controlled"
                || FORBIDDEN_APPS
                    .iter()
                    .any(|sh| exe_lower.ends_with(&format!("\\{sh}")) || exe_lower == *sh)
            {
                return BrokerDecision::Deny {
                    reason: format!(
                        "Untrusted or project-local test runner executable rejected by host broker: '{exe_str}'."
                    ),
                };
            }
            let Some(proj_dir) = details.get("project_dir").and_then(Value::as_str) else {
                return BrokerDecision::Deny {
                    reason: "Missing project_dir in project.run_tests execution_details."
                        .to_string(),
                };
            };
            let roots = self
                .approved_roots
                .lock()
                .expect("roots lock poisoned")
                .clone();
            if roots.is_empty() {
                return BrokerDecision::Deny {
                    reason: "Host PermissionBroker has no approved workspace roots configured."
                        .to_string(),
                };
            }
            if let Err(err) = verify_path_in_roots(proj_dir, &roots, false) {
                return BrokerDecision::Deny { reason: err };
            }
            let cmd_str = details
                .get("command")
                .and_then(Value::as_str)
                .unwrap_or(exe_str);
            approval_reason = format!(
                "Running '{profile}' tests executes project-controlled code in '{proj_dir}' via '{cmd_str}'."
            );
        }

        // Enforce workspace boundary containment on Rust side for path tools
        if tool_name.starts_with("workspace.")
            || tool_name.starts_with("file.")
            || tool_name.starts_with("git.")
            || tool_name.starts_with("project.")
        {
            let roots = self
                .approved_roots
                .lock()
                .expect("roots lock poisoned")
                .clone();
            if roots.is_empty() {
                return BrokerDecision::Deny {
                    reason: "Host PermissionBroker has no approved workspace roots configured."
                        .to_string(),
                };
            }

            let Some(arg_map) = args else {
                return BrokerDecision::Deny {
                    reason: format!("Missing sanitized_args for path-scoped tool '{tool_name}'."),
                };
            };

            let required_keys: &[&str] = match tool_name {
                "file.read" | "file.create" | "file.write" | "workspace.get_file_metadata" => {
                    &["path"]
                }
                "file.rename" => &["source_path", "destination_path"],
                _ => &[],
            };
            for req_key in required_keys {
                let valid = arg_map
                    .get(*req_key)
                    .and_then(Value::as_str)
                    .map(|s| !s.trim().is_empty())
                    .unwrap_or(false);
                if !valid {
                    return BrokerDecision::Deny {
                        reason: format!(
                            "Missing required path argument '{req_key}' for '{tool_name}'."
                        ),
                    };
                }
            }

            for key in ["path", "source_path", "destination_path", "subpath"] {
                if let Some(raw_p) = arg_map.get(key).and_then(Value::as_str) {
                    let allow_new = matches!(tool_name, "file.create" | "file.write")
                        || key == "destination_path";
                    if let Err(err) = verify_path_in_roots(raw_p, &roots, allow_new) {
                        return BrokerDecision::Deny { reason: err };
                    }
                }
            }
        }

        if category == "execution"
            || category == "sensitive"
            || matches!(
                tool_name,
                "file.write" | "file.rename" | "project.run_tests" | "system.open_application"
            )
        {
            return BrokerDecision::RequireApproval {
                reason: approval_reason,
                target_resource,
                reversible,
                execution_details,
            };
        }

        BrokerDecision::Allow {
            reason: "Approved by Rust host PermissionBroker.".to_string(),
        }
    }
}

fn has_reparse_or_symlink(path: &Path) -> bool {
    let Ok(meta) = fs::symlink_metadata(path) else {
        return false;
    };
    if meta.file_type().is_symlink() {
        return true;
    }
    #[cfg(windows)]
    {
        if (meta.file_attributes() & FILE_ATTRIBUTE_REPARSE_POINT) != 0 {
            return true;
        }
    }
    false
}

fn canonicalize_clean(path: &Path) -> Result<PathBuf, String> {
    let canon = fs::canonicalize(path).map_err(|e| e.to_string())?;
    #[cfg(windows)]
    {
        let s = canon.to_string_lossy();
        if let Some(rest) = s.strip_prefix(r"\\?\") {
            if rest.starts_with("UNC\\") {
                return Err("UNC network paths are disallowed.".to_string());
            }
            return Ok(PathBuf::from(rest));
        }
    }
    Ok(canon)
}

fn canonicalize_existing_dir(path: &Path) -> Result<PathBuf, String> {
    if !path.exists() {
        return Err(format!(
            "Workspace root '{}' does not exist.",
            path.display()
        ));
    }
    if has_reparse_or_symlink(path) {
        return Err(format!(
            "Workspace root '{}' cannot be a symlink or junction.",
            path.display()
        ));
    }
    let canon = canonicalize_clean(path)?;
    if !canon.is_dir() {
        return Err(format!(
            "Workspace root '{}' is not a directory.",
            path.display()
        ));
    }
    Ok(canon)
}

const WINDOWS_RESERVED_DEVICES: &[&str] = &[
    "con", "prn", "aux", "nul", "com1", "com2", "com3", "com4", "com5", "com6", "com7", "com8",
    "com9", "lpt1", "lpt2", "lpt3", "lpt4", "lpt5", "lpt6", "lpt7", "lpt8", "lpt9",
];

fn validate_path_syntax(raw_path: &str) -> Result<(), String> {
    if raw_path.trim().is_empty() || raw_path.contains('\0') {
        return Err("Empty or NUL-containing path rejected.".to_string());
    }
    if raw_path.starts_with("\\\\") || raw_path.starts_with("//") || raw_path.starts_with("\\??\\")
    {
        return Err("UNC or Windows device paths are disallowed.".to_string());
    }
    if let Some(pos) = raw_path.find(':') {
        let bytes = raw_path.as_bytes();
        let valid_drive = pos == 1
            && bytes[0].is_ascii_alphabetic()
            && (bytes.get(2) == Some(&b'\\') || bytes.get(2) == Some(&b'/'));
        if !valid_drive || raw_path[2..].contains(':') {
            return Err("Alternate data stream or invalid drive syntax rejected.".to_string());
        }
    }
    for segment in raw_path.split(['\\', '/']) {
        if segment.is_empty() || segment == "." || segment == ".." {
            continue;
        }
        if segment.ends_with(' ') || segment.ends_with('.') {
            return Err(format!(
                "Path component '{segment}' with trailing dot or space rejected."
            ));
        }
        let stem = segment.split('.').next().unwrap_or("").to_ascii_lowercase();
        if WINDOWS_RESERVED_DEVICES.contains(&stem.as_str()) {
            return Err(format!(
                "Windows reserved device name '{segment}' rejected."
            ));
        }
    }
    Ok(())
}

fn is_sensitive_path(path: &Path) -> bool {
    let name = path
        .file_name()
        .map(|s| {
            s.to_string_lossy()
                .trim_end_matches([' ', '.'])
                .to_ascii_lowercase()
        })
        .unwrap_or_default();
    if SAFE_ENV_EXAMPLES.contains(&name.as_str()) {
        return false;
    }
    if SENSITIVE_FILENAMES.contains(&name.as_str()) || name.starts_with(".env.") {
        return true;
    }
    if SENSITIVE_EXTENSIONS.iter().any(|ext| name.ends_with(ext)) {
        return true;
    }
    path.components().any(|c| {
        c.as_os_str()
            .to_string_lossy()
            .trim_end_matches([' ', '.'])
            .eq_ignore_ascii_case(".git")
    })
}

fn strip_prefix_ci(path: &Path, root: &Path) -> Option<PathBuf> {
    let mut p_comps = path.components();
    for r_comp in root.components() {
        let p_comp = p_comps.next()?;
        #[cfg(windows)]
        {
            if !p_comp
                .as_os_str()
                .to_string_lossy()
                .eq_ignore_ascii_case(&r_comp.as_os_str().to_string_lossy())
            {
                return None;
            }
        }
        #[cfg(not(windows))]
        {
            if p_comp != r_comp {
                return None;
            }
        }
    }
    Some(p_comps.collect())
}

fn lexical_normalize(path: &Path) -> PathBuf {
    let mut out = PathBuf::new();
    for comp in path.components() {
        match comp {
            std::path::Component::CurDir => {}
            std::path::Component::ParentDir => {
                out.pop();
            }
            _ => out.push(comp.as_os_str()),
        }
    }
    out
}

fn verify_path_in_roots(
    raw_path: &str,
    roots: &[PathBuf],
    _allow_new: bool,
) -> Result<PathBuf, String> {
    validate_path_syntax(raw_path)?;
    for root in roots {
        if has_reparse_or_symlink(root) {
            return Err(format!(
                "Approved workspace root '{}' is a symlink or junction.",
                root.display()
            ));
        }
    }
    let input = Path::new(raw_path);
    let candidates: Vec<PathBuf> = if input.is_absolute() {
        vec![lexical_normalize(input)]
    } else {
        roots
            .iter()
            .map(|r| lexical_normalize(&r.join(input)))
            .collect()
    };

    for cand in candidates {
        // Walk every component of cand upwards so 8.3 short names or mixed case cannot hide
        // a symlink/junction anywhere below an approved root.
        let mut cur_walk = cand.clone();
        loop {
            if has_reparse_or_symlink(&cur_walk) {
                if let Some(parent) = cur_walk.parent() {
                    if let Ok(canon_parent) = canonicalize_clean(parent) {
                        if roots
                            .iter()
                            .any(|r| strip_prefix_ci(&canon_parent, r).is_some())
                        {
                            return Err(format!(
                                "Refusing path traversing symlink or junction at '{}'.",
                                cur_walk.display()
                            ));
                        }
                    }
                }
            }
            if !cur_walk.pop() {
                break;
            }
        }
        // Resolve the deepest existing ancestor to handle nonexistent leaf targets cleanly.
        let mut probe = cand.clone();
        while !probe.exists() {
            if has_reparse_or_symlink(&probe) {
                return Err(format!(
                    "Symlink/junction rejected at '{}'.",
                    probe.display()
                ));
            }
            if !probe.pop() {
                break;
            }
        }
        if !probe.exists() {
            continue;
        }
        let Ok(canon_ancestor) = canonicalize_clean(&probe) else {
            continue;
        };
        for root in roots {
            if let Some(rel) = strip_prefix_ci(&canon_ancestor, root) {
                // Walk intermediate components between root and existing probe for reparse points
                let mut cur = root.clone();
                for comp in rel.components() {
                    cur.push(comp.as_os_str());
                    if has_reparse_or_symlink(&cur) {
                        return Err(format!(
                            "Refusing path through symlink/junction at '{}'.",
                            cur.display()
                        ));
                    }
                }
                let full_check = if cand.exists() {
                    if has_reparse_or_symlink(&cand) {
                        return Err(format!(
                            "Target '{}' is a symlink or junction.",
                            cand.display()
                        ));
                    }
                    canonicalize_clean(&cand)?
                } else {
                    let tail = strip_prefix_ci(&cand, &probe).unwrap_or_default();
                    if tail
                        .components()
                        .any(|c| matches!(c, std::path::Component::ParentDir))
                    {
                        return Err(
                            "Relative '..' escape on nonexistent leaf rejected.".to_string()
                        );
                    }
                    canon_ancestor.join(tail)
                };
                if is_sensitive_path(&full_check) {
                    return Err(format!(
                        "Access to sensitive file '{}' denied by Rust host broker.",
                        full_check.display()
                    ));
                }
                return Ok(full_check);
            }
        }
    }

    Err(format!(
        "Path '{raw_path}' escapes approved workspace boundaries."
    ))
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn broker_enforces_workspace_boundaries_allowlists_and_emergency_stop() {
        let tmp = std::env::temp_dir().join(format!("nova_sec_test_{}", uuid::Uuid::new_v4()));
        let root_dir = tmp.join("workspace");
        fs::create_dir_all(&root_dir).expect("create root");
        let readme = root_dir.join("README.md");
        fs::write(&readme, "# NOVA").expect("write readme");
        let secret_env = root_dir.join(".env");
        fs::write(&secret_env, "SECRET=1").expect("write .env");

        let broker = PermissionBroker::new(tmp.join("approved_roots.json"));
        broker
            .add_root(&root_dir.to_string_lossy())
            .expect("should add root");

        // Allowed read inside workspace
        let allow_res = broker.evaluate_authorization_request(&json!({
            "tool_name": "file.read",
            "category": "read_only",
            "reversible": true,
            "target_resource": "README.md",
            "sanitized_args": { "path": "README.md" }
        }));
        assert!(matches!(allow_res, BrokerDecision::Allow { .. }));

        // Sensitive .env read denied
        let env_res = broker.evaluate_authorization_request(&json!({
            "tool_name": "file.read",
            "category": "read_only",
            "reversible": true,
            "target_resource": ".env",
            "sanitized_args": { "path": ".env" }
        }));
        assert!(matches!(env_res, BrokerDecision::Deny { .. }));

        // Traversal outside workspace denied
        let trav_res = broker.evaluate_authorization_request(&json!({
            "tool_name": "file.read",
            "category": "read_only",
            "reversible": true,
            "target_resource": "../outside.txt",
            "sanitized_args": { "path": "..\\..\\Windows\\System32\\drivers\\etc\\hosts" }
        }));
        assert!(matches!(trav_res, BrokerDecision::Deny { .. }));

        // Shell execution always denied
        let shell_res = broker.evaluate_authorization_request(&json!({
            "tool_name": "system.open_application",
            "category": "execution",
            "reversible": false,
            "target_resource": "powershell",
            "sanitized_args": { "app_name": "powershell" }
        }));
        assert!(matches!(shell_res, BrokerDecision::Deny { .. }));

        // Write requires explicit user approval
        let write_res = broker.evaluate_authorization_request(&json!({
            "tool_name": "file.write",
            "category": "reversible_write",
            "reversible": true,
            "target_resource": "README.md",
            "sanitized_args": { "path": "README.md" }
        }));
        assert!(matches!(write_res, BrokerDecision::RequireApproval { .. }));

        // Emergency stop denies everything
        broker.set_emergency_stop(true);
        let stopped_res = broker.evaluate_authorization_request(&json!({
            "tool_name": "system.get_stats",
            "category": "read_only",
            "reversible": true,
            "target_resource": "system.get_stats",
            "sanitized_args": {}
        }));
        assert!(matches!(stopped_res, BrokerDecision::Deny { .. }));

        // Reset emergency stop and verify project.run_tests approval binding & runner checks
        broker.set_emergency_stop(false);
        let bad_runner = broker.evaluate_authorization_request(&json!({
            "tool_name": "project.run_tests",
            "category": "execution",
            "reversible": true,
            "target_resource": "pytest in .",
            "sanitized_args": { "profile": "pytest", "path": "." },
            "execution_details": {
                "profile": "pytest",
                "project_dir": root_dir.to_string_lossy(),
                "executable": format!("{}\\.venv\\Scripts\\pytest.exe", root_dir.to_string_lossy()),
                "executable_origin": "project_controlled"
            }
        }));
        assert!(matches!(bad_runner, BrokerDecision::Deny { .. }));

        let good_runner = broker.evaluate_authorization_request(&json!({
            "tool_name": "project.run_tests",
            "category": "execution",
            "reversible": true,
            "target_resource": "pytest in .",
            "sanitized_args": { "profile": "pytest", "path": "." },
            "execution_details": {
                "executes_project_code": true,
                "profile": "pytest",
                "project_dir": root_dir.to_string_lossy(),
                "executable": "C:\\Python313\\python.exe",
                "command": "C:\\Python313\\python.exe -m pytest -q",
                "executable_origin": "nova_runtime_managed"
            }
        }));
        match good_runner {
            BrokerDecision::RequireApproval {
                reason,
                execution_details,
                ..
            } => {
                assert!(reason.contains("project-controlled code"));
                assert!(execution_details.is_some());
            }
            other => panic!("Expected RequireApproval, got {other:?}"),
        }

        // Single-use take_pending + clear_task_pending prevents stale approvals
        broker.record_pending(PendingApproval {
            task_id: "t1".to_string(),
            invocation_id: "inv_t1".to_string(),
            tool_name: "file.write".to_string(),
            target_resource: "README.md".to_string(),
            reason: "r".to_string(),
            risk_level: "medium".to_string(),
            reversible: true,
            execution_details: None,
        });
        broker.record_pending(PendingApproval {
            task_id: "t2".to_string(),
            invocation_id: "inv_t2".to_string(),
            tool_name: "file.write".to_string(),
            target_resource: "README.md".to_string(),
            reason: "r".to_string(),
            risk_level: "medium".to_string(),
            reversible: true,
            execution_details: None,
        });
        broker.clear_task_pending("t1");
        assert!(broker.take_pending("inv_t1").is_none());
        // Wrong task_id must NOT destroy inv_t2 pending approval
        assert!(broker
            .take_pending_for_task("inv_t2", "wrong_task")
            .is_err());
        assert!(broker.take_pending_for_task("inv_t2", "t2").is_ok());
        assert!(broker.take_pending("inv_t2").is_none());

        // system.open_application validates target_path and rejects target_path for calc
        let app_bad_path = broker.evaluate_authorization_request(&json!({
            "tool_name": "system.open_application",
            "category": "execution",
            "reversible": false,
            "target_resource": "notepad (.env)",
            "sanitized_args": { "app_name": "notepad", "target_path": ".env" }
        }));
        assert!(matches!(app_bad_path, BrokerDecision::Deny { .. }));

        let app_calc_path = broker.evaluate_authorization_request(&json!({
            "tool_name": "system.open_application",
            "category": "execution",
            "reversible": false,
            "target_resource": "calc (README.md)",
            "sanitized_args": { "app_name": "calc", "target_path": "README.md" }
        }));
        assert!(matches!(app_calc_path, BrokerDecision::Deny { .. }));

        let app_ok_path = broker.evaluate_authorization_request(&json!({
            "tool_name": "system.open_application",
            "category": "execution",
            "reversible": false,
            "target_resource": "notepad (README.md)",
            "sanitized_args": { "app_name": "notepad", "target_path": "README.md" }
        }));
        assert!(matches!(
            app_ok_path,
            BrokerDecision::RequireApproval { .. }
        ));

        // Missing path args for file tools must fail closed
        let missing_path = broker.evaluate_authorization_request(&json!({
            "tool_name": "file.read",
            "category": "read_only",
            "reversible": true,
            "target_resource": "file.read",
            "sanitized_args": {}
        }));
        assert!(matches!(missing_path, BrokerDecision::Deny { .. }));

        // project.run_tests without execution_details or with profile mismatch / outside project_dir denied
        let missing_details = broker.evaluate_authorization_request(&json!({
            "tool_name": "project.run_tests",
            "category": "execution",
            "reversible": true,
            "target_resource": "pytest in .",
            "sanitized_args": { "profile": "pytest", "path": "." }
        }));
        assert!(matches!(missing_details, BrokerDecision::Deny { .. }));

        let mismatched_details = broker.evaluate_authorization_request(&json!({
            "tool_name": "project.run_tests",
            "category": "execution",
            "reversible": true,
            "target_resource": "pytest in .",
            "sanitized_args": { "profile": "pytest", "path": "." },
            "execution_details": {
                "profile": "vitest",
                "project_dir": root_dir.to_string_lossy(),
                "executable": "C:\\Python313\\python.exe",
                "command": "C:\\Python313\\python.exe -m pytest -q",
                "executable_origin": "nova_runtime_managed"
            }
        }));
        assert!(matches!(mismatched_details, BrokerDecision::Deny { .. }));

        // Trailing dots/spaces and DOS device names rejected
        for bad_name in ["secret.key.", "id_rsa ", "NUL", "COM1.txt", ".git./config"] {
            let res = broker.evaluate_authorization_request(&json!({
                "tool_name": "file.create",
                "category": "reversible_write",
                "reversible": true,
                "target_resource": bad_name,
                "sanitized_args": { "path": bad_name }
            }));
            assert!(
                matches!(res, BrokerDecision::Deny { .. }),
                "Expected Deny for '{bad_name}'"
            );
        }

        // Case-insensitive Windows junction traversal blocked
        #[cfg(windows)]
        {
            let real_sub = root_dir.join("real_sub");
            let junc_sub = root_dir.join("junc_sub");
            fs::create_dir_all(&real_sub).expect("create real_sub");
            let mk = std::process::Command::new("cmd")
                .args([
                    "/c",
                    "mklink",
                    "/J",
                    &junc_sub.to_string_lossy(),
                    &real_sub.to_string_lossy(),
                ])
                .output();
            if let Ok(out) = mk {
                if out.status.success() {
                    let mixed_case = junc_sub
                        .join("new_file.txt")
                        .to_string_lossy()
                        .to_ascii_lowercase();
                    let junc_res = broker.evaluate_authorization_request(&json!({
                        "tool_name": "file.create",
                        "category": "reversible_write",
                        "reversible": true,
                        "target_resource": "junc_sub/new_file.txt",
                        "sanitized_args": { "path": mixed_case }
                    }));
                    assert!(
                        matches!(junc_res, BrokerDecision::Deny { .. }),
                        "Mixed-case path through NTFS junction must be denied"
                    );
                }
            }
        }

        let _ = fs::remove_dir_all(&tmp);
    }
}
