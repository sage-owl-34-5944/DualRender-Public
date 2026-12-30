"""Folder picker, settings, presets, open-folder and FFmpeg arguments. No external tools run."""
import json
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dualrender import gui, core

def main():
    with tempfile.TemporaryDirectory() as temp, patch.object(gui, 'list_local_ips', return_value=[]), patch.object(gui.checks, 'display_drivers', return_value='fixture'), patch.object(gui.messagebox, 'showerror', side_effect=AssertionError):
        d = Path(temp)
        gui.DATA_DIR = d / 'settings'
        gui.SETTINGS = gui.DATA_DIR / 'settings.json'
        gui.LINK_STATE = gui.DATA_DIR / 'link.json'
        folder = d / 'School results'
        folder.mkdir()
        a = gui.App()
        a.withdraw()
        try:
            with patch.object(gui.filedialog, 'askdirectory', return_value=str(folder)) as dialog:
                a.choose_workspace()
                dialog.assert_called_once()
            results = folder / 'Results'
            assert all(((folder / k).is_dir() for k in ('Results', 'Cache', 'Task Records')))
            assert Path(a.worker_cache.get()) == folder / 'Cache'
            assert Path(a.host_root.get()) == folder / 'Task Records'
            assert a.output_entry.get() == str(results)
            config = core.read(gui.SETTINGS)
            assert config['workspace_root'] == str(folder)
            assert not set(config) & {'output_root', 'host_root', 'worker_cache'}
            a.destroy()
            a = gui.App()
            a.withdraw()
            assert a.workspace_root.get() == str(folder)
            a.choose_role(0)
            a.c = core.Coordinator(a.host_root.get())
            a._sync_output()
            assert a.c.default_output_root == str(results)
            preset = d / 'preset.json'
            with patch.object(gui.filedialog, 'asksaveasfilename', return_value=str(preset)):
                a.save_preset()
            doc = core.read(preset)
            assert 'output_root' not in doc['fields']
            doc['fields']['output_root'] = 'C:/test-do-not-create'
            core.atomic_json(preset, doc)
            with patch.object(gui.filedialog, 'askopenfilename', return_value=str(preset)):
                a.load_preset()
            assert a.output_entry.get() == str(results)
            with patch.object(gui.messagebox, 'showinfo') as blocked, patch.object(gui.filedialog, 'askdirectory') as dialog:
                a.choose_workspace()
                dialog.assert_not_called()
                blocked.assert_called_once()
            job = a.c.prepare(driver='command', template='unused', span='1')['job']
            expected = results / ('DualRender-' + job) / 'frames'
            with patch.object(gui.os, 'startfile') as open_folder:
                a.open_results()
                open_folder.assert_called_once_with(str(expected))
            a.c.state['mode'] = 'complete'
            a.ffmpeg.set(str(preset))
            with patch.object(a, 'run_bg', side_effect=lambda f: f()), patch.object(gui.subprocess, 'run') as run:
                a.encode()
                cmd = run.call_args_list[0].args[0]
                assert Path(cmd[cmd.index('-i') + 1]) == expected / '%06d.png'
                assert Path(cmd[-1]).parent == expected and cmd[-1].endswith('.mp4')
            assert not list(folder.rglob('*.mp4')) and (not list(folder.rglob('*.png')))
            print('GUI_OUTPUTS_OK folder, settings, reset, presets, open and mocked FFmpeg paths')
        finally:
            a.destroy()
if __name__ == '__main__':
    main()
