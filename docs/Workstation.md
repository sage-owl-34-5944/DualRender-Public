# Working in one host window

## v1.8.0 local test build

**Resume a job**　Close the previous host for this workspace. Extract the entire package into a new folder. Leave the original workspace and frames in place. The first launch looks for previous settings. New preferences are stored separately. On the left click **Host → Check (F5) → Resume**. Checking never starts a render. If no job appears, use **File → Workspace** before starting the host and choose the original parent of Task Records. Find archived jobs under **Render → Queue and history**.

- The left Host button starts a local listener. The current job reopens paused or complete. When idle, F5 checks the snapshot assets, images and checksums. This can take time on large jobs. During rendering or outstanding assignments, F5 refreshes live counts only. Back up conflicting files and resolve the reported differences. Missing frames can be rendered again.
- Use **Deploy worker** for a second PC. Pause dispatch and wait for outstanding results before switching. Update older Workers to the host version. A session firewall rule requires consent. Test on the worker before launching a new distributed frame render. For custom scripts use **Devices → Full worker**.
- **Pause dispatch** lets active work drain. **Stop this PC** interrupts local work and pauses dispatch if no other eligible worker is online. On exit choose Stop now, Finish frame, or Cancel. Versions share the original job records. Close the new version before switching back.
- Local frames use direct filesystem delivery. Resident workers can upload the last frame while starting the next batch, with at most two overlapping leases. Verified files are reused. Eligible blends use 1 MiB incremental transfers. Expired frames get priority. Repeated failures are isolated. Use **Render → Failures** to retry before exporting.
- Production settings and the PNG workflow are preserved. Optional PNG repacking is off by default and operates only on the compressed data stream. **Render → Lossless FFV1 master** creates an MKV and compares decoded pixels frame by frame. **Export HQ MP4** is a lossy viewing copy. Both require FFmpeg. For stepped selections, confirm one video frame per selected image at the job frame rate.

## New project

1. Use File → Workspace to select a writable folder on a drive other than C. Use a separate workspace for testing. Verify the original job ID, output folder and frame count before resuming an existing job.
2. Drop a packed .blend or press Ctrl+O. Check the resolution, frame rate and output at lower left. The scene list is a limited inspection view. Double-click a camera in still mode to select it. Animation follows the saved timeline and camera cuts.
3. Click Start render at the top right, then choose This PC only or Connect worker. For two PCs, follow the address and six-digit code on the host. If you first chose This PC only, you can still click Deploy worker later.
4. Check the verified test frame, then click Start render again and confirm. Live details shows phases, frame counts and logs.

## Review

- Drag the timeline, click thumbnails or enter a frame number. Click the viewer to leave a text field. Press Space for playback or use the arrow keys to step. Playback reads PNGs directly and skips gaps. Selecting a gap displays its status.
- Follow tracks the last frame verified by the host in arrival order. Pin a reference with A, select another frame and toggle A/B. Drag at 1:1 to pan. Press F11 to hide or restore the side panels, filmstrip and monitors. F1 shows current messages.
- Lanes show frame ownership. Samples refer to the phase reported by the renderer. On supported NVIDIA systems, nvidia-smi reports device utilization including other applications. Older workers or missing driver data may leave a graph blank. Additional workers share the worker lane.
