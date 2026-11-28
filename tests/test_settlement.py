import base64
import hashlib
import json
from pathlib import Path
import shutil
from types import SimpleNamespace

import pytest
from receipt_calendar_matcher.collection import Collection,atomic_json
from receipt_calendar_matcher.dashboard import Dashboard,Conflict
from receipt_calendar_matcher.settlement import excel_rows
from receipt_calendar_matcher.xlsx_writer import SheetSpec,write_workbook
from receipt_calendar_matcher.xlsx_reader import read_workbook

@pytest.fixture
def settlement(tmp_path,monkeypatch):
    drive=tmp_path/'Drive';business=drive/'Business_Receipts';root=business/'text'
    source=drive/'2026-07'/'source.jpg';source.parent.mkdir(parents=True);source.write_bytes(b'original receipt bytes')
    drop=business/'Receipt_Drop';drop.mkdir(parents=True)
    c=Collection(root);rid=c.asset(source.read_bytes(),source.name,'receipt',str(source),month='2026-07');c.close()
    (root/'config.yaml').write_text(f'receipt_drop_folder: {drop}\narchive_root_folder: {business}\nprocessing:\n  local_state_file: .state/state.json\n')
    d=Dashboard(root);monkeypatch.setattr(d.learning,'schedule',lambda:None)
    final=root/'test-final.xlsx';write_workbook(final,[SheetSpec('Final',['File','Currency','Total'],[[source.name,'USD',10]])])
    d.invoice.register_final('2026-07',final.name,base64.b64encode(final.read_bytes()).decode(),'10','USD',d.auto.delivery('2026-07')['revision'])
    d.settlement.confirm_sent({'month':'2026-07','reference':'TEST Invoice','sent_date':'2026-07-31','confirmed':True})
    return d,source,rid,final

def build(ctx,**options):
    d,source,rid,final=ctx;s=d.settlement.status('2026-07')
    data={'month':'2026-07','months':['2026-07'],'revision':s['revision'],'confirmed':True,'items':[{'id':rid,'dext_ref':'0:2','note':''}],
          'unlinked_confirmed':True,'unlinked_reason':'The first row is the header',**options}
    return d.settlement.build(data)['package']

def trash_mock(monkeypatch,tmp_path):
    moved=[];folder=tmp_path/'fake-trash';folder.mkdir()
    def move(path):
        path=Path(path);target=folder/(str(len(moved))+'-'+path.name);shutil.move(str(path),target);moved.append((path,target))
    monkeypatch.setattr('send2trash.send2trash',move)
    return moved


def test_build_preserves_sources_final_excel_and_records_actual_row_addresses(settlement):
    d,source,rid,final=settlement;before=source.read_bytes();package=build(settlement)
    folder=d.settlement.folder/package['folder'];row=package['rows'][0]
    assert source.read_bytes()==before==(folder/row['file']).read_bytes()
    assert row['renamed_name'].startswith('R0001_2026-07_날짜미확인_') and row['dext_address']=='Final!2'
    assert (folder/'02_Dext최종제출목록.xlsx').read_bytes()==final.read_bytes()
    book=read_workbook(folder/'03_영수증파일대조표.xlsx')
    assert book['원본-변경이름 대조'][0]['원래 파일명']==source.name
    assert book['Dext 전체 행 대조'][1]['영수증 번호']=='R0001'
    assert d.settlement.verify(package['id'])['ok']


def test_build_requires_sent_and_complete_receipt_mapping(settlement):
    d,source,rid,_=settlement;s=d.settlement.read('2026-07');s.pop('sent');d.settlement.write('2026-07',s)
    with pytest.raises(Conflict):build(settlement)
    d.settlement.confirm_sent({'month':'2026-07','reference':'TEST','sent_date':'2026-07-31','confirmed':True})
    with pytest.raises(Conflict):build(settlement,items=[])
    with pytest.raises(ValueError):build(settlement,items=[{'id':rid,'dext_ref':'archive_only','note':''}])
    with pytest.raises(ValueError):build(settlement,unlinked_confirmed=False)


