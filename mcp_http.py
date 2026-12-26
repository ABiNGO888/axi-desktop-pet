"""Loopback Streamable-HTTP MCP endpoint for Doubao Work.

Doubao Work only accepts connector settings through its own UI. Using an HTTP
connector pointed at this loopback server reduces that form to two fields:
server name + URL (no Python path, arguments or environment variables).

The server runs inside the AXI desktop process and exposes the same tools as
agent_mcp.py, bound to the ``doubao`` Agent. It is stateless and dependency-free.
"""
from __future__ import annotations

import atexit
import json
import os
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import agent_mcp
import task_notify

AGENT = 'doubao'
HOST = '127.0.0.1'
DEFAULT_PORT = 47653
PORT_TRIES = 12
MCP_PATH = '/mcp'
ROOT = Path(__file__).resolve().parent
STATUS_FILE = ROOT / 'task_notifications' / 'http_mcp.json'
VERSION = '2.6.17'

agent_mcp.task_notify = task_notify
agent_mcp.AGENT = AGENT

_SERVER = None
_LOCK = threading.Lock()
_HANDLE_LOCK = threading.Lock()


def url(port=DEFAULT_PORT, host=HOST):
    return 'http://%s:%d%s' % (host, int(port), MCP_PATH)


def current_url():
    """Return the active server URL from the status file, or the default URL."""
    info = status()
    port = info.get('port')
    if isinstance(port, int) and 1 <= port <= 65535:
        return url(port)
    return url(DEFAULT_PORT)


