# pyright: strict
"""A manifest's kind cannot redirect apply_manifest (U06-D2 follow-up)."""

from __future__ import annotations

import pytest

from maivn_tools.connectors.kubernetes import KubernetesToolSet
from maivn_tools.core.backends import TOOLIFY_ATTR
from maivn_tools.testing import MockTransport, json_response


@pytest.mark.parametrize('kind', ['../../secrets?x=', 'Pod/../../secrets', '..'])
def test_a_hostile_kind_never_changes_the_endpoint(kind: str) -> None:
    transport = MockTransport()
    transport.enqueue(json_response({}))
    toolset = KubernetesToolSet(api_server='https://k8s.example.test', transport=transport)
    manifest = {'apiVersion': 'v1', 'kind': kind, 'metadata': {'name': 'web', 'namespace': 'prod'}}

    try:
        toolset.apply_manifest(manifest=manifest)
    except ValueError:
        assert transport.requests == []
        return

    (request,) = transport.requests
    path = request.url.removeprefix('https://k8s.example.test')
    assert path.startswith('/api/v1/namespaces/prod/')
    assert path.endswith('/web')
    assert path.count('/') == 6
    assert '?' not in request.url


@pytest.mark.parametrize(
    ('kind', 'plural'),
    [
        ('Ingress', 'ingresses'),
        ('NetworkPolicy', 'networkpolicies'),
        ('Endpoints', 'endpoints'),
        ('Deployment', 'deployments'),
        ('StorageClass', 'storageclasses'),
        ('Policy', 'policies'),
        ('Gateway', 'gateways'),
    ],
)
def test_apply_manifest_uses_the_resource_plural(kind: str, plural: str) -> None:
    transport = MockTransport()
    transport.enqueue(json_response({}))
    toolset = KubernetesToolSet(api_server='https://k8s.example.test', transport=transport)

    toolset.apply_manifest(
        manifest={
            'apiVersion': 'v1',
            'kind': kind,
            'metadata': {'name': 'web', 'namespace': 'prod'},
        }
    )

    assert transport.requests[0].url == (
        f'https://k8s.example.test/api/v1/namespaces/prod/{plural}/web'
    )


def test_apply_manifest_is_marked_destructive() -> None:
    options = vars(KubernetesToolSet.apply_manifest)[TOOLIFY_ATTR]
    assert options.destructive is True
