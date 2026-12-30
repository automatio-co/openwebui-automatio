"""Loads the file with Open WebUI's own loader and prints the functions a model would see."""

import asyncio
import json
from pathlib import Path

from open_webui.utils import plugin
from open_webui.utils.tools import get_tool_specs


async def no_sandbox():
    return None


async def main():
    plugin.get_tool_sandbox_engine = no_sandbox
    source = (Path(__file__).parents[1] / "automatio.py").read_text()
    tools, header, _ = await plugin.load_tool_module_by_id("automatio", content=source)
    assert header["title"] == "Automatio"
    assert plugin.resolve_valves_schema_options(tools.Valves, tools.Valves.model_json_schema())["properties"]["api_key"]
    specs = get_tool_specs(tools)
    print(json.dumps(specs, indent=1))
    assert sorted(s["name"] for s in specs) == [
        "get_task",
        "read_web_page",
        "run_task",
        "search_web",
        "take_screenshot",
    ]
    for spec in specs:
        shown = spec["parameters"]["properties"]
        assert shown and not any(name.startswith("__") for name in shown)
        assert all(value.get("description") for value in shown.values())


asyncio.run(main())
