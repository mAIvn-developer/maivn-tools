# pyright: strict
"""Characterization tests for the Kubernetes connector (U06 child B)."""

from __future__ import annotations

from typing import Any

import pytest

from maivn_tools.connectors.kubernetes import KubernetesToolSet
from maivn_tools.testing import MockTransport, json_response, text_response

API = 'https://k8s.example.test:6443'


def _k8s(*bodies: Any, token: str | None = 'k8s-token') -> tuple[KubernetesToolSet, MockTransport]:
    transport = MockTransport()
    for body in bodies:
        transport.enqueue(body if hasattr(body, 'status') else json_response(body))
    return KubernetesToolSet(api_server=f'{API}/', token=token, transport=transport), transport


def test_constructor_auth_modes_and_validation() -> None:
    k8s, transport = _k8s({'gitVersion': 'v1.30'})
    assert k8s.get_version() == {'gitVersion': 'v1.30'}
    request = transport.requests[0]
    assert request.url == f'{API}/version'
    assert request.headers['Authorization'] == 'Bearer k8s-token'
    assert k8s.client.auth is not None
    anonymous, anonymous_transport = _k8s({}, token=None)
    anonymous.get_version()
    assert 'Authorization' not in anonymous_transport.requests[0].headers
    with pytest.raises(ValueError, match='api_server is required'):
        KubernetesToolSet(api_server='')


# MARK: - Listing


def test_list_namespaces() -> None:
    k8s, transport = _k8s(
        {
            'items': [
                {
                    'metadata': {'name': 'default', 'uid': 'u1', 'creationTimestamp': 'c'},
                    'status': {'phase': 'Active'},
                },
                'junk',
                {'metadata': {'name': 'kube-system'}},
            ]
        },
        {'items': [{'metadata': {'name': 'x'}}]},
        {'items': None},
        {'items': [], 'raw': True},
    )
    result = k8s.list_namespaces(include_ids=True)
    assert transport.requests[0].url == f'{API}/api/v1/namespaces'
    assert result['namespaces'][0] == {
        'namespace_ref': 'namespace_1',
        'name': 'default',
        'phase': 'Active',
        'created_at': 'c',
        'uid': 'u1',
    }
    assert result['namespaces'][1]['namespace_ref'] == 'namespace_3'
    assert 'uid' not in k8s.list_namespaces()['namespaces'][0]
    assert k8s.list_namespaces() == {'namespaces': []}
    assert k8s.list_namespaces(include_metadata=False) == {'items': [], 'raw': True}


def test_list_namespaces_caps_summaries() -> None:
    items = [{'metadata': {'name': f'ns{i}'}} for i in range(30)]
    k8s, _ = _k8s({'items': items})
    assert len(k8s.list_namespaces()['namespaces']) == 25


def test_list_pods_summaries_and_scoping() -> None:
    k8s, transport = _k8s(
        {
            'items': [
                {
                    'metadata': {
                        'name': 'web-1',
                        'namespace': 'prod',
                        'uid': 'u1',
                        'resourceVersion': '9',
                    },
                    'status': {
                        'phase': 'Running',
                        'startTime': 's',
                        'containerStatuses': [{'ready': True}, {'ready': False}],
                    },
                    'spec': {'nodeName': 'node-1'},
                },
                'junk',
                {'metadata': {'name': 'bare'}},
            ],
            'metadata': {'continue': 'tok'},
        },
        {'items': []},
        {'items': [], 'raw': True},
    )
    result = k8s.list_pods(
        namespace='prod',
        label_selector='app=web',
        field_selector='status.phase=Running',
        limit=500,
        include_ids=True,
    )
    request = transport.requests[0]
    assert request.url == f'{API}/api/v1/namespaces/prod/pods'
    assert request.params == {
        'limit': 25,
        'labelSelector': 'app=web',
        'fieldSelector': 'status.phase=Running',
    }
    assert result['continue'] == 'tok'
    assert result['pods'][0] == {
        'pod_ref': 'pod_1',
        'name': 'web-1',
        'namespace': 'prod',
        'phase': 'Running',
        'ready': '1/2',
        'node': 'node-1',
        'start_time': 's',
        'uid': 'u1',
        'resource_version': '9',
    }
    assert result['pods'][1]['pod_ref'] == 'pod_3'
    assert result['pods'][1]['ready'] == ''
    plain = k8s.list_pods()
    assert transport.requests[1].url == f'{API}/api/v1/pods'
    assert transport.requests[1].params == {'limit': 25}
    assert plain == {'pods': [], 'continue': ''}
    assert k8s.list_pods(include_metadata=False, limit=500) == {'items': [], 'raw': True}
    assert transport.requests[2].params == {'limit': 500}
    for bad in (0, 1001):
        with pytest.raises(ValueError, match='limit must be between 1 and 1000'):
            k8s.list_pods(limit=bad)


