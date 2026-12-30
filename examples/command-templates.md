# Command templates

Use a trusted command template that produces exactly one PNG per requested frame. Supported placeholders: `{blender}`, `{blend}`, `{frame}`, `{fid}`, `{out}`, `{outdir}`, `{stem}`. Example:

```text
"{blender}" -b "{blend}" -o "{outdir}/f_" -F PNG -f {frame}
```

Select explicit frame ranges, e.g. `1-120` or `1,3,5-10`. `frame` is the animation frame; `fid` is the queue frame ID. Use `{out}` for deterministic output when applicable. Do not run untrusted scripts. Preflight validates configuration without executing the command. Test a tiny independent job first.
