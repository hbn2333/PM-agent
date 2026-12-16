"""Read-only local preflight. Do not start the service, a solver, or Codex."""
import argparse
from contextlib import closing
from importlib import import_module
import json
from pathlib import Path
import re
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
NOTE = '只读检查。没有运行外部程序、验证 OpenMP、COMSOL 许可证或 Codex 登录，也没有打开项目数据库。'


def _python():
    version = sys.version.split()[0]
    if sys.version_info < (3, 10):
        raise ValueError(f'{version}，研究流程使用 Python 3.10 起支持的 zip(strict=True)')
    return f'{version}  {sys.executable}'


def _sqlite():
    import sqlite3
    with closing(sqlite3.connect(':memory:')) as db:
        if db.execute("""SELECT json_extract('[1]', '$[0]'), json_array_length('[1]')""").fetchone() != (1, 1):
            raise ValueError('缺少 JSON 查询支持')
    return f'{sqlite3.sqlite_version}，内存 JSON 查询通过'


def _files(*paths, dirs=()):
    missing = [p for p in paths if not p.is_file()] + [p for p in dirs if not p.is_dir()]
    if missing:
        raise ValueError('缺少 ' + '、'.join(map(str, missing)))
    return '、'.join(str(p.relative_to(ROOT) if p.is_relative_to(ROOT) else p)
                     for p in (*paths, *dirs))


def _server():
    _files(ROOT/'server.py', ROOT/'launch.py')
    # Import definitions only. serve() creates the database and recovers unfinished jobs.
    for name in ('launch', 'server', 'design', 'carbon', 'copper', 'topics', 'scripts.structures'):
        import_module(name)
    return 'server.py、launch.py 和设计模块导入成功'


def _web():
    folder = ROOT/'web'
    page = (folder/'index.html').read_text(encoding='utf-8')
    assets = set(re.findall(r"""(?:src|href)=["']/((?:vendor/)?[\w.-]+\.(?:js|css|svg))["']""", page))
    _files(*(folder/name for name in sorted(assets | {'app.js', 'style.css'})))
    return f'web/index.html 及 {len(assets)} 个引用文件'


def _templates():
    data = json.loads((ROOT/'templates.json').read_text(encoding='utf-8'))
    if not isinstance(data, list) or not data or not all(
            isinstance(t, dict) and t.get('name') and isinstance(t.get('spec'), dict) for t in data):
        raise ValueError('templates.json 缺少示例名称或设计表')
    return f'templates.json 含 {len(data)} 组示例'


def _plugins():
    from plugin_host import Host, SHIPPED
    plugins, _ = Host().discover()
    missing = [key for key, digest in SHIPPED.items()
               if not plugins.get(key, {}).get('enabled') or plugins[key]['fingerprint'] != digest]
    if missing:
        raise ValueError('缺失、未启用或与分发指纹不符 ' + '、'.join(missing))
    return 'plugins/ 下分发指纹匹配 ' + '、'.join(SHIPPED)


def _package(name):
    module = import_module(name)
    if name == 'scipy':
        import_module('scipy.sparse.linalg')
    return f'{module.__version__}  {module.__file__}'


def _command(*names):
    for name in names:
        found = shutil.which(name)
        if found:
            return found
    raise ValueError('PATH 中未找到 ' + ' 或 '.join(names))


def _comsol(kind):
    from scripts import pcm_transient as pcm, verify_comsol as installation
    if kind == 'batch':
        return _files(installation.BATCH, installation.SLAB)
    sources = {'pcm': ('PmPcm.java',), 'cht': ('PmConjugate.java', 'conjugate.py', 'cht_reference.py'),
               'macro': ('PmMacro.java', 'comsol_macro.py', 'local_compute.py'),
               'model': ('PmBuilder.java', 'model_spec.py', 'comsol_model.py', 'comsol_macro.py', 'local_compute.py')}[kind]
    return _files(pcm.COMPILER, pcm.JAVA, *(ROOT/'scripts'/name for name in sources),
                  dirs=(pcm.BASE/'plugins', pcm.BASE/'lib/win64'))


