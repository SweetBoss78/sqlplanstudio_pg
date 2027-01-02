"""A minimal MCP tool server on 127.0.0.1, protected by a per-run token.

It lets a local AI CLI call functions of this process. Only one JSON response
per request is needed, so event streams and sessions are not offered.
"""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import hmac
import json
import secrets
import threading


MAX_REQUEST = 1024 * 1024


class MCPToolServer:
    def __init__(self, name, tools, call):
        """tools: {name: {description, inputSchema}}; call(name, arguments) returns JSON data."""
        self.token = secrets.token_urlsafe(32)
        self._name, self._tools, self._call = name, tools, call
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_arguments):
                pass

            def _reply(self, status, value=None):
                body = b'' if value is None else json.dumps(value, ensure_ascii=False, default=str).encode('utf-8')
                self.send_response(status)
                if body:
                    self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                self._reply(405)

            do_DELETE = do_GET

            def do_POST(self):
                expected = 'Bearer ' + owner.token
                if not hmac.compare_digest(self.headers.get('Authorization', '').encode(), expected.encode()):
                    return self._reply(401)
                try:
                    length = int(self.headers.get('Content-Length', 0))
                    if not 0 < length <= MAX_REQUEST:
                        return self._reply(413)
                    request = json.loads(self.rfile.read(length))
                    method = request['method']
                except (ValueError, KeyError, TypeError):
                    return self._reply(400)
                if 'id' not in request:
                    return self._reply(202)
                self._reply(200, {'jsonrpc': '2.0', 'id': request['id'],
                                  **owner._answer(method, request.get('params') or {})})

        self._server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self._server.daemon_threads = True
        self.url = f'http://127.0.0.1:{self._server.server_address[1]}/mcp'
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    def _answer(self, method, parameters):
        if method == 'initialize':
            return {'result': {'protocolVersion': parameters.get('protocolVersion', '2025-06-18'),
                               'capabilities': {'tools': {}},
                               'serverInfo': {'name': self._name, 'version': '1'}}}
        if method == 'ping':
            return {'result': {}}
        if method == 'tools/list':
            return {'result': {'tools': [{'name': name, **item} for name, item in self._tools.items()]}}
        if method == 'tools/call':
            try:
                value, failed = self._call(parameters.get('name'), parameters.get('arguments') or {}), False
            except Exception as error:  # Tool failures are answers for the AI, not server failures.
                value, failed = {'error': str(error).strip()[:1000] or type(error).__name__}, True
            text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
            return {'result': {'content': [{'type': 'text', 'text': text}], 'isError': failed}}
        return {'error': {'code': -32601, 'message': 'Method not found'}}

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, *_error):
        self._server.shutdown()
        self._server.server_close()
