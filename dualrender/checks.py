"""Read-only startup and job checks. Never execute a project driver or render a frame."""
import json
import os
from pathlib import Path
from . import children
import shutil
import subprocess
import sys

from . import core, outputs

INSPECT = r"""
import bpy, json, os
s=bpy.context.scene
r=s.render
external=[i.name for i in bpy.data.images if i.users and i.source in {'FILE','SEQUENCE','MOVIE','TILED'} and not i.packed_file]
libraries=[x.name for x in bpy.data.libraries if not x.packed_file]
print('DRCHECK '+json.dumps(dict(images=len(bpy.data.images),external=external,libraries=libraries,
 start=s.frame_start,end=s.frame_end,width=r.resolution_x,height=r.resolution_y,
 percent=r.resolution_percentage,camera=s.camera.name if s.camera else '',engine=r.engine)))
"""


def folder_info(folder):
    path = Path(folder).resolve()
    while not path.exists() and path != path.parent:
        path = path.parent
    if not path.is_dir() or not os.access(path, os.W_OK):
        raise ValueError(f"目录不可写或磁盘不可用，检查 {folder}")
    return shutil.disk_usage(path).free


def display_drivers():
    """Read Windows device status. A healthy device does not prove Cycles support."""
    if os.name != "nt":
        return "显卡驱动信息仅在 Windows 可用"
    powershell = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    script = ("[Console]::OutputEncoding=[Text.Encoding]::UTF8; "
              "Get-CimInstance Win32_VideoController -ErrorAction Stop | "
              "Select-Object Name,DriverVersion,ConfigManagerErrorCode | ConvertTo-Json -Compress")
    try:
        res = subprocess.run([str(powershell), "-NoProfile", "-NonInteractive", "-Command", script],
                             encoding="utf-8-sig", errors="replace", capture_output=True,
                             timeout=8, check=True, creationflags=core.NO_WINDOW)
        rows = json.loads(res.stdout)
        devices = []
        for row in rows if isinstance(rows, list) else [rows]:
            code = row.get("ConfigManagerErrorCode")
            status = "设备正常" if code == 0 else ("状态未知" if code is None else f"设备错误码 {code}")
            version = row.get("DriverVersion") or "未知"
            devices.append(f"{row.get('Name') or '显卡'} · 驱动 {version} · {status}")
        if devices:
            return "  /  ".join(devices)
    except (OSError, subprocess.SubprocessError, ValueError, AttributeError):
        pass
    return "未读到显卡驱动信息，请在设备管理器中核对"


def startup(root, cache, blender):
    lines = []
    for name, folder in (("数据盘",root),) if Path(root).drive==Path(cache).drive else (("主机盘",root),("缓存盘",cache)):
        try:
            lines.append(f"{name} {Path(folder).drive} 可用 {folder_info(folder)/2**30:.1f} GiB")
        except Exception:
            lines.append(f"{name}需检查")
    lines.append("已找到 Blender" if blender and Path(blender).is_file() else "未指定 Blender，可由主机分发")
    return "   ·   ".join(lines)


def find_blender():
    from glob import glob
    paths = [shutil.which('blender.exe'),Path(sys.executable).parent/'blender.exe']
    for root in (os.getenv('ProgramFiles','C:/Program Files'), 'D:/Program Files', 'D:/', 'E:/'):
        paths.extend(sorted(glob(str(Path(root)/'Blender Foundation'/'Blender *'/'blender.exe')),reverse=True))
        paths.append(Path(root)/'Blender'/'blender.exe')
    return next((str(p) for p in paths if p and Path(p).is_file()),'')


def inspect_scene(exe, model):
    result = children.run([str(exe), "-b", "--factory-startup", "--disable-autoexec", str(model),
                             "--python-exit-code", "1", "--python-expr", INSPECT],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=240,
                            encoding="utf8", errors="replace", creationflags=core.NO_WINDOW)
    for line in result.stdout.splitlines():
        if result.returncode == 0 and line.startswith("DRCHECK "):
            return json.loads(line[8:])
    raise ValueError("模型只读检查失败，请检查文件与 Blender 版本。")


