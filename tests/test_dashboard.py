import base64
import hashlib
import json
from pathlib import Path
import threading
from urllib.request import Request, urlopen
from urllib.error import HTTPError

import pytest

from receipt_calendar_matcher.collection import Collection
from receipt_calendar_matcher.dashboard import Dashboard, Conflict, filename_date, make_server

PNG = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=')

@pytest.fixture
def dashboard(tmp_path):
    root = tmp_path / 'text'
    collection = Collection(root)
    collection.asset(PNG, '20260704_123000.png', 'receipt', '/original/photo.png', month='2026-07')
    collection.close()
    (root / 'config.yaml').write_text('receipt_drop_folder: /unused\narchive_root_folder: /unused\nprocessing:\n  local_state_file: .state/state.json\n')
    return Dashboard(root)

def add(dashboard, payload=b'second photo', name='unknown.png', month='2026-07'):
    collection = Collection(dashboard.root)
    try: return collection.asset(payload, name, 'receipt', '/original/' + name, month=month)
    finally: collection.close()

def test_inventory_deduplicates_bytes_and_separates_unknown_and_mismatch(dashboard):
    add(dashboard, PNG, 'duplicate.png')
    add(dashboard, b'unknown', 'scan.png')
    add(dashboard, b'%PDF', '20260630.pdf')
    result = dashboard.month('2026-07')
    assert result['counts']['photos'] == 2
    assert result['counts']['duplicates'] == 1
    assert result['counts']['date_unknown'] == 1
    assert result['counts']['month_mismatch'] == 1
    assert len(result['calendar']['2026-07-04']) == 1
    assert result['cards'][0]['count'] is None
    assert filename_date('20260230.jpg') is None
    assert '추정' in result['receipts'][1]['date_basis']

def test_confirmation_persists_and_new_material_invalidates_without_losing_history(dashboard):
    old = dashboard.month('2026-07')
    dashboard.confirm_photos('2026-07', old['revision'])
    restored = Dashboard(dashboard.root)
    assert restored.month('2026-07')['photo_check']['state'] == 'confirmed'
    restored.confirm_photos('2026-07', old['revision'])
    assert len(restored.month('2026-07')['photo_check']['history']) == 1
    add(restored)
    assert restored.month('2026-07')['photo_check']['state'] == 'changed'
    with pytest.raises(Conflict): restored.confirm_photos('2026-07', old['revision'])
    restored.confirm_photos('2026-07', restored.month('2026-07')['revision'])
    assert len(restored.month('2026-07')['photo_check']['history']) == 2

def test_scan_timestamp_alone_does_not_invalidate(dashboard):
    before = dashboard.month('2026-07')
    dashboard.confirm_photos('2026-07', before['revision'])
    with dashboard.connect(write=True) as con:
        con.execute("UPDATE origins SET last_seen='2099-01-01'")
        con.commit()
    assert dashboard.month('2026-07')['photo_check']['state'] == 'confirmed'

def test_cancel_keeps_audit_and_reconfirmation_appends(dashboard):
    revision = dashboard.month('2026-07')['revision']
    dashboard.confirm_photos('2026-07', revision)
    dashboard.cancel_photo_check('2026-07', revision)
    assert dashboard.month('2026-07')['photo_check']['state'] == 'unconfirmed'
    assert len(dashboard.month('2026-07')['photo_check']['history']) == 2
    dashboard.confirm_photos('2026-07', revision)
    assert dashboard.month('2026-07')['photo_check']['state'] == 'confirmed'
    assert len(dashboard.month('2026-07')['photo_check']['history']) == 3

def test_new_card_data_invalidates_photo_confirmation(dashboard):
    revision = dashboard.month('2026-07')['revision']
    dashboard.confirm_photos('2026-07', revision)
    with dashboard.connect(write=True) as con:
        con.execute("INSERT INTO transactions VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)", ('test','legacy','samsung','Samsung domestic','2026-07-01','','Coffee','100','KRW','','123','masked','verified_fields','{}'))
        con.commit()
    assert dashboard.month('2026-07')['photo_check']['state'] == 'changed'

def test_empty_month_cannot_be_confirmed(dashboard):
    empty = dashboard.month('2026-11')
    assert empty['counts']['photos'] == 0
    assert all(c['count'] is None for c in empty['cards'])
    with pytest.raises(ValueError): dashboard.confirm_photos('2026-11', empty['revision'])

def test_review_date_and_manual_corrections_are_read_only(dashboard):
    sha = hashlib.sha256(PNG).hexdigest()
    folder = dashboard.root / 'results/2026-07'
    folder.mkdir(parents=True)
    path = folder / 'dext_reimbursement_workbook_2026-07.review.json'
    path.write_text(json.dumps({'exported':{'receipt:'+sha:{'Date':'2026-07-05','Decision':'Include'}},'overrides':{'receipt:'+sha:{'Date':'2026-06-30','Uploaded':'Yes'}}}))
    original = path.read_bytes()
    result = dashboard.month('2026-07')
    assert result['receipts'][0]['date'] == '2026-06-30'
    assert '사용자' in result['receipts'][0]['date_basis']
    dashboard.confirm_photos('2026-07', result['revision'])
    assert path.read_bytes() == original
    assert dashboard.asset_path(sha)[0].read_bytes() == PNG

def test_corrupt_archive_cannot_be_served_or_confirmed(dashboard):
    result = dashboard.month('2026-07')
    sha = result['receipts'][0]['id']
    path, _ = dashboard.asset_path(sha)
    path.write_bytes(b'broken')
    with pytest.raises(Conflict): dashboard.asset_path(sha)
    with pytest.raises(Conflict): dashboard.confirm_photos('2026-07', result['revision'])
    assert not dashboard.month('2026-07')['photo_check']['history']

def test_archive_path_escape_rejected(dashboard, tmp_path):
    external = tmp_path / 'outside.png'; external.write_bytes(PNG)
    with dashboard.connect(write=True) as con:
        con.execute('UPDATE assets SET archive_path=?', (str(external),)); con.commit()
    assert dashboard.month('2026-07')['counts']['unavailable'] == 1
    with pytest.raises(FileNotFoundError): dashboard.asset_path(hashlib.sha256(PNG).hexdigest())

def test_http_security_and_stale_write(dashboard):
    server = make_server(dashboard, 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
    url = f'http://127.0.0.1:{server.server_port}'
    def post(body, token=None, origin=None):
        headers={'Content-Type':'application/json'}
        if token: headers['X-Receipt-Token']=token
        if origin: headers['Origin']=origin
        return urlopen(Request(url+'/api/photo-check', data=json.dumps(body).encode(), headers=headers), timeout=3)
    try:
        with urlopen(url+'/api/month?month=2026-07') as response:
            result=json.load(response)
            assert response.headers['X-Content-Type-Options']=='nosniff'
        for token, origin in [(None,None),(dashboard.token,'https://evil.example')]:
            with pytest.raises(HTTPError) as exc: post({},token,origin)
            assert exc.value.code == 403
        with pytest.raises(HTTPError) as exc: post({'month':'2026-07','revision':'stale'},dashboard.token)
        assert exc.value.code == 409
        with post({'month':'2026-07','revision':result['revision']},dashboard.token,url) as response:
            assert json.load(response)['state']=='confirmed'
        with pytest.raises(HTTPError) as exc: urlopen(Request(url+'/api/bootstrap', headers={'Host':'evil.example'}))
        assert exc.value.code == 403
        with pytest.raises(HTTPError) as exc: urlopen(url+'/../config.yaml')
        assert exc.value.code == 404
    finally:
        server.shutdown(); server.server_close(); thread.join()
