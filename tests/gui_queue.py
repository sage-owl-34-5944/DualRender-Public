"""Two queued snapshots and a manual restore with inert test files only."""
from pathlib import Path
import sys, tempfile, time
from unittest.mock import patch
from tkinter import simpledialog
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from dualrender import gui, core


def main():
    with tempfile.TemporaryDirectory() as d, patch.object(gui,"list_local_ips",return_value=[]), \
            patch.object(gui.messagebox,"askyesno",return_value=True), \
            patch.object(gui.messagebox,"showerror",side_effect=AssertionError), \
            patch.object(simpledialog,"askstring",side_effect=["Project A","Project B"]):
        gui.DATA_DIR = Path(d)/"settings"
        gui.SETTINGS = gui.DATA_DIR/"settings.json"
        gui.LINK_STATE = gui.DATA_DIR/"direct-link-backup.json"
        a = gui.App()
        a.withdraw()
        def settle():
            end=time.time()+8
            while a.busy and time.time()<end:
                a.update()
                time.sleep(.02)
            assert not a.busy
        try:
            a.choose_role(0)
            a.c=core.Coordinator(Path(d)/"host")
            a.task_type.set("命令模板")
            a.apply_task_type()
            a.blender.set("")
            a.model.set("")
            a.template.set("never execute")
            a.span_vars["command"].set("1-2")
            a.prepare(enqueue=True)
            settle()
            a.prepare(enqueue=True)
            settle()
            first, second=a.c.order
            a.show_queue()
            settle()
            assert a.jobs_table.get_children()==(first,second)
            from types import SimpleNamespace
            tree=a.jobs_table
            with patch.object(tree,"identify_row",side_effect=[second,first]):
                a.drag_begin(SimpleNamespace(y=41,state=0))
                a.drag_end(SimpleNamespace(y=24,state=0))
                settle()
            assert a.c.order==[second,first]
            tree.selection_set(first,second)
            a.queue_action("remove")
            settle()
            assert not a.c.order
            for expected_order in ([second,first],[first,second]):
                a.queue_batch("undo")
                settle()
                assert a.c.order==expected_order
            a.jobs_table.selection_set(second)
            before=set(a.winfo_children())
            a.queue_action("audit")
            settle()
            report=next(w for w in a.winfo_children() if w not in before and isinstance(w,gui.tk.Toplevel))
            assert "帧文件检查" in report.title()
            report.destroy()
            assert not a.worker and not a.c.state
            a.queue_action("up")
            settle()
            assert a.c.order==[second,first]
            a.queue_action("restore")
            settle()
            assert a.c.state["job"]==second and a.c.status()["mode"]=="paused"
            assert a.worker is None and not a.c.workers
            a.show_status(a.c.status())
            assert "等待 1" in a.status.get()
            a.archive_job()
            settle()
            assert not a.c.state
            a.load_history()
            settle()
            assert a.jobs_table.set(second,"state")=="历史"
            # Use synthetic uploaded bytes. No worker or external commands are started.
            import io, hashlib
            from PIL import Image
            data = io.BytesIO()
            Image.new("RGB",(4,4)).save(data,format="PNG")
            raw = data.getvalue()
            a.c.edit_queue(second,"add")
            a.begin_queue()
            settle()
            for expected in (first,second):
                assert a.c.state["job"]==expected and a.c.queue_running
                task=a.c.claim("dummy","dummy","")
                for fid,_ in task["frames"]:
                    a.c.upload("dummy",expected,task["lease"],fid,hashlib.sha256(raw).hexdigest(),raw,1)
                a.poll()
                settle()
            assert not a.c.queue_running and not a.c.order
            assert a.c.status()["mode"]=="complete" and not a.worker
            print("GUI_QUEUE_OK reorder, restore, history, two automatic handoffs with synthetic files")
        finally:
            a.destroy()


if __name__=="__main__":
    main()
