import os
from pathlib import Path
from types import SimpleNamespace
from receipt_calendar_matcher.collection import Collection
from receipt_calendar_matcher.mobile_inbox import scan,folder,month_hint,status


def setup(tmp_path):
    root=tmp_path/'text';c=Collection(root);base=folder(root);base.mkdir(parents=True);return c,base


def put(base,name,payload=b'receipt'):
    p=base/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(payload);os.utime(p,(1,1));return p


def test_mobile_scan_idempotent_preserves_originals_and_month(tmp_path):
    c,base=setup(tmp_path);p=put(base,'20260715_120000.jpg')
    assert scan(c)['scanned']==1
    one=c.db.execute('select sha256,archive_path from assets').fetchone();assert (c.root/one['archive_path']).read_bytes()==p.read_bytes()
    assert c.db.execute('select folder_month from origins').fetchone()[0]=='2026-07'
    assert scan(c)['scanned']==1
    assert c.db.execute('select count(*) from assets').fetchone()[0]==1
    assert c.db.execute('select count(*) from origins').fetchone()[0]==1
    assert p.read_bytes()==b'receipt';c.close()


def test_mobile_scan_skips_unstable_symlinks_and_generated_folders(tmp_path):
    c,base=setup(tmp_path);p=base/'new.jpg';p.write_bytes(b'uploading')
    original=tmp_path/'original.jpg';original.write_bytes(b'outside');(base/'alias.jpg').symlink_to(original)
    put(base,'archive/fake.jpg');put(base,'tax_handoff/fake.jpg');put(base,'2026-07/20260701.jpg')
    r=scan(c);assert r['scanned']==1 and r['deferred']==1
    assert original.read_bytes()==b'outside';c.close()


def test_mobile_folder_link_is_rejected(tmp_path):
    import pytest
    c,base=setup(tmp_path);base.rmdir();base.symlink_to(tmp_path,target_is_directory=True)
    with pytest.raises(ValueError):scan(c)
    c.close()


def test_missing_date_is_received_month_not_claimed_transaction_date():
    assert month_hint(Path('/inbox/image.jpg'),'2026-11')==('2026-11','최초 수집월 · 거래월 확인 필요')
    assert month_hint(Path('/inbox/20260231.jpg'),'2026-11')[0]=='2026-11'
    assert month_hint(Path('/inbox/2026-07/photo.jpg'),'2026-11')[0]=='2026-07'


def test_mobile_intake_runs_from_regular_scanner_without_recursive_reingestion(tmp_path):
    c,base=setup(tmp_path);put(base,'20260701.jpg');drive=tmp_path/'drive';business=drive/'Business_Receipts';drop=business/'Receipt_Drop';drop.mkdir(parents=True)
    config=SimpleNamespace(archive_root_folder=business,receipt_drop_folder=drop)
    c.scan(config);c.scan(config)
    assert c.db.execute("select count(*) from assets where kind='receipt'").fetchone()[0]==1;c.close()


def test_mobile_cleanup_waits_for_settlement_and_keeps_tax_copy(settlement,monkeypatch,tmp_path):
    # Fixture is defined in test_settlement, imported explicitly below.
    from test_settlement import build,trash_mock
    d,source,rid,final=settlement
    c=Collection(d.root);base=folder(d.root);base.mkdir(parents=True);p=put(base,'2026-07/source.jpg',source.read_bytes());scan(c);c.close()
    assert p.exists()
    package=build(settlement);moved=trash_mock(monkeypatch,tmp_path)
    later=put(base,'2026-08/next-month.jpg',b'future receipt')
    plan=d.settlement.cleanup_plan(package['id'],'sources_only')
    assert str(p) in [a['path'] for a in plan['actions']]
    d.settlement.cleanup({'package_id':package['id'],'scope':'sources_only','revision':plan['revision'],'confirmed':True})
    assert not p.exists() and d.settlement.verify(package['id'])['ok']
    assert later.read_bytes()==b'future receipt'
    assert d.asset_path(rid)[0].exists()

from test_settlement import settlement
