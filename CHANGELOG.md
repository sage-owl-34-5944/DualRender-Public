## v1.6.0 (preview)

- Dark workstation with verified live frame, dual progress/scrub tracks, direct PNG playback, A/B and 1:1 inspection.
- Per-device actual sample counts (Cycles when available), measured phases, elapsed time, VRAM and transfer speed. No estimated frame percent.
- Existing guided setup, short-code worker deployment, queue and classic controls remain available.
- This is a test release; physical two-PC rendering and cable-loss acceptance are pending.

# Changelog

## 1.5.1

- Auto-detect connected wired adapters; wait for DHCP or APIPA without changing settings.
- Short local browser address with numeric fallback, six-digit download request and host confirmation.
- Keep device pairing separate; reuse trusted connection on next launch.
- Never silently install or change the remote adapter.


## 1.5.0

- Check for stable releases asynchronously. Users choose whether to download and switch when idle. Keep the previous folder. Install manually once from 1.4.0.
- Offer a short-lived LAN link to a standalone Worker. Confirm pairing before participation. Support link-local IPv4, verified component caching and partial download recovery.
- Drop a Blender file, inspect dependencies and cameras, select a still or use the timeline, preview three frames and approve a returned test image. Advanced controls remain in Professional mode.
- Preserve unacknowledged results across restarts. Resident Worker rendering can overlap a single upload, subject to host verification and leases.
- Set Python UTF-8 on Windows CI. Run the GUI and automation checks in separate steps. Cover updates, temporary links, cache and offline results.


## 1.4.0 — Resident Blender
- Public edition: generalized model-series matching and shot-project preflight; removed private project-specific drivers, internal handover material and fixtures. Built-in frame rendering retains resident mode; custom scripts use separate batches.


- Keep the built-in frame-rendering Blender process alive across compatible batches; retain scene and Cycles caches.
- Safe fallback for unsupported scripts, process failure recovery, memory monitoring for supported NVIDIA systems, and improved steady-frame ETA.
- Preserve existing verified frames and immutable job snapshots. Pausing, stopping, switching jobs or prolonged idle time releases the process.
- English-only UI, local notices, dialogs, reports, scripts and guides. Default English workspace is independent of the Chinese edition. Legacy preset type labels are accepted for compatibility.

## 1.3.8 — Unified workspace

Use one workspace folder for cache, results and job records. Preserve existing settings, frames and snapshots.

## 1.3.7–1.3.0

Non-C storage policy, incremental frame transfer and cleanup, simplified role UI, synchronized node diagnostics, queue/history, repair and local simulation, presets, command templates and camera-driven rendering.
