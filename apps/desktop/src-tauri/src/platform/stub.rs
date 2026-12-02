use std::process::{Child, Command};

pub fn configure_hidden_window(_cmd: &mut Command) {}

pub struct ProcessGuard;

impl ProcessGuard {
    pub fn attach(_child: &Child) -> Result<Self, String> {
        Ok(Self)
    }
}
