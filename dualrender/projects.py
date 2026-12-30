"""Validated shot presets and paused-only queue insertion for local automation."""
from pathlib import Path
import json
import os
import re
import tempfile
from . import core, checks

SHOT = "镜头驱动（film.py）"
GENERIC = "通用帧渲染"


def load(path):
    path=Path(path).resolve()
    if path.suffix.lower()!=".json" or not path.is_file() or path.stat().st_size>1048576:
        raise ValueError("请选择有效的预设 JSON 文件")
    data=core.read(path)
    fields=data.get("fields") if isinstance(data,dict) else None
    if not isinstance(fields,dict) or data.get("format")!="DualRender/1" or not all(isinstance(v,str) for v in fields.values()):
        raise ValueError("需要 DualRender/1 预设")
    for name in ("model","blender","engine","ffmpeg","output_root"):
        if fields.get(name):
            fields[name]=str((path.parent/fields[name]).resolve())
    return data


def find_latest(template, directory="", output="", engine=""):
    data=load(template)
    fields=data["fields"]
    if fields.get("task_type")!=SHOT or not fields.get("model") or not fields.get("engine"):
        raise ValueError("请选择带模型路径和镜头目录的项目镜头预设")
    folder=Path(directory).resolve() if directory else Path(fields["model"]).parent
    if not folder.is_dir():
        raise ValueError("模型目录不存在")
    def version(path):
        m=re.search(r"R(\d+(?:\.\d+)*)$",path.stem,re.I)
        return tuple(map(int,m[1].split("."))) if m else ()
    prefix = re.sub(r"R\d+(?:\.\d+)*$", "", Path(fields["model"]).stem, flags=re.I).casefold()
    if not version(Path(fields["model"])):
        raise ValueError("模型文件名须以 R 版本号结尾，例如 Scene-R1.2")
    models = [p for p in folder.glob("*.blend") if p.is_file() and version(p)
              and re.sub(r"R\d+(?:\.\d+)*$", "", p.stem, flags=re.I).casefold() == prefix]
    if not models:
        raise ValueError("目录中没有同名系列的带版本号模型")
    models.sort(key=lambda p:(version(p),p.stat().st_mtime_ns,p.name),reverse=True)
    latest=models[0]
    digest=core.sha(latest)
    base=Path(template).resolve().parent
    drivers = [Path(engine).resolve()] if engine else [Path(fields["engine"]), *sorted(p for p in base.iterdir() if p.is_dir() and (p / "config.json").is_file())]
    match=None
    for candidate in dict.fromkeys(drivers):
        try:
            cfg=core.read(candidate/"config.json")
            if str(cfg.get("model_sha256","")).lower()==digest:
                match=candidate
                break
        except (OSError,ValueError,AttributeError):
            continue
    result=dict(model=str(latest),version="R"+".".join(map(str,version(latest))),sha256=digest,
                candidates=len(models),matched=match is not None,created=False)
    if not match:
        result["reason"]="最新模型未匹配镜头 SHA-256，已保留原预设。请提供经核对的对应镜头目录。"
        return result
    result["engine"]=str(match)
    if not output:
        return result
    from .storage import writable_path
    dest=writable_path(Path(output).resolve())
    if dest.suffix.lower()!=".json" or dest.exists():
        raise ValueError("请指定未占用的新 JSON 文件名，原预设不会被覆盖")
    fields.update(model=str(latest),profile="preview",span_shot="",template="")
    fields["engine"]=match.name if match.parent==dest.parent else str(match)
    from .automation import inspect_preset
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        pending=Path(tmp)/"preset.json"
        core.atomic_json(pending,dict(data,fields=dict(fields,engine=str(match))))
        preview=inspect_preset(str(pending))
        if not preview.get("hash_verified"):
            raise ValueError("镜头绑定缺失")
        result["profiles"]=preview["profiles"]
        core.atomic_json(pending,data)
        # Create only. A simultaneous request cannot overwrite the winner.
        if os.name=="nt":
            pending.rename(dest)
        else:
            os.link(pending,dest)
    return dict(result,created=True,preset=str(dest))


