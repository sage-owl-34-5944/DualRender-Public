# DualRender v1.8.0

## v1.8.0 local test build

**Resume a job**　Close the previous host for this workspace. Extract the entire package into a new folder. Leave the original workspace and frames in place. The first launch looks for previous settings. New preferences are stored separately. On the left click **Host → Check (F5) → Resume**. Checking never starts a render. If no job appears, use **File → Workspace** before starting the host and choose the original parent of Task Records. Find archived jobs under **Render → Queue and history**.

- The left Host button starts a local listener. The current job reopens paused or complete. When idle, F5 checks the snapshot assets, images and checksums. This can take time on large jobs. During rendering or outstanding assignments, F5 refreshes live counts only. Back up conflicting files and resolve the reported differences. Missing frames can be rendered again.
- Use **Deploy worker** for a second PC. Pause dispatch and wait for outstanding results before switching. Update older Workers to the host version. A session firewall rule requires consent. Test on the worker before launching a new distributed frame render. For custom scripts use **Devices → Full worker**.
- **Pause dispatch** lets active work drain. **Stop this PC** interrupts local work and pauses dispatch if no other eligible worker is online. On exit choose Stop now, Finish frame, or Cancel. Versions share the original job records. Close the new version before switching back.
- Local frames use direct filesystem delivery. Resident workers can upload the last frame while starting the next batch, with at most two overlapping leases. Verified files are reused. Eligible blends use 1 MiB incremental transfers. Expired frames get priority. Repeated failures are isolated. Use **Render → Failures** to retry before exporting.
- Production settings and the PNG workflow are preserved. Optional PNG repacking is off by default and operates only on the compressed data stream. **Render → Lossless FFV1 master** creates an MKV and compares decoded pixels frame by frame. **Export HQ MP4** is a lossy viewing copy. Both require FFmpeg. For stepped selections, confirm one video frame per selected image at the job frame rate.

[Workstation controls and review shortcuts](docs/Workstation.md)

A Windows host manages Blender snapshots, schedules frames and receives verified PNGs. A second PC can download a standalone Worker directly from the host over a trusted LAN. Both computers need a writable data drive other than C.

## First render

1. Extract the Windows ZIP into a new folder on the host. Keep `_gui`, `_cli` and `DualRender-Worker.exe` beside **DualRender-GUI.exe**. Use `dualrender.exe` for the CLI. Upgrading from 1.4.0 requires this manual step once.
2. Use File → Workspace. To resume an existing job, select its original workspace, start the host and verify its job ID and completed frame count before resuming. Leave the original snapshot and queue intact.
3. Drop a .blend file into the viewer or press Ctrl+O. Check the detected Blender installation, camera, engine, resolution, timeline range, device and output folder. To add a camera in Blender, choose Add → Camera and press Ctrl+Numpad 0 with the camera selected. Save the scene.
4. Connect the Ethernet cable and click **Deploy worker** at lower left. Confirm once to allow the other PC to connect; Windows may ask again. IP is not changed. Multiple or static adapters require a choice. If you first chose This PC only, click Deploy worker later; do not restart the app.
5. Open the displayed short local address in the second PC’s browser (use the numeric fallback if .local cannot resolve). Enter the six-digit download code and approve the request on the host. Run the downloaded Worker; its filename pre-fills the host address. Compare the new device pairing code and approve it. Click **Join / resume**. The download request expires after ten minutes or five wrong attempts; device pairing remains separate and a trusted device can reconnect on startup. Use only a trusted link.
6. Use an unmodified stock installation and select **Prepare Blender** on the host. The host builds and tests isolated components. The worker downloads missing components on its first assignment. For a single-PC job enable host participation and skip packaging.
7. Pick **Start render** at the top right. On first use select **This PC only** or **Connect worker**. After the verified test image arrives, click **Start render** again and confirm the full render. Pause lets current work drain. Stop interrupts local rendering. Live details shows current phases and logs.

## Output and recovery

- Timeline mode keeps the scene's frame numbers, step, keyframes and camera cuts. Still mode allows a frame and camera override. Final renders retain scene sampling and scale by default. Previews cap scale at 25% and Cycles samples at four. Built-in rendering produces PNG, including alpha and 8/16-bit support. Multilayer EXR, floating-point output and the original movie format are outside this workflow.
- The built-in frame driver expects a self-contained file. Use File → External Data → Find Missing Files and Pack Resources, then save a copy. Bake plug-in effects, simulations, scripted drivers and external caches as needed. Checks cover visible paths and some undefined nodes. They cannot identify every custom plug-in or modification to a built-in file.
- Pause a worker after its current frame, disconnect or exit. A running worker retries network interruptions. After restarting, reconnect and join the original host. Keep `Cache/Blender-parts` for reusable components and `Cache/Outbox` for unacknowledged results. A stale frame cannot replace a requeued frame or a different worker's lease. Local copies are removed after confirmation.
- Click **File → Show results** to open the active job's frames. Job records and snapshots remain in the workspace. Run only one host for a workspace.
- The host menus and **Advanced options** retain resident Blender, retry and batch settings, queue management, repair, diagnostics, FFmpeg assembly, CLI and MCP. The standalone Worker accepts built-in frames only. Use the full client for trusted film.py and command jobs. These use separate batch processes with the user's permissions.

## If a new PC cannot reach the link

Check expiration, adapter selection, subnet, router guest isolation and inbound TCP access for the trusted link on the host (default 8765). The HTTP transport belongs on a trusted network. No remote installation is performed.

If automatic addressing is unavailable on the dedicated cable, record the selected Ethernet adapter's IPv4, DNS, gateway and DHCP settings on both PCs. After checking for conflicts, an example pair is 192.168.50.1 on the host and 192.168.50.2 on the worker, prefix length 24, no gateway or DNS on this link. Restore the recorded values afterwards. The advanced setup tool previews the adapter and asks for confirmation. Use its restore command on computers configured by that tool.

## Updates and rollback

The full app checks [official releases](https://github.com/sage-owl-34-5944/DualRender-Public/releases) asynchronously. Offline use remains available. **Update now** downloads the matching stable language package. The updater checks the source, byte count and GitHub SHA-256 digest, then extracts to a sibling folder. A running host or busy client receives a notification only. Reopen when idle for installation. Switching requires confirmation. To roll back, exit the new app and launch the previous folder. Download the matching standalone Worker again from the updated host. If the Worker version differs from the host, it asks you to download again and does not install anything automatically.

## Build and test

Use Windows x64 and Python 3.12. From the source root on a writable non-C drive, run

```powershell
py -3.12 -m pip install -r requirements-dev.txt
.\scripts\build.bat
```

The build writes the source and Windows ZIPs and their checksums to `dist`. CI uses isolated folders. To include real, small Blender tests in unittest discovery, point `DR_BLENDER` at a test installation. See [physical deployment acceptance](docs/Acceptance.md), [CLI and MCP](docs/CLI-MCP.md) and [networking](docs/Networking.md).