def preflight(root, *, driver, blender="", model="", engine_dir="", profile="draft", span="",
              options=None, template="", size=None, output_root="", **unused):
    from .storage import writable_path
    writable_path(root)
    if output_root:
        writable_path(output_root)
    report = []
    if driver not in core.DRIVERS:
        raise ValueError("任务类型无效")
    count = 0
    source_size = 0
    cfg = {}
    if driver == "command":
        if not template.strip():
            raise ValueError("命令模板为空")
        if "{blender}" in template and not blender:
            raise ValueError("命令需要指定 Blender")
        if "{blend}" in template and not model:
            raise ValueError("命令需要指定模型")
        count = len(core.parse_free_range(span))
        report.append("命令模板只检查占位符和范围，未执行命令")
    if driver == "shot":
        directory = Path(engine_dir)
        for name in ("film.py", "config.json", "shots.json"):
            if not (directory / name).is_file():
                raise ValueError(f"脚本目录缺少 {name}")
        compile((directory / "film.py").read_text("utf-8-sig"), "film.py", "exec")
        cfg = core.read(directory / "config.json")
        rows = core.read(directory / "shots.json")
        frames = core.frame_rows(rows, cfg, profile)
        count = len(core.parse_range(span, len(frames)))
        size = cfg["profiles"][profile][:2]
        if not count or len(size) != 2 or min(size) <= 0:
            raise ValueError("分镜数量或分辨率无效")
        report.append(f"驱动语法通过，{len(rows)} 镜，{profile} 选中 {count}/{len(frames)} 帧")
    if driver != "command" or blender:
        if not Path(blender).is_file():
            raise ValueError("找不到 Blender 内核")
        report.append(core.version(blender))
    if driver != "command" or model:
        if not Path(model).is_file():
            raise ValueError("请选择有效的模型文件")
        source_size = Path(model).stat().st_size
        if cfg.get("model_sha256") and core.sha(model).lower() != cfg["model_sha256"].lower():
            raise ValueError("模型与镜头驱动绑定的版本不符，请选择对应版本")
        if blender and Path(model).suffix.lower() == ".blend":
            sc = inspect_scene(blender, model)
            missing = sc["external"] + sc["libraries"]
            if missing:
                raise ValueError(f"发现 {len(missing)} 个未打包依赖，副机可能无法读取。请打包资源后另存副本。\n" + "、".join(missing[:8]))
            report.append(f"模型可读，共 {sc['images']} 张图像，未发现未打包图像或链接库")
            if driver == "frames":
                if not sc["camera"]:
                    raise ValueError("场景没有活动相机")
                count = len(core.parse_range(span, sc["end"]-sc["start"]+1))
                percent = (options or {}).get("resolution_percent") or sc["percent"]
                size = [int(sc[k]*percent/100) for k in ("width", "height")]
                report.append(f"{sc['engine']} · {sc['camera']} · {sc['start']}–{sc['end']}，选中 {count} 帧")
        elif driver == "frames":
            raise ValueError("通用帧模式需要 .blend 模型")
    output_root=outputs.normalize(output_root)
    free = folder_info(root)
    if driver=="shot":
        source_size+=sum((directory/name).stat().st_size for name in ("shots.json","config.json","film.py"))
    images=outputs.image_bytes(count,size)
    estimate=source_size+2097152+(0 if output_root else images)
    if output_root:
        available=outputs.space(root,output_root,source_size+2097152,images)
        report.append(f"结果目录 {output_root} · 可用 {available/2**30:.2f} GiB · 帧文件估算 {images/2**30:.2f} GiB")
    if free < estimate:
        raise ValueError(f"磁盘空间不足，预计需 {estimate/2**30:.2f} GiB，可用 {free/2**30:.2f} GiB")
    if size:
        report.append(f"输出 {size[0]} × {size[1]}")
    report.append(f"主机盘可用 {free/2**30:.1f} GiB，本盘估算 {estimate/2**30:.2f} GiB")
    return report
