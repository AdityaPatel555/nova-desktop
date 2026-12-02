#[cfg(not(windows))]
mod stub;
#[cfg(windows)]
mod windows;

#[cfg(not(windows))]
pub use stub::{configure_hidden_window, ProcessGuard};
#[cfg(windows)]
pub use windows::{configure_hidden_window, ProcessGuard};

pub const DEFAULT_GLOBAL_SHORTCUT: &str = "Ctrl+Shift+Space";
