"""Role-specific quick actions. All operations reuse the desktop controllers."""
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from pathlib import Path
from . import diagnostics
HELP = {'Keep Blender running': 'Reuse the loaded scene and Cycles cache across compatible batches. Takes effect on the next batch. Pausing or stopping releases the process. Unsupported scripts use the ordinary batch mode.', 'Choose workspace': 'Select one writable non-C drive folder. Cache, Results and Task Records are created automatically. Selecting a new workspace never moves old jobs.', 'Open workspace': 'Open the local workspace. Temporary files are cleaned automatically; results and job records remain.', 'Host controls': 'Choose this role on the computer that stores the model, manages jobs and receives final frames.', 'Find host': 'Choose this role on a computer that assists with rendering. Pairing initially enables view-only access.', 'Start host': 'Start listening on the selected private IP and port. This does not create or start a rendering job.', 'Copy pairing details': 'Copy the host address and pairing code for manual entry on a worker.', 'Paired devices': 'Review authorized workers. Clearing pairing revokes access after confirmation.', 'Set up direct link': 'Only needed for a new direct Ethernet link. Configure the host first, then the worker. Administrator confirmation is required. Skip on an existing LAN.', 'Restore network': 'Restore the original adapter configuration. This may disconnect a direct Ethernet link.', 'Back to role selection': 'Return to the role selection page. Close and reopen the program if the host is running.', 'Devices and diagnostics': 'Review GPU, VRAM, connected nodes, link tests and errors. Export diagnostic reports if needed.', 'Advanced tools': 'Show networking, engine, quality, frame range, queue, repair, video assembly and logs.', 'Simple view': 'Hide advanced options while retaining role, connection and job settings.', 'Button help': 'Search descriptions of buttons. Hover over a button for help; press F1 to open this list.', 'Load preset': 'Load project paths and rendering options from a JSON preset. Does not create or start a job.', 'Save preset': 'Save the current settings as JSON. Does not copy models or frames.', 'Project preflight': 'Read-only check of the selected camera preset, model, textures, shots and disk capacity.', 'Select model': 'Choose a Blender animation file; the scene settings define the frame range. Use Load preset for shot-based projects.', 'Adaptive batching': 'Automatically adjust frames per batch using recent node performance. Disable to use the fixed batch size.', 'Preflight': 'Read-only check of model, dependencies and storage. Does not create a job or render.', 'Create snapshot (paused)': 'Validate and copy the model and required scripts. The source files remain unchanged; the prepared job is paused.', 'Validate and prepare': 'Create a separate immutable snapshot of model, scripts and settings. The job remains paused until you start it.', 'Render on host': 'Allow this host PC to claim frames as a worker as well. If a job is running, it joins immediately.', 'Start / Resume': 'Dispatch pending frames after confirmation. Only participating computers claim work.', 'Pause dispatch': 'Stop assigning new frames and switching queued jobs. In-flight work finishes normally.', 'Retry failed frames': 'Reset retry limits after fixing errors. A running job can reassign those frames.', 'Add to queue': 'Save a separate paused snapshot and add it to the waiting queue. Does not start rendering.', 'Queue and history': 'Manage waiting jobs, restore snapshots, verify failed or missing frames and prepare repairs.', 'Re-render frames...': 'Select frames to render again. Confirm to back up the existing frames and return them to the pending queue.', 'Render new version...': 'Create a new paused job from an existing snapshot using different quality settings or frame range.', 'Job details / camera path': 'Inspect job settings, output location, shot progress and camera path.', 'Failed frame details': 'Review failed frames and causes; retry separately or together.', 'Archive current job': 'Move a paused or completed job into history without deleting its frames.', 'Package portable Blender': 'Package the host Blender runtime so workers without a matching executable can download it as needed.', 'Open output folder': 'Open the directory containing the current job frames or video.', 'Assemble complete frame sequence': 'Use FFmpeg to assemble a complete, consecutive frame sequence. Sparse previews or missing frames cannot be assembled.', 'Discover again': 'Search for available hosts on the LAN.', 'Confirm pairing': 'Confirm that both computers display the same six-digit code. Pairing grants view-only access until you join rendering.', 'Connection diagnostics': 'Check host address, port and authorization without claiming jobs.', 'Forget host': 'Remove saved pairing details on this computer. A new pairing will be required.', 'Paste pairing details': 'Fill the host address and pairing code copied from the host.', 'Test connection': 'Test transfer in both directions, reconnect and verify checksums using temporary files. No rendering.', 'Join rendering': 'Claim host assignments when rendering is active. The worker uploads each frame and removes its temporary copy after host confirmation.', 'Stop after current frame': 'Stop claiming additional frames on this computer without pausing other workers.', 'Export diagnostics': 'Save hardware, progress and connection measurements; excludes pairing codes, raw logs and project paths.', 'View local log': 'Open the recent operation and error log for this computer.', 'Refresh GPU': 'Refresh GPU, VRAM and driver information.', 'Start queue': 'Resume the current job and automatically run queued jobs in order after it completes.', 'Refresh list': 'Reload the current queue and history.', 'Undo edit': 'Undo the most recent queue ordering or removal within this session.', 'Move up': 'Move the selected waiting job up one position.', 'Move down': 'Move the selected waiting job down one position.', 'Remove from queue': 'Remove selected waiting jobs while retaining snapshots and frames.', 'Queue historical job': 'Add the selected historical job back to the waiting queue.', 'Restore selected (paused)': 'Verify completed frames and restore the historical job in a paused state.', 'Verify frame files': 'Check completed frames for correct size, format and checksums; list any missing or corrupt files.', 'Export audit report': 'Save the project audit including model version, dependencies and available disk capacity.', 'Export full report': 'Save all verification details as JSON.', 'Preview repair plan': 'Review missing or corrupt frames and create a separate repair job only after confirmation.', 'Retry selected frames': 'Allow workers to claim the selected failed frames again.', 'Retry all': 'Allow workers to claim all failed frames again.', 'Start re-render': 'Back up the existing frames and return them to the pending queue; you must start rendering manually.', 'Local two-node simulation (no rendering)': 'Simulate two nodes locally with temporary test files. Does not connect a real worker or claim production tasks.', 'Rehearse': 'Repeat the local simulation without rendering.', 'Export simulation report': 'Save the simulation results locally.', 'Close': 'Close this window.', 'Cancel': 'Cancel the action and return.', 'Browse': 'Choose the file or directory for this field.'}

