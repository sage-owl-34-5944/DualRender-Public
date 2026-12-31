> Historical reference. See [Workstation](Workstation.md) for v1.7.0 setup, deployment and review.

# Usage reference

See the quick start in README. Roles: Host creates/verifies jobs and receives frames; Worker claims tasks and reports status. Pairing is view-only until Join rendering. The host may participate as a worker. Each job captures a separate model, scripts and configuration; changing the original file does not alter a prepared job.

Quality modes: standard `.blend` frames honor the scene unless a valid override is supplied; shot driver supports preview (one frame per shot), draft and final as configured; command templates require explicit frame IDs and a unique PNG output. Batch size is frames claimed at once, not simultaneous GPU renders. Adaptive batching regulates assignments based on measured time. Resident Blender preserves loaded compatible scenes across batches, not across arbitrary jobs.

Pause does not delete frames. Worker completion reports and verified frame files are persisted. The queue can be stopped/resumed, reordered or restored; archiving retains history. A repair plan is read-only until confirmed. Use FFmpeg only for complete consecutive sequences. Save presets for reusable configuration; they do not include model or output images.

