"""PM-Agent local workbench. Run python server.py and visit the printed URL."""
import argparse
import json
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, parse_qs

import codex_bridge
from agent_core.orchestrator import Research
from lab import Lab
from plugin_host import LAYERS
from workbench import ROOT, RUNS, Store, Conflict, registry, checks, run_check, dump


def trusted(host, origin, port):
    return host in (f'127.0.0.1:{port}', f'localhost:{port}') and (
        origin is None or origin == 'http://' + host)


class Web(BaseHTTPRequestHandler):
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
            if path == '/favicon.svg':
                return self.reply(200,(ROOT/'web'/'favicon.svg').read_bytes(),'image/svg+xml')
            if path in ('/', '/app.js', '/fields.js', '/style.css', '/lab.js', '/lab.css',
                        '/evidence.js','/evidence.css','/pilot.js','/pore.js','/pore.css',
                        '/copper.js','/copper.css','/research.js','/research.css','/investigation.js',
                        '/exploration.js','/exploration.css','/inquiry.js','/memory.js','/memory.css',
                        '/refinement.css','/refinement.js','/comparison.js','/comparison.css',
                        '/thermal-trial.js','/thermal-trial.css','/conjugate.js','/conjugate.css','/ltne.js','/ltne.css',
                        '/entry.js','/entry.css','/project.js','/project.css'):
                file = ROOT / 'web' / ('index.html' if path == '/' else path[1:])
                return self.reply(200, file.read_bytes(), {'.html':'text/html','.js':'text/javascript',
                                  '.css':'text/css'}[file.suffix])
            if path == '/api/list':
                return self.reply(200, db.list())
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
            if path == '/api/record':
                return self.reply(200, self.server.lab.read(parse_qs(route.query)['run'][0]))
            if path == '/api/studies':
                q = parse_qs(route.query)
                return self.reply(200, self.server.research.index(q['id'][0],int(q['revision'][0])))
            if path == '/api/study':
                return self.reply(200, self.server.research.read(parse_qs(route.query)['study'][0]))
            if path == '/api/codex':
                return self.reply(200, codex_bridge.probe())
        else:
            n = int(self.headers.get('Content-Length','0'))
            if not 0 < n <= 256000 or self.headers.get_content_type() != 'application/json':
                return self.reply(400, {'error':'需要有效 JSON 请求，最大 256 KB。'})
            obj = json.loads(self.rfile.read(n).decode('utf-8'))
            if not isinstance(obj, dict):
                raise ValueError('输入应为设计对象')
            if path == '/api/save':
                return self.reply(200, db.save(obj))
            if path == '/api/review':
                return self.reply(200, db.review(obj['id'], obj['revision'], obj['note']))
            if path == '/api/ask':
                return self.reply(200, db.consult(obj['id'], obj['revision'], obj['question']))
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
        except RuntimeError as err:
            self.reply(502, {'error':str(err)})
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass
        except Exception:
            traceback.print_exc()
            self.reply(500, {'error':'本地服务异常，请查看运行日志。'})

    do_POST = do_GET


def serve(port=8765, path=RUNS / 'workbench.sqlite'):
    httpd = ThreadingHTTPServer(('127.0.0.1',port), Web)
    db = httpd.store = Store(path)
    httpd.lab = Lab(db)
    httpd.lab.recover()
    httpd.research = Research(httpd.lab,auto_review=True)
    httpd.research.recover()
    if not db.list():
        for template in reversed(json.loads((ROOT/'templates.json').read_text(encoding='utf-8'))):
            db.save(template)
    print(f'PM-Agent   http://127.0.0.1:{httpd.server_port}', flush=True)
    with httpd:
        httpd.serve_forever()


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--port',type=int,default=8765)
    serve(parser.parse_args().port)
