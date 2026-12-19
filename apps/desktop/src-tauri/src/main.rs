#![windows_subsystem = "windows"]
mod session;
mod shell;
mod voice;
fn main() {
    shell::run()
}
