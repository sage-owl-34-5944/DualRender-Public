# -*- coding: utf-8 -*-
"""GUI 组网流程测试（不调用真实 PowerShell 改网卡，只验证界面状态机与结果处理）。

覆盖：直连状态标签、主机/副机组网结果回填（绑定 IP / 副机地址）、恢复结果、
退出时三选一（取消 / 恢复并退出 / 不恢复直接退出）、下次启动的“未恢复”提醒弹窗。
需要带 tkinter 的 Python，如 py -3.12。
"""
import json, sys, time, tempfile, shutil
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import dualrender.gui as gui


def write_state(path, role="Host", ip="192.168.50.1", peer="192.168.50.2", port=8765, alias="以太网"):
    path.write_text(json.dumps({"Version": 2, "Role": role, "IP": ip, "PeerIp": peer, "Port": port, "Alias": alias,
                                "RuleName": f"DualRender-DirectCable-TCP{port}", "RuleCreated": True, "Added": True}, ensure_ascii=False), "utf-8")


def kill(app):
    try:
        app.closing = True
        if app.server:
            app.server.shutdown(); app.server.server_close()
        if app.hostlock:
            app.hostlock.close()
        app.destroy()
    except Exception:
        pass


def main():
    tmp = Path(tempfile.mkdtemp(prefix="dr-gui-link-"))
    gui.DATA_DIR = tmp / "appdata"; gui.CACHE = gui.DATA_DIR / "cache"
    gui.SETTINGS = gui.DATA_DIR / "settings.json"; gui.LINK_STATE = gui.DATA_DIR / "backup.json"
    gui.DATA_DIR.mkdir(parents=True, exist_ok=True)
    answers = {"yesno": True, "yesnocancel": True}
    calls = []
    with mock.patch.object(gui.messagebox, "askyesno", side_effect=lambda *a, **k: (calls.append(("ask", a[0] if a else "")), answers["yesno"])[1]), \
         mock.patch.object(gui.messagebox, "askyesnocancel", side_effect=lambda *a, **k: (calls.append(("ask3", a[0] if a else "")), answers["yesnocancel"])[1]), \
         mock.patch.object(gui.messagebox, "showwarning", side_effect=lambda *a, **k: calls.append(("warn", a))), \
         mock.patch.object(gui.messagebox, "showinfo", side_effect=lambda *a, **k: calls.append(("info", a))), \
         mock.patch.object(gui.messagebox, "showerror", side_effect=lambda *a, **k: calls.append(("error", a))):

        # ---------- A. 组网结果回填 / 恢复结果 / 标签 ----------
        app = gui.App(); app.withdraw(); app.update_idletasks()
        assert "未配置" in app.link_label.get(), app.link_label.get()
        write_state(gui.LINK_STATE)
        app._on_link_done(("Auto", "一键组网", {"Status": "ok", "Action": "setup", "Role": "Host", "IP": "192.168.50.1",
                                                "PeerIp": "192.168.50.2", "Port": 8765, "Alias": "以太网"}))
        print("A1 host setup:", app.link_label.get(), "| host_ip:", app.host_ip.get(), "| leftover:", app.link_leftover)
        assert app.host_ip.get() == "192.168.50.1" and app.link_leftover is True
        assert "主机 192.168.50.1" in app.link_label.get() and "多机" not in app.link_label.get()
        assert json.loads(gui.SETTINGS.read_text("utf-8"))["link_leftover"] is True
        # 副机结果
        write_state(gui.LINK_STATE, role="Worker", ip="192.168.50.3", peer="192.168.50.1", alias="以太网")
        app._on_link_done(("Auto", "一键组网", {"Status": "ok", "Action": "setup", "Role": "Worker", "IP": "192.168.50.3",
                                                "PeerIp": "192.168.50.1", "Port": 8765, "Alias": "以太网"}))
        print("A2 worker setup:", app.link_label.get(), "| url:", app.url.get())
        assert app.url.get() == "http://192.168.50.1:8765" and "副机 192.168.50.3" in app.link_label.get()
        # 取消 / 错误结果
        n_before = len(calls)
        app._on_link_done(("Auto", "一键组网", {"Status": "cancelled", "Message": "已取消"}))
        app._on_link_done(("Auto", "一键组网", {"Status": "error", "Message": "没有检测到已连接的物理以太网口"}))
        assert any(c[0] == "warn" for c in calls[n_before:])
        # 恢复结果
        gui.LINK_STATE.unlink()
        app._on_link_done(("Restore", "恢复网络", {"Status": "ok", "Action": "restore"}))
        print("A3 restored:", app.link_label.get(), "| leftover:", app.link_leftover)
        assert app.link_leftover is False and "未配置" in app.link_label.get()
        assert json.loads(gui.SETTINGS.read_text("utf-8"))["link_leftover"] is False
        app.link_leftover = False
        kill(app)

        # ---------- B. 关闭时：取消 → 不关；不恢复 → 直接退出并保留状态；恢复 → 调用 Restore 后退出 ----------
        write_state(gui.LINK_STATE)
        gui.SETTINGS.write_text(json.dumps({"link_leftover": True, "host_root": str(tmp / "h"), "port": "18777"}, ensure_ascii=False), "utf-8")
        fake = []
        def fake_restore(role, extra=None, timeout=0, remove=True):
            fake.append((role, tuple(extra or []), timeout))
            if remove and gui.LINK_STATE.exists():
                gui.LINK_STATE.unlink()
            return {"Status": "ok", "Action": "restore", "Message": "已恢复原网络设置"}

        # B1: 取消
        app2 = gui.App(); app2.withdraw(); app2.update_idletasks()
        app2._run_link_script = lambda role, extra=None, timeout=0: fake_restore(role, extra, timeout, remove=False)
        answers["yesnocancel"] = None
        app2.close()
        assert app2.closing is False and not fake and gui.LINK_STATE.exists()
        print("B1 cancel close: still open")
        # B2: 不恢复直接退出
        answers["yesnocancel"] = False
        app2.close()
        assert app2.closing is True and not fake and gui.LINK_STATE.exists()
        assert json.loads(gui.SETTINGS.read_text("utf-8"))["link_leftover"] is True
        print("B2 close without restore: leftover kept True, state file kept")
        # B3: 恢复并退出
        app3 = gui.App(); app3.withdraw(); app3.update_idletasks()
        app3._run_link_script = lambda role, extra=None, timeout=0: fake_restore(role, extra, timeout)
        answers["yesnocancel"] = True
        app3.close()
        print("B3 close with restore: fake calls:", fake)
        assert fake == [("Restore", ("-Yes",), 90)] and not gui.LINK_STATE.exists()
        s = json.loads(gui.SETTINGS.read_text("utf-8")); assert s["link_leftover"] is False

        # ---------- C. 上次未恢复 → 启动提醒弹窗 → 选“是”触发恢复 ----------
        write_state(gui.LINK_STATE)
        gui.SETTINGS.write_text(json.dumps({"link_leftover": True, "host_root": str(tmp / "h")}, ensure_ascii=False), "utf-8")
        app4 = gui.App(); app4.withdraw(); app4.update_idletasks()
        assert app4.link_leftover is True
        fake2 = []
        def fake_restore2(role, extra=None, timeout=0):
            fake2.append(role)
            if gui.LINK_STATE.exists():
                gui.LINK_STATE.unlink()
            return {"Status": "ok", "Action": "restore", "Message": "已恢复原网络设置"}
        app4._run_link_script = fake_restore2
        answers["yesno"] = True
        app4._check_leftover_link()
        end = time.time() + 5
        while time.time() < end and app4.link_busy:
            app4.update(); time.sleep(0.03)
        app4.update()
        print("C leftover prompt -> restore called:", fake2, "| label:", app4.link_label.get(), "| leftover:", app4.link_leftover)
        assert fake2 == ["Restore"] and app4.link_leftover is False and not gui.LINK_STATE.exists()
        kill(app4)

        errors = [c for c in calls if c[0] == "error"]
        print("calls: ask=%d ask3=%d warn=%d error=%d" % (sum(c[0] == "ask" for c in calls), sum(c[0] == "ask3" for c in calls),
                                                          sum(c[0] == "warn" for c in calls), len(errors)))
        assert not errors, errors
    try:
        shutil.rmtree(tmp)
    except OSError:
        pass
    print("GUI_LINK_FLOW_OK")


if __name__ == "__main__":
    main()
