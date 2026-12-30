"""Build one Windows and one public source archive. Run from any directory."""
import argparse
import hashlib
import importlib.metadata as metadata
from pathlib import Path
import runpy
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
INFO = runpy.run_path(str(ROOT/'dualrender'/'__init__.py'))
LANG = 'English' if INFO['APP']=='DualRender' else 'Chinese'
GUI = 'DualRender-GUI' if LANG=='English' else INFO['APP']
PREFIX = 'DualRender-v'+INFO['VERSION']+'-'+LANG+'-Public-'

def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()

def files(folder):
    for file in sorted(folder.rglob('*')):
        rel = file.relative_to(folder)
        if '__pycache__' in rel.parts or file.suffix in {'.pyc','.pyo','.bak','.log'}:
            continue
        if file.is_symlink() or file.resolve()!=file:
            raise ValueError('Unexpected link: '+rel.as_posix())
        if file.is_file():
            yield file,rel.as_posix()

def notices(z):
    names = ['PyInstaller','pillow','pywin32','mcp','zeroconf','ifaddr','cryptography',
             'click','attrs','pyyaml','pydantic','pydantic-core','setuptools','websockets',
             'opentelemetry-api','jsonschema','jsonschema-specifications','referencing','rpds-py',
             'idna','httpcore2','httpx2','email-validator','watchfiles','anyio','typing-extensions',
             'annotated-types','pydantic-settings','certifi','sniffio','h11','starlette','uvicorn',
             'sse-starlette','python-multipart','python-dotenv','typing-inspection','dnspython',
             'cffi','pycparser','wsproto','packaging','httpcore','httpx','pyjwt','httpx-sse']
    lines = ['Build environment and third-party notices','Python '+sys.version.split()[0],
             'Blender and FFmpeg are not included in this archive.']
    for name in names:
        try:
            dist = metadata.distribution(name)
        except metadata.PackageNotFoundError:
            continue
        lines.append(name+' '+dist.version)
        for f in dist.files or []:
            if '.dist-info/' not in str(f) or not f.name.lower().startswith(('license','copying','notice')):
                continue
            p = Path(dist.locate_file(f))
            if p.is_file():
                z.write(p,'Notices/'+name+'/'+Path(f).as_posix())
    for file in ['LICENSE.txt','tcl/tcl8.6/license.terms','tcl/tk8.6/license.terms']:
        p = Path(sys.base_prefix)/file
        if p.is_file():
            z.write(p,'Notices/Python/'+file)
    z.writestr('Notices/INDEX.txt','\n'.join(lines)+'\n')

def bundle(out,dist,source):
    dest = out/(PREFIX+('Source.zip' if source else 'Windows.zip'))
    with tempfile.TemporaryDirectory(dir=out) as td:
        draft = Path(td)/dest.name
        with zipfile.ZipFile(draft,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=6,strict_timestamps=False) as z:
            for name in ['LICENSE','README.md','CHANGELOG.md']:
                z.write(ROOT/name,name)
            for name in ['docs','examples','scripts']:
                for p,r in files(ROOT/name):
                    if source or name!='scripts':
                        z.write(p,name+'/'+r)
                    elif p.suffix in {'.cmd','.ps1'}:
                        z.write(p,r)
            if source:
                for name in ['.gitattributes','.gitignore','requirements-dev.txt','run_app.py','run_worker.py',
                             'run_console.py','Worker.spec','dualrender-cli.spec',INFO['APP']+'.spec']:
                    z.write(ROOT/name,name)
                for name in ['dualrender','tests','.github']:
                    for p,r in files(ROOT/name):
                        z.write(p,name+'/'+r)
            else:
                for program,runtime in [(GUI,'_gui'),('dualrender','_cli')]:
                    z.write(dist/program/(program+'.exe'),program+'.exe')
                    for p,r in files(dist/program/runtime):
                        z.write(p,runtime+'/'+r)
                z.write(dist/'DualRender-Worker.exe','DualRender-Worker.exe')
                notices(z)
                for required in ['_cli/python312.dll','_gui/python312.dll','_gui/scripts/DirectLink.ps1',
                                 '_cli/dualrender/bridge.py','_gui/dualrender/bridge.py']:
                    z.getinfo(required)
            keys = [n.casefold() for n in z.namelist()]
            if len(set(keys))!=len(keys):
                raise ValueError('Case-insensitive filename collision')
        with zipfile.ZipFile(draft) as z:
            if z.testzip() is not None:
                raise RuntimeError('Archive validation failed')
        draft.replace(dest)
    return digest(dest)+'  '+dest.name

def main():
    cli = argparse.ArgumentParser()
    cli.add_argument('--dist',type=Path,default=ROOT/'dist')
    cli.add_argument('--out',type=Path,default=ROOT/'dist')
    opts = cli.parse_args()
    out = opts.out.resolve()
    out.mkdir(parents=True,exist_ok=True)
    lines = [bundle(out,opts.dist.resolve(),v) for v in (True,False)]
    (out/(PREFIX+'SHA256.txt')).write_text('\n'.join(lines)+'\n',encoding='ascii')
    print('\n'.join(lines))

if __name__=='__main__':
    main()


