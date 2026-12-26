//! Everything that is changed on the PC is written down before it is changed, so that it is put back at the end, or at the next start after a crash.

use crate::sys::{run, running};
use std::path::PathBuf;
use std::sync::Mutex;

pub const RULE: &str = "OpenVega hotspot";
pub const SERVICES: [&str; 3] = ["icssvc", "SharedAccess", "W32Time"]; // the only ones that are ever stopped, so also the only ones that are started again
pub const CLASS: &str = r"HKLM\SYSTEM\CurrentControlSet\Control\Class\{4d36e972-e325-11ce-bfc1-08002be10318}";

#[derive(Clone, Debug, PartialEq)]
pub enum Change {
    Rule,
    /// An adapter's address. before: "dhcp", or "ADDRESS MASK GATEWAY" with - for none.
    Address { index: u32, before: String },
    /// Its made up hardware address, in this key of the registry. before: the one someone had set there, or -. name: to restart it with.
    Hardware { key: String, before: String, name: String },
    Down { name: String },
    Service(String),
}

fn plain(s: &str) -> bool {
    s.len() == 4 && s.bytes().all(|b| b.is_ascii_digit())
}

impl Change {
    fn line(&self) -> String {
        match self {
            Change::Rule => "rule".into(),
            Change::Address { index, before } => format!("address\t{index}\t{before}"),
            Change::Hardware { key, before, name } => format!("hardware\t{key}\t{before}\t{name}"),
            Change::Down { name } => format!("down\t{name}"),
            Change::Service(s) => format!("service\t{s}"),
        }
    }

    fn read(line: &str) -> Option<Change> {
        match line.split('\t').collect::<Vec<_>>().as_slice() {
            ["rule"] => Some(Change::Rule),
            ["address", index, before] => Some(Change::Address { index: index.parse().ok()?, before: before.to_string() }),
            ["hardware", key, before, name] if plain(key) => Some(Change::Hardware { key: key.to_string(), before: before.to_string(), name: name.to_string() }),
            ["down", name] => Some(Change::Down { name: name.to_string() }),
            ["service", s] if SERVICES.contains(s) => Some(Change::Service(s.to_string())),
            _ => None,
        }
    }

    fn undo(&self) {
        match self {
            Change::Rule => {
                run("netsh", &["advfirewall", "firewall", "delete", "rule", &format!("name={RULE}")]);
            }
            Change::Address { index, before } => {
                let name = format!("name={index}");
                match before.split(' ').collect::<Vec<_>>().as_slice() {
                    [ip, mask, gateway] => {
                        let (ip, mask, router) = (format!("address={ip}"), format!("mask={mask}"), format!("gateway={gateway}"));
                        let words = ["interface", "ipv4", "set", "address", &name, "source=static", &ip, &mask, &router];
                        run("netsh", &words[..if *gateway == "-" { 8 } else { 9 }]);
                    }
                    _ => {
                        run("netsh", &["interface", "ipv4", "set", "address", &name, "source=dhcp"]); // a Wi-Fi Direct adapter may already be gone, which is fine
                    }
                }
            }
            Change::Hardware { key, before, name } => {
                set_hardware(key, before);
                power(name, false);
                power(name, true);
            }
            Change::Down { name } => power(name, true),
            Change::Service(s) => {
                if !running(s) {
                    run("net", &["start", s]);
                }
            }
        }
    }
}

/// Take a whole adapter down, or bring it up. The Fire Stick sees its cable go.
pub fn power(name: &str, on: bool) {
    run("netsh", &["interface", "set", "interface", &format!("name={name}"), if on { "admin=enabled" } else { "admin=disabled" }]);
}

/// The hardware address in the registry, which the adapter takes when it comes up. -: its own.
pub fn set_hardware(key: &str, address: &str) {
    let path = format!("{CLASS}\\{key}");
    if address == "-" {
        run("reg", &["delete", &path, "/v", "NetworkAddress", "/f"]);
    } else {
        run("reg", &["add", &path, "/v", "NetworkAddress", "/t", "REG_SZ", "/d", address, "/f"]);
    }
}

pub struct Journal(Mutex<Vec<Change>>);

fn file() -> PathBuf {
    std::env::temp_dir().join("openvega-hotspot-undo.txt")
}

impl Journal {
    /// Starts by putting back what a crash left behind.
    pub fn new() -> Journal {
        if let Ok(text) = std::fs::read_to_string(file()) {
            for change in text.lines().filter_map(Change::read).collect::<Vec<_>>().iter().rev() {
                change.undo();
            }
            let _ = std::fs::remove_file(file());
        }
        Journal(Mutex::new(Vec::new()))
    }

    fn save(all: &[Change]) {
        let _ = std::fs::write(file(), all.iter().map(|c| c.line() + "\n").collect::<String>());
    }

    /// Before the change is made.
    pub fn add(&self, change: Change) {
        let mut all = self.0.lock().unwrap();
        let same = |c: &Change| match (c, &change) {
            (Change::Address { index: a, .. }, Change::Address { index: b, .. }) => a == b, // the first one knows how it was
            _ => *c == change,
        };
        if !all.iter().any(same) {
            all.push(change);
            Self::save(&all);
        }
    }

    pub fn drop(&self, change: &Change) {
        let mut all = self.0.lock().unwrap();
        all.retain(|c| c != change);
        Self::save(&all);
    }

    pub fn undo_all(&self) {
        let mut all = self.0.lock().unwrap();
        for change in all.drain(..).rev() {
            change.undo();
        }
        let _ = std::fs::remove_file(file());
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn what_is_written_down_can_be_read_again() {
        for c in [
            Change::Rule,
            Change::Address { index: 7, before: "192.168.0.5 255.255.255.0 -".into() },
            Change::Hardware { key: "0004".into(), before: "-".into(), name: "Ethernet 2".into() },
            Change::Down { name: "Ethernet 2".into() },
            Change::Service("W32Time".into()),
        ] {
            assert_eq!(Change::read(&c.line()), Some(c));
        }
    }

    #[test]
    fn nothing_else_is_ever_run() {
        for line in ["service\tWinDefend", "hardware\t..\\..\\x\t-\tEthernet", "run\tcalc", "address\tx\tdhcp", ""] {
            assert_eq!(Change::read(line), None);
        }
    }
}