def test_missing_or_changed_handoff_blocks_all_cleanup(settlement,monkeypatch,tmp_path):
    d,source,rid,_=settlement;p=build(settlement);moved=trash_mock(monkeypatch,tmp_path)
    copied=d.settlement.folder/p['folder']/p['rows'][0]['file'];copied.write_bytes(b'changed')
    assert not d.settlement.verify(p['id'])['ok']
    with pytest.raises(Conflict):d.settlement.cleanup_plan(p['id'],'sources_and_archive')
    assert source.exists() and not moved


def test_changed_original_blocks_cleanup_before_any_move(settlement,monkeypatch,tmp_path):
    d,source,rid,_=settlement;p=build(settlement);moved=trash_mock(monkeypatch,tmp_path);source.write_bytes(b'user replacement')
    with pytest.raises(Conflict):d.settlement.cleanup_plan(p['id'],'sources_and_archive')
    assert not moved and source.read_bytes()==b'user replacement'


def test_sources_only_retains_internal_copy_and_review_state(settlement,monkeypatch,tmp_path):
    d,source,rid,_=settlement;p=build(settlement);moved=trash_mock(monkeypatch,tmp_path)
    archived=d.asset_path(rid)[0];plan=d.settlement.cleanup_plan(p['id'],'sources_only')
    assert plan['count']==1
    result=d.settlement.cleanup({**plan,'confirmed':True})
    assert result['verification']['ok'] and len(moved)==1 and not source.exists()
    assert archived.exists() and d.asset_path(rid)[0]==archived
    assert d.settlement.cleanup_plan(p['id'],'sources_only')['count']==0


def test_internal_copy_cleanup_repoints_lookup_and_reimport_does_not_recreate_duplicate(settlement,monkeypatch,tmp_path):
    d,source,rid,_=settlement;p=build(settlement);moved=trash_mock(monkeypatch,tmp_path)
    archived=d.asset_path(rid)[0];payload=source.read_bytes();plan=d.settlement.cleanup_plan(p['id'],'sources_and_archive')
    assert plan['count']==2
    d.settlement.cleanup({**plan,'confirmed':True})
    assert not source.exists() and not archived.exists() and len(moved)==2
    canonical=d.asset_path(rid)[0];assert canonical.read_bytes()==payload and 'tax_handoff' in canonical.parts
    assert d.month('2026-07')['counts']['unavailable']==0
    c=Collection(d.root);c.asset(payload,'again.jpg','receipt',str(source),month='2026-07');c.close()
    assert not archived.exists() and canonical.read_bytes()==payload
    assert d.settlement.cleanup_plan(p['id'],'sources_and_archive')['count']==0


def test_stale_plan_and_new_receipts_block_cleanup(settlement,monkeypatch,tmp_path):
    d,source,rid,_=settlement;p=build(settlement);plan=d.settlement.cleanup_plan(p['id'],'sources_only');moved=trash_mock(monkeypatch,tmp_path)
    c=Collection(d.root);c.asset(b'new receipt','new.jpg','receipt',str(source.parent/'new.jpg'),month='2026-07');c.close()
    with pytest.raises(Conflict):d.settlement.cleanup({**plan,'confirmed':True})
    assert source.exists() and not moved


def test_replaced_final_excel_requires_new_package(settlement):
    d,source,rid,final=settlement;p=build(settlement)
    write_workbook(final,[SheetSpec('Final',['File','Total'],[[source.name,20]])])
    d.invoice.register_final('2026-07',final.name,base64.b64encode(final.read_bytes()).decode(),'20','USD',d.auto.delivery('2026-07')['revision'])
    assert d.settlement.status('2026-07')['stale']
    with pytest.raises(Conflict):d.settlement.cleanup_plan(p['id'],'sources_only')


def test_trash_failure_preserves_tax_files_and_can_resume(settlement,monkeypatch,tmp_path):
    d,source,rid,_=settlement;p=build(settlement);plan=d.settlement.cleanup_plan(p['id'],'sources_and_archive')
    monkeypatch.setattr('send2trash.send2trash',lambda _:(_ for _ in ()).throw(OSError('Trash unavailable')))
    with pytest.raises(OSError):d.settlement.cleanup({**plan,'confirmed':True})
    assert d.settlement.verify(p['id'])['ok'] and source.exists()
    assert d.settlement.package(p['id'])['cleanup']['status']=='needs_attention'
    moved=trash_mock(monkeypatch,tmp_path);plan=d.settlement.cleanup_plan(p['id'],'sources_and_archive');d.settlement.cleanup({**plan,'confirmed':True})
    assert len(moved)==2 and d.settlement.cleanup_plan(p['id'],'sources_and_archive')['count']==0


