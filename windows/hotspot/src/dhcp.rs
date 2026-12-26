//! Addresses for the Fire Sticks on this hotspot: .20 to .199, for an hour, the same one for the same stick.
//! What it answers is what openvega/core/ethernet.py answers.

use std::collections::HashMap;
use std::net::Ipv4Addr;

const COOKIE: [u8; 4] = [99, 130, 83, 99];
const LEASE: u32 = 3600;
const DISCOVER: u8 = 1;
const OFFER: u8 = 2;
const REQUEST: u8 = 3;
const ACK: u8 = 5;
const NAK: u8 = 6;
const INFORM: u8 = 8;

pub type Mac = [u8; 6];

pub struct Answer {
    pub bytes: Vec<u8>,
    pub to: Ipv4Addr,
    /// A stick that has its address now: IP, hardware address, name.
    pub joined: Option<(Ipv4Addr, Mac, String)>,
}

pub struct Server {
    gateway: Ipv4Addr,
    leases: HashMap<Mac, Ipv4Addr>,
}

pub fn text(mac: &Mac) -> String {
    mac.iter().map(|b| format!("{b:02x}")).collect::<Vec<_>>().join(":")
}

fn ip(b: &[u8]) -> Ipv4Addr {
    Ipv4Addr::new(b[0], b[1], b[2], b[3])
}

impl Server {
    pub fn new(gateway: Ipv4Addr) -> Server {
        Server { gateway, leases: HashMap::new() }
    }

    fn at(&self, last: u8) -> Ipv4Addr {
        let g = self.gateway.octets();
        Ipv4Addr::new(g[0], g[1], g[2], last)
    }

    fn lease(&mut self, mac: Mac) -> Option<Ipv4Addr> {
        if let Some(have) = self.leases.get(&mac) {
            return Some(*have);
        }
        let start = mac.iter().fold(0u32, |sum, b| (sum * 31 + u32::from(*b)) % 180);
        let free = (0..180).map(|n| self.at(20 + ((start + n) % 180) as u8)).find(|ip| !self.leases.values().any(|used| used == ip))?;
        self.leases.insert(mac, free);
        Some(free)
    }

    pub fn answer(&mut self, p: &[u8]) -> Option<Answer> {
        if p.len() < 240 || p[0] != 1 || p[1] != 1 || p[2] != 6 || p[236..240] != COOKIE || p[24..28] != [0; 4] {
            return None;
        }
        let mac: Mac = p[28..34].try_into().ok()?;
        let (mut kind, mut wanted, mut server, mut name) = (0, None, None, String::new());
        let mut i = 240;
        while i < p.len() && p[i] != 255 {
            if p[i] == 0 {
                i += 1;
                continue;
            }
            let size = *p.get(i + 1)? as usize;
            let value = p.get(i + 2..i + 2 + size)?;
            match (p[i], size) {
                (53, 1) => kind = value[0],
                (50, 4) => wanted = Some(ip(value)),
                (54, 4) => server = Some(ip(value)),
                (12, _) => name = String::from_utf8_lossy(value).chars().filter(|c| c.is_ascii_graphic()).collect(),
                _ => {}
            }
            i += 2 + size;
        }
        let has = ip(&p[12..16]);
        // Never to 255.255.255.255: Windows sends that out of whichever adapter it likes best, which could be the home network.
        // This network's own broadcast address only leaves through the hotspot.
        let everyone = self.at(255);
        match kind {
            DISCOVER => {
                let address = self.lease(mac)?;
                Some(Answer { bytes: self.build(p, OFFER, address), to: everyone, joined: None })
            }
            REQUEST => {
                if server.is_some_and(|s| s != self.gateway) {
                    return None; // it took another one's offer
                }
                let address = self.lease(mac)?;
                if wanted.unwrap_or(has) != address {
                    return Some(Answer { bytes: self.build(p, NAK, Ipv4Addr::UNSPECIFIED), to: everyone, joined: None }); // from another network: it has to ask again
                }
                Some(Answer { bytes: self.build(p, ACK, address), to: everyone, joined: Some((address, mac, name)) })
            }
            INFORM => Some(Answer { bytes: self.build(p, ACK, Ipv4Addr::UNSPECIFIED), to: has, joined: None }),
            _ => None,
        }
    }

