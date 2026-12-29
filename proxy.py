#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""bisheng-reverse-proxy - 最小可运行的毕昇工作台反向代理（仅标准库）。

功能：
  * 强制保留上游 Host 头（上游按 Host 路由，Host 不匹配会被直接断连）
  * 剥离 X-Frame-Options / Content-Security-Policy，方便 iframe 嵌入
  * chunked 流式转发（SSE / 长回答不缓冲）
  * 可选 --rewrite：把响应文本里写死的上游域名替换成对外域名
  * 不支持 WebSocket（需要 WS 请用 nginx / caddy 版）

示例：
  python proxy.py --upstream chat.example.edu.cn --port 8787
  python proxy.py --upstream chat.example.edu.cn --port 8787 \
      --public-host 127.0.0.1:8787 --rewrite
"""

from __future__ import annotations

import argparse
import http.client
import http.server
import re
import ssl
import sys
import urllib.parse

HOP_BY_HOP = {
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailers",
    "transfer-encoding",
    "upgrade",
}

TEXTUAL = re.compile(
    r"^(text/|application/(json|javascript|xml|x-www-form-urlencoded))", re.I
)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="bisheng-reverse-proxy (stdlib)")
    p.add_argument("--listen", default="127.0.0.1", help="监听地址（默认 127.0.0.1）")
    p.add_argument("--port", type=int, default=8787, help="监听端口（默认 8787）")
    p.add_argument("--upstream", default="chat.example.edu.cn", help="上游域名（同时作为 Host 头）")
    p.add_argument("--upstream-port", type=int, default=0, help="上游端口（默认按 scheme：443/80）")
    p.add_argument("--scheme", default="https", choices=["http", "https"])
    p.add_argument("--public-host", default="", help="对外 host[:port]，用于 Location / Set-Cookie 改写")
    p.add_argument("--rewrite", action="store_true", help="改写响应文本里写死的上游域名")
    p.add_argument("--timeout", type=float, default=300.0, help="上游超时秒数（默认 300）")
    return p


class ProxyHandler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "bisheng-reverse-proxy"

    upstream_host = "chat.example.edu.cn"
    upstream_port = 443
    scheme = "https"
    public_host = ""
    rewrite = False
    timeout = 300.0

    # ---- 统一的请求入口 ----
    def do_GET(self):
        self._proxy()

    def do_HEAD(self):
        self._proxy()

    def do_POST(self):
        self._proxy()

    def do_PUT(self):
        self._proxy()

    def do_PATCH(self):
        self._proxy()

    def do_DELETE(self):
        self._proxy()

    def do_OPTIONS(self):
        self._proxy()

    def log_message(self, fmt, *args):
        sys.stderr.write("[proxy] %s %s\n" % (self.address_string(), fmt % args))

    # ---- 内部 ----
    def _connection(self):
        if self.scheme == "https":
            ctx = ssl.create_default_context()
            return http.client.HTTPSConnection(
                self.upstream_host, self.upstream_port, context=ctx, timeout=self.timeout
            )
        return http.client.HTTPConnection(
            self.upstream_host, self.upstream_port, timeout=self.timeout
        )

    def _rewrite_host(self, value: str) -> str:
        if not self.public_host:
            return value
        return value.replace(self.upstream_host, self.public_host)

    def _proxy(self):
        u = urllib.parse.urlsplit(self.path)
        path = u.path or "/"
        if u.query:
            path += "?" + u.query

        headers = {}
        for k, v in self.headers.items():
            lk = k.lower()
            if lk in HOP_BY_HOP or lk == "host":
                continue
            headers[k] = v
        headers["Host"] = self.upstream_host
        if self.rewrite:
            headers["Accept-Encoding"] = "identity"

        body = None
        cl = self.headers.get("Content-Length")
        if cl:
            try:
                body = self.rfile.read(int(cl))
            except ValueError:
                body = None

        conn = self._connection()
        try:
            conn.request(self.command, path, body=body, headers=headers)
            resp = conn.getresponse()
        except Exception as e:  # noqa: BLE001
            self.send_error(502, "upstream error: %s" % e)
            return

        ctype = resp.getheader("Content-Type") or ""
        rewritable = self.rewrite and bool(TEXTUAL.match(ctype))

        data = None
        if rewritable:
            data = resp.read()
            if self.public_host:
                data = data.replace(
                    self.upstream_host.encode(), self.public_host.encode()
                )

        self.log_request(resp.status)
        self.send_response_only(resp.status, resp.reason)
        self.send_header("Date", self.date_time_string())
        for k, v in resp.getheaders():
            lk = k.lower()
            if lk in HOP_BY_HOP or lk in ("content-length", "date", "server"):
                continue
            if lk in ("x-frame-options", "content-security-policy"):
                continue
            if lk in ("location", "set-cookie") and self.public_host:
                v = self._rewrite_host(v)
            self.send_header(k, v)

        no_body = (
            self.command == "HEAD"
            or resp.status in (204, 304)
            or 100 <= resp.status < 200
        )
        if no_body:
            self.end_headers()
            resp.close()
            conn.close()
            return

        if data is not None:
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        else:
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            try:
                while True:
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    self.wfile.write(b"%x\r\n" % len(chunk) + chunk + b"\r\n")
                    self.wfile.flush()
                self.wfile.write(b"0\r\n\r\n")
                self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                pass
        resp.close()
        conn.close()


def main() -> int:
    args = build_parser().parse_args()
    ProxyHandler.upstream_host = args.upstream
    ProxyHandler.upstream_port = args.upstream_port or (
        443 if args.scheme == "https" else 80
    )
    ProxyHandler.scheme = args.scheme
    ProxyHandler.rewrite = args.rewrite
    ProxyHandler.timeout = args.timeout
    if args.rewrite and not args.public_host:
        ProxyHandler.public_host = "%s:%d" % (args.listen, args.port)
    else:
        ProxyHandler.public_host = args.public_host

    httpd = http.server.ThreadingHTTPServer((args.listen, args.port), ProxyHandler)
    print(
        "[proxy] http://%s:%d -> %s://%s  (Host: %s)"
        % (args.listen, args.port, args.scheme, args.upstream, args.upstream)
    )
    print("[proxy] Ctrl+C 停止")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