def test_no_cleanup_without_explicit_confirmation(settlement):
    d,source,rid,_=settlement;p=build(settlement);plan=d.settlement.cleanup_plan(p['id'],'sources_and_archive')
    with pytest.raises(ValueError):d.settlement.cleanup({**plan,'confirmed':False})
    assert source.exists()


def test_sent_confirmation_blocks_duplicate_invoice_without_changing_old_workflow(settlement):
    d,*_=settlement
    assert d.invoice.history.check('2026-07','reimbursement')['blocked']
    assert d.auto.delivery('2026-07')['prior_invoice_sent']['reference']=='TEST Invoice'

def test_duplicate_receipt_paths_share_one_tax_copy_and_are_all_in_the_mapping(settlement,monkeypatch,tmp_path):
    d,source,rid,_=settlement;duplicate=source.with_name('other-name.jpg');duplicate.write_bytes(source.read_bytes())
    c=Collection(d.root);c.asset(duplicate.read_bytes(),duplicate.name,'receipt',str(duplicate),month='2026-07');c.close()
    p=build(settlement);assert len(p['rows'])==1
    book=read_workbook(d.settlement.folder/p['folder']/'03_영수증파일대조표.xlsx')
    row=book['원본-변경이름 대조'][0];assert 'other-name.jpg' in row['같은 내용의 다른 원본 이름']
    assert row['영수증 열기'].text.startswith('HYPERLINK(')
    assert d.settlement.cleanup_plan(p['id'],'sources_and_archive')['count']==3


def test_symlink_source_is_never_a_cleanup_target(settlement,tmp_path):
    d,source,rid,_=settlement;p=build(settlement)
    elsewhere=tmp_path/'unrelated.jpg';elsewhere.write_bytes(source.read_bytes());source.unlink();source.symlink_to(elsewhere)
    plan=d.settlement.cleanup_plan(p['id'],'sources_only')
    assert plan['count']==0 and elsewhere.exists()


def test_receipt_metadata_and_review_decisions_survive_cleanup(settlement,monkeypatch,tmp_path):
    from receipt_calendar_matcher.review_state import ReviewState
    d,source,rid,_=settlement
    review=d.root/'results/2026-07/dext_reimbursement_workbook_2026-07.xlsx'
    write_workbook(review,[SheetSpec('Test',['test'],[['value']])])
    state=ReviewState(review);state.data['exported']={'receipt:'+rid:{'Date':'2026-07-02'}}
    state.set('receipt:'+rid,'Decision','Personal');state.set('receipt:'+rid,'Uploaded','☑');state.set('receipt:'+rid,'Description','user description');state.save()
    ledger=review.with_suffix('.review.json');before=ledger.read_bytes();book=review.read_bytes()
    p=build(settlement,items=[{'id':rid,'dext_ref':'archive_only','note':'Keep original for accountant; not in this claim'}])
    trash_mock(monkeypatch,tmp_path);plan=d.settlement.cleanup_plan(p['id'],'sources_and_archive');d.settlement.cleanup({**plan,'confirmed':True})
    assert ledger.read_bytes()==before and review.read_bytes()==book
    assert d.settlement.package(p['id'])['rows'][0]['decision']=='Personal'


def test_get_final_file_rejects_path_traversal_and_tampering(settlement):
    d,*_=settlement;p=build(settlement)
    with pytest.raises(ValueError):d.settlement.file('../outside',0)
    file=d.settlement.file(p['id'],1);file.write_bytes(b'tamper')
    with pytest.raises(Conflict):d.settlement.file(p['id'],1)


def test_finder_metadata_is_ignored_but_unknown_documents_block(settlement):
    d,source,rid,_=settlement;p=build(settlement);folder=d.settlement.folder/p['folder']
    (folder/'.DS_Store').write_bytes(b'Finder metadata')
    assert d.settlement.verify(p['id'])['ok']
    (folder/'unexpected.xlsx').write_bytes(b'extra document')
    assert not d.settlement.verify(p['id'])['ok']
