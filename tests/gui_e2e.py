# -*- coding: utf-8 -*-
"""GUI 端到端测试（命令模板，源码级，需要带 tkinter 的 Python，如 py -3.12）。

真实走一遍：启动主机（后台线程 + 端口监听）→ 创建快照 → 主机也参与 → 开始 → 完成 →
重渲单帧（RequeueDialog）→ 再完成 → 二次渲染新任务（prepare_repeat）→ 归档 → 任务详情（非镜头驱动）
→ 再建任务 → 停止工作机。对话框全部 monkeypatch 自动确认；所有写入路径重定向到临时目录。
"""
import sys, time, tempfile, shutil
from pathlib import Path
from unittest import mock
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import dualrender.gui as gui


def pump(app, seconds, until=None):
    end = time.time() + seconds
    while time.time() < end:
        app.update()
        time.sleep(0.03)
        if until and until():
            return True
    return bool(until and until())


def main():
    tmp = Path(tempfile.mkdtemp(prefix="dr-gui-e2e-"))
    gui.DATA_DIR = tmp / "appdata"
    gui.CACHE = gui.DATA_DIR / "cache"
    gui.SETTINGS = gui.DATA_DIR / "settings.json"
    gui.LINK_STATE = gui.DATA_DIR / "direct-link-backup.json"

    calls = []
    with mock.patch.object(gui.messagebox, "askyesno", side_effect=lambda *a, **k: (calls.append(("ask", a[0] if a else "")), True)[1]), \
         mock.patch.object(gui.messagebox, "showerror", side_effect=lambda *a, **k: calls.append(("error", a))), \
         mock.patch.object(gui.messagebox, "showinfo", side_effect=lambda *a, **k: calls.append(("info", a))):
        app = gui.App()
        app.withdraw()
        app.update()

        # ---------- 1) 启动主机 ----------
        app.host_root.set(str(tmp / "host")); app.host_ip.set("127.0.0.1"); app.port.set("18765")
        app.task_type.set("命令模板"); app.apply_task_type()
        app.blender.set(""); app.model.set("")
        img = tmp / "sample.png"; Image.new("RGB", (64, 48), (3, 4, 5)).save(img)
        tpl = f'"{sys.executable}" -c "import shutil;shutil.copy(r\'{img}\', r\'{{out}}\')"'
        app.template.set(tpl)
        app.span_vars["command"].set("1-3"); app.cmd_fps.set("3"); app.cmd_size.set("64x48"); app.chunk.set("2")
        app.worker_cache.set(str(tmp / "cache"))
        app.host_start()
        assert pump(app, 15, lambda: app.c is not None), calls
        print("1 host started:", app.url.get(), "| token:", app.key.get())
        assert app.url.get() == "http://127.0.0.1:18765" and "-" in app.key.get()

        # ---------- 2) 创建快照 ----------
        app.prepare()
        assert pump(app, 20, lambda: not app.busy and app.c.state is not None), calls
        st = app.c.status()
        print("2 prepared: total=%s mode=%s driver=%s" % (st["total"], st["mode"], st["driver"]))
        assert st["total"] == 3 and st["mode"] == "paused" and st["driver"] == "command"

        # ---------- 3) 主机也参与 + 开始 ----------
        app.local_worker()
        assert app.worker is not None and app.wthread.is_alive()
        app.host_mode("running")
        assert pump(app, 30, lambda: app.c.status()["mode"] == "complete"), app.c.status()
        app.poll(); pump(app, 0.4)
        print("3 complete status label:", app.status.get())
        assert "已完成" in app.status.get() and "3/3" in app.status.get()
        rows = [app.tree.item(i, "values") for i in app.tree.get_children()]
        print("  tree rows:", rows)
        assert rows and app.tree.set(app.tree.get_children()[0],"link") == "在线" and app.tree.set(app.tree.get_children()[0],"done") == "3 / 3"
        for fid in (1, 2, 3):
            assert app.c.images(fid).is_file()

        # ---------- 4) 重渲单帧 ----------
        dlg = gui.RequeueDialog(app)
        dlg.spec.set("2"); dlg.go(); app.update()
        s = app.c.status()
        print("4 requeued:", s["mode"], "done", s["done"], "pending", s["pending"])
        assert (s["mode"], s["done"], s["pending"]) == ("paused", 2, 1)
        app.host_mode("running")
        assert pump(app, 20, lambda: app.c.status()["mode"] == "complete"), app.c.status()
        assert app.c.images(2).is_file()

        # ---------- 5) 二次渲染：基于当前快照新建任务（沿用上次选帧） ----------
        old_job = app.c.state["job"]
        app.span_vars["command"].set("")      # 留空 = 与上次相同
        app.repeat_job()
        assert pump(app, 20, lambda: not app.busy and app.c.state["job"] != old_job), calls
        s2 = app.c.status()
        print("5 repeated job:", s2["job"], "total", s2["total"], "mode", s2["mode"], "ids", [f["id"] for f in app.c.state["frames"]])
        assert s2["total"] == 3 and s2["mode"] == "paused" and [f["id"] for f in app.c.state["frames"]] == [1, 2, 3]
        assert (tmp / "host" / "jobs" / old_job / "archived-active.json").is_file()
        app.host_mode("running")
        assert pump(app, 25, lambda: app.c.status()["mode"] == "complete"), app.c.status()

        # ---------- 6) 归档 → 任务详情（命令模板：无镜头表）→ 用归档快照再二次渲染 ----------
        app.archive_job()
        assert app.c.state is None and app.last_job == s2["job"]
        d = gui.JobDetailDialog(app, app.last_job); app.update()
        assert d.tree is None and d.canvas is None
        d.destroy(); app.update()
        print("6 archived + detail dialog ok")
        app.span_vars["command"].set("5")
        app.repeat_job()
        assert pump(app, 20, lambda: not app.busy and app.c.state is not None), calls
        s3 = app.c.status()
        print("  repeat from archived:", s3["job"], "total", s3["total"], "mode", s3["mode"])
        assert s3["total"] == 1 and s3["mode"] == "paused" and app.c.state["frames"][0]["id"] == 5

        # ---------- 7) 停止工作机并清理 ----------
        app.stop_worker()
        assert pump(app, 15, lambda: not app.wthread.is_alive())
        app.closing = True
        app.server.shutdown(); app.server.server_close(); app.hostlock.close()
        app.destroy()
        errors = [c for c in calls if c[0] == "error"]
        print("dialog calls: ask=%d info=%d error=%d" % (sum(c[0] == "ask" for c in calls), sum(c[0] == "info" for c in calls), len(errors)))
        assert len(errors) == 0, errors
    shutil.rmtree(tmp, ignore_errors=True)
    print("GUI_E2E_OK")


if __name__ == "__main__":
    main()
