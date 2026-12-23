import asyncio
import json

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.precheck import MAX_MATERIAL_CHARS, Input, chat, material_char_limit
from app.precheck import make_router as make_precheck_router
from app.precheck_rag import SOURCE
from app.precheck_workflow import Workflow, make_workflow_router

BODY = {'material': '申请人：小林\n联系人邮箱：', 'event': 'community', 'applicant': 'student'}
BASE = '/api/precheck/workflows'


def client(flow):
    app = FastAPI()
    app.include_router(make_workflow_router(flow))
    return TestClient(app)


async def fixed_extract(_):
    return {'has_name': True, 'has_email': False}


def attempts(state):
    return [state['steps'][key]['attempts'] for key in ('extract', 'lookup', 'validate', 'draft')]


def test_rules_endpoint_returns_full_source_without_creating_task(tmp_path):
    db = tmp_path / 'flow.db'
    with client(Workflow(db)) as c:
        response = c.get(BASE + '/rules')
        assert response.status_code == 200
        assert response.headers['content-type'] == 'text/plain; charset=utf-8'
        assert response.text == SOURCE.read_text(encoding='utf-8')
        assert not db.exists()


def test_resume_after_timeout_and_reopen(tmp_path):
    db = tmp_path / 'flow.db'
    with client(Workflow(db, extractor=fixed_extract)) as c:
        new = c.post(BASE, json={**BODY, 'simulate_lookup_timeout': True})
        assert new.status_code == 201
        key = new.json()['id']
        failed = c.post(f'{BASE}/{key}/run').json()
        assert failed['status'] == 'failed' and failed['draft'] is None
        assert failed['steps']['lookup']['error'] == 'timeout' and attempts(failed) == [1, 1, 0, 0]

    async def must_not_extract(_):
        pytest.fail('checkpointed extraction should not run again')

    with client(Workflow(db, extractor=must_not_extract)) as c:
        assert c.get(f'{BASE}/{key}').json() == failed
        done = c.post(f'{BASE}/{key}/run').json()
        assert done['status'] == 'draft_ready' and attempts(done) == [1, 2, 1, 1]
        assert done['steps']['extract'] == failed['steps']['extract']
        assert done['draft']['items'][1] == {'field': '联系人邮箱', 'status': '规则冲突', 'rule_ids': ['R202', 'R203']}
        assert c.post(f'{BASE}/{key}/run').json() == done


def test_recover_interrupted_lookup(tmp_path):
    db = tmp_path / 'flow.db'
    flow = Workflow(db, extractor=fixed_extract)
    state = flow.create({**BODY, 'simulate_lookup_timeout': False})
    state['steps']['extract'].update(status='succeeded', attempts=1, output=asyncio.run(fixed_extract(None)))
    state['steps']['lookup'].update(status='running', attempts=1)
    state['status'] = 'running'
    flow.save(state)
    with client(Workflow(db, extractor=fixed_extract)) as c:
        path = f'{BASE}/{state["id"]}'
        assert c.get(path).json()['steps']['lookup']['error'] == 'interrupted'
        assert attempts(c.post(path + '/run').json()) == [1, 2, 1, 1]


def test_invalid_extraction_does_not_advance(tmp_path):
    async def bad(_):
        return {'has_name': 'true', 'has_email': False}

    with client(Workflow(tmp_path / 'flow.db', extractor=bad)) as c:
        key = c.post(BASE, json=BODY).json()['id']
        state = c.post(f'{BASE}/{key}/run').json()
        assert state['status'] == 'failed' and state['draft'] is None
        assert attempts(state) == [1, 0, 0, 0]
        assert state['steps']['extract']['error'] == 'step_failed'
        assert c.post(BASE, json={**BODY, 'material': '   '}).status_code == 422
        assert c.post(BASE, json={**BODY, 'event': 'unknown'}).status_code == 422


