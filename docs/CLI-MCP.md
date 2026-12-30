# Local CLI and MCP

`dualrender.exe --help` lists available commands. `doctor` is read-only hardware/storage discovery; `rehearse` runs a local two-node simulation on loopback using temporary fixtures; `hosts` enumerates active local GUI host sessions. Commands provide structured JSON for local automation. Start the GUI host before selecting a session for status, queue operations or diagnostic reports. Use `inspect-preset` before queueing a preset; read the command's help for its options. `mcp` starts the stdio MCP server. The MCP interface supports authorized local operations and read-only reporting. It does not expose a public web service or independently start a production render. Review any preset or command template before using it.

## Versioned projects and preflight

Use latest-preset <template.json> for a matching model series (e.g. Scene-R1.0.blend, Scene-R1.2.blend). The filename prefix must match the template. A new preview preset is created only with an explicit --output, matching model SHA-256 and validated shot files. Use --engine to choose a script directory explicitly. project-health <preset.json> --offline checks a shot preset, Blender, model binding, textures and available disk capacity without rendering. Standard frame projects have a read-only preflight in the GUI. If no model hash is provided, verify the scene manually before rendering.
