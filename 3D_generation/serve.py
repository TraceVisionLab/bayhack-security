#!/usr/bin/env python3
"""托管孪生页面，并把 /api/ 的读取请求转发到后端。只用标准库。

后端没有跨域响应头，页面必须和接口同源：页面一律请求同源的 /api/v1，由这个脚本转给后端。
页面只读后端，所以只转发 GET 和 HEAD；写入（边端上报、扫码登记）直接找后端，不经过这里。

    python3 serve.py                                   # http://127.0.0.1:8799 ，后端 http://127.0.0.1:18000
    python3 serve.py --backend http://192.168.1.20:18000
    python3 serve.py --host 0.0.0.0                    # 让局域网里的手机、别的电脑也能打开
"""
import argparse
import http.client
import os
import sys
import urllib.parse
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

# 逐跳的头不转发；Content-Length 两个方向都重新给
HOP = {'connection', 'keep-alive', 'proxy-authenticate', 'proxy-authorization', 'te', 'trailers',
       'transfer-encoding', 'upgrade', 'host', 'content-length'}
ROOT = os.path.dirname(os.path.abspath(__file__))
SEED = 'replay-seed.json'   # tools/edge_replay.py 写的记录：哪几段录像是它报上去的


class Handler(SimpleHTTPRequestHandler):
    backend = None  # urllib.parse.SplitResult

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=ROOT, **kwargs)

    def end_headers(self):
        # 页面是一组 ES 模块：每次都向服务器核对，改了文件不会读到旧的
        if not self.path.startswith('/api/'):
            self.send_header('Cache-Control', 'no-cache')
        super().end_headers()

    def log_message(self, fmt, *args):
        if self.path.startswith('/api/'):
            sys.stderr.write('%s %s\n' % (self.log_date_time_string(), fmt % args))

    def _proxy(self):
        u = self.backend
        headers = {k: v for k, v in self.headers.items() if k.lower() not in HOP}
        headers['Host'] = u.netloc
        make = http.client.HTTPSConnection if u.scheme == 'https' else http.client.HTTPConnection
        conn = make(u.hostname, u.port, timeout=180)
        try:
            conn.request(self.command, u.path.rstrip('/') + self.path, headers=headers)
            resp = conn.getresponse()
        except OSError as err:
            conn.close()
            self.send_error(502, 'backend unreachable', str(err))
            return
        try:
            self.send_response(resp.status)
            for key, value in resp.getheaders():
                if key.lower() not in HOP and key.lower() not in ('date', 'server'):   # 这两个头本服务自己会给
                    self.send_header(key, value)
            size = resp.getheader('Content-Length')
            if size is not None:
                self.send_header('Content-Length', size)
            self.send_header('Connection', 'close')
            self.end_headers()
            if self.command != 'HEAD':
                # 一块一块转：录像不整段进内存
                while True:
                    chunk = resp.read1(64 * 1024)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            conn.close()
            self.close_connection = True

    def _route(self):
        if self.command not in ('GET', 'HEAD'):
            self.send_error(405)
        elif self.path.startswith('/api/'):
            self._proxy()
        elif self.path.split('?')[0] == '/' + SEED and not os.path.exists(os.path.join(ROOT, SEED)):
            # 没跑过上传工具就没有这份记录：给一份空的，页面不必为它报一次 404
            body = b'{"runs": []}'
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            if self.command == 'GET':
                self.wfile.write(body)
        else:
            getattr(super(), 'do_' + self.command)()

    do_GET = do_HEAD = do_POST = do_PUT = do_PATCH = do_DELETE = _route


def main():
    ap = argparse.ArgumentParser(description='托管孪生页面，并把 /api/ 转发到后端')
    ap.add_argument('--host', default='127.0.0.1', help='监听地址；0.0.0.0 表示局域网可访问')
    ap.add_argument('--port', type=int, default=8799)
    ap.add_argument('--backend', default=os.environ.get('BACKEND_URL', 'http://127.0.0.1:18000'), help='后端地址，不带 /api/v1')
    args = ap.parse_args()
    backend = urllib.parse.urlsplit(args.backend)
    if backend.scheme not in ('http', 'https') or not backend.hostname:
        ap.error('--backend 要写成 http://主机:端口')
    Handler.backend = backend
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    server.daemon_threads = True
    print(f'孪生页面  http://{args.host}:{args.port}/   （/api/ → {args.backend}）', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    main()
