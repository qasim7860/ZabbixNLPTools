# ZabbixNLPTools

Ask questions about your Zabbix monitoring in plain English. An AI agent built on Anthropic's Claude turns a question like *"show me my hosts"* or *"what was the CPU load on my Linux servers yesterday?"* into Zabbix API calls. It runs those calls and combines the results into an answer.

![How a question flows through the agents](flowchart.png)

## How it works

The work is split between two agents, shown on the right of the flowchart above.

**1. Zabbix Orchestrator** ([main.py](main.py)) receives the question and plans the work. It has three tools:

| Tool | What it does |
|---|---|
| `host_get` | Finds hosts with Zabbix's `host.get` API (filter by group, tag, name and so on). |
| `os_type` | Sorts hosts into Linux, Windows, Unix, network device or virtualization, using each host's inventory and, if that's empty, its item keys. |
| `zabbix_client` | Hands a question about one group of hosts to the second agent. |

Its instructions tell it to always find the hosts first, group them by OS, send one sub-question per group, and then combine the answers.

**2. Zabbix Client** ([zabbix_client.py](zabbix_client.py)) answers each sub-question. Before it starts, it receives the list of metrics (item keys) that exist on those hosts, so it can pick the right ones. Its tools:

| Tool | What it does |
|---|---|
| `item_get` | Looks up items (metrics) with Zabbix's `item.get`. |
| `history_get` | Reads raw values with `history.get`. |
| `trend_get` | Reads hourly min/avg/max values with `trend.get`. |
| `py_run` | Runs a short Python script the model writes, for calculations on the data. |

The "Router" and "Information Retrieval Agent" boxes in the flowchart belong to the larger application this code came from. They aren't in this repository.

## Files

| File | Contents |
|---|---|
| `main.py` | The orchestrator agent, its tools and its system prompt, plus a small loop that runs one question. |
| `zabbix_client.py` | The `Zabbix` class: the data-collection agent and its tools. |
| `flowchart.png` | The diagram above. |

## Requirements

- Python 3
- The Python packages `anthropic`, `pyzabbix` and `loguru`
- A Zabbix server whose web frontend you can reach (for example `http://your-server/zabbix/`)
- An Anthropic API key, read from the `API_KEY` environment variable

The model is set in `main.py` (`claude-3-5-haiku-latest`).

## Using it

1. Put your Zabbix address and login in `main.py`. They currently appear in four places as `ZabbixAPI("http://52.117.221.103/zabbix/")` followed by `login("Admin", "zabbix")`. These are placeholder values.
2. Set your API key:

   ```bash
   export API_KEY=your-anthropic-key
   ```

3. Change `user_query` near the bottom of `main.py` to your question, then run `main.py`.

## Before it will run

This code was taken out of a larger project, so it doesn't run on its own yet:

- `zabbix_client.py` imports `app.whisper.consts`, `app.whisper.llms.anthropic.AnthropicLLM` and `prompt.SYSTEM`. None of these are in this repository, so you need to supply them: a message-history wrapper around the Anthropic client, and the client agent's system prompt.
- `main.py` imports `zabbix_client` with a relative import (`from .zabbix_client import Zabbix`), so both files need to sit inside a Python package.
- `main.py` calls `os.getenv` but never runs `import os`.

## Safety note

The `py_run` tool runs model-written Python with `exec()`, and `main.py` builds tool arguments with `eval()`. Only use this against a test Zabbix server, and don't let untrusted people send it questions.
