use std::os::windows::io::AsRawHandle;
use std::os::windows::process::CommandExt;
use std::process::{Child, Command};

use windows_sys::Win32::Foundation::{CloseHandle, HANDLE, INVALID_HANDLE_VALUE};
use windows_sys::Win32::System::JobObjects::{
    AssignProcessToJobObject, CreateJobObjectW, JobObjectExtendedLimitInformation,
    SetInformationJobObject, JOBOBJECT_EXTENDED_LIMIT_INFORMATION,
    JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
};

const CREATE_NO_WINDOW: u32 = 0x0800_0000;

/// Configures a child process not to spawn a visible console window on Windows.
pub fn configure_hidden_window(cmd: &mut Command) {
    cmd.creation_flags(CREATE_NO_WINDOW);
}

/// Ensures the supervised Python child process is killed if the Rust host terminates unexpectedly.
pub struct ProcessGuard {
    job_handle: HANDLE,
}

unsafe impl Send for ProcessGuard {}
unsafe impl Sync for ProcessGuard {}

impl ProcessGuard {
    pub fn attach(child: &Child) -> Result<Self, String> {
        // SAFETY: Win32 job object lifecycle with verified handle checks and Drop cleanup.
        unsafe {
            let job = CreateJobObjectW(std::ptr::null(), std::ptr::null());
            if job.is_null() || job == INVALID_HANDLE_VALUE {
                return Err("CreateJobObjectW failed".to_string());
            }

            let mut info: JOBOBJECT_EXTENDED_LIMIT_INFORMATION = std::mem::zeroed();
            info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;

            let set_ok = SetInformationJobObject(
                job,
                JobObjectExtendedLimitInformation,
                (&raw const info).cast(),
                std::mem::size_of::<JOBOBJECT_EXTENDED_LIMIT_INFORMATION>() as u32,
            );
            if set_ok == 0 {
                CloseHandle(job);
                return Err("SetInformationJobObject failed".to_string());
            }

            let child_handle = child.as_raw_handle() as HANDLE;
            let assign_ok = AssignProcessToJobObject(job, child_handle);
            if assign_ok == 0 {
                CloseHandle(job);
                return Err("AssignProcessToJobObject failed".to_string());
            }

            Ok(Self { job_handle: job })
        }
    }
}

impl Drop for ProcessGuard {
    fn drop(&mut self) {
        if !self.job_handle.is_null() && self.job_handle != INVALID_HANDLE_VALUE {
            // SAFETY: Closing the job handle triggers JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE.
            unsafe {
                CloseHandle(self.job_handle);
            }
        }
    }
}
