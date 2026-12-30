"""Exercise real stdio MCP tools and CLI against an isolated host. No render worker."""
import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from mcp import ClientSession, StdioServerParameters, stdio_client
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from dualrender import control, core, automation

async def main():
    programs = [str(Path(sys.argv[1]).resolve())] if len(sys.argv) > 1 else [sys.executable, str(ROOT / 'run_console.py')]
    with tempfile.TemporaryDirectory() as d:
        os.environ['LOCALAPPDATA'] = d
        env = dict(os.environ, PYTHONPATH='', TEMP=d, TMP=d)

        def cli(*args, code=0):
            proc = subprocess.run([*programs, *args], capture_output=True, timeout=45, env=env, creationflags=core.NO_WINDOW)
            assert proc.returncode == code, (proc.returncode, proc.stderr.decode('utf8', 'replace')[-1400:], proc.stdout[:180])
            return json.loads(proc.stdout)
        assert cli('hosts') == {'hosts': []}
        assert 'error' in cli('status', code=1)
        co = core.Coordinator(Path(d) / 'test')

        def add(label):
            return co.prepare(driver='command', template='DO_NOT_RUN', project=label, span='1-2', enqueue=True)
        j1 = add('One.')
        j2 = add('Two.')
        bridge = control.HostControl(co)
        try:
            assert cli('hosts')['hosts'][0]['host'] == bridge.identity
            assert cli('status')['order'] == [j1, j2]
            assert cli('move', j2, 'up')['order'] == [j2, j1]
            assert not cli('schedule', 'fixed')['smart']
            params = StdioServerParameters(command=programs[0], args=programs[1:] + ['mcp'], env=env)
            async with stdio_client(params) as (read, write):
                async with ClientSession(read, write) as session:
                    init = await session.initialize()
                    print('MCP initialize', init.server_info.name, init.server_info.version, init.protocol_version)
                    tools = await session.list_tools()
                    names = {item.name for item in tools.tools}
                    assert names == {'dualrender_' + fn.__name__ for fn in automation.TOOLS}
                    print('MCP tools', len(names))

                    async def call(tool, **args):
                        response = await session.call_tool('dualrender_' + tool, args)
                        assert not response.is_error, str(response.content)[:300]
                        value = response.structured_content
                        assert value is not None
                        assert all((x not in str(value) for x in (co.token, 'DO_NOT_RUN', str(co.root))))
                        return value
                    assert (await call('hosts'))['hosts'][0]['host'] == bridge.identity
                    assert len((await call('history'))['jobs']) == 2
                    assert (await call('move', job=j1, direction='up'))['order'] == [j1, j2]
                    assert (await call('schedule', mode='smart'))['smart']
                    assert (await call('status', host=bridge.identity))['mode'] == 'none'
                    assert (await call('report'))['task']['queued'] == 2
                    assert (await call('doctor'))['version'] == automation.VERSION
                    preset = Path(d) / 'Test.json'
                    preset.write_text(json.dumps(dict(format='DualRender/1', fields=dict(task_type='Command template', template='DO_NOT_RUN', span_cmd='1-4'))), 'utf8')
                    assert (await call('inspect_preset', path=str(preset)))['frames'] == 4
                    assert (await call('rehearse'))['passed']
                    assert co.order == [j1, j2] and (not co.state) and (not co.workers)
                    extra = await call('enqueue_preset', path=str(preset), project='MCP-test', position=2, output_root=str(Path(d) / 'Result document'))
                    folder = Path(extra['result_directory'])
                    assert folder.is_dir() and folder.parent.parent == Path(d) / 'Result document'
                    assert extra['mode'] == 'paused' and co.order == [j1, extra['job'], j2]
                    audit = await call('audit_frames', job=extra['job'])
                    assert audit['counts']['pending'] == 4 and (not audit['counts']['missing'])
                    plan = await call('repair_plan', job=extra['job'])
                    assert not plan['can_queue'] and plan['count'] == 0
                    batch = await call('batch_queue', edit='remove', jobs=[extra['job'], j2])
                    assert batch['order'] == [j1]
                    undo = await call('batch_queue', edit='undo')
                    assert undo['order'] == [j1, extra['job'], j2]
                    co.activate(j1)
                    assert (await call('pause'))['mode'] == 'paused'
                    assert not co.workers and co.status()['done'] == 0
                    print('ALL_TOOLS_OK')
        finally:
            bridge.close()
        assert cli('hosts') == {'hosts': []}
        print('CLI_MCP_OK')
if __name__ == '__main__':
    asyncio.run(main())
