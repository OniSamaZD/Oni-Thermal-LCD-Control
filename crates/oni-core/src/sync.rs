//! `sync.py`: display sync coordinates timeline commands only; it never owns media or transport.
//! On "play" all displays get one shared epoch 50 ms in the future so both panels start together.

use std::time::{Duration, Instant};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum SyncAction {
    Play,
    Pause,
    Stop,
}

/// A display that can follow coordinated timeline commands.
pub trait SyncTarget {
    fn set_timeline_epoch(&mut self, epoch: Instant);
    fn apply(&mut self, action: SyncAction, coordinated: bool);
}

#[derive(Debug, Default)]
pub struct DisplaySyncController {
    pub enabled: bool,
    pub epoch: Option<Instant>,
    pub command_count: u64,
}

impl DisplaySyncController {
    pub fn set_enabled(&mut self, enabled: bool) { self.enabled = enabled; }

    /// Returns false when sync is off (each display then handles the command alone).
    pub fn coordinate(&mut self, action: SyncAction, targets: &mut [&mut dyn SyncTarget], prepare_shared: Option<&mut dyn FnMut(Instant)>, stop_shared: Option<&mut dyn FnMut()>) -> bool {
        if !self.enabled {
            return false;
        }
        self.command_count += 1;
        if action == SyncAction::Play {
            let epoch = Instant::now() + Duration::from_millis(50);
            self.epoch = Some(epoch);
            for t in targets.iter_mut() {
                t.set_timeline_epoch(epoch);
            }
            if let Some(p) = prepare_shared {
                p(epoch);
            }
        }
        for t in targets.iter_mut() {
            t.apply(action, true);
        }
        if action == SyncAction::Stop {
            if let Some(s) = stop_shared {
                s();
            }
        }
        true
    }
}

/// "Link brightness": with sync and link both on, a brightness change on one display is mirrored.
pub fn linked_brightness(sync_enabled: bool, link_enabled: bool, value: i64) -> Option<i64> { (sync_enabled && link_enabled).then_some(value.clamp(0, 100)) }
