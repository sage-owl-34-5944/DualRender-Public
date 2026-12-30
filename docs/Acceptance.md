# Physical acceptance checklist

Use an isolated fixture and a dedicated test link. Loopback results do not establish physical acceptance.

1. Start with a stock Blender installation and the full host package. Use a second Windows PC without Python, Blender or DualRender and a writable non-C data drive. Record both adapters, graphics devices and drivers. Repeat once over a direct cable and once over a router.
2. Run without internet. Click Deploy worker; verify direct Ethernet auto-selection, no IP changes, short mDNS URL or numeric fallback, six-digit download request, host approval, one-time download and expiry/lockout. Compare Worker SHA-256 against host copy with Get-FileHash. Test a misconfigured static adapter and multiple adapters without changing their settings.
3. Reject pairing once. Confirm matching codes on the next attempt. Verify no claims before joining. Revoke pairing, disconnect and pair again.
4. Use a small scene spanning frames 11 through 15 with two different cameras and a cut at 14. Verify missing-file diagnostics, then pack resources. Keep host participation off. Prepare Blender, interrupt the first component transfer and check range recovery and integrity.
5. Verify the node, image, resolution and alpha on the host. Decline a trial and check that full dispatch remains gated. Approve one, render five frames, inspect previews 11, 13 and 15 and override the camera for a still. Check cache reuse on the next job.
6. Unplug the dedicated cable during a larger frame upload for more than 120 seconds. Check Outbox and reconnect. Verify no duplicate or overwritten frames after reassignment. Test pause and release, host restart and retry.
7. Save job IDs, image hashes, failures and adapter restoration results. Restore any settings changed for testing and compare original project and old application files.
