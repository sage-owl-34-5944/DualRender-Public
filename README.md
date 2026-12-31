# DualRender

**Local Blender frame rendering on Windows.**

Put an idle PC to work. DualRender uses a trusted wired or wireless LAN to distribute Blender animation frames and collect verified images. The host manages the project and queue; each participating PC renders different frames. No cloud service or shared network drive is required.

[简体中文](https://github.com/sage-owl-34-5944/DualRender-Public/tree/zh-CN#readme) · [All releases](https://github.com/sage-owl-34-5944/DualRender-Public/releases) · [Changelog](CHANGELOG.md) · [MIT license](LICENSE)

## Download

| Channel | Release | Windows x64 |
| --- | --- | --- |
| Stable | [v1.5.0](https://github.com/sage-owl-34-5944/DualRender-Public/releases/tag/v1.5.0) | [English](https://github.com/sage-owl-34-5944/DualRender-Public/releases/download/v1.5.0/DualRender-v1.5.0-English-Public-Windows.zip) · [中文](https://github.com/sage-owl-34-5944/DualRender-Public/releases/download/v1.5.0/DualRender-v1.5.0-Chinese-Public-Windows.zip) |
| Preview | [v1.8.0](https://github.com/sage-owl-34-5944/DualRender-Public/releases/tag/v1.8.0) | [English](https://github.com/sage-owl-34-5944/DualRender-Public/releases/download/v1.8.0/DualRender-v1.8.0-English-Public-Windows.zip) · [中文](https://github.com/sage-owl-34-5944/DualRender-Public/releases/download/v1.8.0/DualRender-v1.8.0-Chinese-Public-Windows.zip) |

To resume in v1.8.0, open the previous workspace and select **Host → Check (F5) → Resume**. Use matching workers and the full client for custom scripts. Extract the preview into a separate folder. Automatic updates follow stable releases only.

## What it does

- **Distribute frames** — render an animation across PCs, with a single host tracking the queue and results.
- **Deploy a worker** — download the standalone worker from the host on the local network; transfer matching Blender components as needed.
- **Stay productive** — reuse Blender processes and cached assets for built-in frame jobs, pause after a frame, and recover unacknowledged results after a disconnect.
- **Respect the source scene** — use the Blender timeline, camera cuts and render settings; inspect dependencies and approve a trial frame before starting.
- **Keep advanced control** — job history, retry, diagnostics, custom shot scripts in the full client, CLI and MCP.

## Start a render

1. Extract the full Windows ZIP on the host and launch **DualRender-GUI.exe**.
2. Connect both PCs on a trusted LAN or dedicated Ethernet cable. Select a workspace, open a .blend file and start the host.
3. On the other PC, download and run the suggested Worker, confirm pairing, and prepare Blender from the host. Click **Join / resume**.
4. Render one test frame, verify the received image, and start the full frame range.

In stable v1.5.0, use the existing adapter selection and temporary worker URL. The v1.5.1 preview adds automatic wired-discovery assistance and a short address with a six-digit download code. The v1.6.0 preview retains these features and adds the review workstation.

[Full setup guide](docs/Quickstart.md) · [Networking and recovery](docs/Networking.md) · [CLI and MCP](docs/CLI-MCP.md) · [Architecture](docs/Architecture.md)

## Release notes

| Version | Changes |
| --- | --- |
| [v1.8.0 Preview](https://github.com/sage-owl-34-5944/DualRender-Public/releases/tag/v1.8.0) | Workspace recovery, F5 checks, overlapping uploads, direct local delivery and verified FFV1 masters. |
| [v1.6.0 Preview](https://github.com/sage-owl-34-5944/DualRender-Public/releases/tag/v1.6.0) | Workstation, verified frame playback, A/B, dual timelines and measured sample/transfer progress. |
| [v1.5.1 Preview](https://github.com/sage-owl-34-5944/DualRender-Public/releases/tag/v1.5.1) | Wired adapter detection, shorter browser deployment address, one-time download code and trusted worker reconnect. |
| [v1.5.0 Stable](https://github.com/sage-owl-34-5944/DualRender-Public/releases/tag/v1.5.0) | Project wizard, worker download, trial rendering, optional updates, cache and upload recovery, corrected Windows CI. |
| [v1.4.0](https://github.com/sage-owl-34-5944/DualRender-Public/releases/tag/v1.4.0) | Portable bilingual release and resident Blender backend for the built-in workflow. |

Both language editions have Windows automated tests. Physical Ethernet, cable interruption, and GPU combinations still require on-device acceptance; see [the test checklist](docs/Acceptance.md). No unmeasured render-speed claim is made.

## Requirements

Windows x64 · Blender on the host · writable non-system workspaces on both PCs · trusted local network. A new worker does not need a preinstalled Blender runtime. Rendering is distributed by frame, not by splitting a single image between GPUs.

[Build and implementation details](docs/Quickstart.md#build-and-test) · [Report an issue](https://github.com/sage-owl-34-5944/DualRender-Public/issues)
