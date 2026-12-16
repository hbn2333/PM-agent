"""Double-click start.cmd to open or start this copy of PM-Agent."""
from http.client import HTTPConnection, HTTPException
import json
import re
import threading
import time
from uuid import uuid4
import webbrowser

from server import RUNS, runtime_info, serve

PORT = 8765
URL = f'http://127.0.0.1:{PORT}/'


def _get(path):
    # Only the local listener, with no redirects or proxy.
    # Windows may take just over two seconds to report a refused connection.
    connection = HTTPConnection('127.0.0.1', PORT, timeout=5)
    try:
        connection.request('GET', path)
        response = connection.getresponse()
        return response.status, response.read(4096)
    finally:
        connection.close()


def probe():
    try:
        status, data = _get('/api/runtime')
        if status == 200:
            info = json.loads(data)
            if isinstance(info, dict) and info.get('app') == 'PM-Agent':
                return info
        elif status == 404 and b'<title>PM-Agent' in _get('/')[1]:
            raise RuntimeError(f'旧版 PM-Agent 仍在使用端口 {PORT}。请在原来显示 PM-Agent 地址的终端按 Ctrl+C，再双击 start.cmd。关闭浏览器标签页不会停止它。')
    except ConnectionRefusedError:
        return None
    except (OSError, HTTPException, ValueError) as exc:
        raise RuntimeError(f'端口 {PORT} 上的服务没有正常响应，未启动第二个工作台。') from exc
    raise RuntimeError(f'端口 {PORT} 已由其他程序使用。')


def signal_path(database, info):
    ticket = info.get('ticket')
    if not isinstance(ticket, str) or not re.fullmatch('[0-9a-f]{32}', ticket):
        raise RuntimeError('请在手动启动 PM-Agent 的终端按 Ctrl+C，再双击 start.cmd。')
    return database.parent / ('.reload-' + ticket)


def run_workbench(httpd):
    # Only a launcher with access to this workspace can request a handover.
    httpd.runtime['ticket'] = uuid4().hex
    signal = signal_path(httpd.store.path, httpd.runtime)
    threading.Thread(target=webbrowser.open, args=(URL,), daemon=True).start()
    httpd.timeout = .4
    while True:
        httpd.handle_request()
        try:
            age = time.time() - signal.stat().st_mtime
        except FileNotFoundError:
            continue
        # A launcher that has gone away must not shut down a later idle session.
        if 0 <= age < 8 and httpd.release_if_idle():
            return


def start(database=RUNS/'workbench.sqlite'):
    peer = probe()
    if peer is not None:
        current = runtime_info(database)
        if peer.get('workspace') != current['workspace']:
            raise RuntimeError(f'端口 {PORT} 上的 PM-Agent 使用另一个工作目录，未切换项目库。')
        if peer.get('backend') == current['backend']:
            webbrowser.open(URL)
            return
        if peer.get('busy'):
            raise RuntimeError(f"{peer['busy']}，已保留当前服务。稍后再双击 start.cmd 更新。")
        signal = signal_path(database, peer)
        print('检测到工作台更新，正在等待原服务释放端口。', flush=True)
        signal.touch(exist_ok=False)
        try:
            for _ in range(10):
                time.sleep(.6)
                active = probe()
                if active is None:
                    break
                if active.get('ticket') != peer['ticket']:
                    raise RuntimeError('服务已切换，请再次双击 start.cmd 检查。')
                if active.get('busy'):
                    raise RuntimeError(f"{active['busy']}，已保留当前服务。稍后再双击 start.cmd 更新。")
            else:
                raise RuntimeError(f'原服务尚未释放端口 {PORT}，未启动第二个工作台。')
        finally:
            signal.unlink(missing_ok=True)
    print('关闭此窗口会停止本次启动的服务。', flush=True)
    serve(port=PORT, path=database, run=run_workbench)


if __name__ == '__main__':
    try:
        start()
    except KeyboardInterrupt:
        pass
    except (OSError, RuntimeError) as error:
        print(error)
        raise SystemExit(1)
