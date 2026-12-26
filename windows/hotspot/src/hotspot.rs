//! The hotspot on Windows: a Wi-Fi Direct network that any Wi-Fi client can join, or an Ethernet adapter.

use crate::ap::Ap;
use crate::dhcp::{self, Mac};
use crate::sys::{adapter, adapters, answers, run as tool, running, Adapter};
use crate::undo::{power, set_hardware, Change, Journal, CLASS, RULE, SERVICES};
use crate::{gateway, made_up, say, Asked};
use std::collections::{HashMap, HashSet};
use std::io::{BufRead, BufReader, ErrorKind};
use std::net::{Ipv4Addr, TcpListener, TcpStream, UdpSocket};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::thread::{sleep, JoinHandle};
use std::time::{Duration, Instant};
use windows::Win32::System::WinRT::{RoInitialize, RO_INIT_MULTITHREADED};

type Joined = Arc<Mutex<HashMap<Mac, Ipv4Addr>>>;

fn wait<T>(seconds: u64, mut look: impl FnMut() -> Option<T>) -> Option<T> {
    let end = Instant::now() + Duration::from_secs(seconds);
    loop {
        if let Some(found) = look() {
            return Some(found);
        }
        if Instant::now() > end {
            return None;
        }
        sleep(Duration::from_millis(150));
    }
}

/// The addresses, on their own thread until it is dropped.
struct Addresses {
    over: Arc<AtomicBool>,
    thread: Option<JoinHandle<()>>,
}

impl Addresses {
    fn start(ours: Ipv4Addr, joined: Joined) -> Result<Addresses, String> {
        // On the hotspot's own address, not on all of them: Windows still hands over what is sent to everyone, and nothing of the home network comes in.
        let line = wait(10, || UdpSocket::bind((ours, 67)).ok()).ok_or("Port 67 is in use by another program.")?;
        let _ = line.set_broadcast(true);
        let _ = line.set_read_timeout(Some(Duration::from_millis(300)));
        let over = Arc::new(AtomicBool::new(false));
        let stop = over.clone();
        let thread = std::thread::spawn(move || {
            let (mut server, mut room) = (dhcp::Server::new(ours), [0u8; 2048]);
            while !stop.load(Ordering::Relaxed) {
                let size = match line.recv_from(&mut room) {
                    Ok((size, _)) => size,
                    Err(why) if matches!(why.kind(), ErrorKind::WouldBlock | ErrorKind::TimedOut | ErrorKind::ConnectionReset) => continue,
                    Err(_) => {
                        sleep(Duration::from_millis(300)); // the adapter is down for a moment
                        continue;
                    }
                };
                let Some(answer) = server.answer(&room[..size]) else { continue };
                let _ = line.send_to(&answer.bytes, (answer.to, 68));
                if let Some((ip, mac, name)) = answer.joined {
                    joined.lock().unwrap().insert(mac, ip);
                    say(format!("joined {ip} {} {name}", dhcp::text(&mac)).trim_end());
                }
            }
        });
        Ok(Addresses { over, thread: Some(thread) })
    }
}

impl Drop for Addresses {
    fn drop(&mut self) {
        self.over.store(true, Ordering::Relaxed);
        if let Some(thread) = self.thread.take() {
            let _ = thread.join();
        }
    }
}

struct Hotspot {
    asked: Asked,
    journal: Journal,
    ap: Option<Ap>,
    index: u32,
    addresses: Option<Addresses>,
    joined: Joined,
}

impl Hotspot {
    fn link_off(&mut self, seconds: u64) {
        say("link off");
        self.addresses = None;
        if self.asked.wifi.is_some() {
            self.ap = None; // stops it
        } else {
            self.journal.add(Change::Down { name: self.asked.adapter.clone() });
            power(&self.asked.adapter, false);
        }
        sleep(Duration::from_secs(seconds));
    }

    fn link_on(&mut self) -> Result<(), String> {
        if let Some((name, password)) = self.asked.wifi.clone() {
            let before: HashSet<u32> = adapters().iter().filter(|a| a.is_wifi_direct() && a.up).map(|a| a.index).collect();
            self.ap = Some(Ap::start(&name, &password).map_err(|(why, _)| format!("Wi-Fi hotspot did not start. {why}"))?);
            let find = || {
                let up: Vec<Adapter> = adapters().into_iter().filter(|a| a.is_wifi_direct() && a.up).collect();
                up.iter().find(|a| !before.contains(&a.index)).or(up.first()).cloned() // a screen that is being cast to uses one too
            };
            self.index = wait(15, find).ok_or("Wi-Fi hotspot did not start. Windows made no adapter for it.")?.index;
        } else {
            self.made_up_hardware();
            power(&self.asked.adapter, true);
            self.journal.drop(&Change::Down { name: self.asked.adapter.clone() });
            let name = self.asked.adapter.clone();
            self.index = wait(15, || adapters().into_iter().find(|a| a.name == name)).ok_or(format!("Adapter not found: {name}"))?.index;
        }
        self.free_ports()?;
        self.address()?;
        say("link on");
        self.addresses = Some(Addresses::start(self.asked.gateway, self.joined.clone())?);
        Ok(())
    }

    /// Windows' own internet sharing and clock use the ports a stick asks at. They are started again at the end.
    fn free_ports(&self) -> Result<(), String> {
        for service in SERVICES {
            if running(service) {
                self.journal.add(Change::Service(service.into()));
                tool("net", &["stop", service, "/y"]);
            }
        }
        wait(15, || (!SERVICES.iter().any(|s| running(s))).then_some(())).ok_or("Windows' internet sharing could not be stopped.".into())
    }