def as_kwargs(path, trusted_blender):
    data=load(path)
    f=data["fields"]
    kind=f.get("task_type")
    if kind not in (SHOT,GENERIC,"命令模板"):
        raise ValueError("预设类型无效")
    chunk=int(f.get("chunk") or 6)
    if not 1<=chunk<=64:
        raise ValueError("每批上限为 1 到 64")
    kw=dict(chunk=chunk,blender=f.get("blender",""),model=f.get("model",""),output_root=f.get("output_root"))
    if kw["blender"]:
        if not trusted_blender or Path(kw["blender"]).resolve()!=Path(trusted_blender).resolve():
            raise ValueError("预设的 Blender 与本机主机配置不一致，请在主机核对内核")
    if kind==SHOT:
        kw.update(driver="shot",engine_dir=f.get("engine",""),profile=f.get("profile","preview"),span=f.get("span_shot",""))
        if kw["profile"] not in ("preview","draft","final") or not kw["engine_dir"]:
            raise ValueError("镜头设置无效")
    elif kind==GENERIC:
        opts=dict(device=f.get("device") or "GPU")
        for key,field,limit in [("samples","samples",1000000),("resolution_percent","res_pct",1000)]:
            if f.get(field):
                opts[key]=int(f[field])
                if not 1<=opts[key]<=limit:
                    raise ValueError("采样或尺寸设置无效")
        kw.update(driver="frames",options=opts,span=f.get("span_frames",""))
    else:
        size=None
        if f.get("cmd_size"):
            m=re.fullmatch(r"\s*(\d+)\s*[xX×*]\s*(\d+)\s*",f["cmd_size"])
            if not m:
                raise ValueError("命令输出尺寸无效")
            size=list(map(int,m.groups()))
        kw.update(driver="command",span=f.get("span_cmd",""),size=size,fps=float(f.get("cmd_fps") or 24),
                  template=f.get("template",""))
    return kw


def enqueue(co, path, project="", position=0, output_root=None):
    if type(position) is not int or position<0:
        raise ValueError("位置从 1 开始，0 表示队尾")
    with co.lock:
        if co.queue_running or (co.state and co.state["mode"]=="running"):
            raise ValueError("请先暂停派发")
        if position>len(co.order)+1:
            raise ValueError("插入位置超出队列范围")
    kw=as_kwargs(path,getattr(co,"local_blender",""))
    if getattr(co,"workspace_root",None):
        if output_root and Path(output_root).resolve()!=Path(co.default_output_root):
            raise ValueError("总目录已统一，请省略 output_root。新任务自动存入渲染成果。")
        kw["output_root"]=co.default_output_root
    elif output_root is not None:
        kw["output_root"]=output_root
    if kw["output_root"] is None:
        kw["output_root"]=co.default_output_root
    sources={}
    if kw["model"]:
        sources["model.blend"]=Path(kw["model"])
    if kw["driver"]=="shot":
        for name in ("config.json","shots.json","film.py"):
            sources[name]=Path(kw["engine_dir"])/name
    expected={k:core.sha(p) for k,p in sources.items()}
    checks.preflight(co.root,**kw)
    if any(core.sha(p)!=expected[k] for k,p in sources.items()):
        raise ValueError("预检期间模型或镜头发生变化，请重试")
    # A separate queue lock protects the commit without holding up heartbeats during preflight.
    job=co.prepare(**kw,enqueue=True,project=project.strip() or Path(path).stem,
                   queue_position=position,expected_sources=expected)
    with co.lock:
        from . import outputs
        snapshot=co._job_meta(job)
        return dict(job=job,mode="paused",order=list(co.order),frames=len(snapshot["frames"]),dispatched=False,
                    result_directory=str(outputs.frames(co.root,snapshot)) if snapshot.get("output_root") else "jobs/"+job+"/frames")
