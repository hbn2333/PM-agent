"""PM-Agent local workbench. Run python server.py and visit the printed URL."""
import argparse
from hashlib import sha256
import json
import os
import shutil
from pathlib import Path
import threading
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, parse_qs

import codex_bridge
from agent_core.orchestrator import Research
from lab import Lab
from plugin_host import LAYERS
from scripts import comsol_macro
from workbench import BUSY, CONSULTING, ROOT, RUNS, Store, Conflict, registry, checks, run_check, dump


def backend_id(root=ROOT):
    # Static assets are read per request. Python modules stay loaded until exit.
    digest = sha256()
    for folder in (root, root/'agent_core', root/'scripts'):
        for path in sorted(folder.glob('*.py')):
            if path.is_file() and not path.is_symlink():
                digest.update(path.relative_to(root).as_posix().encode() + b'\0')
                digest.update(sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def runtime_info(path):
    database = os.path.normcase(str(Path(path).resolve()))
    return dict(app='PM-Agent', workspace=sha256(database.encode()).hexdigest(),
                backend=backend_id(), pid=os.getpid())


class WorkbenchServer(ThreadingHTTPServer):
    # On Windows SO_REUSEADDR can let two processes own the same listening port.
    allow_reuse_address = os.name != 'nt'

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.guard = threading.Lock()
        self.writes = 0
        self.closing = False

    def busy_reason(self):
        if CONSULTING.locked():
            return 'Codex 正在回复'
        if BUSY.locked() or self.lab.gate.locked():
            return '实验正在运行'
        if self.writes:
            return '工作台正在处理请求'
        with self.store.connect() as db:
            if db.execute("SELECT 1 FROM experiments WHERE state='running' LIMIT 1").fetchone():
                return '实验正在运行'
            if db.execute("SELECT 1 FROM studies WHERE json_extract(state,'$.status')='running' LIMIT 1").fetchone():
                return '研究计划正在收集实验结果'
        return ''

    def release_if_idle(self):
        # Register incoming writes and decide to hand over the port under the same lock.
        with self.guard:
            if self.busy_reason():
                return False
            self.closing = True
            return True


def trusted(host, origin, port):
    return host in (f'127.0.0.1:{port}', f'localhost:{port}') and (
        origin is None or origin == 'http://' + host)


class Web(BaseHTTPRequestHandler):
    def download(self, path):
        with path.open('rb') as f:
            self.send_response(200)
            self.send_header('Content-Type', 'application/octet-stream')
            self.send_header('Content-Disposition', f'attachment; filename="{path.name}"')
            self.send_header('Content-Length', str(os.fstat(f.fileno()).st_size))
            self.send_header('Cache-Control','no-store')
            self.send_header('X-Content-Type-Options','nosniff')
            self.end_headers()
            shutil.copyfileobj(f, self.wfile, length=256*1024)

    def reply(self, status, value, mime='application/json'):
        body = value if isinstance(value, bytes) else dump(value).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', mime + '; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Security-Policy',
                         "default-src 'self'; style-src 'self' 'unsafe-inline'; base-uri 'none'; "
                         "object-src 'none'; frame-ancestors 'none'; form-action 'self'")
        self.end_headers()
        self.wfile.write(body)

    def handle_api(self):
        if not trusted(self.headers.get('Host'), self.headers.get('Origin'), self.server.server_port):
            return self.reply(403, {'error':'仅允许从本机工作台访问。'})
        route = urlsplit(self.path)
        path = route.path
        db = self.server.store
        if self.command == 'GET':
            if path == '/api/runtime':
                return self.reply(200, dict(self.server.runtime, busy=self.server.busy_reason()))
            if path == '/favicon.svg':
                return self.reply(200,(ROOT/'web'/'favicon.svg').read_bytes(),'image/svg+xml')
            if path in ('/', '/app.js', '/fields.js', '/style.css', '/lab.js', '/lab.css',
                        '/vendor/markdown-it.min.js','/vendor/katex.min.js','/markdown.js','/markdown.css',
                        '/evidence.js','/evidence.css','/pilot.js','/pore.js','/pore.css',
                        '/copper.js','/copper.css','/research.js','/research.css','/investigation.js',
                        '/exploration.js','/exploration.css','/inquiry.js','/memory.js','/memory.css',
                        '/refinement.css','/refinement.js','/comparison.js','/comparison.css',
                        '/thermal-trial.js','/thermal-trial.css','/conjugate.js','/conjugate.css','/ltne.js','/ltne.css',
                        '/entry.js','/entry.css','/project.js','/project.css','/rbc.js','/comsol.js','/comsol.css',
                        '/builder.js','/builder.css'):
                file = ROOT / 'web' / ('index.html' if path == '/' else path[1:])
                return self.reply(200, file.read_bytes(), {'.html':'text/html','.js':'text/javascript',
                                  '.css':'text/css'}[file.suffix])
            if path == '/api/list':
                return self.reply(200, db.list())
            if path == '/api/trash':
                return self.reply(200, db.list(trash=True))
            if path == '/api/topics':
                import topics
                return self.reply(200, dict(topics=topics.catalog()))
            if path == '/api/project':
                query = parse_qs(route.query)
                return self.reply(200, db.get(query['id'][0], int(query['revision'][0])
                                             if 'revision' in query else None))
            if path == '/api/tools':
                return self.reply(200, dict(items=registry(), checks=checks()))
            if path == '/api/evidence':
                return self.reply(200, self.server.lab.evidence.list())
            if path == '/api/plugins':
                plugins, errors = self.server.lab.host.discover()
                examples = {n: (ROOT/'examples'/(n+'.csv')).read_text(encoding='utf-8-sig')
                            for n in ('monitor','monitor-drift','monitor-transient')}
                return self.reply(200, dict(plugins=list(plugins.values()), errors=errors,
                                            layers=LAYERS, examples=examples))
            if path == '/api/runs':
                q = parse_qs(route.query)
                return self.reply(200, self.server.lab.list(q['id'][0],int(q['revision'][0])))
            if path in ('/api/comsol-plan','/api/comsol-file'):
                q=parse_qs(route.query,keep_blank_values=True)
                if any(len(v)!=1 for v in q.values()):
                    raise ValueError('COMSOL 参数重复。')
                if path=='/api/comsol-file':
                    if q.keys()!={'run','file'}:
                        raise ValueError('请指定实验编号和文件。')
                    return self.download(self.server.lab.comsol_file(q['run'][0],q['file'][0]))
                if q.keys()-{'id','revision','reference'}-comsol_macro.DEFAULTS.keys():
                    raise ValueError('存在不支持的 COMSOL 参数。')
                reference=q.get('reference',['0'])[0]
                if reference not in ('0','1'):
                    raise ValueError('请核对是否同意独立对照。')
                args={k:type(default)(q[k][0]) for k,default in comsol_macro.DEFAULTS.items() if k in q}
                return self.reply(200,self.server.lab.compute_plan(q['id'][0],int(q['revision'][0]),
                                  'comsol-macro',reference=reference=='1',**args))
            if path in ('/api/rbc-plan','/api/poiseuille-plan','/api/heat-plan','/api/mass-plan','/api/phase-plan','/api/kelvin-plan'):
                q = parse_qs(route.query)
                plugin=path[5:-5]+'-mpi'
                fields={'rbc-mpi':{'mode':str},'poiseuille-mpi':{'nu':float,'umax':float},
                        'phase-mpi':{'diffusivity':float,'latent':float}}.get(plugin,{'diffusivity':float})
                if plugin=='kelvin-mpi':
                    fields={'size':int,'processes':int}
                else:
                    fields.update(width=int,height=int,processes=int)
                args={k:parse(q[k][0]) for k,parse in fields.items() if k in q}
                if plugin=='kelvin-mpi':
                    args.setdefault('size',32)
                else:
                    args.setdefault('height',100 if plugin=='rbc-mpi' else 64)
                args.setdefault('processes',0)
                args['reference']=q.get('reference',['0'])[0]=='1'
                return self.reply(200,self.server.lab.compute_plan(q['id'][0],int(q['revision'][0]),plugin,**args))
            if path == '/api/record':
                return self.reply(200, self.server.lab.read(parse_qs(route.query)['run'][0]))
            if path == '/api/studies':
                q = parse_qs(route.query)
                return self.reply(200, self.server.research.index(q['id'][0],int(q['revision'][0])))
            if path == '/api/study':
                return self.reply(200, self.server.research.read(parse_qs(route.query)['study'][0]))
            if path == '/api/codex':
                return self.reply(200, codex_bridge.probe())
            if path == '/api/ask-status':
                query = parse_qs(route.query)
                return self.reply(200, db.ask_status(query['id'][0], int(query['revision'][0])))
        else:
            n = int(self.headers.get('Content-Length','0'))
            if not 0 < n <= 256000 or self.headers.get_content_type() != 'application/json':
                return self.reply(400, {'error':'需要有效 JSON 请求，最大 256 KB。'})
            obj = json.loads(self.rfile.read(n).decode('utf-8'))
            if not isinstance(obj, dict):
                raise ValueError('输入应为设计对象')
            if path == '/api/save':
                return self.reply(200, db.save(obj))
            if path == '/api/lifecycle':
                return self.reply(200, db.lifecycle(obj['id'], obj['revision'], obj['action'], obj['expected']))
            if path == '/api/review':
                return self.reply(200, db.review(obj['id'], obj['revision'], obj['note']))
            if path == '/api/ask':
                return self.reply(200, db.consult(obj['id'], obj['revision'], obj['question'],
                                                 lab=getattr(self.server,'lab',None),compute=obj.get('compute',False),
                                                 request_id=obj.get('request_id'),rounds=obj.get('rounds')))
            if path == '/api/stop-compute':
                return self.reply(200, db.stop_compute(obj['id'],obj['revision']))
            if path == '/api/check':
                return self.reply(200, run_check(obj['tool']))
            if path == '/api/run':
                return self.reply(200, self.server.lab.start(obj))
            if path == '/api/study':
                return self.reply(200, self.server.research.start(obj))
            if path == '/api/advance':
                return self.reply(200, self.server.research.advance(obj))
            if path == '/api/pore-preview':
                from scripts.pore_study import preview
                return self.reply(200, preview(obj))
            if path == '/api/geometry':
                from scripts.structures import preview
                return self.reply(200, preview(obj))
            if path == '/api/stop':
                return self.reply(200, self.server.lab.stop(obj['run']))
            if path == '/api/evidence':
                return self.reply(200, self.server.lab.evidence.add(obj))
            if path == '/api/match':
                return self.reply(200, self.server.lab.match(obj))
        self.reply(404, {'error':'未找到该页面或接口'})

    def do_GET(self):
        try:
            self.handle_api()
        except Conflict as err:
            self.reply(409, {'error':str(err)})
        except (KeyError, TypeError, ValueError, OverflowError) as err:
            self.reply(400, {'error':str(err) if isinstance(err,ValueError) else '请核对输入字段'})
        except codex_bridge.ConnectionFailure as err:
            self.reply(502, {'error':str(err), 'connection':True})
        except RuntimeError as err:
            self.reply(502, {'error':str(err)})
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass
        except Exception:
            traceback.print_exc()
            self.reply(500, {'error':'本地服务异常，请查看运行日志。'})

    def do_POST(self):
        host = getattr(self, 'server', None)
        if not isinstance(host, WorkbenchServer):
            return self.do_GET()
        with host.guard:
            if host.closing:
                return self.reply(503, {'error':'工作台正在更新，请刷新后重试。'})
            host.writes += 1
        try:
            return self.do_GET()
        finally:
            with host.guard:
                host.writes -= 1


def serve(port=8765, path=RUNS / 'workbench.sqlite', *, run=None):
    with WorkbenchServer(('127.0.0.1',port), Web) as httpd:
        httpd.runtime = runtime_info(path)
        db = httpd.store = Store(path)
        httpd.lab = Lab(db)
        httpd.lab.recover()
        httpd.research = Research(httpd.lab,auto_review=True)
        httpd.research.recover()
        if not db.list() and not db.list(trash=True):
            for template in reversed(json.loads((ROOT/'templates.json').read_text(encoding='utf-8'))):
                db.save(template)
        print(f'PM-Agent   http://127.0.0.1:{httpd.server_port}   PID {os.getpid()}', flush=True)
        if run is None:
            httpd.serve_forever()
        else:
            run(httpd)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--port',type=int,default=8765)
    serve(parser.parse_args().port)
