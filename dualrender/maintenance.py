"""Read-only project health and explicit, non-destructive repair snapshots."""
from pathlib import Path
import copy
import hashlib
import json
import shutil
import time
import uuid

from . import audit, checks, core, projects, outputs

REPAIRABLE=("missing","corrupt","conflict")


def plan_from_audit(report):
    selected={k:report["ranges"].get(k,"") for k in REPAIRABLE}
    count=sum(report["counts"][k] for k in REPAIRABLE)
    plan=dict(job=report["job"],count=count,selection=selected,bad_assets=report["bad_assets"],
              in_flight=report["counts"]["in_flight"],pending=report["counts"]["pending"])
    plan["can_queue"]=bool(count and not plan["bad_assets"] and not plan["in_flight"])
    plan["reference"]=hashlib.sha256(json.dumps(plan,sort_keys=True).encode()).hexdigest()[:20]
    return plan


def plan_repair(co,job):
    if not co.valid_job(job):
        raise ValueError("请选择有效任务")
    with co.lock:
        state=co.state or {}
        busy=[f["id"] for f in state.get("frames",[]) if state["job"]==job and f["status"]=="leased"]
    return plan_from_audit(audit.inspect_job(co.root,job,busy))


def queue_repair(co,job,reference):
    # Preserve exact frame IDs and shot coordinates. Never modify or replace the source job.
    with co._staging:
        def check_idle():
            if co.queue_running or (co.state and co.state["mode"]=="running"):
                raise ValueError("请先暂停派发并等待工作机交回当前批次")
            for j in co.order:
                if co._job_meta(j).get("repair_reference")==reference:
                    raise ValueError("相同修复清单已在等待队列")
        with co.lock:
            check_idle()
        plan=plan_repair(co,job)
        if not plan["can_queue"] or plan["reference"]!=reference:
            raise ValueError("修复清单不可用或已变化，请重新预览")
        selected=set()
        for spec in plan["selection"].values():
            if spec:
                selected.update(core.parse_free_range(spec))
        with co.lock:
            check_idle()
            meta=copy.deepcopy(co._job_meta(job))
        frames=[f for f in meta["frames"] if f["id"] in selected]
        if len(frames)!=plan["count"]:
            raise ValueError("修复帧与原快照不匹配")
        new=uuid.uuid4().hex[:16]
        meta.update(job=new,mode="paused",created=time.time(),frames=frames,
                    repair_source=job,repair_reference=reference,
                    project="修复 · "+(meta.get("project") or job[:8]),
                    title=f"修复 {len(frames)} 帧 · 原任务 {job[:8]}")
        size=meta.get("size")
        per=size[0]*size[1]*3.02+2048 if size else 8388608
        outputs.space(co.root,meta.get("output_root"),sum(v["size"] for v in meta["assets"].values()),len(frames)*per)
        dest=co.root/"jobs"/new
        src=co.root/"jobs"/job/"assets"
        dest.mkdir()
        reserved=None
        try:
            reserved=outputs.reserve(co.root,meta)
            (dest/"assets").mkdir()
            for name,info in meta["assets"].items():
                if name not in core.ALLOWED_ASSETS:
                    raise ValueError("快照素材名称异常")
                file=dest/"assets"/name
                shutil.copyfile(src/name,file)
                if core.sha(file)!=info["sha"]:
                    raise ValueError("素材发生变化，请重新核对")
            with co.lock:
                check_idle()
                co._stage_job(meta,dest,automation=True)
        except Exception:
            outputs.rollback(reserved)
            shutil.rmtree(dest,ignore_errors=True)
            raise
        return dict(job=new,source=job,mode="paused",count=len(frames),dispatched=False)


def health(path,root=None,co=None,blender="",output_root=None):
    """Read a shot preset and its scene with the host's trusted Blender only."""
    path=Path(path).resolve()
    f=projects.load(path)["fields"]
    if f.get("task_type")!=projects.SHOT:
        raise ValueError("请选择镜头预设")
    result=dict(preset=path.name,read_only=True,rendered=False,items=[])
    def add(name,state,text):
        result["items"].append(dict(name=name,state=state,detail=str(text)))
    model=Path(f.get("model",""))
    if co:
        root=co.root
        blender=getattr(co,"local_blender","")
    else:
        root=root or path.parent
        blender=blender or checks.find_blender()
    try:
        latest=projects.find_latest(path)
        current=Path(latest["model"])==model
        add("模型版本","ok" if current else "warn",f"预设 {model.name} · 目录最新 {latest['version']}")
    except Exception as e:
        add("模型版本","warn",e)
    try:
        from .automation import inspect_preset
        details=inspect_preset(str(path))
        result["profiles"] = details["profiles"]
        verified = details.get("hash_verified")
        add("模型绑定", "ok" if verified else "warn",
            "模型 SHA-256 绑定已核对" if verified else "未提供可选的 SHA-256 绑定，渲染前请核对场景")
        config=core.read(Path(f["engine"])/"config.json")
        rows=core.read(Path(f["engine"])/"shots.json")
        rate=config["fps"]
        add("镜头与帧数","ok",f"{len(rows)} 镜 · {rate} fps · {details['profile']} 已选 {details['selected_frames']} 帧")
    except Exception as e:
        add("镜头与绑定","error",e)
    try:
        if not blender or not Path(blender).is_file() or Path(blender).resolve()!=Path(f.get("blender","")).resolve():
            raise ValueError("主机和预设内核不一致，未打开模型")
        version=core.version(blender)
        add("Blender","ok",version)
        if not model.is_file() or model.suffix.lower()!=".blend":
            raise ValueError("未找到 .blend 模型")
        scene=checks.inspect_scene(blender,model)
        missing=scene["external"]+scene["libraries"]
        add("贴图与外部库","error" if missing else "ok",
            f"{scene['images']} 张图像 · 未打包依赖 {len(missing)} 项 "+"、".join(missing[:8]))
    except Exception as e:
        add("内核与场景","error",e)
    try:
        if getattr(co,"workspace_root",None):
            output_root=co.default_output_root
        target=outputs.normalize(f.get("output_root",getattr(co,"default_output_root","")) if output_root is None else output_root)
        free=checks.folder_info(target or root)/2**30
        selected=result.get("profiles",{}).get(f.get("profile","preview"),{})
        estimate=selected.get("estimate_gib")
        if estimate is None:
            add("磁盘空间","warn",f"可用 {free:.2f} GiB，任务占用未知")
        else:
            if target:
                outputs.space(root,target,model.stat().st_size+2097152,
                              outputs.image_bytes(selected["frames"],[selected["width"],selected["height"]]))
            add("磁盘空间","ok" if target or free>=estimate else "error",
                f"可用 {free:.2f} GiB · 当前规格全片估算 {estimate:.2f} GiB")
    except Exception as e:
        add("磁盘空间","error",e)
    if co:
        st=co.status()
        result["queue"]=dict(mode=st["mode"],waiting=st["queued"],failed=st["failed"],running=st["queue_running"])
        add("主机队列","warn" if st["failed"] else "ok",
            f"当前 {st['mode']} · 等待 {st['queued']} 项 · 失败 {st['failed']} 帧")
    else:
        add("主机队列","info","未连接主机，未读取队列")
    result["passed"]=not any(item["state"]=="error" for item in result["items"])
    return result
