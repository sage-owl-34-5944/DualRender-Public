"""Persistent ordered snapshots. Only an explicit UI action arms automatic dispatch."""
import copy
import re
import shutil
import threading


class JobQueue:
    def init_queue(self):
        from .core import read
        self._staging = threading.Lock()
        self._undo_orders=[]
        self.order_file = self.root / "queue.json"
        self.queue_running = False
        order = read(self.order_file) if self.order_file.exists() else []
        if not isinstance(order, list) or not all(self.valid_job(j) for j in order):
            raise ValueError("queue.json 格式错误，未修改队列或现有快照")
        current = self.state and self.state["job"]
        self.order = list(dict.fromkeys(j for j in order if j != current))
        if order != self.order:
            self._save_order(self.order)

    @staticmethod
    def valid_job(job):
        return isinstance(job, str) and re.fullmatch("[a-f0-9]{16}", job)

    def _save_order(self, order):
        from .core import atomic_json
        atomic_json(self.order_file, order)
        self.order = order

    def _stage_job(self, state, directory, position=0, automation=False):
        from .core import atomic_json
        with self.lock:
            if self.queue_running:
                raise ValueError("请先暂停队列再加入新的项目")
            if automation and (getattr(self,"control_closing",False) or (self.state and self.state["mode"]=="running")):
                raise ValueError("主机正在运行或关闭，未加入队列")
            if not 0<=position<=len(self.order)+1:
                raise ValueError("队列顺序已变化，请重新核对位置")
            order=list(self.order)
            order.insert(position-1 if position else len(order),state["job"])
            pending = copy.copy(self)
            pending.state = state
            atomic_json(directory / "archived-active.json", pending._snapshot_dict())
            self._save_order(order)
            self._undo_orders.clear()
            return state["job"]

    def edit_queue(self, job, action):
        with self.lock:
            if self.queue_running:
                raise ValueError("请先暂停队列再调整顺序")
            if not self.valid_job(job) or (self.state and job == self.state["job"]):
                raise ValueError("请选择等待中或历史任务")
            order = list(self.order)
            if action == "add":
                if job in order or self._job_meta(job)["job"] != job:
                    raise ValueError("任务已在队列或快照不匹配")
                order.append(job)
            else:
                if job not in order:
                    raise ValueError("请在等待列表选择任务")
                i = order.index(job)
                if action == "remove":
                    order.remove(job)
                elif action in ("up", "down"):
                    dest = max(0, min(len(order)-1, i + (-1 if action == "up" else 1)))
                    order.insert(dest, order.pop(i))
                else:
                    raise ValueError("操作无效")
            self._commit_edit(order)

    def _commit_edit(self,order):
        if order==self.order:
            return
        before=list(self.order)
        self._save_order(order)
        self._undo_orders=(self._undo_orders+[before])[-20:]

    def batch_edit(self,action,jobs=(),position=0):
        with self.lock:
            if self.queue_running:
                raise ValueError("请先暂停队列再编辑")
            if action=="undo":
                if not self._undo_orders:
                    raise ValueError("本次会话暂无可撤销的队列编辑")
                original=self._undo_orders[-1]
                if any(not (self.root/"jobs"/j/"archived-active.json").is_file() for j in original):
                    raise ValueError("快照已缺失，请先核对历史任务")
                self._save_order(list(original))
                self._undo_orders.pop()
            else:
                if not isinstance(jobs,(list,tuple)) or not jobs or not all(self.valid_job(j) and j in self.order for j in jobs) or len(set(jobs))!=len(jobs):
                    raise ValueError("只可选择等待中的任务，每项只能选一次")
                chosen=set(jobs)
                rest=[j for j in self.order if j not in chosen]
                if action=="move":
                    if type(position) is not int or not 1<=position<=len(rest)+1:
                        raise ValueError("目标位置超出可用范围")
                    rest[position-1:position-1]=[j for j in self.order if j in chosen]
                elif action!="remove":
                    raise ValueError("无效的批量操作")
                self._commit_edit(rest)
            return dict(order=list(self.order),undo_available=len(self._undo_orders))

    def history(self):
        from .core import Journal
        with self.lock:
            order = list(self.order)
            cur = self.state["job"] if self.state else ""
            active = self.status() if cur else {}
        jobs = [d.name for d in (self.root / "jobs").glob("*") if self.valid_job(d.name)
                and d.name != cur and d.name not in order and (d / "archived-active.json").is_file()]
        rows = []
        for job in ([cur] if cur else []) + order + jobs:
            try:
                meta = self._job_meta(job)
                if job == cur:
                    kind = "当前"
                    count = active["done"]
                else:
                    kind = f"等待 {order.index(job)+1}" if job in order else "历史"
                    done = set()
                    for e in Journal(self.root / "jobs" / job / "journal.ndjson").events():
                        if e.get("e") == "done":
                            done.add(e["fid"])
                        elif e.get("e") == "requeue":
                            done.difference_update(e.get("fids", []))
                    count = len(done)
                rows.append((job, kind, meta.get("project",""), meta["title"], count, len(meta["frames"]), meta.get("created",0)))
            except Exception:
                rows.append((job,"快照异常","","请检查任务目录",0,0,0))
        head = len(order) + int(bool(cur))
        return rows[:head] + sorted(rows[head:], key=lambda r:r[-1], reverse=True)

    def activate(self, job, *, automatic=False):
        """Verify assets and replay the journal before replacing the active snapshot."""
        from .core import atomic_json, read, sha, ALLOWED_ASSETS
        with self.lock:
            if not self.valid_job(job) or (self.state and self.state["mode"] != "complete"):
                raise ValueError("先暂停并归档当前未完成的任务，原有进度会保留")
            if automatic and (not self.queue_running or not self.order or self.order[0] != job):
                raise ValueError("队列已改变，请重新确认")
            directory = self.root / "jobs" / job
            candidate = copy.copy(self)
            candidate.snapshotfile = directory / "archived-active.json"
            if not candidate.snapshotfile.is_file() or read(candidate.snapshotfile).get("job") != job:
                raise ValueError("任务快照缺失或编号不符")
            candidate._load()
            for name, info in candidate.state["assets"].items():
                if name not in ALLOWED_ASSETS or sha(directory / "assets" / name) != info["sha"]:
                    raise ValueError("任务素材校验失败，已停止切换")
            candidate.reconcile()
            size = candidate.state.get("size")
            remaining = sum(f["status"] != "done" for f in candidate.state["frames"])
            per = (size[0]*size[1]*3.02 + 2048) if size else 8388608
            from . import outputs
            outputs.space(self.root,candidate.state.get("output_root"),0,remaining*per)
            self._archive_current_snapshot()
            atomic_json(self.snapshotfile, candidate._snapshot_dict())
            for field in ("state", "journal", "verified", "done_log", "_node_durs"):
                setattr(self, field, getattr(candidate, field))
            self.run_since = None
            self.active_seconds = 0.0
            self._undo_orders.clear()
            self.queue_running = automatic
            if job in self.order:
                try:
                    self._save_order([j for j in self.order if j != job])
                except Exception:
                    self.queue_running = False
                    self.order.remove(job)
                    raise

    def advance_queue(self, start=False):
        with self.lock:
            if start:
                self.queue_running = True
            if not self.queue_running:
                return
            try:
                while not self.state or self.state["mode"] == "complete":
                    if not self.order:
                        self.queue_running = False
                        return
                    self.activate(self.order[0], automatic=True)
                if self.state["mode"] == "paused":
                    self.mode("running")
            except Exception:
                self.queue_running = False
                raise