    fn build(&self, asked: &[u8], kind: u8, address: Ipv4Addr) -> Vec<u8> {
        let mut p = vec![0u8; 240];
        p[0..3].copy_from_slice(&[2, 1, 6]);
        p[4..8].copy_from_slice(&asked[4..8]);
        p[10..16].copy_from_slice(&asked[10..16]);
        p[16..20].copy_from_slice(&address.octets());
        p[28..44].copy_from_slice(&asked[28..44]);
        p[236..240].copy_from_slice(&COOKIE);
        let mut add = |code: u8, value: &[u8]| {
            p.push(code);
            p.push(value.len() as u8);
            p.extend_from_slice(value);
        };
        let ours = self.gateway.octets();
        add(53, &[kind]);
        add(54, &ours);
        if kind != NAK {
            if address != Ipv4Addr::UNSPECIFIED {
                add(51, &LEASE.to_be_bytes());
                add(58, &(LEASE / 2).to_be_bytes());
                add(59, &(LEASE * 7 / 8).to_be_bytes());
            }
            add(1, &[255, 255, 255, 0]);
            add(28, &self.at(255).octets());
            for code in [3, 6, 42] {
                add(code, &ours); // the router, the names and the time are all us
            }
        }
        p.push(255);
        p.resize(p.len().max(300), 0);
        p
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn ask(kind: u8, mac: Mac, wanted: Option<[u8; 4]>, server: Option<[u8; 4]>) -> Vec<u8> {
        let mut p = vec![0u8; 240];
        p[0..3].copy_from_slice(&[1, 1, 6]);
        p[28..34].copy_from_slice(&mac);
        p[236..240].copy_from_slice(&COOKIE);
        p.extend([53, 1, kind]);
        for (code, value) in [(50, wanted), (54, server)] {
            if let Some(v) = value {
                p.extend([code, 4]);
                p.extend(v);
            }
        }
        p.extend([12, 9]);
        p.extend(b"firestick");
        p.push(255);
        p
    }

    #[test]
    fn a_stick_gets_an_address_and_keeps_it() {
        let mut s = Server::new(Ipv4Addr::new(10, 89, 73, 1));
        let offer = s.answer(&ask(DISCOVER, [2, 1, 2, 3, 4, 5], None, None)).unwrap();
        assert_eq!((offer.bytes[242], offer.to, offer.bytes.len() >= 300), (OFFER, Ipv4Addr::new(10, 89, 73, 255), true));
        let got: [u8; 4] = offer.bytes[16..20].try_into().unwrap();
        assert!((20..200).contains(&got[3]));
        let ack = s.answer(&ask(REQUEST, [2, 1, 2, 3, 4, 5], Some(got), Some([10, 89, 73, 1]))).unwrap();
        assert_eq!((ack.bytes[242], ack.joined), (ACK, Some((got.into(), [2, 1, 2, 3, 4, 5], "firestick".into()))));
        let other = s.answer(&ask(DISCOVER, [2, 1, 2, 3, 4, 6], None, None)).unwrap();
        assert_ne!(other.bytes[16..20], got);
    }

    #[test]
    fn an_address_from_another_network_is_refused() {
        let mut s = Server::new(Ipv4Addr::new(10, 89, 73, 1));
        let no = s.answer(&ask(REQUEST, [2; 6], Some([192, 168, 0, 7]), None)).unwrap();
        assert_eq!((no.bytes[242], no.joined), (NAK, None));
        assert!(s.answer(&ask(REQUEST, [2; 6], None, Some([192, 168, 0, 1]))).is_none());
        assert!(s.answer(&[0; 100]).is_none());
    }
}
