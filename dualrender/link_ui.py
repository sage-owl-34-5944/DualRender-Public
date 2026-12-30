"""Role selection and pairing UI. All network work runs outside Tk's event loop."""
import secrets
import socket
import threading
import time
import tkinter as tk
from tkinter import ttk, messagebox
from . import VERSION, lan, checks
from .core import Client

class LinkUI:

    def init_link_ui(self, stored):
        self._role = ''
        saved = stored.get('partner')
        self._saved_pair = saved if isinstance(saved, dict) and all((isinstance(saved.get(k), str) and saved.get(k) for k in ('id', 'secret', 'url'))) else {}
        self._paired_client = None
        self._known_hosts = []
        self._link_wait = False
        self._network_epoch = 0
        self._net_retry = 0
        self._auto_offer = True
        self._announce = None
        self._interfaces = []
        self.smart = tk.BooleanVar(value=stored.get('smart', True))
        self.network_note = tk.StringVar(value='Choose the worker role to find a host. Once paired, click Join rendering to claim jobs.')
        self.machine_note = tk.StringVar(value='Checking storage and Blender...')
        self.gpu_note = tk.StringVar(value='Reading GPU driver...')
        self.adapter_note = tk.StringVar(value='Checking network adapters...')

    def role_page(self):
        bg = '#eef3f7'
        self.entry_page = page = tk.Frame(self, bg=bg)
        page.place(x=0, y=0, relwidth=1, relheight=1)
        page.lift()
        center = tk.Frame(page, bg=bg)
        center.place(relx=0.5, rely=0.49, anchor='center')

        def text(parent, msg, size=11, color='#405367', weight='normal', **kw):
            return tk.Label(parent, text=msg, bg=parent['bg'], fg=color, font=('Segoe UI', size, weight), **kw)
        text(center, 'DUALRENDER    /    ' + VERSION, 11, '#007568', 'bold').pack(anchor='w')
        text(center, 'What will this computer do?', 27, '#132b41', 'bold').pack(anchor='w', pady=(6, 2))
        text(center, 'The host manages the project; workers assist with rendering. Choose one role per PC.').pack(anchor='w')
        cards = tk.Frame(center, bg=bg)
        cards.pack(fill='x', pady=23)
        for i, (title, desc, fill) in enumerate([('Host this project', 'Choose projects, assign jobs and collect render results', '#125a70'), ('Join as worker', 'Find the host, confirm pairing and render assigned frames', '#087263')]):
            card = tk.Frame(cards, bg='white', padx=25, pady=22, highlightthickness=1, highlightbackground='#dae4ec')
            card.grid(row=0, column=i, padx=(0, 10) if not i else (10, 0), sticky='nsew')
            icon = tk.Canvas(card, width=295, height=62, bg='white', highlightthickness=0)
            icon.pack(anchor='w')
            for x in [3, 65]:
                line = fill if (x == 3) == (i == 0) else '#afbecb'
                icon.create_rectangle(x, 9, x + 41, 37, outline=line, width=2)
                icon.create_rectangle(x + 5, 14, x + 36, 32, fill=line, outline='')
                icon.create_line(x + 20, 37, x + 20, 44, fill=line, width=2)
                icon.create_line(x + 10, 45, x + 30, 45, fill=line, width=2)
            icon.create_line(45, 23, 63, 23, width=2, dash=(3, 2), fill=fill)
            text(card, title, 19, '#142e42', 'bold').pack(anchor='w')
            text(card, desc, 10, wraplength=310, justify='left').pack(anchor='w', pady=(4, 20))
            tk.Button(card, text='Host controls' if not i else 'Find host', bg=fill, fg='white', activebackground='#143d53', activeforeground='white', font=('Segoe UI', 11, 'bold'), bd=0, pady=10, cursor='hand2', command=lambda n=i: self.open_wizard() if not n and hasattr(self,'open_wizard') else self.choose_role(n)).pack(fill='x')
        audit_bar = tk.Frame(center, bg=bg)
        audit_bar.pack(fill='x')
        text(audit_bar, 'Local checks /    ' + socket.gethostname(), 11, '#142e42', 'bold').pack(side='left')
        self.rehearsal_button = ttk.Button(audit_bar, text='Local two-node simulation (no rendering)', command=self.rehearse)
        self.rehearsal_button.pack(side='right')
        text(center, '', 10, textvariable=self.machine_note).pack(anchor='w', pady=(6, 0))
        storage_row = tk.Frame(center, bg=bg)
        storage_row.pack(fill='x', pady=(4, 2))
        ttk.Button(storage_row, text='Choose workspace', command=self.choose_workspace).pack(side='right')
        ttk.Button(storage_row, text='Open workspace', command=self.open_workspace).pack(side='right', padx=5)
        text(storage_row, 'Workspace   ', 10, '#142e42', 'bold').pack(side='left')
        text(storage_row, '', 10, textvariable=self.workspace_root, anchor='w', width=1).pack(side='left', fill='x', expand=True)
        text(center, 'The task record is automatically divided into "Temporary Cache" "Rendering Results". Change directories do not move old jobs.', 9).pack(anchor='w', pady=2)
        text(center, '', 10, textvariable=self.gpu_note, wraplength=690, justify='left').pack(anchor='w')
        text(center, '', 10, textvariable=self.adapter_note, wraplength=690, justify='left').pack(anchor='w')
        text(center, 'A direct connection to the web can be a "one-key web" at the back of the entry point. It is already connected directly to the same local area network.', 10).pack(anchor='w', pady=(12, 0))
        info = (self.host_root.get(), self.worker_cache.get(), self.blender.get() or self.worker_engine.get())

        def audit():
            self.events.put(('machine', checks.startup(*info)))
            self.events.put(('gpu', checks.display_drivers()))
        threading.Thread(target=audit, daemon=True).start()

    def rehearse(self):
        from .rehearsal_ui import RehearsalDialog
        if self._role or self.busy or self.starting or self.link_busy or self.worker_active() or self.server:
            return messagebox.showinfo('Local two-node simulation', 'At the end of the current operation, start the exercise on the role selection page.')
        dialog = getattr(self, '_rehearsal', None)
        if dialog and dialog.winfo_exists():
            return dialog.lift()
        self._rehearsal = RehearsalDialog(self)

    def choose_role(self, index):
        self.entry_page.place_forget()
        self._worker_down = False
        self._worker_fail = 0
        self.tree.delete(*self.tree.get_children())
        self.progress['value'] = 0
        self._last_status = {}
        self._last_test = None
        self._role = 'worker' if index else 'host'
        self._auto_offer = True
        self.tabs.select(index)
        self.display_mode(False)
        self.tabs.configure(height=(self.worker_panel if index else self.host_panel).winfo_reqheight())
        if index:
            self.status.set('Searching for the host, matching only to see progress.')
            self.find_hosts()
        else:
            self.status.set('Select the network adapter, click Start host and wait for workers.')

    def tab_changed(self, event=None):
        if not self._role or self.closing:
            return
        index = self.tabs.index('current')
        panel = self.worker_panel if index else self.host_panel
        self.tabs.configure(height=panel.winfo_reqheight())
        if (index == 1) != (self._role == 'worker'):
            if self._link_wait or self.worker_active() or self.server or self.starting:
                self.tabs.select(1 if self._role == 'worker' else 0)
                return
            self.choose_role(index)

    def role_home(self):
        if self.busy:
            return messagebox.showinfo('Choose role', 'Please wait for the current operation to be completed.')
        if self.server or self.starting or self.worker_active() or self._link_wait:
            return messagebox.showinfo('Choose role', 'The connection is still working. To switch roles, stop the work engine or restart the application after it is closed.')
        self._role = ''
        self._network_epoch += 1
        self._paired_client = None
        self.entry_page.place(x=0, y=0, relwidth=1, relheight=1)
        self.entry_page.lift()

    def worker_active(self):
        return bool(self.wthread and self.wthread.is_alive())

    def schedule_mode(self):
        if self.c:
            self.c.smart = self.smart.get()
        self.save_settings()
        self.report('Smart allocation is enabled, and batch is adjusted to the nearest time-consuming node' if self.smart.get() else 'Switched to a fixed batch, effective next collection')

    def network_panel(self, parent):
        line = ttk.Frame(parent)
        line.grid(row=0, column=0, columnspan=3, sticky='ew', pady=(0, 8))
        self.host_choices = ttk.Combobox(line, width=39, state='readonly')
        self.host_choices.pack(side='left', padx=(0, 7))
        self.host_choices.bind('<<ComboboxSelected>>', self.select_discovered)
        ttk.Button(line, text='Discover again', command=self.find_hosts).pack(side='left', padx=3)
        ttk.Button(line, text='Confirm pairing', command=self.request_pair, style='Accent.TButton').pack(side='left', padx=3)
        ttk.Button(line, text='Connection diagnostics', command=self.check_link).pack(side='left', padx=3)
        ttk.Button(line, text='Forget host', command=self.forget_partner).pack(side='left', padx=3)
        ttk.Label(parent, textvariable=self.network_note, foreground='#126554', wraplength=890, justify='left').grid(row=1, column=0, columnspan=3, sticky='w', pady=(3, 9))

    def announce_host(self, ip, port):
        c = self.c
        c.smart = self.smart.get()
        c.pairing.callback = lambda data: self.events.put(('pair_prompt', data))
        if ip == '127.0.0.1':
            self.report('The address of this test is available only for use by this machine.')
            return

        def start():
            try:
                service = lan.Announcement(ip, port, c.pairing.identity)
                if self.closing:
                    service.close()
                else:
                    self._announce = service
                    self.report('The host can already be found by the LAN sub-manufacturer and awaiting matchmaking.')
            except Exception as e:
                self.report('Automatically finds that the posting failed and you can manually fill in the host address.' + str(e))
        threading.Thread(target=start, daemon=True).start()

    def host_prompt(self, request):
        pairs, name, ip, code, digest = request
        allow = False
        try:
            if not self.closing and self.c and (self.c.pairing is pairs):
                allow = messagebox.askyesno('Host confirm pairing', f'Worker {name}（{ip}) To apply for pairing.\n\nCompare this code with the worker    {code}\n\nApprove only if the codes match and you recognize the worker.', parent=self)
            if pairs.resolve(digest, allow):
                self.report(f'{name}  ' + ('Matched, waiting for the second-hand participation.' if allow else 'Rejected pairing'))
            else:
                self.report('The match has expired, and the side-to-side is requested to try again.')
        except Exception as e:
            self.report('Save pair failed:' + str(e))

    def forget_all(self):
        if not self.c:
            return messagebox.showinfo('Paired devices', 'Please start the host first.')
        devices = list(self.c.pairing.devices.values())
        if not devices:
            return messagebox.showinfo('Paired devices', "We haven't passed the confirmation dialog pair yet.")
        if messagebox.askyesno('Paired devices', '\n'.join((f"{x['name']}   {x['ip']}" for x in devices)) + "\n\nYou'll lose your permission to clear all the windows above? You'll lose your permission to participate.", default='no'):
            self.c.pairing.forget_all()
            self.report('Cleared all confirmation dialog pairs')

    def forget_partner(self):
        if self.worker_active():
            return messagebox.showinfo('Forget host', 'Stop the machine and forget the host.')
        self._network_epoch += 1
        self._link_wait = False
        self._saved_pair = {}
        self._last_test = None
        self._last_status = {}
        self._paired_client = None
        self._auto_offer = False
        self._known_hosts = []
        self.host_choices.set('')
        self.host_choices.configure(values=[])
        self.key.set('')
        self.save_settings()
        self.network_note.set('Local pairing removed. The host can revoke access in Paired devices.')

    def net_job(self, label, fn, automatic=False):
        if self._link_wait or self.closing:
            return
        self._link_wait = True
        self._network_epoch += 1
        epoch = self._network_epoch
        if not automatic or not self._paired_client:
            self.network_note.set(label)

        def work():
            try:
                event, payload = fn()
            except Exception as e:
                event, payload = ('failed', lan.diagnose(e))
            self.events.put(('network', (epoch, event, payload, automatic)))
        threading.Thread(target=work, daemon=True).start()

    def find_hosts(self, automatic=False):
        if self.worker_active() or self.server or self._link_wait:
            return
        if not automatic:
            self._auto_offer = True
        ips = list(self._interfaces)
        saved = dict(self._saved_pair)
        try:
            direct = self.direct_url()
        except (TypeError, ValueError):
            direct = ''
            self.report('The end-end address in the direct-link backup is invalid and is found using the local area network.')

        def find():
            prior = ''
            if saved:
                try:
                    return ('connected', lan.connect_saved(saved, saved['url']))
                except Exception as e:
                    prior = lan.diagnose(e)
            peers, notes = lan.discover(ips, direct)
            if saved:
                for peer in peers:
                    if peer['id'] == saved.get('id'):
                        return ('connected', lan.connect_saved(saved, peer['url']))
            return ('hosts', (peers, [prior] + notes if prior else notes))
        self.net_job('Checking matching host and local area network services...', find, automatic)

    def select_discovered(self, event=None):
        idx = self.host_choices.current()
        if 0 <= idx < len(self._known_hosts):
            url = self._known_hosts[idx]['url']
            if self.url.get() != url:
                self.key.set('')
                self._paired_client = None
            self.url.set(url)
            self.network_note.set('Select ' + url + ', you can initiate double-calibration or manual input of pairs.')

    def request_pair(self):
        if self.worker_active() or self.server:
            return messagebox.showinfo('Double pair.', 'Please stop the current node and use another computer to match the host.')
        url = self.url.get().strip()
        self.net_job('Confirming peer identity...', lambda: ('offer', lan.identify(url)))

    def offer_pair(self, peer):
        key = 'dr2-' + secrets.token_hex(32)
        code = lan.pair_code(peer['id'], lan.fingerprint(key))
        self._auto_offer = False
        if not messagebox.askyesno("I'll confirm the match.", f"""Connection {peer['name']}  ·  {peer['url']} ？\n\nCurrent reconciliation number    {code}\n\nClick "Yes" to check with the host and confirm. Matching will not take up the task.""", parent=self):
            self.status.set('Matching cancelled.')
            self.network_note.set('Canceled. You can choose another host or pair later.')
            return
        self.net_job(f'Waiting for host confirmation    {code}    • Verify the six-digit code on the host.', lambda: ('paired', lan.pair_device(peer, key)))

    def network_result(self, data):
        epoch, kind, payload, auto = data
        if self.closing or epoch != self._network_epoch:
            return
        self._link_wait = False
        self._net_retry = time.monotonic() + 10
        if kind == 'failed':
            self.network_note.set(payload)
            self.status.set('If the connection is not complete, please check the above diagnostic tips.')
            if not auto:
                self.report(payload)
            if not self.worker_active():
                self._paired_client = None
            return
        if kind == 'hosts':
            peers, notes = payload
            self.status.set('Host found, please confirm match.' if peers else 'Not yet connected, waiting for the host to go online.')
            self._known_hosts = peers
            self._paired_client = None
            self.host_choices.configure(values=[f"{p['name']}  ·  {p['url'][7:]}" for p in peers])
            self.host_choices.set('')
            if not peers:
                self.network_note.set((notes[0] if notes else 'No host found. Please "start the host" at another computer point.') + ' It is also possible to fill in the "connected diagnosis" at the back of the host address.')
            elif len(peers) == 1 and (not self._saved_pair):
                self.host_choices.current(0)
                self.select_discovered()
                if self._auto_offer and (not self.link_busy):
                    self.offer_pair(peers[0])
            else:
                self.network_note.set(f'Found {len(peers)} host, select a match after the list.')
        elif kind == 'offer':
            self.offer_pair(payload)
        elif kind in ('connected', 'paired', 'manual', 'participate'):
            info, client, st = payload
            if self._paired_client and self._paired_client.url != client.url:
                self._last_test = None
            if kind in ('connected', 'paired'):
                if kind == 'paired':
                    try:
                        self._saved_pair = {'id': info['id'], 'name': info['name'], 'url': client.url, 'secret': lan.protect(client.key)}
                    except Exception:
                        self._saved_pair = {}
                        self.report('System proof storage is not available and this match is valid only for the current session.')
                elif self._saved_pair:
                    self._saved_pair['url'] = client.url
                self.key.set('')
                self.url.set(client.url)
                self._paired_client = client
                self.save_settings()
            elif kind == 'manual':
                self._paired_client = client
            if kind == 'connected':
                self._known_hosts = [info]
                self.host_choices.configure(values=[f"{info['name']}  ·  {client.url[7:]}"])
                self.host_choices.current(0)
            self._paired_client = client
            self._on_worker_status(st)
            self.network_note.set(f"Connected  {info['name']}  ·  {client.url}  ·  " + ('Joined rendering' if self.worker_active() or kind == 'participate' else 'View only · Click Join rendering to claim work.'))
            self._net_retry = time.monotonic() + 5
            if kind == 'participate':
                self.start_worker(client, self.worker_engine.get().strip())

    def check_link(self, join=False):
        url = self.url.get().strip().rstrip('/')
        code = self.key.get().strip()
        paired = self._paired_client
        saved = dict(self._saved_pair)
        if not url:
            return self.network_note.set('Please select the host or address first.')

        def check():
            if code:
                client = Client(url, code)
                status = client.json('/api/status', timeout=4)
                return ('participate' if join else 'manual', ({'name': 'Manual pairing'}, client, status))
            if saved and saved.get('url') == url:
                return ('participate' if join else 'connected', lan.connect_saved(saved, url))
            if paired and paired.url == url:
                return ('participate' if join else 'manual', ({'name': 'Paired host'}, paired, paired.json('/api/status', timeout=3)))
            info = lan.identify(url)
            raise ValueError(f"{info['name']} v{info['version']} Do you want to double-check pairs or enter pairs manually?")
        self.net_job('Checking address, host service and matching state...', check)

    def idle_connection(self):
        if self._role != 'worker' or self.link_busy or self._link_wait or self.worker_active() or self.server or self.busy or (time.monotonic() < self._net_retry):
            return
        if self._paired_client and self._paired_client.url == self.url.get().strip().rstrip('/'):
            return
        if self._saved_pair and (not self.key.get().strip()) and (self.url.get().rstrip('/') == self._saved_pair.get('url')):
            self.find_hosts(automatic=True)
        elif not self._known_hosts and self._auto_offer and (not self.key.get().strip()) and (not self._paired_client):
            self.find_hosts(automatic=True)
