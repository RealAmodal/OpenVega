//! Makes one adapter of a Windows PC a hotspot for Fire Sticks, until OpenVega closes. The same job as openvega/system/linux-network.sh.
//!
//! Windows starts it as administrator, and then nothing can be read from it, so it connects back to OpenVega on this PC and shows it the key it was given.
//! It says "link off", "link on", "ready", "joined IP MAC NAME" and "left MAC", or "error ..." before it ends, and takes "replug GATEWAY MAC" and "reconnect".
//! When the connection closes, everything it changed is put back.
//!
//! openvega-hotspot --to PORT --key KEY --allow PROGRAM ADAPTER GATEWAY MAC|- [WIFI-NAME WIFI-PASSWORD]
#![cfg_attr(windows, windows_subsystem = "windows")]
#![cfg_attr(not(windows), allow(dead_code))]

mod dhcp;
mod sys;
mod undo;

#[cfg(windows)]
mod ap;
#[cfg(windows)]
mod hotspot;

use std::io::Write;
use std::net::{Ipv4Addr, TcpStream};
use std::sync::Mutex;

static OUT: Mutex<Option<TcpStream>> = Mutex::new(None);

/// One line to OpenVega.
pub fn say(line: &str) {
    if let Some(out) = OUT.lock().unwrap().as_mut() {
        let _ = out.write_all(format!("{line}\n").as_bytes());
    }
}

/// Something that only matters when it is looked into. OpenVega leaves these out.
#[macro_export]
macro_rules! note {
    ($($t:tt)*) => { $crate::say(&format!("note {}", format!($($t)*))) };
}

pub struct Asked {
    pub program: String,
    pub adapter: String,
    pub gateway: Ipv4Addr,
    pub mac: String,
    pub wifi: Option<(String, String)>,
}

/// 10.89.x.1, or nothing.
pub fn gateway(text: &str) -> Option<Ipv4Addr> {
    text.parse::<Ipv4Addr>().ok().filter(|ip| matches!(ip.octets(), [10, 89, _, 1]))
}

/// "" for the adapter's own, 12 letters for a made up one, or nothing when it is neither.
pub fn made_up(text: &str) -> Option<String> {
    let plain = text.replace(':', "").to_uppercase();
    match text {
        "-" => Some(String::new()),
        _ if plain.len() == 12 && plain.starts_with("02") && plain.bytes().all(|b| b.is_ascii_hexdigit()) => Some(plain),
        _ => None,
    }
}

fn read(words: &[String]) -> Option<(u16, String, Asked)> {
    let (mut port, mut key, mut program, mut rest) = (0, String::new(), String::new(), Vec::new());
    let mut words = words.iter();
    while let Some(word) = words.next() {
        match word.as_str() {
            "--to" => port = words.next()?.parse().ok()?,
            "--key" => key = words.next()?.clone(),
            "--allow" => program = words.next()?.clone(),
            _ => rest.push(word.clone()),
        }
    }
    let wifi = match rest.len() {
        3 => None,
        5 => Some((rest[3].clone(), rest[4].clone())),
        _ => return None,
    };
    let asked = Asked { program, adapter: rest[0].clone(), gateway: gateway(&rest[1])?, mac: made_up(&rest[2])?, wifi };
    (port != 0 && !key.is_empty()).then_some((port, key, asked))
}

fn main() {
    let words: Vec<String> = std::env::args().skip(1).collect();
    let Some((port, key, asked)) = read(&words) else { std::process::exit(2) };
    let Ok(line) = TcpStream::connect(("127.0.0.1", port)) else { std::process::exit(3) };
    let _ = line.set_nodelay(true);
    *OUT.lock().unwrap() = line.try_clone().ok();
    say(&key);
    #[cfg(windows)]
    let code = hotspot::run(asked, line);
    #[cfg(not(windows))]
    let code = {
        let _ = asked.program.len() + asked.adapter.len() + asked.mac.len() + asked.wifi.map_or(0, |w| w.0.len());
        say("error This is only for Windows.");
        2
    };
    std::process::exit(code);
}

#[cfg(test)]
mod tests {
    use super::*;

    fn words(text: &str) -> Vec<String> {
        text.split(' ').map(String::from).collect()
    }

    #[test]
    fn what_it_is_asked() {
        let (port, key, a) = read(&words("--to 5000 --key abc --allow C:\\o.exe Ethernet 10.89.73.1 -")).unwrap();
        assert_eq!((port, key.as_str(), a.adapter.as_str(), a.mac.as_str(), a.wifi), (5000, "abc", "Ethernet", "", None));
        let a = read(&words("--to 5000 --key abc --allow x Wi-Fi 10.89.74.1 02:aa:bb:cc:dd:ee wifi-1 12345678")).unwrap().2;
        assert_eq!((a.mac.as_str(), a.wifi), ("02AABBCCDDEE", Some(("wifi-1".into(), "12345678".into()))));
        for wrong in ["--to 5000 --key abc --allow x Ethernet 192.168.0.1 -", "--to 5000 --key abc --allow x Ethernet 10.89.73.1 aa", "--to 5000 --allow x Ethernet 10.89.73.1 -", "Ethernet"] {
            assert!(read(&words(wrong)).is_none(), "{wrong}");
        }
    }
}