@pytest.mark.asyncio
async def test_concurrent_run_of_same_id_does_not_repeat(tmp_path):
    entered, release = asyncio.Event(), asyncio.Event()

    async def wait(_):
        entered.set()
        await release.wait()
        return {'has_name': True, 'has_email': False}

    flow = Workflow(tmp_path / 'flow.db', extractor=wait)
    key = flow.create({**BODY, 'simulate_lookup_timeout': False})['id']
    running = asyncio.create_task(flow.run(key))
    try:
        await asyncio.wait_for(entered.wait(), 2)
        duplicate = await flow.run(key)
        assert duplicate['status'] == 'running' and attempts(duplicate) == [1, 0, 0, 0]
    finally:
        release.set()
        done = await running
    assert attempts(done) == [1, 1, 1, 1]


def test_confirmation_is_explicit_and_survives_reopen(tmp_path):
    db = tmp_path / 'flow.db'
    with client(Workflow(db, extractor=fixed_extract)) as c:
        key = c.post(BASE, json=BODY).json()['id']
        path = f'{BASE}/{key}'
        assert c.post(path + '/confirm', json={'draft_id': '0' * 64}).status_code == 409
        ready = c.post(path + '/run').json()
        assert ready['status'] == 'draft_ready' and 'confirmation' not in ready
        assert [row['id'] for row in ready['draft']['evidence']] == ['R201', 'R202', 'R203']
        assert c.post(path + '/confirm', json={}).status_code == 422
        assert c.post(path + '/confirm', json={'draft_id': '0' * 64}).status_code == 409
        assert c.get(path).json() == ready
        request = {'draft_id': ready['draft']['draft_id']}
        assert c.post(path + '/run').json() == ready
        confirmed = c.post(path + '/confirm', json=request).json()
        assert confirmed['status'] == 'completed' and confirmed['draft'] == ready['draft']
        assert confirmed['confirmation']['draft_id'] == request['draft_id']
        assert confirmed['confirmation']['confirmed_at']
    with client(Workflow(db, extractor=fixed_extract)) as c:
        assert c.get(path).json() == confirmed
        assert c.post(path + '/confirm', json=request).json() == confirmed
        assert c.post(path + '/run').json() == confirmed
        assert c.post(path + '/confirm', json={'draft_id': '0' * 64}).status_code == 409
        assert attempts(confirmed) == [1, 1, 1, 1]


@pytest.mark.parametrize('event,applicant,status,ids,allowed', [
    ('lecture', 'student', '依据不全', [], False),
    ('community', 'staff', '选填', ['R202'], True),
])
def test_evidence_gap_is_not_the_same_as_optional(tmp_path, event, applicant, status, ids, allowed):
    with client(Workflow(tmp_path / 'flow.db', extractor=fixed_extract)) as c:
        key = c.post(BASE, json={**BODY, 'event': event, 'applicant': applicant}).json()['id']
        path = f'{BASE}/{key}'
        ready = c.post(path + '/run').json()
        assert ready['status'] == 'draft_ready'
        assert ready['draft']['items'][1] == {'field': '联系人邮箱', 'status': status, 'rule_ids': ids}
        assert ready['draft']['missing_evidence'] == ([] if allowed else ['联系人邮箱'])
        result = c.post(path + '/confirm', json={'draft_id': ready['draft']['draft_id']})
        assert result.status_code == (200 if allowed else 409)
        assert c.get(path).json()['status'] == ('completed' if allowed else 'draft_ready')


def test_legacy_draft_gets_review_snapshot_without_rerun(tmp_path):
    flow = Workflow(tmp_path / 'flow.db', extractor=fixed_extract)
    key = flow.create({**BODY, 'simulate_lookup_timeout': False})['id']
    state = asyncio.run(flow.run(key))
    draft = state['draft']
    state['draft'] = {name: draft[name] for name in ('items', 'evidence')}
    state['steps']['draft']['output'] = state['draft']
    flow.save(state)
    read = flow.read(key)
    assert read['status'] == 'draft_ready' and read['draft'] == draft
    assert attempts(read) == [1, 1, 1, 1]
    assert flow.confirm(key, draft['draft_id'])['status'] == 'completed'