def test_list_deployments_and_services() -> None:
    k8s, transport = _k8s(
        {
            'items': [
                {
                    'metadata': {
                        'name': 'web',
                        'namespace': 'prod',
                        'uid': 'u',
                        'resourceVersion': '3',
                    },
                    'spec': {'replicas': 3},
                    'status': {'readyReplicas': 2, 'availableReplicas': 2},
                },
                'junk',
                {},
            ]
        },
        {'items': []},
        {'items': [], 'raw': True},
        {
            'items': [
                {
                    'metadata': {'name': 'web', 'namespace': 'prod', 'uid': 'su'},
                    'spec': {
                        'type': 'ClusterIP',
                        'clusterIP': '10.0.0.1',
                        'ports': [
                            {'name': 'http', 'port': 80, 'targetPort': 8080, 'protocol': 'TCP'},
                            'junk',
                            {},
                        ],
                    },
                },
                'junk',
            ]
        },
        {'items': []},
        {'items': [], 'raw': True},
    )
    deployments = k8s.list_deployments(namespace='prod', label_selector='app=web', include_ids=True)
    assert transport.requests[0].url == f'{API}/apis/apps/v1/namespaces/prod/deployments'
    assert transport.requests[0].params == {'labelSelector': 'app=web'}
    assert deployments['deployments'][0] == {
        'deployment_ref': 'deployment_1',
        'name': 'web',
        'namespace': 'prod',
        'replicas': 3,
        'ready_replicas': 2,
        'available_replicas': 2,
        'uid': 'u',
        'resource_version': '3',
    }
    assert deployments['deployments'][1]['replicas'] == 0
    k8s.list_deployments()
    assert transport.requests[1].url == f'{API}/apis/apps/v1/deployments'
    assert transport.requests[1].params == {}
    assert k8s.list_deployments(include_metadata=False) == {'items': [], 'raw': True}
    services = k8s.list_services('prod', include_ids=True)
    assert transport.requests[3].url == f'{API}/api/v1/namespaces/prod/services'
    assert services['services'][0] == {
        'service_ref': 'service_1',
        'name': 'web',
        'namespace': 'prod',
        'type': 'ClusterIP',
        'cluster_ip': '10.0.0.1',
        'ports': [
            {'name': 'http', 'port': 80, 'target_port': 8080, 'protocol': 'TCP'},
            {'name': '', 'port': 0, 'target_port': 0, 'protocol': ''},
        ],
        'uid': 'su',
    }
    k8s.list_services()
    assert transport.requests[4].url == f'{API}/api/v1/services'
    assert k8s.list_services(include_metadata=False) == {'items': [], 'raw': True}


# MARK: - Single resources


def test_get_pod_and_logs() -> None:
    k8s, transport = _k8s(
        {'kind': 'Pod'},
        text_response('line1\nline2'),
        text_response('prev'),
    )
    assert k8s.get_pod(namespace='prod', name='web-1') == {'kind': 'Pod'}
    assert transport.requests[0].url == f'{API}/api/v1/namespaces/prod/pods/web-1'
    assert k8s.get_pod_logs(
        namespace='prod',
        name='web-1',
        container='app',
        tail_lines=50,
        since_seconds=60,
        previous=True,
    ) == {'status': 200, 'logs': 'line1\nline2'}
    k8s.get_pod_logs(namespace='prod', name='web-1')
    logs, bare = transport.requests[1:]
    assert logs.url == f'{API}/api/v1/namespaces/prod/pods/web-1/log'
    assert logs.params == {
        'container': 'app',
        'tailLines': 50,
        'sinceSeconds': 60,
        'previous': 'true',
    }
    assert bare.params == {}
    for call in (
        lambda: k8s.get_pod(namespace='', name='x'),
        lambda: k8s.get_pod(namespace='x', name=''),
        lambda: k8s.get_pod_logs(namespace='', name='x'),
    ):
        with pytest.raises(ValueError, match=r'is required|are required'):
            call()


# MARK: - Writes


