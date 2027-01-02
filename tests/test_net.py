"""A new connection that hangs is tried again; a request that was sent is not."""
import asyncio

import pytest

from desk import net


def serve(handler):
    async def go():
        s = await asyncio.start_server(handler, "127.0.0.1", 0)
        return s, s.sockets[0].getsockname()[1]
    return go()


def test_opening_is_tried_again(monkeypatch):
    import httpx2, httpcore2
    real, fails = httpcore2.AnyIOBackend.connect_tcp if hasattr(httpcore2, "AnyIOBackend") else None, [2]
    if real is None:
        pytest.skip("no backend to break")

    async def connect(self, *a, **k):
        if fails[0]:
            fails[0] -= 1
            raise httpcore2.ConnectTimeout("hung")
        return await real(self, *a, **k)

    async def answer(r, w):
        await r.readuntil(b"\r\n\r\n"); w.write(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok"); await w.drain()

    async def main():
        monkeypatch.setattr(httpcore2.AnyIOBackend, "connect_tcp", connect)
        s, port = await serve(answer)
        async with net.client({}) as c:
            assert (await c.get(f"http://127.0.0.1:{port}/")).text == "ok"
        s.close()
    asyncio.run(main()); assert fails == [0]


def test_a_sent_request_is_not_sent_twice():
    seen = []

    async def drop(r, w):
        await r.readuntil(b"\r\n\r\n"); seen.append(1); w.close()

    async def main():
        s, port = await serve(drop)
        async with net.client({}) as c:
            with pytest.raises(Exception):
                await c.post(f"http://127.0.0.1:{port}/", content=b"x")
        s.close()
    asyncio.run(main()); assert seen == [1]
