//! Windows' own tools, and its network adapters.

use std::process::Command;

/// Run one of Windows' own tools without a window. Whether it worked, and what it said.
pub fn run(program: &str, words: &[&str]) -> (bool, String) {
    let mut command = Command::new(program);
    command.args(words);
    #[cfg(windows)]
    std::os::windows::process::CommandExt::creation_flags(&mut command, 0x0800_0000);
    match command.output() {
        Ok(o) => (o.status.success(), String::from_utf8_lossy(&o.stdout).into_owned() + &String::from_utf8_lossy(&o.stderr)),
        Err(why) => (false, why.to_string()),
    }
}

/// Is this service on?
pub fn running(service: &str) -> bool {
    let (ok, said) = run("sc", &["query", service]);
    ok && said.contains("RUNNING")
}

#[cfg(windows)]
pub use adapters::*;

#[cfg(windows)]
mod adapters {
    use std::net::Ipv4Addr;
    use windows::Win32::NetworkManagement::IpHelper::*;
    use windows::Win32::NetworkManagement::Ndis::IfOperStatusUp;
    use windows::Win32::Networking::WinSock::{AF_INET, SOCKADDR_IN, SOCKET_ADDRESS};

    #[derive(Clone, Debug)]
    pub struct Adapter {
        pub index: u32,
        pub id: String,          // {GUID}
        pub name: String,        // what Windows calls it, such as Ethernet 2
        pub description: String, // what the driver calls it
        pub up: bool,
        pub automatic: bool, // its address comes from DHCP
        pub address: Option<(Ipv4Addr, u8)>,
        pub gateway: Option<Ipv4Addr>,
    }

    impl Adapter {
        pub fn is_wifi_direct(&self) -> bool {
            self.description.to_ascii_lowercase().contains("wi-fi direct")
        }

        /// How its address is now, in the words of undo.rs.
        pub fn before(&self) -> String {
            match self.address.filter(|(ip, _)| !self.automatic && !ip.is_link_local()) {
                Some((ip, prefix)) => {
                    let mask = Ipv4Addr::from(u32::MAX.checked_shl(32 - u32::from(prefix)).unwrap_or(0));
                    format!("{ip} {mask} {}", self.gateway.map_or("-".into(), |g| g.to_string()))
                }
                None => "dhcp".into(),
            }
        }
    }

    unsafe fn wide(p: windows::core::PWSTR) -> String {
        if p.is_null() { String::new() } else { unsafe { p.to_string().unwrap_or_default() } }
    }

    unsafe fn ipv4(a: &SOCKET_ADDRESS) -> Option<Ipv4Addr> {
        unsafe {
            if a.lpSockaddr.is_null() || (*a.lpSockaddr).sa_family != AF_INET {
                return None;
            }
            Some(Ipv4Addr::from(u32::from_be((*(a.lpSockaddr as *const SOCKADDR_IN)).sin_addr.S_un.S_addr)))
        }
    }

    pub fn adapters() -> Vec<Adapter> {
        // ALL_INTERFACES: or one that just lost its address is left out
        let flags = GAA_FLAG_SKIP_ANYCAST | GAA_FLAG_SKIP_MULTICAST | GAA_FLAG_SKIP_DNS_SERVER | GAA_FLAG_INCLUDE_GATEWAYS | GAA_FLAG_INCLUDE_ALL_INTERFACES;
        let mut size: u32 = 32 * 1024;
        let mut room: Vec<u64> = Vec::new(); // u64: it has to start on a multiple of 8
        for _ in 0..4 {
            room = vec![0u64; (size as usize).div_ceil(8)];
            match unsafe { GetAdaptersAddresses(AF_INET.0 as u32, flags, None, Some(room.as_mut_ptr().cast()), &mut size) } {
                0 => break,
                111 => continue, // it needs more room, and now says how much
                _ => return vec![],
            }
        }
        let mut found = Vec::new();
        let mut at = room.as_ptr() as *const IP_ADAPTER_ADDRESSES_LH;
        while !at.is_null() {
            let a = unsafe { &*at };
            let (mut address, mut gateway) = (None, None);
            let mut u = a.FirstUnicastAddress;
            while !u.is_null() {
                let one = unsafe { &*u };
                if let Some(ip) = unsafe { ipv4(&one.Address) } {
                    if address.is_none() || !ip.is_link_local() {
                        address = Some((ip, one.OnLinkPrefixLength));
                    }
                }
                u = one.Next;
            }
            let mut g = a.FirstGatewayAddress;
            while !g.is_null() {
                let one = unsafe { &*g };
                gateway = gateway.or(unsafe { ipv4(&one.Address) });
                g = one.Next;
            }
            found.push(Adapter {
                index: unsafe { a.Anonymous1.Anonymous.IfIndex },
                id: unsafe { a.AdapterName.to_string().unwrap_or_default() },
                name: unsafe { wide(a.FriendlyName) },
                description: unsafe { wide(a.Description) },
                up: a.OperStatus == IfOperStatusUp,
                automatic: unsafe { a.Anonymous2.Flags } & 0x4 != 0,
                address,
                gateway,
            });
            at = a.Next;
        }
        found
    }

    pub fn adapter(index: u32) -> Option<Adapter> {
        adapters().into_iter().find(|a| a.index == index)
    }

    /// Does this address still answer? Asks for its hardware address.
    pub fn answers(ip: Ipv4Addr) -> bool {
        let (mut hardware, mut size) = ([0u32; 2], 6u32);
        unsafe { SendARP(u32::from_ne_bytes(ip.octets()), 0, hardware.as_mut_ptr().cast(), &mut size) == 0 }
    }
}
