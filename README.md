# DualRender v1.6.0

A Windows host manages Blender snapshots, schedules frames and receives verified PNGs. A second PC can download a standalone Worker directly from the host over a trusted LAN. Both computers need a writable data drive other than C.

## First render

1. Extract the Windows ZIP into a new folder on the host. Keep `_gui`, `_cli` and `DualRender-Worker.exe` beside **DualRender-GUI.exe**. Use `dualrender.exe` for the CLI. Upgrading from 1.4.0 requires this manual step once.
2. Choose a workspace. To resume an existing job, select its original workspace, start the host and verify its job ID and completed frame count before resuming. Leave the original snapshot and queue intact.
3. Drop a .blend file on the start window or choose the host role and browse. Check the detected Blender installation, camera, engine, resolution, timeline range, device and output folder. To add a camera in Blender, choose Add → Camera and press Ctrl+Numpad 0 with the camera selected. Save the scene.
4. Connect the Ethernet cable and click **Deploy worker** in the wizard. The host selects a single usable wired adapter after DHCP/APIPA addressing; multiple or static adapters require confirmation. No network settings are changed. A running LAN host uses its existing bind address.
5. Open the displayed short local address in the second PC’s browser (use the numeric fallback if .local cannot resolve). Enter the six-digit download code and approve the request on the host. Run the downloaded Worker; its filename pre-fills the host address. Compare the new device pairing code and approve it. Click **Join / resume**. The download request expires after ten minutes or five wrong attempts; device pairing remains separate and a trusted device can reconnect on startup. Use only a trusted link.
6. Use an unmodified stock installation and select **Prepare Blender** on the host. The host builds and tests isolated components. The worker downloads missing components on its first assignment. For a single-PC job enable host participation and skip packaging.
7. To verify the second PC, leave host participation off. Click **Test one frame**. Inspect the returned image and the worker name on the host. Click **Image is correct**, then **Start render**. Changes to the settings require another test. You can also request low-resolution first, middle and last frames. Previews, trials and final output have separate job folders.

## Output and recovery

- Timeline mode keeps the scene's frame numbers, step, keyframes and camera cuts. Still mode allows a frame and camera override. Final renders retain scene sampling and scale by default. Previews cap scale at 25% and Cycles samples at four. Built-in rendering produces PNG, including alpha and 8/16-bit support. Multilayer EXR, floating-point output and the original movie format are outside this workflow.
- The wizard expects a self-contained file. Use File → External Data → Find Missing Files and Pack Resources, then save a copy. Bake plug-in effects, simulations, scripted drivers and external caches as needed. Checks cover visible paths and some undefined nodes. They cannot identify every custom plug-in or modification to a built-in file.
- Pause a worker after its current frame, disconnect or exit. A running worker retries network interruptions. After restarting, reconnect and join the original host. Keep `Cache/Blender-parts` for reusable components and `Cache/Outbox` for unacknowledged results. A stale frame cannot replace a requeued frame or a different worker's lease. Local copies are removed after confirmation.
- Click **Results** to open the active job's frames. Job records and snapshots remain in the workspace. Run only one host for a workspace.
- **Professional mode** retains resident Blender, retry and batch settings, queue management, repair, diagnostics, FFmpeg assembly, CLI and MCP. The standalone Worker accepts built-in frames only. Use the full client for trusted film.py and command jobs. These use separate batch processes with the user's permissions.

## If a new PC cannot reach the link

Check expiration, adapter selection, subnet, router guest isolation and inbound TCP access for the trusted link on the host (default 8765). The HTTP transport belongs on a trusted network. No remote installation is performed.

If automatic addressing is unavailable on the dedicated cable, record the selected Ethernet adapter's IPv4, DNS, gateway and DHCP settings on both PCs. After checking for conflicts, an example pair is 192.168.50.1 on the host and 192.168.50.2 on the worker, prefix length 24, no gateway or DNS on this link. Restore the recorded values afterwards. The advanced setup tool previews the adapter and asks for confirmation. Use its restore command on computers configured by that tool.

## Updates and rollback

The full app checks [official releases](https://github.com/sage-owl-34-5944/DualRender-Public/releases) asynchronously. Offline use remains available. **Update now** downloads the matching stable language package. The updater checks the source, byte count and GitHub SHA-256 digest, then extracts to a sibling folder. A running host or busy client receives a notification only. Reopen when idle for installation. Switching requires confirmation. To roll back, exit the new app and launch the previous folder. Download the matching standalone Worker again from the updated host.

## Build and test

Use Windows x64 and Python 3.12. From the source root on a writable non-C drive, run

```powershell
py -3.12 -m pip install -r requirements-dev.txt
.\scripts\build.bat
```

The build writes the source and Windows ZIPs and their checksums to `dist`. CI uses isolated folders. To include real, small Blender tests in unittest discovery, point `DR_BLENDER` at a test installation. See [physical deployment acceptance](docs/Acceptance.md), [CLI and MCP](docs/CLI-MCP.md) and [networking](docs/Networking.md).


## v1.6.0 (preview)

- Dark workstation with verified live frame, dual progress/scrub tracks, direct PNG playback, A/B and 1:1 inspection.
- Per-device actual sample counts (Cycles when available), measured phases, elapsed time, VRAM and transfer speed. No estimated frame percent.
- Existing guided setup, short-code worker deployment, queue and classic controls remain available.
- This is a test release; physical two-PC rendering and cable-loss acceptance are pending.

[Workstation](docs/Workstation.md)
