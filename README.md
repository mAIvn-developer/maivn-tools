# maivn-tools

Ready-made tools for [mAIvn](https://github.com/mAIvn-developer/maivn) agents: more than 170 toolsets for the services you already use, plus files, web APIs and your own connectors.

[Quickstart](docs/quickstart.md) · [Find a connector](docs/index.md#connectors-by-category) · [Permissions and dry runs](docs/permissions.md) · [Write your own](docs/toolsets.md)

> **Test before you rely on it.** Most connectors are covered by offline tests and have not all been run against live provider accounts. Try the exact operations and permissions you plan to use before you connect production data.

## Install

Tools 3.1.0 requires Python 3.11 or newer, mAIvn SDK 3.3.0 or later in
the 3.x line and Pillow 13 or newer.

```bash
pip install maivn-tools
```

The package installs `maivn` as a direct dependency. Provider credentials stay
in the caller's process; use the authentication and secret-resolver APIs rather
than putting credentials in prompts, tool metadata, or source code.

## Start here

- [Quickstart](docs/quickstart.md)
- [Toolset authoring](docs/toolsets.md)
- [Authentication and secrets](docs/auth.md)
- [Permissions and dry runs](docs/permissions.md)
- [Connector catalog](docs/index.md#connectors-by-category)

Set `MAIVN_API_KEY` in the environment before constructing the agent below.
The package exports more than 170 toolsets. Register only the tools and
permissions needed for a workflow, and exclude destructive tools when the
application does not need them.

```python
from pathlib import Path

from maivn import Agent
from maivn_tools import LocalFilesToolSet

workspace = Path('./documents')
workspace.mkdir(exist_ok=True)

agent = Agent(name='Document reviewer')
agent.add_toolset(LocalFilesToolSet(workspace), include_tags=['read'])
```

See each connector page for its constructor, provider scopes, pagination,
write behavior, and current validation limits.
