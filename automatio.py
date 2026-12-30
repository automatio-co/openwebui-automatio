"""
title: Automatio
author: Automatio
author_url: https://automatio.ai
git_url: https://github.com/automatio-co/openwebui-automatio
description: Search the web, read a page, take a screenshot, or hand a longer task to a separate Automatio agent and get its written answer.
version: 1.0.0
license: MIT
"""

import asyncio
import time
import uuid
from typing import Any, Literal
from urllib.parse import quote

import httpx
from pydantic import BaseModel, Field

API = "https://automatio.ai/api/v1"
KEYS = "https://automatio.ai/integrations?tab=api-keys"


class _Refused(Exception):
    """A call that brought no result. Its text goes to the model."""


class Tools:
    class Valves(BaseModel):
        api_key: str = Field(
            "",
            description=f"Automatio API key, used for everyone who has no key of their own. Create one at {KEYS}",
            json_schema_extra={"input": {"type": "password"}},
        )
        country: str = Field("", description="Two-letter country code for local search results, for example de")
        language: str = Field("", description="Two-letter language code of the search results, for example en")
        max_page_chars: int = Field(20000, ge=500, description="Characters of a page handed to the model")
        max_task_seconds: int = Field(
            600, ge=10, description="How long run_task waits. A longer task keeps running, and get_task reads it later"
        )

    class UserValves(BaseModel):
        api_key: str = Field(
            "",
            description=f"Your own Automatio API key. Create one at {KEYS}",
            json_schema_extra={"input": {"type": "password"}},
        )

    def __init__(self):
        self.valves = self.Valves()

    async def search_web(self, query: str, __user__: dict | None = None, __event_emitter__: Any = None) -> str | dict:
        """
        Search the web. Returns the title, address, date and a short preview of each page found.
        :param query: The search words.
        """
        body = {"query": query, "country": self.valves.country.strip(), "language": self.valves.language.strip()}
        try:
            data = await self._tool("web_search", {k: v for k, v in body.items() if v}, __user__)
        except _Refused as reason:
            return str(reason)
        found = [
            {k: row[k] for k in ("title", "url", "date", "description") if row.get(k)}
            for row in data.get("results") or []
            if row.get("url")
        ]
        for page in found:
            await _source(__event_emitter__, page.get("title") or page["url"], page["url"], page.get("description", ""))
        return {"results": found} if found else "No results for that query."

    async def read_web_page(self, url: str, __user__: dict | None = None, __event_emitter__: Any = None) -> str:
        """
        Read the main text of one web page, for example one that a search found.
        :param url: The full address of the page, starting with https://.
        """
        try:
            data = await self._tool("web_read_url", {"url": url}, __user__)
        except _Refused as reason:
            return str(reason)
        text, limit = data.get("content") or "", self.valves.max_page_chars
        if not text:
            return "The page has no readable text."
        await _source(__event_emitter__, data.get("title") or url, url, text[:limit])
        if len(text) > limit:
            return f"{text[:limit]}\n\n[The first {limit} of {len(text)} characters.]"
        return text

    async def take_screenshot(
        self, url: str, device: Literal["desktop", "tablet", "mobile"] = "desktop", __user__: dict | None = None
    ) -> str:
        """
        Take a picture of a web page. Returns a link to the picture, which works for a limited time.
        :param url: The full address of the page, starting with https://.
        :param device: The screen size of the picture.
        """
        try:
            data = await self._tool("web_screenshot", {"url": url, "device": device}, __user__)
        except _Refused as reason:
            return str(reason)
        link = data.get("screenshotUrl")
        return f"![Screenshot of {url}]({link})" if link else "Automatio returned no picture."

    async def run_task(self, goal: str, __user__: dict | None = None, __event_emitter__: Any = None) -> str | dict:
        """
        Hand a longer job to a separate agent that searches and reads the web on its own and writes the answer.
        It takes minutes. A result with the status "running" is not finished yet: get_task reads it later.
        :param goal: What the agent finds out or writes, with everything it needs to know, because it does not see this chat.
        """
        try:
            # The key lets a repeated request return the same task instead of starting a second one.
            started = await self._call(
                "POST", "/agent", __user__, {"goal": goal, "idempotencyKey": f"openwebui-{uuid.uuid4()}"}, repeat=True
            )
            task_id = started.get("jobId")
            if not task_id:
                return "Automatio returned an answer without a task id."
            begun = time.monotonic()
            while True:
                task = await self._task(task_id, __user__)
                spent = time.monotonic() - begun
                if task["status"] != "running" or spent + 5 > self.valves.max_task_seconds:
                    break
                await _status(__event_emitter__, f"Automatio is working ({int(spent)} s)", done=False)
                await asyncio.sleep(5)
        except _Refused as reason:
            await _status(__event_emitter__, "The Automatio task brought no result", done=True)
            return str(reason)
        await _status(__event_emitter__, f"Automatio task: {task['status']}", done=True)
        return task

    async def get_task(self, task_id: str, __user__: dict | None = None) -> str | dict:
        """
        Read the state of an earlier task and, once it has ended, its result.
        :param task_id: The task_id that run_task returned.
        """
        try:
            return await self._task(task_id, __user__)
        except _Refused as reason:
            return str(reason)

    async def _task(self, task_id: str, user: dict | None) -> dict:
        body = await self._call("GET", f"/agent/{quote(task_id, safe='')}", user, repeat=True)
        return {"task_id": task_id, "status": body.get("status") or "unknown", "result": body.get("result") or ""}

    async def _tool(self, name: str, params: dict, user: dict | None) -> dict:
        body = await self._call("POST", f"/tools/{name}", user, params)
        data = body.get("data")
        if body.get("success") is False or not isinstance(data, dict):
            said = body.get("error")
            raise _Refused(said if isinstance(said, str) else "Automatio returned an answer without data.")
        return data

    async def _call(self, method: str, path: str, user: dict | None, body: dict | None = None, repeat: bool = False):
        own = getattr((user or {}).get("valves"), "api_key", "")
        key = (own or self.valves.api_key).strip()
        if not key:
            raise _Refused(f"No Automatio API key is set. Add one in this tool's Valves. Keys are made at {KEYS}")
        if not (key.isascii() and key.isprintable()):
            raise _Refused("The Automatio API key holds a character no key has. Copy it again.")
        # httpx follows no redirects by default, so the key goes to automatio.ai only.
        async with httpx.AsyncClient(timeout=90) as http:
            for attempt in (1, 2, 3):
                try:
                    answer = await http.request(
                        method, API + path, json=body, headers={"Authorization": f"Bearer {key}"}
                    )
                except httpx.TransportError as error:
                    answer, reason = None, f"Could not reach Automatio: {type(error).__name__}"
                # A search or a page read costs credits each time, so it is not repeated by itself.
                if attempt == 3 or not repeat or (answer is not None and answer.status_code < 500):
                    break
                await asyncio.sleep(attempt)
        if answer is None:
            raise _Refused(reason)
        try:
            said = answer.json()
        except ValueError:
            said = None
        if not isinstance(said, dict):
            raise _Refused(f"Automatio returned an answer in an unexpected shape (HTTP {answer.status_code}).")
        if not answer.is_success:
            remedy = said.get("remedy") if isinstance(said.get("remedy"), dict) else {}
            parts = [said.get("error"), remedy.get("action"), remedy.get("url")]
            text = " ".join(part for part in parts if isinstance(part, str))
            raise _Refused(f"Automatio refused the call ({answer.status_code}): {text or 'no reason given'}")
        return said


async def _status(emit: Any, text: str, done: bool) -> None:
    if emit:
        await emit({"type": "status", "data": {"description": text, "done": done}})


async def _source(emit: Any, name: str, url: str, text: str) -> None:
    if emit:
        data = {"document": [text], "metadata": [{"source": url}], "source": {"name": name, "url": url}}
        await emit({"type": "source", "data": data})
