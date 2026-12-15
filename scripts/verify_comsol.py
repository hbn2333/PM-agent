"""Run one bundled COMSOL tutorial without writing to installed or user models."""
import json
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

BASE = Path(r'E:\comsol\COMSOL64\Multiphysics')
ROOT = Path(__file__).resolve().parents[1] / '.runtime' / 'comsol'
BATCH = BASE / 'bin/win64/comsolbatch.exe'
SLAB = BASE / 'applications/Heat_Transfer_Module/Tutorials,_Conduction/heat_conduction_in_slab.mph'


def passed(folder, code):
    result = folder / 'result.mph'
    status = folder / 'result.mph.status'
    return (code == 0 and result.is_file() and result.stat().st_size > 1024
            and status.is_file() and status.read_text(errors='replace').strip().endswith('Done'))


def main():
    run = ROOT / uuid.uuid4().hex
    run.mkdir(parents=True)
    info = dict(ok=False, run_id=run.name)
    try:
        shutil.copyfile(SLAB, run / 'input.mph')
        args = [str(BATCH), '-np', '1', '-inputfile', 'input.mph', '-outputfile',
                'result.mph', '-batchlog', 'batch.log', '-prefsdir', 'prefs', '-tmpdir', 'tmp']
        with (run / 'console.log').open('wb') as log:
            proc = subprocess.run(args, cwd=run, timeout=160, stdout=log, stderr=subprocess.STDOUT,
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if not passed(run, proc.returncode):
            raise ValueError('求解未成功完成，请检查运行目录下的 batch.log。')
        info.update(ok=True, detail='COMSOL 平板导热例题已用单核求解并保存 result.mph。仅验证批处理链路。')
    except (OSError, ValueError, subprocess.TimeoutExpired) as err:
        info.update(detail=str(err))
    text = json.dumps(info, ensure_ascii=False)
    (run / 'summary.json').write_text(text, encoding='utf-8')
    (ROOT / 'summary.json').write_text(text, encoding='utf-8')
    print(text)
    return 0 if info['ok'] else 1


if __name__ == '__main__':
    sys.exit(main())
