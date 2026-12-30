# Changelog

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
