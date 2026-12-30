"""In-process rehearsal. Only loopback sockets, empty temporary queues and PNG fixtures."""
from contextlib import contextmanager
from pathlib import Path
import secrets
import tempfile
import time
from urllib.error import HTTPError

from PIL import Image
from . import VERSION, core, diagnostics, lan

STEPS = (
    "临时配对与只读连接",
    "测试连接中断与文件校验",
    "两个节点按速度分配",
    "断线改派与重复回传",
    "主机重启与进度恢复",
    "切换项目与清理临时数据",
)


def require(value, message):
    if not value:
        raise ValueError(message)


@contextmanager
def local_host(co):
    server = core.start_server(co, "127.0.0.1", 0)
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()


def rejected(client, fid, owner, task, file):
    try:
        client.put(fid, owner, task["job"], task["lease"], file)
    except HTTPError as exc:
        with exc:
            require(exc.code == 409, "迟到文件未收到预期的拒收回执")
        return
    raise ValueError("不应确认迟到或内容不同的回传")


def run(progress=None):
    """Never create a Worker, execute a command, open a project, or advertise a service."""
    start = time.monotonic()
    report = dict(version=VERSION, scope="loopback", passed=False, steps=[],
                  time=time.strftime("%Y-%m-%d %H:%M:%S"))
    def begin():
        item = dict(title=STEPS[len(report["steps"])], state="running", detail="")
        report["steps"].append(item)
        if progress:
            progress(dict(item))
    def finish(detail):
        item = report["steps"][-1]
        item.update(state="passed", detail=detail)
        if progress:
            progress(dict(item))
    def claim(client, node):
        task = client.json("/api/claim", {"node":node, "name":node})
        require(task.get("mode") == "work","节点未获得测试批次")
        return task
    def send(client, owner, task, rows):
        for fid,_ in rows:
            response = client.put(fid, owner, task["job"], task["lease"], sample, 2 if owner=="A" else 8)
            require(response.get("ok") and not response.get("already"),"测试文件未按预期入账")
    try:
        begin()
        with tempfile.TemporaryDirectory(prefix="dualrender-rehearsal-") as tmp:
            root = Path(tmp)
            sample, other = root/"sample.png", root/"other.png"
            Image.new("RGB",(4,4),(22,111,122)).save(sample)
            Image.new("RGB",(4,4),(114,51,35)).save(other)
            co = core.Coordinator(root/"isolated")
            with local_host(co) as url:
                peer = lan.identify(url)
                key = "dr2-"+secrets.token_hex(32)
                code = lan.pair_code(peer["id"],lan.fingerprint(key))
                co.pairing.callback = lambda req:req[0].resolve(req[-1],req[-2] == code)
                _, client, state = lan.pair_device(peer,key)
                record = dict(id=peer["id"],secret=lan.protect(key))
                require(not state["workers"] and not state["job"],"配对后意外产生任务")
                finish("模拟双方确认，连接后未领任务")
                begin()
                test = diagnostics.transfer_test(client)
                require(test.get("sha256_ok") and not co.workers,"联调校验失败")
                finish("重连成功，4 MiB 文件双向校验一致")
                begin()
                opts = dict(driver="command",template="fixture-only",size=[4,4],chunk=6,enqueue=True)
                first = co.prepare(**opts, project="A",span="1-16")
                second = co.prepare(**opts, project="B",span="1-2")
                co.advance_queue(start=True)
                a,b = claim(client,"A"),claim(client,"B")
                require(a["job"]==b["job"]==first and len(a["frames"])==len(b["frames"])==2,"首次分配异常")
                send(client,"A",a,a["frames"])
                send(client,"B",b,b["frames"][:1])
                late = b["frames"][1][0]
                with co.lock:
                    for frame in co.state["frames"]:
                        if frame["status"]=="leased" and frame["owner"]=="B":
                            frame["until"] = time.time()-1
                fast,slow = claim(client,"A"),claim(client,"B")
                ids = {row[0] for row in fast["frames"]}
                others = {row[0] for row in slow["frames"]}
                require(late in ids and not ids.intersection(others) and len(ids)>len(others),"未按模拟速度分配独立批次")
                finish(f"模拟 2 秒和 8 秒每帧，分别领取 {len(ids)} 和 {len(others)} 帧")
                begin()
                rejected(client,late,"B",b,other)
                send(client,"A",fast,fast["frames"])
                send(client,"B",slow,slow["frames"])
                rejected(client,late,"B",b,other)
                rejected(client,late,"A",fast,other)
                ack = client.put(late,"A",first,fast["lease"],sample)
                before = co.status()["done"]
                require(ack.get("already") and before==3+len(ids)+len(others) and
                        core.sha(co.images(late))==core.sha(sample),"重复回传影响了文件或进度")
                finish("旧批次和不同内容被拒，同一文件重试仅记一次")
                begin()
                claim(client,"A")  # Simulate a restart with unfinished work in flight.
            recovered = core.Coordinator(root/"isolated")
            with local_host(recovered) as url:
                _,client,state = lan.connect_saved(record,url)
                require(state["job"]==first and state["done"]==before and not state["leased"] and
                        state["mode"]=="paused" and not state["queue_running"] and recovered.order==[second],
                        "重启后进度、暂停状态或队列顺序有误")
                finish(f"重新认证后仍暂停，保留 {before}/16 帧和 1 个排队项目")
                begin()
                recovered.advance_queue(start=True)
                for _ in range(16):
                    if recovered.status()["mode"]=="complete":
                        break
                    task = claim(client,"A")
                    require(all(row[0]>before for row in task["frames"]),"已完成帧被重复派发")
                    send(client,"A",task,task["frames"])
                recovered.advance_queue()
                last = claim(client,"B")
                require(last["job"]==second,"队列未按顺序切换")
                send(client,"B",last,last["frames"])
                recovered.advance_queue()
                require(not recovered.queue_running and not recovered.order and
                        recovered.status()["mode"]=="complete","队列结束后仍在运行")
                recovered.pairing.forget_all()
                require(not recovered.pairing.trusted(key),"临时配对未释放")
        require(not root.exists(),"临时目录尚未清理")
        finish("两个临时项目共 18 帧已核对，队列停止，临时目录已清理")
        report["passed"] = True
    except Exception as exc:
        item = report["steps"][-1]
        # Never include raw system messages containing paths or credentials in reports.
        detail = "请检查本机回环连接、临时目录和可用空间"
        if isinstance(exc,ValueError) and type(exc) is ValueError and all(c not in str(exc) for c in ("/","\\",":")):
            detail = str(exc)[:90]
        item.update(state="failed",detail=f"{type(exc).__name__} · {detail}")
        if progress:
            progress(dict(item))
    report["seconds"] = round(time.monotonic()-start,2)
    return report