    fn address(&self) -> Result<(), String> {
        let now = adapter(self.index).ok_or("The adapter is gone.")?;
        self.journal.add(Change::Address { index: self.index, before: now.before() });
        let ours = self.asked.gateway;
        // active: only until the PC restarts, in case nothing else puts it back
        let (ok, said) = tool("netsh", &["interface", "ipv4", "set", "address", &format!("name={}", self.index), "source=static", &format!("address={ours}"), "mask=255.255.255.0", "store=active"]);
        wait(20, || TcpListener::bind((ours, 0)).ok()).map(drop).ok_or_else(|| format!("Windows did not take the address {ours}. {}", if ok { "" } else { said.trim() }).trim().into())
    }

    /// Another hardware address makes it an adapter the stick has not seen. Not every driver takes one, and then only the network is another.
    fn made_up_hardware(&self) {
        if self.asked.mac.is_empty() {
            return;
        }
        let Some(a) = adapters().into_iter().find(|a| a.name == self.asked.adapter) else { return };
        let key = (0..200).map(|n| format!("{n:04}")).find(|key| tool("reg", &["query", &format!("{CLASS}\\{key}"), "/v", "NetCfgInstanceId"]).1.contains(&a.id));
        let Some(key) = key else { return };
        let (_, said) = tool("reg", &["query", &format!("{CLASS}\\{key}"), "/v", "NetworkAddress"]);
        let before = said.split("REG_SZ").nth(1).map(str::trim).filter(|v| !v.is_empty()).unwrap_or("-").to_string();
        self.journal.add(Change::Hardware { key: key.clone(), before, name: self.asked.adapter.clone() });
        set_hardware(&key, &self.asked.mac);
    }

    /// Windows keeps strangers out. Only OpenVega may be reached, only on this network, and only while it is on.
    fn let_in(&self) {
        self.journal.add(Change::Rule);
        tool("netsh", &["advfirewall", "firewall", "delete", "rule", &format!("name={RULE}")]);
        let own = std::env::current_exe().map(|p| p.to_string_lossy().into_owned()).unwrap_or_default();
        for (program, protocol, ports) in [(self.asked.program.as_str(), "TCP", "80,443"), (self.asked.program.as_str(), "UDP", "53,123"), (own.as_str(), "UDP", "67")] {
            tool("netsh", &["advfirewall", "firewall", "add", "rule", &format!("name={RULE}"), "dir=in", "action=allow", "profile=any", &format!("program={program}"),
                &format!("protocol={protocol}"), &format!("localport={ports}"), &format!("remoteip={}", if ports == "67" { "any" } else { "10.89.0.0/16" })]);
        }
    }

    fn start(&mut self) -> Result<(), String> {
        if self.asked.wifi.is_none() {
            let name = &self.asked.adapter;
            let a = adapters().into_iter().find(|a| a.name == *name).ok_or(format!("Adapter not found: {name}"))?;
            if a.up && a.gateway.is_some() {
                return Err(format!("{name} is this PC's internet connection.")); // we would hand out addresses on someone's home network
            }
        }
        self.let_in();
        let pause = if self.asked.wifi.is_some() { 0 } else { 3 }; // a stick already on the cable has to see it go
        self.link_off(pause);
        self.link_on()
    }

    fn replug(&mut self, gateway: Ipv4Addr, mac: String) -> Result<(), String> {
        self.asked.gateway = gateway;
        self.asked.mac = mac;
        self.joined.lock().unwrap().clear();
        self.link_off(3);
        self.link_on()
    }
}

/// Over Wi-Fi nothing says that a stick left, so they are asked now and then whether they are still there.
fn look_after(joined: Joined, over: Arc<AtomicBool>) {
    let mut missed: HashMap<Mac, u32> = HashMap::new();
    while !over.load(Ordering::Relaxed) {
        sleep(Duration::from_secs(4));
        let now: Vec<(Mac, Ipv4Addr)> = joined.lock().unwrap().iter().map(|(m, i)| (*m, *i)).collect();
        for (mac, ip) in now {
            let times = missed.entry(mac).or_default();
            *times = if answers(ip) { 0 } else { *times + 1 };
            if *times == 4 && joined.lock().unwrap().remove(&mac).is_some() {
                say(&format!("left {}", dhcp::text(&mac)));
            }
        }
    }
}

pub fn run(asked: Asked, line: TcpStream) -> i32 {
    unsafe {
        let _ = RoInitialize(RO_INIT_MULTITHREADED);
    }
    let wifi = asked.wifi.is_some();
    let over = Arc::new(AtomicBool::new(false));
    let mut h = Hotspot { asked, journal: Journal::new(), ap: None, index: 0, addresses: None, joined: Joined::default() };
    let mut went = h.start();
    if went.is_ok() {
        say("ready");
        if wifi {
            let (joined, over) = (h.joined.clone(), over.clone());
            std::thread::spawn(move || look_after(joined, over));
        }
        for command in BufReader::new(line).lines().map_while(Result::ok) {
            let words: Vec<&str> = command.split(' ').collect();
            went = match words.as_slice() {
                ["replug", to, mac] => match (gateway(to), made_up(mac)) {
                    (Some(to), Some(mac)) => h.replug(to, mac).map(|()| say("ready")),
                    _ => Ok(()),
                },
                ["reconnect"] => {
                    h.link_off(1);
                    h.link_on()
                }
                _ => Ok(()),
            };
            if went.is_err() {
                break;
            }
        }
    }
    if let Err(why) = &went {
        say(&format!("error {why}"));
    }
    over.store(true, Ordering::Relaxed);
    h.addresses = None;
    h.ap = None;
    h.journal.undo_all();
    i32::from(went.is_err())
}
