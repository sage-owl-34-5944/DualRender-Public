# LAN and direct Ethernet

Existing LAN: connect machines to the same trusted LAN, select a private address on the host (not loopback for two PCs), port 8765 by default, and start the host. Worker discovers or enters the host URL, confirms the same six-digit pairing code with the host, runs connection diagnostics and joins rendering when ready.

Direct link: connect the two PCs with an Ethernet cable; on host open Set up direct link, select the physical adapter, check the proposed scoped IPv4/firewall changes and confirm administrator permission. On the second PC do the same as worker. The scripts `Setup-DirectLink.cmd`, `Set-Host.cmd`, `Set-Worker.cmd`, `Setup-MultiNode.cmd`, and `Restore-Network.cmd` are optional helpers. Multi-node uses a switch and scoped local /24 rule; only use when intended. No firewall disabling or unrelated adapter changes. Save/restore uses a local backup; do not reconfigure if recovery is incomplete. Restore before reconnecting the router cable as appropriate.

Connection test transfers and verifies temporary files both ways, including reconnect behavior. It does not render. Keep the service on a trusted LAN, not exposed to the public internet. Pairing details are private; remove authorizations when sharing is no longer needed.