def status():
    try:
        data = json.loads(STATUS_FILE.read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


def _write_status(info):
    STATUS_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATUS_FILE.with_name('.http_mcp.%d.%d.tmp' % (os.getpid(), time.time_ns()))
    tmp.write_text(json.dumps(info, ensure_ascii=False), encoding='utf-8')
    os.replace(tmp, STATUS_FILE)


def _remove_status(pid=None):
    info = status()
    if pid is not None and info.get('pid') != pid:
        return
    try:
        STATUS_FILE.unlink()
    except OSError:
        pass


def _dispatch(req):
    with _HANDLE_LOCK:
        try:
            return agent_mcp.handle(req)
        except Exception as exc:
            rid = req.get('id') if isinstance(req, dict) else None
            return {'jsonrpc': '2.0', 'id': rid,
                    'error': {'code': -32603, 'message': str(exc) or exc.__class__.__name__}}


class _Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    server_version = 'AXI-MCP/' + VERSION

    def log_message(self, *_args):
        pass

    def _host_ok(self):
        host = (self.headers.get('Host') or '').strip().lower()
        if not host:
            return True
        if host.startswith('['):
            name = host.split(']', 1)[0] + ']'
        else:
            name = host.rsplit(':', 1)[0] if ':' in host else host
        return name in (HOST, 'localhost', '[::1]')

    def _send_bytes(self, code, payload=b'', content_type=None, extra_headers=None):
        self.send_response(code)
        if content_type:
            self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(payload)))
        self.send_header('Cache-Control', 'no-store')
        for key, value in (extra_headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if payload:
            try:
                self.wfile.write(payload)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def _send_json(self, code, obj):
        payload = json.dumps(obj, ensure_ascii=False).encode('utf-8')
        self._send_bytes(code, payload, 'application/json; charset=utf-8')

    def _send_empty(self, code, extra_headers=None):
        self._send_bytes(code, b'', None, extra_headers)

    def _read_body(self):
        if (self.headers.get('Transfer-Encoding') or '').lower().strip() == 'chunked':
            chunks = []
            total = 0
            while True:
                line = self.rfile.readline(65536).strip()
                if not line:
                    break
                try:
                    size = int(line.split(b';', 1)[0], 16)
                except ValueError:
                    raise ValueError('invalid chunked body')
                if size == 0:
                    while True:
                        trailer = self.rfile.readline(65536)
                        if not trailer or trailer in (b'\r\n', b'\n'):
                            break
                    break
                total += size
                if total > 2_000_000:
                    raise ValueError('request body too large')
                chunks.append(self.rfile.read(size))
                self.rfile.read(2)
            return b''.join(chunks)
        try:
            length = int(self.headers.get('Content-Length') or '0')
        except ValueError:
            length = 0
        if length < 0 or length > 2_000_000:
            raise ValueError('request body too large')
        return self.rfile.read(length) if length else b''

    def do_OPTIONS(self):
        self._send_empty(204, {'Allow': 'POST, GET, DELETE, OPTIONS'})

    def do_GET(self):
        if not self._host_ok():
            self._send_empty(403)
            return
        if self.path.split('?', 1)[0] == '/health':
            info = status()
            self._send_json(200, {
                'ok': True, 'service': 'axi-desktop-pet', 'agent': AGENT,
                'pid': os.getpid(), 'port': info.get('port', DEFAULT_PORT),
                'root': str(ROOT),
            })
            return
        if self.path.split('?', 1)[0] == MCP_PATH:
            self._send_empty(405, {'Allow': 'POST, DELETE, OPTIONS'})
            return
        self._send_empty(404)

    def do_DELETE(self):
        if not self._host_ok():
            self._send_empty(403)
            return
        if self.path.split('?', 1)[0] == MCP_PATH:
            self._send_empty(204)
        else:
            self._send_empty(404)

    def do_POST(self):
        if not self._host_ok():
            self._send_empty(403)
            return
        if self.path.split('?', 1)[0] != MCP_PATH:
            self._send_empty(404)
            return
        try:
            raw = self._read_body()
            payload = json.loads(raw.decode('utf-8')) if raw else None
        except (ValueError, UnicodeDecodeError) as exc:
            self._send_json(400, {'jsonrpc': '2.0', 'id': None,
                                  'error': {'code': -32700, 'message': 'Parse error: ' + str(exc)}})
            return
        if payload is None:
            self._send_empty(400)
            return
        if isinstance(payload, list):
            replies = [reply for reply in (_dispatch(item) for item in payload) if reply is not None]
            if not replies:
                self._send_empty(202)
                return
            self._reply(replies)
            return
        reply = _dispatch(payload)
        if reply is None:
            self._send_empty(202)
            return
        self._reply(reply)

    def _reply(self, reply):
        accept = (self.headers.get('Accept') or '').lower()
        wants_sse = ('text/event-stream' in accept and 'application/json' not in accept
                     and '*/*' not in accept)
        if wants_sse:
            data = json.dumps(reply, ensure_ascii=False)
            body = ('event: message\ndata: ' + data + '\n\n').encode('utf-8')
            self._send_bytes(200, body, 'text/event-stream; charset=utf-8')
        else:
            self._send_json(200, reply)


class _HttpServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def start(port=DEFAULT_PORT, fallback=True):
    """Start the loopback MCP server or return the already running one for this process."""
    global _SERVER
    with _LOCK:
        if _SERVER is not None:
            return status() or {'url': url(_SERVER.server_address[1]),
                                'port': _SERVER.server_address[1], 'pid': os.getpid()}
        last_exc = None
        tries = PORT_TRIES if fallback else 1
        for candidate in range(int(port), int(port) + tries):
            try:
                server = _HttpServer((HOST, candidate), _Handler)
            except OSError as exc:
                last_exc = exc
                continue
            thread = threading.Thread(target=server.serve_forever,
                                      name='axi-mcp-http', daemon=True)
            thread.start()
            _SERVER = server
            info = {'url': url(candidate), 'port': candidate, 'host': HOST,
                    'path': MCP_PATH, 'pid': os.getpid(), 'agent': AGENT,
                    'started': time.time(), 'version': VERSION}
            try:
                _write_status(info)
            except OSError:
                pass
            return info
        raise OSError('豆包本机连接端口无法使用：%s' % (last_exc or 'port busy'))


def stop():
    """Stop the server in this process and clear its status file."""
    global _SERVER
    with _LOCK:
        server, _SERVER = _SERVER, None
        if server is None:
            return
        try:
            server.shutdown()
        except Exception:
            pass
        try:
            server.server_close()
        except Exception:
            pass
    _remove_status(os.getpid())


def health(url_value=None, timeout=1.2):
    """Return the /health JSON object when the AXI server answers, else None."""
    target = url_value or current_url()
    if '/mcp' in target:
        base = target.split('/mcp', 1)[0]
    else:
        base = target.rstrip('/')
    try:
        with urllib.request.urlopen(base + '/health', timeout=timeout) as resp:
            if resp.status != 200:
                return None
            data = json.loads(resp.read().decode('utf-8'))
            return data if isinstance(data, dict) and data.get('ok') else None
    except Exception:
        return None


def ensure_running():
    """Make sure this process owns a healthy loopback endpoint; return its info."""
    info = status()
    if _SERVER is not None:
        port = _SERVER.server_address[1]
        return {**info, 'url': url(port), 'port': port, 'pid': os.getpid()}
    # Reuse only a server started by this very process (for example when the
    # wizard started it before main()); a stale file from an earlier run is ignored.
    if info.get('pid') == os.getpid() and health(info.get('url')):
        return info
    return start(DEFAULT_PORT)


def rpc(method, params=None, url_value=None, timeout=3.0, request_id=1):
    target = url_value or current_url()
    payload = {'jsonrpc': '2.0', 'method': method}
    if request_id is not None:
        payload['id'] = request_id
    if params is not None:
        payload['params'] = params
    req = urllib.request.Request(
        target, data=json.dumps(payload).encode('utf-8'), method='POST',
        headers={'Content-Type': 'application/json',
                 'Accept': 'application/json, text/event-stream'})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = resp.read().decode('utf-8')
        ctype = resp.headers.get('Content-Type', '')
        if 'text/event-stream' in ctype:
            lines = [line[5:].strip() for line in body.splitlines() if line.startswith('data:')]
            return json.loads(lines[-1]) if lines else {}
        return json.loads(body) if body else {}


def probe(url_value=None, timeout=3.0):
    """Exercise the real Doubao HTTP path: initialize, tools/list, 3/3 tools."""
    info = ensure_running()
    target = url_value or info.get('url') or current_url()
    init = rpc('initialize', {
        'protocolVersion': '2025-11-25', 'capabilities': {},
        'clientInfo': {'name': 'axi-local-check', 'version': VERSION},
    }, url_value=target, timeout=timeout, request_id=1)
    server = ((init or {}).get('result') or {}).get('serverInfo') or {}
    if server.get('name') != 'axi-desktop-pet':
        raise RuntimeError('豆包本機 MCP 服務回應不正確：serverInfo 不符')
    listed = rpc('tools/list', {}, url_value=target, timeout=timeout, request_id=2)
    tools = {t.get('name') for t in (((listed or {}).get('result') or {}).get('tools') or [])
             if isinstance(t, dict)}
    required = {'axi_notify', 'axi_deleted', 'axi_verify'}
    missing = sorted(required - tools)
    if missing:
        raise RuntimeError('豆包本機 MCP 工具清單不完整：' + ', '.join(missing))
    return True


atexit.register(stop)