class GuidedUI:

    def init_guided(self, heading, linkbar, statusbar):
        self.advanced = False
        self._preset_file = ''
        self._linkbar, self._statusbar = (linkbar, statusbar)
        self._tip = self._tip_timer = None
        self.bind_all('<F1>', lambda e: self.button_help(), add='+')
        for cls in ('TButton', 'TCheckbutton', 'Button'):
            for seq in ('<Enter>', '<FocusIn>'):
                self.bind_class(cls, seq, self._hint_enter, add='+')
            for seq in ('<Leave>', '<FocusOut>', '<ButtonPress-1>', '<Unmap>'):
                self.bind_class(cls, seq, self._hint_off, add='+')
        self.more = ttk.Button(heading, text='Advanced tools', command=lambda: self.display_mode(not self.advanced))
        self.more.pack(side='right', padx=6)
        ttk.Button(heading, text='Button help', command=self.button_help).pack(side='right')
        self.diag = ttk.Button(heading, text='Devices and diagnostics', command=self.diagnostics_window)
        self.diag.pack(side='right', padx=6)
        self.guide = tk.Frame(self, bg='#eef3f7')
        head = tk.Frame(self.guide, bg='#15394e', padx=17, pady=10)
        head.pack(fill='x')
        self.lead = tk.Label(head, bg='#15394e', fg='white', font=('Segoe UI', 13, 'bold'), anchor='w')
        self.lead.pack(side='left')
        self.badge = tk.Label(head, bg='#15394e', fg='#9ce8d3', font=('Segoe UI', 10, 'bold'))
        self.badge.pack(side='right')
        self.pages = {}
        self.notes = {}
        self.buttons = {}
        for role in ('host', 'worker'):
            self.pages[role] = tk.Frame(self.guide, bg='#dce5ed')

        def row(role, num, key, title, actions):
            area = tk.Frame(self.pages[role], bg='white', padx=16, pady=10)
            area.pack(fill='x', pady=(0, 1))
            tk.Label(area, text=f'0{num}', font=('Segoe UI', 12, 'bold'), fg='#087263', bg='white').pack(side='left', padx=(0, 14))
            c = tk.Frame(area, bg='white')
            c.pack(side='left', fill='x', expand=True)
            tk.Label(c, text=title, font=('Segoe UI', 11, 'bold'), bg='white', fg='#14354b').pack(anchor='w')
            self.notes[key] = tk.Label(c, text='', font=('Segoe UI', 9), bg='white', fg='#476176', anchor='w', width=1)
            self.notes[key].pack(fill='x')
            for label, command in reversed(actions):
                b = ttk.Button(area, text=label, command=command, cursor='hand2')
                b.pack(side='right', padx=(7, 0))
                self.buttons[role, label] = b
            return area
        row('host', 1, 'net', 'Connect two computers', [('Set up direct link', self.setup_network), ('Start host', self.host_start)])
        row('host', 2, 'model', 'Select project', [('Select model', self.pick_blend), ('Load preset', self.load_preset)])
        row('host', 3, 'output', 'Validate and prepare job', [('Open workspace', self.open_workspace), ('Validate and prepare', self.prepare)])
        row('host', 4, 'run', 'Participation and rendering', [('Render on host', self.local_worker), ('Start / Resume', lambda: self.host_mode('running')), ('Pause dispatch', lambda: self.host_mode('paused'))])
        first = row('worker', 1, 'connect', 'Connect Host', [('Set up direct link', self.setup_network), ('Discover again', self.find_hosts), ('Confirm pairing', self.request_pair)])
        self.quick_hosts = ttk.Combobox(first, width=25, state='readonly')
        self.quick_hosts.bind('<<ComboboxSelected>>', self.choose_quick_host)
        row('worker', 2, 'check', 'Test Connection', [('Test connection', self.test_connection)])
        row('worker', 3, 'join', 'Is this computer on the job?', [('Join rendering', self.remote_worker), ('Stop after current frame', self.stop_worker)])
        self.sync_line = tk.Label(self.guide, bg='#dbedea', fg='#125a54', font=('Segoe UI', 9), anchor='w', padx=12, pady=7)
        self.sync_line.pack(fill='x', pady=(6, 0))
        self.quick_tail = ttk.Frame(self.guide)
        for title, cmd in [('Open output folder', self.open_results), ('Queue and history', self.show_queue)]:
            b = ttk.Button(self.quick_tail, text=title, command=cmd)
            b.pack(side='right', padx=(5, 0))
            self.buttons['host', title] = b
        ttk.Label(self.quick_tail, text='Stay on the button to see instructions / F1 to see all', foreground='#476176').pack(side='left')
        self._host_names = ()

    def display_mode(self, advanced):
        self.advanced = advanced
        self.header_role.configure(text='Host' if self._role == 'host' else 'Worker')
        self.more.configure(text='Simple view' if advanced else 'Advanced tools')
        for w in (self.guide, self.tabs, self._linkbar, self.log, self.diag, *self.pages.values(), self.quick_tail):
            w.pack_forget()
        if advanced:
            self._linkbar.pack(before=self._statusbar, fill='x', padx=18, pady=(6, 0))
            self.tabs.pack(before=self._statusbar, fill='x', padx=18, pady=8)
            self.log.pack(fill='both', expand=True, padx=18, pady=(0, 10))
        else:
            self.diag.pack(side='right', padx=6)
            self.guide.pack(before=self._statusbar, fill='x', padx=18, pady=(10, 4))
            self.pages[self._role].pack(before=self.sync_line, fill='x')
            if self._role == 'host':
                self.quick_tail.pack(fill='x', pady=(5, 0))
            self.refresh_guide()

    def choose_quick_host(self, event):
        self.host_choices.current(self.quick_hosts.current())
        self.select_discovered()

    def pick_blend(self):
        file = filedialog.askopenfilename(title='Select a Blender project with a camera', filetypes=[('Blender project', '*.blend')])
        if file:
            self.task_type.set('Frame rendering')
            self.model.set(file)
            self.span_vars['frames'].set('')
            self.samples.set('')
            self.res_pct.set('')
            self._preset_file = ''
            self.preset_note.set('Normal model · Use scene setting')
            self.apply_task_type()
            self.refresh_guide()

    def refresh_guide(self):
        if not self._role or self.advanced or self.closing:
            return
        s = self._last_status
        active = self.worker_active()
        busy = self.busy or self.starting or self.link_busy
        role = self._role

        def note(key, text):
            if self.notes[key].cget('text') != text:
                self.notes[key].configure(text=text)

        def action(label, enabled=True, highlight=False):
            b = self.buttons[role, label]
            style = 'Accent.TButton' if enabled and highlight else 'TButton'
            if str(b.cget('style')) != style:
                b.configure(style=style)
            if b.instate(['disabled']) == bool(enabled):
                b.state(['!disabled' if enabled else 'disabled'])
        mode = s.get('mode', 'none')
        run = mode == 'running'
        t = s.get('link_test')
        if role == 'host':
            ready = bool(self.c)
            ip = self.host_ip.get().strip()
            allowed = not busy and (mode in ('none', 'complete') and (not s.get('queue_running')))
            command = self.task_type.get() == 'Command template'
            source = bool(self.template.get().strip() if command else self.model.get().strip())
            nodes = [w for w in s.get('workers', []) if w['online'] and w.get('node') not in s.get('viewers', [])]
            canstart = mode == 'paused' and bool(nodes) and (not busy)
            net = 'Host started    ' + self._host_url + '    • I can connect with "I\'m the co-pilot" on the side.' if ready else ip + '    • The same router is activated directly and the line line is used for the first time in front of the front network'
            if ready and '127.0.0.1' in self._host_url:
                net = 'This is the current test. Please restart the application and select the physical net card in " More Tools " when the double machine is in use.'
            if '127.0.0.1' in ip and (not ready):
                net = 'The current address is only available here.'
            note('net', net)
            path = Path(self.model.get()).name
            quality = {'preview': 'One frame per shot', 'draft': 'Draft animation', 'final': 'Final quality'}.get(self.profile.get(), '')
            if self.task_type.get().startswith('Shot'):
                span = self.span_vars['shot'].get().strip()
                label = 'Selected frames' if span else 'All'
                if span and all((v.strip().isdigit() for v in span.split(','))):
                    label = f"Check. {len(set(span.split(',')))} frames"
                path = path + '   ·   ' + quality + '   ·   ' + label
            elif self.span_vars['frames'].get().strip():
                path += '   • Selected frames'
            if command:
                path = 'Command template · Review command in Advanced tools'
            note('model', ('Next job    ' if mode in ('running', 'paused') else '') + path if source else 'Use Load preset for shot-based projects or Select model for standard animations.')
            folder = self.output_root.get().strip() or str(Path(self.host_root.get()) / 'jobs')
            note('output', 'Output folder:    ' + (folder if len(folder) < 47 else '…' + folder[-46:]) + '    • Prepared jobs remain paused')
            note('run', ("This computer joined" if active else 'The host can also render frames.') + '    ·    ' + ('The current frame finishes before pausing.' if run else 'Only participating computers claim frames after confirmation.'))
            action('Start host', not ready and (not busy), True)
            action('Set up direct link', not ready and (not busy) and (not self.btn_setup_net.instate(['disabled'])))
            action('Load preset', allowed, ready and (not source))
            action('Select model', allowed)
            action('Open workspace', True)
            action('Validate and prepare', ready and allowed and source, True)
            action('Render on host', ready and (not busy) and (not active), mode == 'paused' and (not nodes))
            action('Start / Resume', canstart, True)
            if mode == 'paused' and s.get('failed') and (not s.get('pending')):
                note('run', 'Failed frames remain. Open Advanced tools to review and retry.')
            action('Pause dispatch', run or bool(s.get('queue_running')), True)
            action('Open output folder', ready and bool(s.get('job')))
            action('Queue and history', ready and (not busy))
            title = 'Starting host...' if self.starting else 'Start the host and wait for workers to connect.' if not ready else "Dispatching render jobs" if run else "Processing. Please wait..." if busy else 'Job paused. Confirm to resume.' if canstart else 'Join rendering on at least one computer.' if mode == 'paused' else 'Job complete. View results or prepare the next job.' if mode == 'complete' else 'Review the project, then click Validate and prepare.' if source else 'Select a project to render'
            badge = f"{len(nodes)} workers joined ·    {len(s.get('viewers', []))} viewers" if ready else 'Not started'
        else:
            paired = bool(active or (self._paired_client and self._paired_client.url == self.url.get().strip().rstrip('/')))
            free = not busy and (not self._link_wait)
            names = tuple(self.host_choices.cget('values'))
            if len(names) > 1 and (not paired):
                if names != self._host_names:
                    self.quick_hosts.configure(values=names)
                    self._host_names = names
                if not self.quick_hosts.winfo_manager():
                    self.quick_hosts.pack(side='right')
            else:
                self.quick_hosts.pack_forget()
            action('Confirm pairing', free and (not paired), True)
            action('Discover again', free and (not active))
            action('Set up direct link', free and (not paired) and (not self.btn_setup_net.instate(['disabled'])))
            action('Test connection', paired and free, not self._last_test and (not t))
            action('Join rendering', paired and free and (not active), bool(self._last_test or t))
            action('Stop after current frame', active)
            text = self.network_note.get()
            if paired and (not self._worker_down):
                text = 'Connected   ' + self.url.get() + '    ·    ' + ('Joined' if active else 'View only')
            note('connect', text.splitlines()[0] if text else 'Start the host on another computer.')
            note('check', 'Transfer and reconnection test uses temporary files only; results sync to the host. No rendering.')
            note('join', 'Upload each frame; delete the local temporary copy after host confirmation. Temporary workspace is cleaned when the job ends.' if active else 'Joining allows this worker to claim frames when the host starts the job. Final frames stay on the host; local storage is temporary.')
            title = 'Connection interrupted, retrying' if self._worker_down else 'Checking, please wait...' if busy else 'Joined rendering; waiting for or executing host assignments' if active else 'Connected. Test the link, then join rendering.' if paired else 'Discovering hosts...' if self._link_wait else 'Waiting for the host. Verify the six-digit pairing code.'
            badge = 'Joined' if active else 'View only' if paired else 'Awaiting pairing'
            if self._last_test and (not self._last_test.get('synced') or not t):
                t = self._last_test
        if self.lead.cget('text') != title:
            self.lead.configure(text=title)
        if self.badge.cget('text') != badge:
            self.badge.configure(text=badge)
        summary = t.get('node', 'This computer') + '   ' + t.get('time', '') + '    ' + diagnostics.link_summary(t) + ('   • Not synced' if t.get('synced') is False else '') if t else 'Connection test · Run Test connection on the worker to view results on both PCs.'
        if self.sync_line.cget('text') != summary:
            self.sync_line.configure(text=summary)

    def _hint_off(self, event=None):
        if self._tip_timer:
            self.after_cancel(self._tip_timer)
            self._tip_timer = None
        if self._tip:
            if self._tip.winfo_exists():
                self._tip.destroy()
            self._tip = None

    def _hint_enter(self, event):
        self._hint_off()
        widget = event.widget
        label = str(widget.cget('text')).strip()
        if label.startswith('Preview repair plan'):
            label = 'Preview repair plan'
        msg = getattr(widget, 'help_text', HELP.get(label))
        if not msg:
            return

        def show():
            self._tip_timer = None
            if not widget.winfo_exists() or not widget.winfo_viewable():
                return
            top = self._tip = tk.Toplevel(widget)
            top.overrideredirect(True)
            top.attributes('-topmost', True)
            tk.Label(top, text=msg, justify='left', wraplength=300, padx=12, pady=8, bg='#14354b', fg='white', font=('Segoe UI', 10)).pack()
            top.update_idletasks()
            if not top.winfo_exists():
                return
            x = max(0, min(widget.winfo_rootx(), self.winfo_screenwidth() - top.winfo_reqwidth() - 8))
            y = widget.winfo_rooty() + widget.winfo_height() + 4
            if y + top.winfo_reqheight() > self.winfo_screenheight() - 42:
                y = widget.winfo_rooty() - top.winfo_reqheight() - 4
            top.geometry(f'+{x}+{max(0, y)}')
        self._tip_timer = self.after(450, show)

    def button_help(self):
        top = tk.Toplevel(self)
        top.title('Button help')
        top.geometry('770x560')
        query = tk.StringVar(master=top)
        ttk.Label(top, text='Find a button or feature', font=('Segoe UI', 13, 'bold')).pack(anchor='w', padx=18, pady=10)
        search = ttk.Entry(top, textvariable=query)
        search.pack(fill='x', padx=18, pady=(0, 10))
        search.focus_set()
        box = tk.Text(top, wrap='word', font=('Segoe UI', 10), bg='white', fg='#354f65', bd=0, padx=16, pady=10)
        bar = ttk.Scrollbar(top, command=box.yview)
        bar.pack(side='right', fill='y', padx=(0, 14))
        box.configure(yscrollcommand=bar.set)
        box.pack(fill='both', expand=True, padx=(18, 0), pady=(0, 12))
        box.tag_configure('name', foreground='#087263', font=('Segoe UI', 11, 'bold'), spacing1=8)

        def find(*args):
            box.configure(state='normal')
            box.delete('1.0', 'end')
            key = query.get().strip().lower()
            for name, msg in HELP.items():
                if key in (name + msg).lower():
                    box.insert('end', name + '\n', 'name')
                    box.insert('end', msg + '\n')
            if not box.get('1.0', 'end').strip():
                box.insert('end', 'No relevant buttons were found, and try "show" or "results."')
            box.configure(state='disabled')
        query.trace_add('write', find)
        find()
        top.bind('<Escape>', lambda e: top.destroy())
