#![windows_subsystem = "windows"]
mod session;
mod shell;
mod task;
mod voice;
mod voice_job;
fn main() {
    shell::run()
}
