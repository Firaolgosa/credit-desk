"""The HTTP client both links to Sim Hours use.

On 2 January one new connection in four to the server hung, while open ones worked. The library's own client closes a connection after 5 idle seconds, waits 30 seconds
for a new one and doesn't try again, so a week opened many and each could stall. Only opening is tried again here: nothing has been sent by then, so nothing is done twice."""
import httpx2

OPEN_S, TRIES, KEEP_S = 4, 5, 45


def client(headers):
    return httpx2.AsyncClient(
        headers=headers, timeout=httpx2.Timeout(30, connect=OPEN_S, read=300),
        transport=httpx2.AsyncHTTPTransport(retries=TRIES, limits=httpx2.Limits(max_connections=100, max_keepalive_connections=20, keepalive_expiry=KEEP_S)))