def test_config_and_material_limit_match_stronger_model_budget(tmp_path):
    with client(Workflow(tmp_path / 'flow.db', model='qwen4:35b-a3b-nvfp4',
                         options={'num_ctx': 32768}, extract_timeout=180)) as c:
        cfg = c.get(BASE + '/config')
        assert cfg.status_code == 200
        assert cfg.json() == {
            'max_material_chars': MAX_MATERIAL_CHARS,
            'model': 'qwen4:35b-a3b-nvfp4',
            'extract_timeout_seconds': 180,
            'num_ctx': 32768,
        }
        assert MAX_MATERIAL_CHARS == 48000
        body = {**BODY, 'material': 'a' * MAX_MATERIAL_CHARS}
        assert c.post(BASE, json=body).status_code == 201
        assert c.post(BASE, json={**body, 'material': 'a' * (MAX_MATERIAL_CHARS + 1)}).status_code == 422
        legacy = Input.model_validate({'material': 'a' * MAX_MATERIAL_CHARS,
                                       'applicant': 'student', 'rules': [], 'event': 'lecture'})
        assert len(legacy.material) == MAX_MATERIAL_CHARS


def test_material_limit_scales_down_for_smaller_context_and_rejects_early(tmp_path):
    assert material_char_limit(65536) == MAX_MATERIAL_CHARS
    assert material_char_limit(32768) < MAX_MATERIAL_CHARS
    assert material_char_limit(16384) < material_char_limit(32768)
    assert material_char_limit(8192) >= 1000
    with client(Workflow(tmp_path / 'flow.db', max_material_chars=2000)) as c:
        response = c.post(BASE, json={**BODY, 'material': 'a' * 2001})
        assert response.status_code == 422
        assert '最多 2000 字' in response.json()['detail']


def test_legacy_router_enforces_effective_material_limit():
    app = FastAPI()
    app.include_router(make_precheck_router(lambda data: {'ok': True}, max_material_chars=2000))
    with TestClient(app) as c:
        response = c.post('/api/precheck', json={'material': 'a' * 2001, 'applicant': 'student',
                                                 'rules': [], 'event': 'lecture'})
        assert response.status_code == 422
        assert '最多 2000 字' in response.json()['message']


@pytest.mark.asyncio
async def test_chat_forwards_configured_model_url_and_options():
    seen = {}

    def handler(request):
        seen['url'] = str(request.url)
        seen['body'] = json.loads(request.content)
        return httpx.Response(200, json={
            'message': {'content': '{"has_name": true, "has_email": false}'},
            'done': True,
        })

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        reply = await chat(http, [{'role': 'user', 'content': '材料'}],
                           model='qwen4:35b-a3b-nvfp4',
                           url='http://127.0.0.1:11434/api/chat',
                           options={'num_ctx': 32768},
                           format={'type': 'object'})
    assert reply['content'] == '{"has_name": true, "has_email": false}'
    assert seen['url'] == 'http://127.0.0.1:11434/api/chat'
    assert seen['body']['model'] == 'qwen4:35b-a3b-nvfp4'
    assert seen['body']['options']['num_ctx'] == 32768
    assert seen['body']['options']['temperature'] == 0
    assert seen['body']['format'] == {'type': 'object'}


def test_default_extractor_receives_configured_model_and_options(tmp_path, monkeypatch):
    captured = {}

    async def fake_extract(material, *, model, url, options):
        captured.update(material=material, model=model, url=url, options=options)
        return {'has_name': True, 'has_email': False}

    monkeypatch.setattr('app.precheck_workflow.extract', fake_extract)
    flow = Workflow(tmp_path / 'flow.db', model='qwen4:35b-a3b-nvfp4',
                    url='http://127.0.0.1:11434/api/chat', options={'num_ctx': 16384})
    key = flow.create({**BODY, 'simulate_lookup_timeout': False})['id']
    done = asyncio.run(flow.run(key))
    assert done['status'] == 'draft_ready'
    assert captured == {'material': BODY['material'], 'model': 'qwen4:35b-a3b-nvfp4',
                        'url': 'http://127.0.0.1:11434/api/chat', 'options': {'num_ctx': 16384}}
