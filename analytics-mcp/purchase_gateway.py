"""Private, read-only HTTP boundary for approved purchase snapshots.

This process has no Firefly token. The analytics service does not mount receipt
state. Only the two fixed queries are exposed, not arbitrary SQL or files.
"""
import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlsplit, parse_qs
import purchases


def dispatch(path):
    if len(path) > 4096:
        raise ValueError('Query too long')
    u = urlsplit(path)
    if u.path not in ('/history', '/prices', '/health') or u.netloc or u.scheme:
        return 404, {'status': 'not_found'}
    q = parse_qs(u.query, keep_blank_values=True, max_num_fields=8)
    if any(len(v) != 1 for v in q.values()):
        raise ValueError('Repeated query parameter')
    args = {k: v[0] for k, v in q.items()}
    if u.path == '/health':
        if args: raise ValueError('Unexpected parameter')
        return 200, {'status': 'ok'}
    allowed = {'start', 'end', 'barcode'}
    if u.path == '/history':
        allowed |= {'merchant', 'product', 'page', 'limit'}
    required = {'start', 'end'} | ({'barcode'} if u.path == '/prices' else set())
    if not required <= args.keys() or not args.keys() <= allowed:
        raise ValueError('Invalid query parameters')
    for key in ('page', 'limit'):
        if key in args: args[key] = int(args[key])
    return 200, (purchases.history_local(**args) if u.path == '/history' else purchases.prices_local(**args))


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        # Never log query strings (which can include product names).
        pass

    def reply(self, status, value):
        data = json.dumps(value, ensure_ascii=False).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        try:
            status, value = dispatch(self.path)
        except (ValueError, TypeError):
            status, value = 400, {'status': 'invalid_query'}
        except Exception:
            status, value = 503, {'status': 'unavailable'}
        self.reply(status, value)

    def do_POST(self): self.reply(405, {'status': 'method_not_allowed'})
    do_PUT = do_PATCH = do_DELETE = do_POST


class Server(HTTPServer):
    def get_request(self):
        sock, addr = super().get_request()
        sock.settimeout(10)
        return sock, addr


if __name__ == '__main__':
    Server(('0.0.0.0', 8090), Handler).serve_forever()
