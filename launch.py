"""Double-click start.cmd to open or start the local workbench."""
import threading
import webbrowser
from urllib.error import URLError
from urllib.request import ProxyHandler, build_opener

from server import serve

URL = 'http://127.0.0.1:8765/'


def running():
    try:
        with build_opener(ProxyHandler({})).open(URL, timeout=2) as response:
            return b'<title>PM-Agent' in response.read(1000)
    except (OSError, URLError):
        return False


if __name__ == '__main__':
    if running():
        webbrowser.open(URL)
    else:
        threading.Timer(1, lambda: running() and webbrowser.open(URL)).start()
        print('关闭此窗口会停止本次启动的服务。')
        serve()
