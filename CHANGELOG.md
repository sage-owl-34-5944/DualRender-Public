## v1.8.0 local test build

**Resume a job**　Close the previous host for this workspace. Extract the entire package into a new folder. Leave the original workspace and frames in place. The first launch looks for previous settings. New preferences are stored separately. On the left click **Host → Check (F5) → Resume**. Checking never starts a render. If no job appears, use **File → Workspace** before starting the host and choose the original parent of Task Records. Find archived jobs under **Render → Queue and history**.

- The left Host button starts a local listener. The current job reopens paused or complete. When idle, F5 checks the snapshot assets, images and checksums. This can take time on large jobs. During rendering or outstanding assignments, F5 refreshes live counts only. Back up conflicting files and resolve the reported differences. Missing frames can be rendered again.
- Use **Deploy worker** for a second PC. Pause dispatch and wait for outstanding results before switching. Update older Workers to the host version. A session firewall rule requires consent. Test on the worker before launching a new distributed frame render. For custom scripts use **Devices → Full worker**.
- **Pause dispatch** lets active work drain. **Stop this PC** interrupts local work and pauses dispatch if no other eligible worker is online. On exit choose Stop now, Finish frame, or Cancel. Versions share the original job records. Close the new version before switching back.
- Local frames use direct filesystem delivery. Resident workers can upload the last frame while starting the next batch, with at most two overlapping leases. Verified files are reused. Eligible blends use 1 MiB incremental transfers. Expired frames get priority. Repeated failures are isolated. Use **Render → Failures** to retry before exporting.
- Production settings and the PNG workflow are preserved. Optional PNG repacking is off by default and operates only on the compressed data stream. **Render → Lossless FFV1 master** creates an MKV and compares decoded pixels frame by frame. **Export HQ MP4** is a lossy viewing copy. Both require FFmpeg. For stepped selections, confirm one video frame per selected image at the job frame rate.

## v1.7.1 (local test build)

- Keep Start render, Pause and Stop visible. Guide first-time rendering through one verified frame.
- Show current device activity and timestamped logs in Live details.
- On Windows, own Blender subprocesses with private job objects. Choose stop now or finish the current frame before exit. Keep verified frames; resume unfinished work.
- Closing the host or Worker window immediately stops local render processes started by that window and waits until they exit. Other Blender processes and DualRender copies started by other apps are left alone.
- Deploy worker asks once, then allows the other PC to connect without changing IP. After a local test frame, connect a worker without restarting. The main window no longer opens the old role page.
- After a Worker connects, a version mismatch asks the user to download Worker again. Nothing is installed automatically.

## v1.7.0 (local test build)

- Open a project, connect devices, test a frame, dispatch and review in one host window. Advanced options open in the right inspector.
- The left column shows jobs and project information. The center displays verified PNGs. The inspector lists scene objects, cameras and render settings. The filmstrip and host and worker lanes share frame numbers.
- Inspect samples, VRAM, elapsed time, transfers, GPU utilization and verified returns below the viewer. Missing readings stay blank.
- Physical two-PC Windows deployment, live GPU rendering and cable-loss recovery still need verification.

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