def test_scale_deployment() -> None:
    k8s, transport = _k8s({'spec': {'replicas': 0}}, {'spec': {'replicas': 5}})
    k8s.scale_deployment(namespace='prod', name='web', replicas=0)
    k8s.scale_deployment(namespace='prod', name='web', replicas=5)
    scale = transport.requests[0]
    assert (scale.method, scale.url) == (
        'PATCH',
        f'{API}/apis/apps/v1/namespaces/prod/deployments/web/scale',
    )
    assert scale.json_body == {'spec': {'replicas': 0}}
    assert scale.headers['Content-Type'] == 'application/strategic-merge-patch+json'
    assert transport.requests[1].json_body == {'spec': {'replicas': 5}}
    with pytest.raises(ValueError, match='replicas must be non-negative'):
        k8s.scale_deployment(namespace='prod', name='web', replicas=-1)
    with pytest.raises(ValueError, match=r'is required|are required'):
        k8s.scale_deployment(namespace='prod', name='', replicas=1)


def test_delete_pod() -> None:
    k8s, transport = _k8s({'status': 'Success'}, {'status': 'Success'})
    k8s.delete_pod(namespace='prod', name='web-1', grace_period_seconds=0)
    k8s.delete_pod(namespace='prod', name='web-1')
    graceful, default = transport.requests
    assert (graceful.method, graceful.url, graceful.params) == (
        'DELETE',
        f'{API}/api/v1/namespaces/prod/pods/web-1',
        {'gracePeriodSeconds': 0},
    )
    assert default.params == {}
    with pytest.raises(ValueError, match=r'is required|are required'):
        k8s.delete_pod(namespace='', name='x')


def test_events_and_nodes() -> None:
    k8s, transport = _k8s({'items': []}, {'items': []}, {'items': []})
    k8s.list_events(namespace='prod', field_selector='type=Warning', limit=10)
    k8s.list_events()
    k8s.list_nodes()
    prod, cluster, nodes = transport.requests
    assert prod.url == f'{API}/api/v1/namespaces/prod/events'
    assert prod.params == {'limit': 10, 'fieldSelector': 'type=Warning'}
    assert cluster.url == f'{API}/api/v1/events'
    assert cluster.params == {'limit': 25}
    assert nodes.url == f'{API}/api/v1/nodes'
    for bad in (0, 1001):
        with pytest.raises(ValueError, match='limit must be between 1 and 1000'):
            k8s.list_events(limit=bad)


def test_apply_manifest_paths_and_server_side_apply_params() -> None:
    k8s, transport = _k8s({}, {}, {}, {}, {})
    core = {'apiVersion': 'v1', 'kind': 'ConfigMap', 'metadata': {'name': 'cfg', 'namespace': 'a'}}
    grouped = {'apiVersion': 'apps/v1', 'kind': 'Deployment', 'metadata': {'name': 'web'}}
    cluster = {'apiVersion': 'v1', 'kind': 'Namespace', 'metadata': {'name': 'new'}}
    k8s.apply_manifest(core)
    k8s.apply_manifest(grouped, namespace='prod', field_manager='agent')
    k8s.apply_manifest(cluster)
    k8s.apply_manifest(core, namespace='override')
    k8s.apply_manifest(grouped)
    assert [r.url for r in transport.requests] == [
        f'{API}/api/v1/namespaces/a/configmaps/cfg',
        f'{API}/apis/apps/v1/namespaces/prod/deployments/web',
        f'{API}/api/v1/namespaces/new',
        f'{API}/api/v1/namespaces/override/configmaps/cfg',
        f'{API}/apis/apps/v1/deployments/web',
    ]
    first, second = transport.requests[:2]
    assert (first.method, first.json_body) == ('PATCH', core)
    assert first.params == {'fieldManager': 'maivn-tools', 'force': 'true'}
    assert first.headers['Content-Type'] == 'application/apply-patch+yaml'
    assert second.params == {'fieldManager': 'agent', 'force': 'true'}


def test_apply_manifest_validation() -> None:
    k8s, transport = _k8s()
    with pytest.raises(ValueError, match='manifest is required'):
        k8s.apply_manifest({})
    for manifest in (
        {'kind': 'Pod', 'metadata': {'name': 'x'}},
        {'apiVersion': 'v1', 'metadata': {'name': 'x'}},
        {'apiVersion': 'v1', 'kind': 'Pod'},
        {'apiVersion': 'v1', 'kind': 'Pod', 'metadata': None},
    ):
        with pytest.raises(ValueError, match=r'apiVersion, kind, and metadata.name'):
            k8s.apply_manifest(manifest)
    assert transport.requests == []
