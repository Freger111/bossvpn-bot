"""HTTP-прокси подписок: отдаёт sub-контент панели 3x-ui через домен бота.

Позволяет раздавать подписки по https://<домен-бота>/sub/<subId> —
нужен, когда порт панели подписок недоступен у клиентов.
"""
from __future__ import annotations

import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from . import config

HOP_HEADERS = {"connection", "keep-alive", "proxy-authenticate",
               "proxy-authorization", "te", "trailers",
               "transfer-encoding", "upgrade", "host", "content-length"}


class SubProxy(BaseHTTPRequestHandler):
    server_version = "SubProxy/1.0"
    db = None  # задаётся в start()

    def _text(self, body: bytes, code: int = 200) -> None:
        self.send_response(code)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _freekassa(self) -> None:
        """Уведомление FreeKassa об оплате -> помечаем заказ оплаченным."""
        from urllib.parse import parse_qs
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length).decode("utf-8", "replace")
        par = parse_qs(body)

        def g(k: str) -> str:
            return (par.get(k) or [""])[0]

        mid, amount = g("MERCHANT_ID"), g("AMOUNT")
        oid, sign = g("MERCHANT_ORDER_ID"), g("SIGN")
        try:
            from . import payments
            ok = payments.freekassa_verify(config.FREEKASSA_ID, config.FREEKASSA_SECRET,
                                           amount, oid, sign)
        except Exception:
            ok = False
        if ok and self.db is not None:
            try:
                self.db.set_status(int(oid), "fk_paid")
            except Exception as exc:
                print("freekassa webhook:", exc)
        self._text(b"YES" if ok else b"NO")

    def _proxy(self) -> None:
        parts = urlsplit(self.path)
        if parts.path not in ("/", "/healthz") and not parts.path.startswith("/sub/"):
            self.send_error(404, "not found")
            return
        if parts.path in ("/", "/healthz"):
            body = b"ok"
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        subid = parts.path[len("/sub/"):].strip("/")
        if not subid or "/" in subid:
            self.send_error(404, "not found")
            return
        upstream = config.SUB_UPSTREAM.rstrip("/") + "/" + subid + ("?" + parts.query if parts.query else "")

        headers = {k: v for k, v in self.headers.items()
                   if k.lower() not in HOP_HEADERS}
        req = urllib.request.Request(upstream, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                body = resp.read()
                self.send_response(resp.status)
                for key, value in resp.headers.items():
                    if key.lower() not in HOP_HEADERS:
                        self.send_header(key, value)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
        except urllib.error.HTTPError as exc:
            body = exc.read() or b""
            self.send_response(exc.code)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except Exception as exc:
            body = f"upstream error: {exc}".encode()
            self.send_response(502)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    do_GET = _proxy
    do_HEAD = _proxy

    def do_POST(self) -> None:
        if urlsplit(self.path).path == "/freekassa":
            self._freekassa()
            return
        self.send_error(404, "not found")

    def log_message(self, fmt, *args) -> None:  # тихие логи
        pass


def serve() -> None:
    port = config.SUB_PORT
    if not port:
        return
    try:
        server = ThreadingHTTPServer(("0.0.0.0", port), SubProxy)
    except OSError as exc:
        print(f"sub-proxy: не удалось слушать порт {port}: {exc}")
        return
    print(f"sub-proxy: http://0.0.0.0:{port}/sub/<subId>  |  /freekassa")
    server.serve_forever()


def start(db=None) -> None:
    if db is not None:
        SubProxy.db = db
    if not config.SUB_PORT:
        return
    threading.Thread(target=serve, daemon=True).start()
