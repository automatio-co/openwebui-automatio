import asyncio
import importlib.util
import inspect
import json
import re
from pathlib import Path

import httpx
import pytest

SOURCE = Path(__file__).parents[1] / "automatio.py"


@pytest.fixture
def module():
    spec = importlib.util.spec_from_file_location("automatio_tool", SOURCE)
    loaded = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loaded)
    return loaded


@pytest.fixture
def make(module, monkeypatch):
    """A toolkit whose requests go to `answer`, and the list of those requests."""

    def build(answer, key="shared"):
        sent = []

        def handle(request):
            sent.append(request)
            return answer(request)

        real = httpx.AsyncClient
        monkeypatch.setattr(module.httpx, "AsyncClient", lambda **k: real(transport=httpx.MockTransport(handle), **k))

        async def no_wait(_):
            pass

        monkeypatch.setattr(module.asyncio, "sleep", no_wait)
        tools = module.Tools()
        tools.valves = tools.Valves(api_key=key)
        return tools, sent

    return build


def data(**fields):
    return httpx.Response(200, json={"success": True, "data": fields})


def collect():
    events = []

    async def emit(event):
        events.append(event)

    return events, emit


def test_header_and_method_rules(module):
    head = SOURCE.read_text().split('"""')[1]
    fields = dict(re.findall(r"^(\w+): (.+)$", head, re.MULTILINE))
    assert {"title", "author", "description", "version", "license"} <= fields.keys()
    names = [n for n, f in inspect.getmembers(module.Tools(), inspect.ismethod) if not n.startswith("_")]
    assert names == ["get_task", "read_web_page", "run_task", "search_web", "take_screenshot"]
    for name in names:
        method = getattr(module.Tools, name)
        assert inspect.iscoroutinefunction(method)
        shown = [p for p in inspect.signature(method).parameters if p != "self" and not p.startswith("__")]
        assert re.findall(r":param (\w+):", method.__doc__) == shown


def test_search_cites_its_pages(make):
    rows = [{"title": "A", "url": "https://a.example", "description": "about a", "date": None}, {"title": "no address"}]
    tools, sent = make(lambda r: data(results=rows))
    tools.valves.country = "de"
    events, emit = collect()
    found = asyncio.run(tools.search_web("cats", __event_emitter__=emit))
    assert found == {"results": [{"title": "A", "url": "https://a.example", "description": "about a"}]}
    assert json.loads(sent[0].content) == {"query": "cats", "country": "de"}
    assert [e["type"] for e in events] == ["source"]


def test_a_persons_own_key_comes_first(make):
    tools, sent = make(lambda r: data(results=[]))
    asyncio.run(tools.search_web("q", __user__={"valves": tools.UserValves(api_key="own")}))
    asyncio.run(tools.search_web("q", __user__={"valves": tools.UserValves()}))
    assert [r.headers["authorization"] for r in sent] == ["Bearer own", "Bearer shared"]


def test_without_a_key_nothing_is_sent(make):
    tools, sent = make(lambda r: data(), key="  ")
    assert "No Automatio API key" in asyncio.run(tools.read_web_page("https://a.example"))
    assert sent == []


def test_long_page_is_cut_and_says_so(make):
    tools, _ = make(lambda r: data(title="T", content="x" * 900))
    tools.valves.max_page_chars = 500
    assert asyncio.run(tools.read_web_page("https://a.example")).endswith("[The first 500 of 900 characters.]")


def test_refusal_reaches_the_model_and_is_not_repeated(make):
    body = {"error": "Out of credits.", "remedy": {"action": "Add credits."}}
    tools, sent = make(lambda r: httpx.Response(402, json=body))
    assert asyncio.run(tools.search_web("q")) == "Automatio refused the call (402): Out of credits. Add credits."
    assert len(sent) == 1


def test_task_is_followed_to_its_end(make):
    answers = iter(
        [
            httpx.Response(502, text="gateway"),
            httpx.Response(202, json={"jobId": "t/1", "status": "running"}),
            httpx.Response(200, json={"status": "running"}),
            httpx.Response(200, json={"status": "completed", "result": "144"}),
        ]
    )
    tools, sent = make(lambda r: next(answers))
    events, emit = collect()
    done = asyncio.run(tools.run_task("12 times 12", __event_emitter__=emit))
    assert done == {"task_id": "t/1", "status": "completed", "result": "144"}
    first, again = (json.loads(r.content)["idempotencyKey"] for r in sent[:2])
    assert first == again
    assert sent[2].url.raw_path.endswith(b"/agent/t%2F1")
    assert [e["data"]["done"] for e in events] == [False, True]


def test_task_past_its_limit_comes_back_running(make):
    replies = iter([httpx.Response(202, json={"jobId": "t1"})])
    tools, _ = make(lambda r: next(replies, httpx.Response(200, json={"status": "running"})))
    tools.valves = tools.Valves(api_key="k").model_copy(update={"max_task_seconds": 1})
    assert asyncio.run(tools.run_task("long"))["status"] == "running"


def test_unreachable_service(make):
    def broken(request):
        raise httpx.ConnectError("down", request=request)

    tools, sent = make(broken)
    assert asyncio.run(tools.get_task("t1")) == "Could not reach Automatio: ConnectError"
    assert len(sent) == 3