def _legacy(kind):
    if kind == 'thermal':
        script = (ROOT/'scripts/verify_lbm.ps1').read_text(encoding='utf-8-sig')
        paths = re.findall(r"\$(?:SourcePath|build|mpi)\s*=\s*'([^']+)'", script)
        if len(paths) != 3:
            raise ValueError('请核对 scripts/verify_lbm.ps1 中的本机路径')
        return _files(*map(Path, paths)) + '、' + _command('powershell.exe')
    adapter = import_module('scripts.verify_' + kind)
    if kind == 'mass':
        return _files(adapter.CXX, adapter.MPI, adapter.SDK/'Include/mpi.h',
                      adapter.SDK/'Lib/x64/msmpi.lib', *adapter.SOURCES)
    return _files(adapter.COMPILER, adapter.SOURCE)


def _rbc_mpi():
    from scripts import local_compute, rbc
    plan = local_compute.plan(200, 100)
    tools = rbc.toolchain()
    return (f"200 × 100 网格建议 {plan['recommended']} 个进程，"
            f"可手动选择 1 至 {plan['max_processes']} 个。"
            + _files(tools['compiler'], tools['mpi'], tools['include']/'mpi.h',
                     tools['lib']/'msmpi.lib', rbc.SOURCE, rbc.HEADER,
                     *(ROOT/'scripts'/f for f in ('poiseuille_mpi.cpp','scalar_mpi.cpp','kelvin_mpi.cpp',
                                                 'poiseuille.py','scalar.py','kelvin_mpi.py','pore_flow.cpp'))))


def report():
    checks = {}

    def check(key, label, probe, required=False):
        try:
            ok, detail = True, probe()
        except Exception as exc:
            ok, detail = False, str(exc) or type(exc).__name__
        checks[key] = dict(label=label, required=required, ok=ok, detail=detail)

    check('python', 'Python', _python, True)
    check('sqlite', 'SQLite', _sqlite, True)
    check('server', '服务入口', _server, True)
    check('web', '页面文件', _web, True)
    check('templates', '初始模板', _templates, True)
    check('examples', '监测样表', lambda: _files(*(ROOT/'examples'/name for name in
          ('monitor.csv', 'monitor-drift.csv', 'monitor-transient.csv'))), True)
    check('plugins', '随附数值插件', _plugins)
    check('numpy', 'NumPy · 几何与流动', lambda: _package('numpy'))
    check('scipy', 'SciPy · 热学复核', lambda: _package('scipy'))
    check('g++', 'g++ · 三维 LBM 编译器路径', lambda: _command('g++'))
    check('rbc-mpi', '介观研究 · Windows MPI 环境与求解器源码', _rbc_mpi)
    check('lbm', '三维 LBM 源文件', lambda: _files(*(ROOT/'scripts'/name for name in
          ('kelvin.py', 'pore_engine.py', 'pore_flow.cpp', 'pore_study.py'))))
    check('comsol-macro', 'COMSOL 宏观仿真文件', lambda: _comsol('macro'))
    check('comsol-model', 'COMSOL 自主建模文件', lambda: _comsol('model'))
    check('comsol-pcm', 'COMSOL 充热文件', lambda: _comsol('pcm'))
    check('comsol-cht', 'COMSOL 流热文件', lambda: _comsol('cht'))
    check('comsol-batch', 'COMSOL 平板基准文件', lambda: _comsol('batch'))
    check('codex', 'Codex CLI 路径', lambda: _command('codex.exe', 'codex'))
    check('node', 'Node.js 前端测试路径', lambda: _command('node'))
    for kind, label in [('flow', '流动'), ('convection', '对流'), ('mass', '传质'), ('thermal', '导热')]:
        check(kind, label + '基准路径', lambda k=kind: _legacy(k))
    return dict(root=str(ROOT), database=str(ROOT/'.runtime/workbench.sqlite'), checks=checks,
                ok=all(row['ok'] for row in checks.values() if row['required']), note=NOTE)


def main():
    parser = argparse.ArgumentParser(description='只读检查 PM-Agent 的本机依赖和路径')
    parser.add_argument('--json', action='store_true', help='输出 JSON')
    args = parser.parse_args()
    result = report()
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print('PM-Agent  ' + result['root'])
        print('项目库路径  ' + result['database'])
        for required, title in [(True, '核心'), (False, '可选依赖与文件')]:
            print('\n' + title)
            for row in result['checks'].values():
                if row['required'] == required:
                    state = '通过' if row['ok'] else '待检查'
                    print(f"[{state}] {row['label']}  {row['detail']}")
        print('\n' + NOTE)
        print('核心检查通过。' if result['ok'] else '核心检查未通过，请参阅 docs/install.md。')
    return 0 if result['ok'] else 1


if __name__ == '__main__':
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(ROOT))
    raise SystemExit(main())
