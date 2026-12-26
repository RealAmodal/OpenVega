//! The hotspot itself: a Wi-Fi Direct group owner with "legacy" (normal
//! Wi-Fi client) access turned on. Windows' own Mobile Hotspot sits on the
//! same API; using it directly skips the internet-sharing layer that needs an
//! upstream connection and switches itself off.

use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};
use windows::core::HSTRING;
use windows::Devices::WiFiDirect::*;
use windows::Foundation::TypedEventHandler;
use windows::Security::Credentials::PasswordCredential;

pub type Status = WiFiDirectAdvertisementPublisherStatus;

pub struct Ap {
    publisher: WiFiDirectAdvertisementPublisher,
    _listener: WiFiDirectConnectionListener,
    last_error: Arc<Mutex<WiFiDirectError>>,
    _devices: Arc<Mutex<Vec<WiFiDirectDevice>>>,
}

pub fn status_name(s: Status) -> &'static str {
    match s {
        Status::Created => "Created",
        Status::Started => "Started",
        Status::Stopped => "Stopped",
        Status::Aborted => "Aborted",
        _ => "Unknown",
    }
}

/// What a WiFiDirectError means for the person at the keyboard.
pub fn explain(e: WiFiDirectError) -> &'static str {
    match e {
        WiFiDirectError::RadioNotAvailable => "Wi-Fi is off or airplane mode is on: turn Wi-Fi on",
        WiFiDirectError::ResourceInUse => {
            "Wi-Fi Direct is busy: turn off Mobile Hotspot, stop any Cast/Miracast or Phone Link session, then retry"
        }
        _ => "the Wi-Fi driver aborted without giving a reason (often transient)",
    }
}

impl Ap {
    fn create(ssid: &str, pass: &str) -> windows::core::Result<Ap> {
        let publisher = WiFiDirectAdvertisementPublisher::new()?;
        let adv = publisher.Advertisement()?;
        // Without autonomous group owner the legacy settings are ignored.
        adv.SetIsAutonomousGroupOwnerEnabled(true)?;
        adv.SetListenStateDiscoverability(WiFiDirectAdvertisementListenStateDiscoverability::Normal)?;
        let legacy = adv.LegacySettings()?;
        legacy.SetIsEnabled(true)?;
        legacy.SetSsid(&HSTRING::from(ssid))?;
        let cred = PasswordCredential::new()?;
        cred.SetPassword(&HSTRING::from(pass))?;
        legacy.SetPassphrase(&cred)?;

        let last_error = Arc::new(Mutex::new(WiFiDirectError::Success));
        let le = last_error.clone();
        publisher.StatusChanged(&TypedEventHandler::new(
            move |_p, args: windows::core::Ref<WiFiDirectAdvertisementPublisherStatusChangedEventArgs>| {
                if let Ok(a) = args.ok() {
                    if let Ok(e) = a.Error() {
                        *le.lock().unwrap() = e;
                    }
                }
                Ok(())
            },
        ))?;

        // Accept connection requests the way Microsoft's sample does. Normal Wi-Fi
        // clients usually get in without this, but some drivers wait for it.
        let devices: Arc<Mutex<Vec<WiFiDirectDevice>>> = Arc::new(Mutex::new(Vec::new()));
        let listener = WiFiDirectConnectionListener::new()?;
        let dv = devices.clone();
        listener.ConnectionRequested(&TypedEventHandler::new(
            move |_l, args: windows::core::Ref<WiFiDirectConnectionRequestedEventArgs>| {
                let Ok(a) = args.ok() else { return Ok(()) };
                let Ok(req) = a.GetConnectionRequest() else { return Ok(()) };
                let Ok(info) = req.DeviceInformation() else { return Ok(()) };
                let id = info.Id().unwrap_or_default();
                let name = info.Name().map(|n| n.to_string()).unwrap_or_default();
                crate::note!("WIFI client connecting: {}", if name.is_empty() { "(unnamed)" } else { &name });
                let dv = dv.clone();
                std::thread::spawn(move || match WiFiDirectDevice::FromIdAsync(&id).and_then(|op| op.join()) {
                    Ok(d) => dv.lock().unwrap().push(d),
                    // Known platform quirk (timeout while the client is in fact connected).
                    Err(e) => crate::note!("WIFI accept call returned {} (client may still be connected)", e.code()),
                });
                Ok(())
            },
        ))?;
        publisher.Start()?;
        Ok(Ap { publisher, _listener: listener, last_error, _devices: devices })
    }

    /// Start and wait until Windows reports Started; retries transient aborts.
    pub fn start(ssid: &str, pass: &str) -> Result<Ap, (String, WiFiDirectError)> {
        let mut last = (String::new(), WiFiDirectError::Success);
        for attempt in 1..=3 {
            match Ap::create(ssid, pass) {
                Ok(ap) => {
                    let t = Instant::now();
                    while t.elapsed() < Duration::from_secs(8) {
                        match ap.status() {
                            Status::Started => return Ok(ap),
                            Status::Aborted => break,
                            _ => std::thread::sleep(Duration::from_millis(100)),
                        }
                    }
                    let err = *ap.last_error.lock().unwrap();
                    last = (format!("hotspot did not start ({}): {}", status_name(ap.status()), explain(err)), err);
                    // Don't Stop() an aborted publisher (Windows rejects it); just drop it.
                    if ap.status() != Status::Aborted {
                        let _ = ap.publisher.Stop();
                    }
                    drop(ap);
                    if err == WiFiDirectError::RadioNotAvailable {
                        return Err(last); // retrying won't help until Wi-Fi is on
                    }
                }
                Err(e) => last = (format!("Wi-Fi Direct API error {}: {}", e.code(), e.message()), WiFiDirectError::Success),
            }
            crate::note!("WIFI attempt {attempt}/3 failed: {}", last.0);
            std::thread::sleep(Duration::from_millis(1500));
        }
        Err(last)
    }

    pub fn status(&self) -> Status {
        self.publisher.Status().unwrap_or(Status::Aborted)
    }

    pub fn stop(&self) {
        // Stop is asynchronous even though the WinRT method itself returns
        // immediately. Calling it unconditionally is harmless for Created or
        // Aborted publishers and avoids leaking a group when StatusChanged
        // races with cleanup.
        let _ = self.publisher.Stop();
        let started = Instant::now();
        while started.elapsed() < Duration::from_secs(5) {
            if matches!(self.status(), Status::Stopped | Status::Aborted) {
                break;
            }
            std::thread::sleep(Duration::from_millis(100));
        }
    }
}

impl Drop for Ap {
    fn drop(&mut self) {
        self.stop();
    }
}
