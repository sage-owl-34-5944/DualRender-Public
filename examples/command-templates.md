# 命令模板示例（command 驱动）

模板在副机以 `cmd.exe /c` 逐帧执行，工作目录是本帧独立的空目录；退出码必须为 0。
占位符：`{blender}` `{blend}` `{frame}` `{fid}` `{out}` `{outdir}` `{stem}`。

> 在 Windows 上写路径时反斜杠与引号交给 cmd 处理：建议所有路径占位符都加双引号；`{outdir}` 在模板里可配 `/` 或 `\`（Python 与 Blender 都接受 `/`）。

## 1. Blender 逐帧 CLI（最常用）

```bat
"{blender}" -b "{blend}" -o "{outdir}/bl_" -F PNG -f {frame}
```

- Blender 会输出 `{outdir}\bl_0001.png`；副机取本帧目录内唯一的成品 PNG 改名为 `000001.png` 回传。
- 期望分辨率留空（接受 `.blend` 输出尺寸）；想强制校验可填 `1920x1080`。
- 想固定 PNG 参数就在模板里加 `-F PNG` 之外，命令行没有 `--python-expr` 时格式由 `.blend` 决定（可能是 JPEG/EXR）——需要 PNG 时请用 `.blend` 自身设置为 PNG，或改用通用帧渲染模式（强制 PNG 8-bit RGB）。

> 注意：`-o` 前缀目录必须已存在；`{outdir}` 就是本帧的独立目录。

## 2. 指定输出路径（命令直接写到 `{out}`）

```bat
"{blender}" -b "{blend}" -o "{outdir}/tmp_" -F PNG -f {frame} && move /Y "{outdir}\tmp_{frame}.png" "{out}"
```

`{out}` 存在时不再扫描目录，最稳妥。

## 3. 只渲染 `.blend` 里的某个相机 / 场景

```bat
"{blender}" -b "{blend}" -S Scene.001 -o "{outdir}/bl_" -F PNG -f {frame}
```

## 4. 用自己的脚本包装

```bat
"D:\tools\venv\Scripts\python.exe" D:\tools\render_one.py --blend "{blend}" --frame {frame} --out "{out}"
```

脚本自己确保退出码 0 且 `{out}` 是合法 PNG（尺寸与“期望分辨率”一致，如填了）。

## 5. 只做后处理 / 转码（不依赖 Blender）

```bat
"D:\tools\ffmpeg\bin\ffmpeg.exe" -y -loglevel error -i "D:\plates\plate_{frame}.png" -vf scale=1920:1080 "{out}"
```

模型与内核都可留空；这样副机只执行本机已有命令。适合把超分、降噪、合成等步骤也交给副机。

## 6. 冒烟测试（不渲染，只验证队列与回传）

```bat
python -c "import shutil; shutil.copy(r'D:\test\sample.png', r'{out}')"
```

主机把"期望分辨率"填成与 `sample.png` 一致的宽高即可走完校验；不填也能过（只校验 PNG 完整性与哈希）。

## 7. 带日志的写法

```bat
"{blender}" -b "{blend}" -o "{outdir}/bl_" -F PNG -f {frame} > "{outdir}\render_{frame}.log" 2>&1
```

副机日志里只显示执行了哪条命令与失败退出码；每帧的 Blender 详细输出会留在批次目录（批次成功后随分块清理）。

## 常见坑

| 现象 | 原因 / 处理 |
|---|---|
| 帧失败“未找到输出 PNG” | 命令没产出 PNG，或产出文件名不是 `.png`；让命令写到 `{out}` 最稳 |
| 帧失败“命令退出码 1” | 看主机日志里的命令文本；把命令复制到副机手动跑一遍 |
| 帧失败“PNG 无效或分辨率错误” | 期望分辨率与实际不符；留空或改成正确尺寸 |
| 模板里写了 `{frame:04d}` | 不支持格式化语法（只做文本替换）；用 `{frame}` 或 `{stem}` |
| `{blender}` 替换后为空 | 任务没有选渲染内核；要使用 Blender 请在主机选 `blender.exe` |
