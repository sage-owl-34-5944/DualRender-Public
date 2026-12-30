"""One-click, isolated two-node simulation from the role picker."""
import json
from pathlib import Path
from .storage import writable_path
import queue
import threading
import time
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from . import rehearsal

class RehearsalDialog(tk.Toplevel):

    def __init__(self, app):
        super().__init__(app)
        self.title('Local two-node simulation')
        self.transient(app)
        self.result = None
        self.updates = queue.Queue()
        self.running = False
        self.resizable(True, False)
        self.protocol('WM_DELETE_WINDOW', self.dismiss)
        self.bind('<Escape>', lambda _: self.dismiss())
        box = ttk.Frame(self, padding=(22, 18))
        box.pack(fill='both', expand=True)
        header = ttk.Frame(box)
        header.pack(fill='x')
        ttk.Label(header, text='Local two-node simulation', style='Title.TLabel').pack(side='left')
        self.count = tk.StringVar()
        ttk.Label(header, textvariable=self.count, foreground='#087263').pack(side='right')
        ttk.Label(box, text='Use only the in-house loop connection and temporary file. You do not open the model, start rendering or change the official queue.', foreground='#476576').pack(anchor='w', pady=(5, 10))
        self.progress = ttk.Progressbar(box, maximum=len(rehearsal.STEPS))
        self.progress.pack(fill='x', pady=(0, 10))
        grid = tk.Frame(box, bg='#ffffff', padx=12, pady=6)
        grid.pack(fill='x')
        grid.columnconfigure(2, weight=1)
        self.rows = {}
        for i, title in enumerate(rehearsal.STEPS):

            def label(value, col):
                widget = tk.Label(grid, text=value, anchor='w', justify='left', font=('Segoe UI', 10), fg='#183047', bg='white', padx=6, pady=10)
                widget.grid(row=i, column=col, sticky='w')
                return widget
            label(title, 1)
            self.rows[title] = (label('To be measured', 0), label('—', 2))
        grid.columnconfigure(0, minsize=70)
        grid.columnconfigure(2, minsize=460)
        self.note = tk.StringVar()
        ttk.Label(box, textvariable=self.note, foreground='#125a70').pack(anchor='w', pady=(12, 4))
        ttk.Label(box, text='Simulates the time-consuming logic of the distribution. The actual network line and router connection is verified by the worker Double-Radio connection.', foreground='#476576').pack(anchor='w')
        bar = ttk.Frame(box)
        bar.pack(fill='x', pady=(16, 0))
        self.export = ttk.Button(bar, text='Export simulation report', command=self.save)
        self.export.pack(side='left')
        self.close_button = ttk.Button(bar, text='Back to role selection', command=self.dismiss, style='Accent.TButton')
        self.close_button.pack(side='right')
        self.repeat = ttk.Button(bar, text='Rehearse', command=self.start)
        self.repeat.pack(side='right', padx=6)
        self.update_idletasks()
        width = min(self.winfo_screenwidth() - 28, max(820, self.winfo_reqwidth()))
        h = self.winfo_reqheight() + 24
        self.geometry(f'{width}x{h}+{max(0, (self.winfo_screenwidth() - width) // 2)}+{max(0, (self.winfo_screenheight() - h) // 2 - 18)}')
        self.grab_set()
        self.start()

    def dismiss(self):
        if not self.running:
            self.destroy()

    def save(self):
        if self.running or not self.result:
            return
        name = filedialog.asksaveasfilename(initialdir=self.master.host_root.get(), parent=self, title='Save single machine exercise reports', defaultextension='.json', filetypes=[('JSON', '*.json')], initialfile=time.strftime('simulation-%Y%m%d-%H%M%S.json'))
        if name:
            try:
                writable_path(name).write_text(json.dumps(self.result, ensure_ascii=False, indent=2), encoding='utf8')
                self.note.set('The report has been saved to the selected location.')
            except (OSError, ValueError) as exc:
                messagebox.showerror('Save failed', str(exc), parent=self)

    def start(self):
        if self.running:
            return
        self.running = True
        self.result = None
        for button in (self.repeat, self.export, self.close_button):
            button.state(['disabled'])
        self.note.set('is running, please wait for the temporary directory to be cleared.')
        self.progress['value'] = 0
        self.count.set(f'0 / {len(self.rows)}')
        for status, detail in self.rows.values():
            status.configure(text='To be measured', fg='#748795')
            detail.configure(text='—', wraplength=445)

        def work():
            try:
                result = rehearsal.run(self.updates.put)
            except Exception as exc:
                result = dict(passed=False, steps=[], error=type(exc).__name__)
            self.updates.put(result)
        threading.Thread(target=work, daemon=True).start()
        self.after(50, self.poll)

    def poll(self):
        while not self.updates.empty():
            event = self.updates.get_nowait()
            if 'passed' in event:
                self.result = event
                self.running = False
                for button in (self.repeat, self.export, self.close_button):
                    button.state(['!disabled'])
                if event['passed']:
                    self.note.set(f"It's all through. It's time. {event['seconds']:.2f} Seconds. Temporary assignments and pairs are cleared.")
                else:
                    self.note.set('The drill is not passed. You can export the report and rerun it after checking.')
                return
            status, detail = self.rows[event['title']]
            label, color = {'running': ('Ongoing', '#125a70'), 'passed': ('Passed', '#087263'), 'failed': ('Failed', '#aa3625')}[event['state']]
            status.configure(text=label, fg=color)
            detail.configure(text=event['detail'] or 'Checking...')
            if event['state'] == 'passed':
                self.progress['value'] += 1
                self.count.set(f"{int(self.progress['value'])} / {len(self.rows)}")
        self.after(50, self.poll)
