# Architecture and protocol

The Coordinator is authoritative for job state and leases. Workers claim a batch via HTTP, render each frame to PNG, validate/upload it, and delete their temporary image only after host confirmation. Stale lease uploads and mismatched repeated content are rejected. Snapshots record immutable assets; append-only journal and verified-frame index support restart/recovery without re-rendering confirmed frames. Pending/leased/failed/done states determine assignment. Local configuration and results are separate from transient cache. LAN discovery uses `_dualrender._tcp.local.` and pairing uses the existing `DualRender/2` protocol.

Resident Blender is tied to a job, driver, script/asset hashes, renderer and profile signature. A compatible worker can retain its process across leases. Failures return pending frames; pause/stop/reload releases resources. Network setup is separate from rendering and requires operator-approved local adapter selection.
