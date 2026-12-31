"""The model client's order of services, against a made-up service."""
import asyncio, json

import httpx, pytest

from desk import llm


def ask(monkeypatch, status):
    """status: address -> HTTP status. Returns the answer and the models asked, in order."""
    asked = []
    for k, v in {"LLM_BASE_URL": "https://main.test", "LLM_API_KEY": "a", "LLM_MODEL": "m1", "LLM_FALLBACK_MODEL": "m2",
                 "LLM_BACKUP_BASE_URL": "https://backup.test", "LLM_BACKUP_API_KEY": "b", "LLM_BACKUP_MODEL": "m3", "LLM_RPM": ""}.items():
        monkeypatch.setenv(k, v)

    def reply(req):
        asked.append((json.loads(req.content)["model"], req.headers["authorization"]))
        return httpx.Response(status[req.url.host], json={"choices": [{"message": {"content": "{\"ok\": 1}"}}]})

    async def go():
        llm._clients.clear(); llm._resting.clear()
        llm._clients[asyncio.get_running_loop()] = httpx.AsyncClient(transport=httpx.MockTransport(reply))
        return await llm.chat_json("s", "u", 5)
    try:
        return asyncio.run(go()), asked
    finally:
        llm._clients.clear()


def test_the_main_service_is_asked_first(monkeypatch):
    (out, info), asked = ask(monkeypatch, {"main.test": 200, "backup.test": 200})
    assert out == {"ok": 1} and asked == [("m1", "Bearer a")]


@pytest.mark.parametrize("code,order", [(429, ["m1", "m2", "m3"]), (401, ["m1", "m3"]), (402, ["m1", "m3"])])
def test_the_backup_answers_with_its_own_key(monkeypatch, code, order):
    (out, info), asked = ask(monkeypatch, {"main.test": code, "backup.test": 200})
    assert [m for m, _ in asked] == order and asked[-1][1] == "Bearer b" and info["model"] == "m3"


def test_a_refused_key_on_both_is_reported(monkeypatch):
    with pytest.raises(RuntimeError, match="refused the key"):
        ask(monkeypatch, {"main.test": 401, "backup.test": 401})
