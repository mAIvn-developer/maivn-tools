# Quickstart

Register a status API on an `Agent`, call a tool directly and reuse the
connector on a `Swarm`. This example uses a mock transport and placeholder
credentials. It makes no network requests and needs no live keys.

## Install

```bash
pip install maivn-tools
```

Installing `maivn-tools` pulls the `maivn` SDK as a direct dependency, so a
single command gives you both. The package is **not** exposed as a
`maivn[tools]` extra — see the install note in [`index.md`](index.md) for
the rationale.

## Configure a generic HTTP connector

`GenericHttpConnector` takes provider metadata, a base URL, an auth
strategy, and a list of `HttpEndpoint` definitions. Each endpoint becomes a
single callable tool.

```python
from maivn import Agent
from maivn_tools import (
    AuthMode,
    BearerTokenAuth,
    GenericHttpConnector,
    HttpEndpoint,
    PermissionFlag,
    PermissionSet,
    ProviderMetadata,
    register_connector,
)

from maivn_tools.testing import MockTransport, json_response

transport = MockTransport()
transport.enqueue(json_response({"id": "inc-123", "status": "open"}))

connector = GenericHttpConnector(
    transport=transport,
    metadata=ProviderMetadata(
        name="status_api",
        display_name="Status API",
        version="0.1.0",
        description="Read and acknowledge incidents.",
        auth_modes=(AuthMode("bearer"),),
    ),
    base_url="https://status.example.com",
    auth=BearerTokenAuth("token-from-secrets"),
    endpoints=[
        HttpEndpoint(
            name="get_incident",
            method="GET",
            path="/incidents/{incident_id}",
            description="Return one incident by id.",
        ),
        HttpEndpoint(
            name="list_incidents",
            method="GET",
            path="/incidents",
            description="List recent incidents.",
            query_params=("severity", "limit"),
        ),
        HttpEndpoint(
            name="acknowledge_incident",
            method="POST",
            path="/incidents/{incident_id}/ack",
            description="Acknowledge an incident.",
            body_params=("comment",),
            permissions=PermissionSet(PermissionFlag.WRITE),
        ),
    ],
)

agent = Agent(name="status-agent", model="auto", api_key="offline-example")
register_connector(agent, connector)
```

`register_connector` calls `agent.add_tool` once per endpoint. Each tool's
`permissions`, `destructive`, and `__doc__` attributes are populated so
hosts can inspect them.

### Model tiers

`model="auto"` selects a mAIvn model tier rather than a specific
provider model id. The SDK accepts these tier values:

| Tier | Use it for |
| --- | --- |
| `"auto"` | Use the platform’s automatic model selection. |
| `"fast"` | Latency-sensitive, low-complexity work. |
| `"balanced"` | Steady mid-tier choice when you want a single tier for everything. |
| `"max"` | Higher-capability routing. |
| `"ultra"` | Highest routing tier; availability and cost depend on the deployment. |

Tier-based selection insulates your application from the underlying
provider's model lifecycle; the runtime resolves each tier using its configured model catalog.
Tier selection does not guarantee a cost or latency.

## Use a tool

Tools take keyword arguments matching their declared path, query, and body
parameters:

```python
incident = connector.tools()[0]  # get_incident
result = incident(incident_id="inc-123")
assert result == {"id": "inc-123", "status": "open"}
```

## Use with a Swarm

`Swarm` exposes the same `add_tool` surface, so `register_connector` works
unchanged:

```python
from maivn import Swarm

swarm = Swarm(name="ops", agents=[agent])
register_connector(swarm, connector)
```

To connect to your own service, remove `transport=transport`, supply your
real base URL and load the bearer token from a secret manager. Remove
`api_key="offline-example"` and set `MAIVN_API_KEY` before invoking a model.
Only register the write endpoint if your application needs it.

## Where to go next

- [Auth & secrets](auth.md) — load credentials from environment variables or
  custom resolvers.
- [Generic adapters](generic-adapters.md) — import OpenAPI documents,
  expose GraphQL operations, or verify webhook deliveries.
- [Testing connectors](testing.md) — write fast unit tests with
  `MockTransport` instead of live network calls.
