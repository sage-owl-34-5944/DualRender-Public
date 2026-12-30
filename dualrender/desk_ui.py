"""Host job list, paired link check, and hardware diagnostics."""
import json
import os
import time
import threading
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
from pathlib import Path
from .storage import writable_path
from . import diagnostics

def duration(value):
    if value is None:
        return '—'
    if value < 60:
        return f'{value:.1f} s'
    if value < 3600:
        return f'{value / 60:.1f} min'
    return f'{value / 3600:.1f} h'

class DeskUI:

    def init_desk(self):
        self._last_status = {}
        self._last_test = None
        self._gpu = {}
        self._hardware_pending = False
        self._read_after = time.monotonic() + 12
        self._jobs_window = None
        self._diagnostic_window = None

    def refresh_hardware(self):
        if self._hardware_pending:
            return
        self._hardware_pending = True
        self._read_after = time.monotonic() + 10
        driver = self.gpu_note.get()

        def probe():
            try:
                self.events.put(('hardware', diagnostics.hardware(driver)))
            except Exception:
                self.events.put(('hardware', {}))
        threading.Thread(target=probe, daemon=True).start()

    def desk_event(self, kind, value):
        if kind == 'hardware':
            self._hardware_pending = False
            self._gpu = value
            if self.worker:
                self.worker.hardware = value
            if self.c:
                self.c.hardware = value
        elif kind == 'transfer':
            self._last_test = value
            msg = self.test_text()
            self.report(msg)
            self.network_note.set(msg)
            if value.get('failed'):
                messagebox.showerror('Connection test failed', msg + '\nCheck the network and the cache disk and try it again.')
            else:
                messagebox.showinfo('Connection test passed', msg + '\nThe Joint Liaison Service uses only temporary documents and does not receive assignments.')
        elif kind == 'project_health':
            self.health_result(value)
        elif kind == 'frame_audit':
            self.audit_result(value)
        elif kind == 'history':
            if self._jobs_window and self._jobs_window.winfo_exists():
                selected = self.jobs_table.selection()
                self.jobs_table.delete(*self.jobs_table.get_children())
                for job, kind, title, spec, n, total, created in value:
                    stamp = time.strftime('%m-%d %H:%M', time.localtime(created)) if created else '—'
                    self.jobs_table.insert('', 'end', iid=job, values=(kind, title or job[:8], spec, f'{n} / {total}', stamp, job[:8]))
                if selected and self.jobs_table.exists(selected[0]):
                    self.jobs_table.selection_set(*[j for j in selected if self.jobs_table.exists(j)])
                    self.jobs_table.see(selected[0])

    def check_project(self):
        if self.busy:
            return
        from .maintenance import health
        file = getattr(self, '_preset_file', '')
        if not file or self.task_type.get() != 'Shot-based (film.py)':
            file = filedialog.askopenfilename(title='Select shot preset', filetypes=[('Shot preset', '*.json')])
        if not file:
            return
        host = self.c
        folder = self.host_root.get().strip()
        blender = self.blender.get().strip()
        self.report('Checking saved preset files ' + Path(file).name)
        output_root = self.output_root.get().strip()
        self.run_bg(lambda: self.events.put(('project_health', health(file, root=folder, co=host, blender=blender, output_root=output_root))))

    def health_result(self, data):
        from tkinter.scrolledtext import ScrolledText
        top = tk.Toplevel(self)
        top.transient(self)
        top.title('Project preflight')
        panel = ttk.Frame(top, padding=16)
        panel.pack(fill='both', expand=True)
        ttk.Label(panel, text='Project preflight · ' + ('No blockage found' if data['passed'] else 'It needs to be handled.'), style='Title.TLabel').pack(anchor='w')
        ttk.Label(panel, text='Check saved files  ' + data['preset'] + '    • Uncreated jobs or render them').pack(anchor='w', pady=8)
        text = ScrolledText(panel, width=84, height=16, wrap='word', relief='flat', font=('Segoe UI', 10), padx=14, pady=12)
        text.pack(fill='both', expand=True)
        for key, color in (('ok', '#087263'), ('warn', '#8c5a00'), ('error', '#aa3625'), ('info', '#476576')):
            text.tag_configure(key, foreground=color)
        labels = {'ok': 'Passed', 'warn': 'Notice', 'error': 'Error', 'info': 'Information'}
        for item in data['items']:
            state = item['state']
            text.insert('end', f"{labels[state]}   {item['name']}\n", state)
            text.insert('end', item['detail'] + '\n\n')
        text.configure(state='disabled')

        def save():
            name = filedialog.asksaveasfilename(initialdir=self.host_root.get(), parent=top, initialfile='project-audit.json', defaultextension='.json')
            if name:
                try:
                    writable_path(name).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf8')
                except (OSError, ValueError) as e:
                    messagebox.showerror('Save failed', str(e), parent=top)
        ttk.Button(panel, text='Export audit report', command=save).pack(anchor='e', pady=(10, 0))

    def audit_result(self, data):
        report = tk.Toplevel(self)
        report.title('Frame file check · ' + data['job'][:8])
        report.transient(self)
        body = ttk.Frame(report, padding=18)
        body.pack(fill='both', expand=True)
        ttk.Label(body, text=f"Available {data['usable_frames']} / {data['total']} Frame  ·   {data['usable_percent']}%", style='Title.TLabel').pack(anchor='w')
        ttk.Label(body, text='Checks files only, without modifying progress or rendering. The frame that is being written is reviewed after the suspension.').pack(anchor='w', pady=6)
        rows = ttk.Treeview(body, columns=('result', 'count', 'frames'), show='headings', height=8)
        for col, title, width in (('result', 'Check results', 180), ('count', 'Count', 70), ('frames', 'Frame (please export long list)', 366)):
            rows.heading(col, text=title)
            rows.column(col, width=width)
        for key, title in (('verified', 'Documentation and consistency of records'), ('recoverable', 'Recoverable, incomplete records.'), ('missing', 'Completed but missing files'), ('corrupt', 'PNG Damage or Carving Error'), ('conflict', 'Validation conflict'), ('pending', 'Not yet completed'), ('in_flight', 'Processing'), ('unreadable', 'Temporary file or not readable')):
            ids = data['ranges'].get(key, '')
            rows.insert('', 'end', values=(title, data['counts'][key], ids[:42] + ('…' if len(ids) > 42 else '')))
        rows.pack(fill='both', expand=True, pady=8)
        ttk.Label(body, text='Scratch material is abnormal.  ' + '、'.join(data['bad_assets']) if data['bad_assets'] else 'Check it out with the material.').pack(anchor='w')

        def save():
            name = filedialog.asksaveasfilename(initialdir=self.host_root.get(), parent=report, title='Save inspection report', initialfile='frame-check-' + data['job'] + '.json', defaultextension='.json')
            if name:
                try:
                    writable_path(name).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf8')
                except (OSError, ValueError) as exc:
                    messagebox.showerror('Export failed', str(exc), parent=report)
        from .maintenance import plan_from_audit, queue_repair
        plan = plan_from_audit(data)
        data['repair_plan'] = plan
        line = ttk.Frame(body)
        line.pack(fill='x', pady=(12, 0))
        ttk.Button(line, text='Export full report', command=save).pack(side='left')

        def confirm():
            if self.busy:
                return
            summary = '\n'.join((f"{label}  {plan['selection'][key][:160] or 'None'}" for label, key in (('Missing', 'missing'), ('Corrupt', 'corrupt'), ('Conflict', 'conflict'))))
            if not messagebox.askyesno('Review repair plan', f"Job {data['job'][:8]} · {plan['count']} frames\n\n{summary}\n\nLong frame lists are truncated. Export the full report if needed.\nRecheck and create an independent paused repair job. Original files remain unchanged. Add to queue?", parent=report, default='no'):
                return

            def execute():
                item = queue_repair(self.c, data['job'], plan['reference'])
                self.report(f"Fix the snapshot. {item['job'][:8]} Join the waiting line, all of you. {item['count']} Frame, not started.")
                self.events.put(('history', self.c.history()))
            report.destroy()
            self.run_bg(execute)
        button = ttk.Button(line, text=f"Preview repair plan · {plan['count']} frames", command=confirm)
        button.pack(side='right')
        if not plan['can_queue']:
            button.state(['disabled'])

    def test_text(self):
        if self._role == 'host':
            items = self._last_status.get('link_tests', [])
            return '\n'.join((t['node'] + '   ' + t['time'] + '\n' + diagnostics.link_summary(t) for t in items)) or "We haven't received the results of the sub-alternation."
        t = self._last_test
        if not t and self._last_status.get('link_test'):
            latest = self._last_status['link_test']
            return 'Host Recent Records   ' + latest['time'] + '   ' + diagnostics.link_summary(latest)
        if not t:
            return diagnostics.link_summary(None)
        return t.get('time', '') + '   ' + diagnostics.link_summary(t) + ('\nSynchronized to host' if t.get('synced') else '\nThe result is not synchronized. Please confirm that both ends have been upgraded to v1.3.5 and reconnected.')

    def test_connection(self):
        client = self.worker.client if self.worker_active() else self._paired_client
        if not client or client.url != self.url.get().strip().rstrip('/'):
            return messagebox.showinfo('Test connection', 'Make sure you pair or use "connected diagnosis" to confirm the manual pairing.')
        if self.busy:
            return
        self._last_test = None
        self.network_note.set('Linking . Testing connection interruptions, reconnection and double-directional file validation...')
        node = self.worker_node.get().strip()

        def execute():
            self.events.put(('transfer', diagnostics.submit_test(client, node)))
        self.run_bg(execute)

    def diagnose_text(self):
        s = self._last_status
        hw = self._gpu
        lines = ['This computer   ' + hw.get('gpu', 'Detecting') + '   :: Visibility ' + hw.get('vram', '—'), self.gpu_note.get(), self.machine_note.get(), self.test_text()]
        if self._role == 'worker' and s.get('link_tests'):
            lines.append('Last connection-test reports received by host')
            lines.extend((t['node'] + '   ' + t['time'] + '   ' + diagnostics.link_summary(t) for t in s['link_tests']))
        if self._role == 'worker' and s.get('host_hardware'):
            h = s['host_hardware']
            lines.append('Host   ' + h.get('gpu', '—') + '   :: Visibility ' + h.get('vram', '—'))
        lines.extend(['', 'Participated computers . VRAM: used/ total, not capable of reading only the total or not read'])
        for w in s.get('workers', []):
            h = w.get('hardware', {})
            lines.extend([f"\n{w['name']}    {('Online' if w['online'] else 'Offline · last sample')}   {h.get('gpu', '—')}    VRAM {h.get('vram', '—')}", 'Driver ' + h.get('driver', '—'), f"Completed {w['done']} frames · average {duration(w.get('avg_sec'))}/ Frames Batch ETA {duration(w.get('batch_eta'))}"])
        if not s.get('workers'):
            lines.append('You will not be able to participate in the proceedings until you click "Participate in rendering" to report on your nodal performance.')
        lines.extend(['', 'Projected balance of current project ' + duration(s.get('eta')) + '    Show when sample is insufficient or suspended —'])
        return '\n'.join(lines)

    def diagnostics_window(self):
        if self._diagnostic_window and self._diagnostic_window.winfo_exists():
            return self._diagnostic_window.lift()
        top = self._diagnostic_window = tk.Toplevel(self)
        top.title('Devices and diagnostics')
        top.geometry('830x490')
        top.transient(self)
        bar = ttk.Frame(top, padding=12)
        bar.pack(fill='x')
        ttk.Label(bar, text='Devices and diagnostics', style='Title.TLabel').pack(side='left')
        ttk.Button(bar, text='Export diagnostics', command=self.export_report).pack(side='right')
        ttk.Button(bar, text='View local log', command=self.view_log).pack(side='right')
        ttk.Button(bar, text='Refresh GPU', command=self.refresh_hardware).pack(side='right', padx=6)
        box = tk.Text(top, wrap='word', font=('Segoe UI', 10), padx=14, pady=12, relief='flat')
        sb = ttk.Scrollbar(top, orient='vertical', command=box.yview)
        sb.pack(side='right', fill='y')
        box.configure(yscrollcommand=sb.set)
        box.pack(fill='both', expand=True, padx=12, pady=(0, 12))

        def update():
            pos = box.yview()[0]
            box.configure(state='normal')
            box.delete('1.0', 'end')
            box.insert('end', self.diagnose_text())
            box.configure(state='disabled')
            box.yview_moveto(pos)
            self.after(2000, tick)

        def tick():
            if not self.closing and top.winfo_exists():
                update()
        update()

    def view_log(self):
        from tkinter.scrolledtext import ScrolledText
        top = tk.Toplevel(self)
        top.title('Last 300 lines of this machine log when it opens')
        top.transient(self)
        text = ScrolledText(top, wrap='word', width=96, height=25, padx=12, pady=8)
        text.pack(fill='both', expand=True)
        text.insert('end', self.log.get('end-301lines', 'end-1c'))
        text.see('end')
        text.configure(state='disabled')

    def export_report(self):
        filename = filedialog.asksaveasfilename(initialdir=self.host_root.get(), title='Keep diagnostic reports.', defaultextension='.json', initialfile=time.strftime('diagnostics-%Y%m%d-%H%M%S.json'), filetypes=[('JSON', '*.json')])
        if not filename:
            return
        try:
            data = diagnostics.report(self._role, self._gpu, self._last_status, self._last_test, self.machine_note.get())
            if self._role == 'worker':
                data['host_hardware'] = diagnostics.public_hardware(self._last_status.get('host_hardware'))
            writable_path(filename).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf8')
            self.report('A diagnostic report is kept. No pairing, address, path or command is included.')
            messagebox.showinfo('Exported', 'Saved to ' + filename)
        except (OSError, ValueError) as exc:
            messagebox.showerror('Save failed', str(exc))

    def show_queue(self):
        if not self.c:
            return messagebox.showinfo('Job list', 'Please start the host first.')
        if self._jobs_window and self._jobs_window.winfo_exists():
            self._jobs_window.lift()
            return self.load_history()
        top = self._jobs_window = tk.Toplevel(self)
        top.title('Queue and history')
        top.geometry(f'{min(980, self.winfo_screenwidth() - 50)}x490')
        top.transient(self)
        header = ttk.Frame(top, padding=12)
        header.pack(fill='x')
        ttk.Label(header, text='Queue and history', style='Title.TLabel').pack(side='left')
        ttk.Button(header, text='Start queue', command=self.begin_queue, style='Accent.TButton').pack(side='right', padx=5)
        ttk.Button(header, text='Pause dispatch', command=lambda: self.host_mode('paused')).pack(side='right')
        ttk.Button(header, text='Refresh list', command=self.load_history).pack(side='right', padx=5)
        ttk.Button(header, text='Undo edit', command=lambda: self.queue_batch('undo')).pack(side='right', padx=4)
        ttk.Label(top, text='Drag to reorder waiting jobs; Ctrl or Shift selects multiple jobs. Removed jobs stay in history. Start queue resumes the current job first.').pack(anchor='w', padx=15)
        body = ttk.Frame(top, padding=12)
        body.pack(fill='both', expand=True)
        cols = ('state', 'project', 'type', 'progress', 'time', 'id')
        tree = self.jobs_table = ttk.Treeview(body, columns=cols, show='headings')
        for col, label, width in zip(cols, ('Position', 'Project', 'Job settings', 'Record completed frame', 'Created', 'Job ID'), (75, 205, 235, 104, 112, 80)):
            tree.heading(col, text=label)
            tree.column(col, width=width, anchor='w')
        scroll = ttk.Scrollbar(body, orient='vertical', command=tree.yview)
        tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right', fill='y')
        tree.pack(fill='both', expand=True)
        self._drag_job = None
        tree.bind('<ButtonPress-1>', self.drag_begin, add='+')
        tree.bind('<ButtonRelease-1>', self.drag_end, add='+')
        foot = ttk.Frame(top, padding=12)
        foot.pack(fill='x')
        for title, cmd in [('Move up', 'up'), ('Move down', 'down'), ('Remove from queue', 'remove'), ('Queue historical job', 'add'), ('Restore selected (paused)', 'restore'), ('Verify frame files', 'audit'), ('Open output folder', 'open')]:
            ttk.Button(foot, text=title, command=lambda action=cmd: self.queue_action(action)).pack(side='left', padx=3)
        self.load_history()

    def load_history(self):
        if self.busy or not self._jobs_window or (not self._jobs_window.winfo_exists()):
            return
        self.run_bg(lambda: self.events.put(('history', self.c.history())))

    def drag_begin(self, event):
        self._drag_job = None
        if not self.busy and (not event.state & 5):
            row = self.jobs_table.identify_row(event.y)
            if row in self.c.order:
                self._drag_job = row

    def drag_end(self, event):
        start = self._drag_job
        self._drag_job = None
        target = self.jobs_table.identify_row(event.y)
        order = list(self.c.order)
        if start and start in order and (target in order) and (start != target):
            self.jobs_table.selection_set(start)
            self.queue_batch('move', [start], order.index(target) + 1)

    def queue_batch(self, action, jobs=(), position=0):
        if self.busy:
            return

        def execute():
            self.c.batch_edit(action, jobs, position)
            self.events.put(('history', self.c.history()))
        self.run_bg(execute)

    def queue_action(self, action):
        selection = self.jobs_table.selection()
        if not selection or self.busy:
            return
        if action == 'remove':
            if len(selection) > 1 and (not messagebox.askyesno('Remove selected', f'Remove Selected {len(selection)} A waiting mission? Can be withdrawn, snapshots retained and results retained.', default='no')):
                return
            return self.queue_batch('remove', selection)
        if len(selection) > 1:
            return messagebox.showinfo('Job list', 'Select only one operation and move out of more than one batch.')
        job = selection[0]
        if action == 'audit':
            from .control import operation

            def inspect():
                result = operation(self.c, 'audit', {'job': job}, self.report)
                self.events.put(('frame_audit', result))
            return self.run_bg(inspect)
        if action == 'open':
            try:
                from . import outputs
                os.startfile(str(outputs.frames(self.c.root, self.c._job_meta(job), check=True)))
            except (OSError, ValueError) as exc:
                messagebox.showerror('Open failed', str(exc))
            return
        if action == 'restore' and (not messagebox.askyesno('Restore job', 'Check completed frames and restore this snapshot? Suspended after resumption, no automatic distribution.')):
            return

        def execute():
            if action == 'restore':
                if self.c.queue_running:
                    raise ValueError('Please suspend the queue.')
                self.c.activate(job)
            else:
                self.c.edit_queue(job, action)
            self.events.put(('history', self.c.history()))
        self.run_bg(execute)

    def begin_queue(self):
        if self.busy or self.c.queue_running:
            return
        if not self.c.order and (not self.c.state or self.c.state['mode'] == 'complete'):
            return messagebox.showinfo('Job list', 'No tasks pending')
        if messagebox.askyesno('Start queue', f'Continue current project and distribute it sequentially {len(self.c.order)} A waiting mission?\nOnly the computer that has been involved will take over.', default='no'):
            self.run_bg(lambda: self.next_job(True))

    def next_job(self, start=False):
        self.c.advance_queue(start)
        self.events.put(('reload_history', None))
        self.report('Sending by queue' if self.c.queue_running else 'Queue completed')
