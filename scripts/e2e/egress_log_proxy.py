"""Egress witness for live tests: a CONNECT-only proxy that logs every tunnel a process opens.

Point the gateway's web proxy at it (VECTOR_WEB_PROXY_URL=http://127.0.0.1:<port>); each CONNECT
is appended to the log as one JSON line {"t": unix time, "target": "host:port"} *before* it is
forwarded to the upstream proxy (or connected directly). The log is therefore independent proof of
when, and to where, the process reached the network; it does not read or alter tunnel contents.

  python scripts/e2e/egress_log_proxy.py --port 8899 --log egress.jsonl [--upstream 127.0.0.1:37947]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import time
from pathlib import Path


async def pipe(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
    try:
        while data := await r.read(65536):
            w.write(data)
            await w.drain()
    except (ConnectionError, asyncio.CancelledError):
        pass
    finally:
        w.close()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--log", required=True)
    ap.add_argument("--upstream", help="host:port of the next proxy; direct when omitted")
    args = ap.parse_args()
    log = Path(args.log)

    async def handle(cr: asyncio.StreamReader, cw: asyncio.StreamWriter) -> None:
        head = await cr.readuntil(b"\r\n\r\n")
        line = head.split(b"\r\n", 1)[0].decode("latin-1")
        method, target, _ = [*line.split(" "), "", ""][:3]
        # written synchronously before forwarding, on purpose: the record must exist first
        with log.open("a", encoding="utf-8") as f:  # noqa: ASYNC230
            f.write(json.dumps({"t": time.time(), "method": method, "target": target}) + "\n")
        if method != "CONNECT":
            cw.write(b"HTTP/1.1 405 Method Not Allowed\r\n\r\n")
            cw.close()
            return
        if args.upstream:
            h, p = args.upstream.rsplit(":", 1)
            ur, uw = await asyncio.open_connection(h, int(p))
            uw.write(head)  # the same CONNECT, forwarded
            await uw.drain()
        else:
            h, p = target.rsplit(":", 1)
            ur, uw = await asyncio.open_connection(h, int(p))
            cw.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
            await cw.drain()
        await asyncio.gather(pipe(cr, uw), pipe(ur, cw))

    async def serve() -> None:
        server = await asyncio.start_server(handle, "127.0.0.1", args.port)
        async with server:
            await server.serve_forever()

    asyncio.run(serve())


if __name__ == "__main__":
    main()
