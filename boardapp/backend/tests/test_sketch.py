import pytest

from .conftest import auth

pytestmark = pytest.mark.asyncio


async def _board(client, token, title='Доска', kind=None):
    payload = {'title': title}
    if kind is not None:
        payload['kind'] = kind
    r = await client.post('/api/boards', json=payload, headers=auth(token))
    assert r.status_code == 201
    return r.json()


async def test_kind_defaults_to_flow_and_accepts_sketch(client, user):
    u = await user('alice')
    flow = await _board(client, u['token'], 'Обычная')
    assert flow['kind'] == 'flow'
    sketch = await _board(client, u['token'], 'Набросок', kind='sketch')
    assert sketch['kind'] == 'sketch'

    r = await client.get('/api/boards', headers=auth(u['token']))
    kinds = {b['title']: b['kind'] for b in r.json()['own']}
    assert kinds == {'Обычная': 'flow', 'Набросок': 'sketch'}

    r = await client.post('/api/boards', json={'title': 'X', 'kind': 'other'},
                          headers=auth(u['token']))
    assert r.status_code == 422


async def test_scene_roundtrip_and_versions(client, user):
    u = await user('alice')
    bid = (await _board(client, u['token'], 'Скетч', kind='sketch'))['id']

    r = await client.get(f'/api/boards/{bid}/scene', headers=auth(u['token']))
    assert r.status_code == 200
    assert r.json() == {'scene': None, 'version': 0, 'updatedAt': None}

    scene = {'elements': [{'id': 'a1', 'type': 'rectangle', 'x': 10, 'y': 20}],
             'appState': {'viewBackgroundColor': '#111317'}, 'files': {}}
    r = await client.put(f'/api/boards/{bid}/scene',
                         json={'scene': scene, 'baseVersion': 0},
                         headers=auth(u['token']))
    assert r.status_code == 200
    assert r.json()['version'] == 1
    assert r.json()['scene'] == scene
    assert r.json()['updatedAt'] is not None

    r = await client.get(f'/api/boards/{bid}/scene', headers=auth(u['token']))
    assert r.json()['scene'] == scene
    assert r.json()['version'] == 1

    scene2 = {**scene, 'elements': scene['elements'] + [{'id': 'b2', 'type': 'ellipse'}]}
    r = await client.put(f'/api/boards/{bid}/scene',
                         json={'scene': scene2, 'baseVersion': 1},
                         headers=auth(u['token']))
    assert r.json()['version'] == 2

    # устаревшая версия — конфликт, данные не перезаписаны
    r = await client.put(f'/api/boards/{bid}/scene',
                         json={'scene': scene, 'baseVersion': 0},
                         headers=auth(u['token']))
    assert r.status_code == 409
    r = await client.get(f'/api/boards/{bid}/scene', headers=auth(u['token']))
    assert r.json()['version'] == 2
    assert len(r.json()['scene']['elements']) == 2

    # без baseVersion — последняя запись побеждает (для простых клиентов)
    r = await client.put(f'/api/boards/{bid}/scene', json={'scene': scene},
                         headers=auth(u['token']))
    assert r.status_code == 200
    assert r.json()['version'] == 3


async def test_scene_permissions(client, user):
    owner = await user('owner')
    editor = await user('editor')
    viewer = await user('viewer')
    mallory = await user('mallory')
    bid = (await _board(client, owner['token'], 'Скетч', kind='sketch'))['id']
    for name, role in (('editor', 'editor'), ('viewer', 'viewer')):
        r = await client.post(f'/api/boards/{bid}/members',
                              json={'username': name, 'role': role},
                              headers=auth(owner['token']))
        assert r.status_code == 201

    scene = {'elements': []}

    r = await client.put(f'/api/boards/{bid}/scene', json={'scene': scene},
                         headers=auth(editor['token']))
    assert r.status_code == 200
    assert r.json()['version'] == 1

    r = await client.get(f'/api/boards/{bid}/scene', headers=auth(viewer['token']))
    assert r.status_code == 200
    r = await client.put(f'/api/boards/{bid}/scene', json={'scene': scene},
                         headers=auth(viewer['token']))
    assert r.status_code == 403

    for method in ('get', 'put'):
        kwargs = {'json': {'scene': scene}} if method == 'put' else {}
        r = await getattr(client, method)(f'/api/boards/{bid}/scene',
                                          headers=auth(mallory['token']), **kwargs)
        assert r.status_code == 404


async def test_scene_validation(client, user):
    u = await user('alice')
    flow = (await _board(client, u['token']))['id']
    sketch = (await _board(client, u['token'], 'Скетч', kind='sketch'))['id']

    r = await client.get(f'/api/boards/{flow}/scene', headers=auth(u['token']))
    assert r.status_code == 400
    r = await client.put(f'/api/boards/{flow}/scene', json={'scene': {'elements': []}},
                         headers=auth(u['token']))
    assert r.status_code == 400

    r = await client.put(f'/api/boards/{sketch}/scene', json={'scene': {'appState': {}}},
                         headers=auth(u['token']))
    assert r.status_code == 422

    huge = {'elements': [], 'appState': {'note': 'x' * (2 * 1024 * 1024 + 100)}}
    r = await client.put(f'/api/boards/{sketch}/scene', json={'scene': huge},
                         headers=auth(u['token']))
    assert r.status_code == 413
