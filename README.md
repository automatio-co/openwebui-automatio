# Automatio tool for Open WebUI

One Python file that gives the models in [Open WebUI](https://openwebui.com) the live web through [Automatio](https://automatio.ai).

| Function | What it does |
| --- | --- |
| `search_web` | Finds pages: title, address, date and a short preview. Each page shows as a source of the answer |
| `read_web_page` | The main text of one page |
| `take_screenshot` | A picture of a page, as a link that works for a limited time |
| `run_task` | A separate Automatio agent searches and reads the web on its own and writes the answer. Takes minutes, and the chat shows that it is working |
| `get_task` | The state and the result of an earlier task |

## Set up

1. In Open WebUI open **Workspace > Tools**, create a tool, and paste [`automatio.py`](automatio.py).
2. Create an API key at [automatio.ai/integrations](https://automatio.ai/integrations?tab=api-keys). For `run_task`, switch on agent runs for the key.
3. Open the tool's **Valves** and paste the key. It is used for everyone who may use the tool. Each person can set a key of their own under **Controls > Valves**, and that key comes first.
4. Switch the tool on in a chat.

Then ask, for example:

> Search the web for the opening hours of the Louvre and tell me which day it is closed.

> Run a task: compare the free plans of three transcription services and write a table with a source for each row.

Calls use credits of the Automatio account that the key belongs to.

## Settings

`country` and `language` are two-letter codes for local search results. `max_page_chars` limits the text of a page that goes to the model. `max_task_seconds` is how long `run_task` waits; a longer task keeps running, and `get_task` reads it later.

## Compatibility

CI loads the file with the loader of Open WebUI 0.14.3. It uses `httpx`, which Open WebUI brings along, so there is nothing to install. It does not run with Open WebUI's Tool Sandbox switched on, because `httpx` is not available there.

Made by the company behind Automatio. MIT licence.
