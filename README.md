# DualRender v1.4.0 — English Edition

DualRender is a Windows rendering queue for Blender on a trusted local network. One host stores project snapshots and collects verified frames; one or more workers render assigned frames. Internet access is not required once the computers, runtime and project are ready.

## Features

- Single-PC and multi-PC rendering, LAN discovery, confirmed pairing and optional direct Ethernet setup.
- Standard Blender animation frames, shot scripts (`film.py`, `shots.json`, `config.json`) and explicit command templates.
- Paused job preparation, immutable model/script snapshots, adaptive batches, queue history, per-frame verification and restart/resume.
- Resident Blender: compatible built-in frame-rendering batches reuse the loaded scene and Cycles cache. Custom shot scripts and command templates use ordinary per-batch mode. Exceptions return unfinished frames for reassignment; a supported single-NVIDIA-GPU memory check may trigger a reload.
- Frame verification, targeted repair jobs, retry, preview and new render variants; optional FFmpeg assembly of complete consecutive frames.
- Read-only diagnostics, local simulation, CLI and stdio MCP interface. Starting a render still requires user action in the GUI.

## Quick start (Windows)

1. Extract the complete English release onto a writable non-C drive. Keep both `_gui` and `_cli` directories. Run **DualRender-GUI.exe**; `dualrender.exe` is the separate CLI.
2. Choose a workspace. New workspaces contain `Cache`, `Results`, and `Task Records`. The program keeps configuration separately under `DualRender Data` on a data drive. An existing Chinese-edition workspace can be recognized if all three original folders already exist; do not run two hosts against the same workspace.
3. On the host, choose **Host this project**. Select a private IPv4 address and port (default 8765), then **Start host**. On a second PC, use **Join as worker**, discover the host and confirm the six-digit pairing code on both computers. The worker initially has view-only access.
4. When both are on an existing LAN, skip network setup. For a new direct Ethernet connection, use **Set up direct link** in the application with the correct physical adapter and confirm the Windows administrator prompt. It does not disable the firewall or change unrelated adapters. Restore original settings when finished.
5. Select a Blender model or load a JSON preset. Set frame range, quality, batch size and engine as appropriate. **Preflight** is read-only. **Validate and prepare** freezes the model and configuration in a paused task. Do not run it again merely to resume a task.
6. Turn on **Keep Blender running** (default). Click **Render on host** and/or **Join rendering** on workers. Confirm device count; click **Start / Resume** to dispatch frames. On pause, current work finishes and workers release their Blender process when the job is no longer active. Stop after current frame to release a single node.
7. On restart, choose the original workspace, confirm job ID and completed frames, then resume. Never archive the active job if you intend to continue it. In Queue and history, verify files before restoring or repairing jobs.
8. When every required consecutive frame has been verified, select **Assemble complete frame sequence** with FFmpeg configured. A sparse preview is not a complete video. Results are in `Results/DualRender-<job-id>/frames`.

## Resident mode

The initial frame still loads the scene and initializes Blender. The next compatible batches reuse the process and scene. Use resident PID/reuse messages to verify this. Cache reuse is tied to a job and scene signature, including built-in driver assets and relevant configuration; custom scripts use ordinary mode. It does not change the output resolution, sampling or camera path. Actual speedup depends on scene, GPU, disk and network; continuous two-computer production speed has not been benchmarked here.

## Prerequisites and safety

Windows, Python 3.12 for source development, a compatible Blender installation or packaged portable runtime, sufficient non-C disk space, and optionally FFmpeg. Use only trusted local networks and project scripts. Do not expose the host port to the internet. Command templates run commands explicitly configured by the operator; review unfamiliar presets before loading. The portable-runtime packaging feature uses the operator's Blender installation; this release does not include Blender itself.

## Source build and tests

```powershell
py -3.12 -m pip install -r requirements-dev.txt
py -3.12 -m unittest discover -s tests -v
py -3.12 -m PyInstaller DualRender.spec --noconfirm --distpath dist --workpath build/gui
py -3.12 -m PyInstaller dualrender-cli.spec --noconfirm --distpath dist --workpath build/cli
```

The output folders contain `DualRender-GUI.exe` with `_gui`, and `dualrender.exe` with `_cli`. Distribute both complete directories together; do not copy an EXE by itself. Source tests use temporary queues and fixtures; real Blender tests require an appropriate executable (`DR_BLENDER`). Optional project-specific integration tests must be run on a separate test workspace with a user-provided model, not on an active production queue.

See [Usage](docs/Usage.md), [Networking](docs/Networking.md), [Architecture](docs/Architecture.md), [Command templates](docs/Command-Templates.md), and [CLI and MCP](docs/CLI-MCP.md). License: see `LICENSE` and accompanying third-party notices in the release package.

## Source build and tests

Use a writable non-C drive for the source and temporary testing area. Run scripts/build.bat from the source folder after installing requirements-dev.txt into Python 3.12. The test suite uses isolated temporary jobs and never requires your render data. Blender-dependent tests are skipped unless a suitable executable is provided.
