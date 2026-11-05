import base64
from datetime import date
import hashlib
import io
import json
from pathlib import Path
from zipfile import ZipFile
from xml.dom import minidom

import pytest

from test_receipt_review import context
from receipt_calendar_matcher.dashboard import Conflict
from receipt_calendar_matcher.invoice import W,period,render_docx,text,final_amount
from receipt_calendar_matcher.invoice_history import periods
from receipt_calendar_matcher.xlsx_writer import SheetSpec,write_workbook

def document(number=67):
    def p(value):return f'<w:p><w:r><w:rPr><w:b/></w:rPr><w:t>{value}</w:t></w:r></w:p>'
    parts=[p(f'Invoice Number: {number}'),p('Invoice Date: 10.16.2026'),p(f'Invoice Number: {number}'),p('Invoice Date: 10.16.2026'),p('Service(s) for:'),p('Monthly Payment')]
    def row(values):return '<w:tr>'+''.join('<w:tc>'+p(v)+'</w:tc>' for v in values)+'</w:tr>'
    parts.append('<w:tbl>'+row(['Date','Description','Total'])+row(['Oct.01.2026 - Oct.30.2026','$ 11,000','$ 11,000'])+'</w:tbl>')
    parts.append(p('Preserve bank details and recipient'))
    payload=io.BytesIO()
    with ZipFile(payload,'w') as z:
        z.writestr('word/document.xml',f'<w:document xmlns:w="{W}"><w:body>'+''.join(parts)+'</w:body></w:document>')
        z.writestr('word/styles.xml','styles untouched')
    return payload.getvalue()

@pytest.fixture
def invoice_context(context,monkeypatch):
    d,*_=context;folder=d.root/'invoice-test/2026-10';folder.mkdir(parents=True)
    source=folder/'BK0067_monthly.docx';source.write_bytes(document())
    d.invoice.drive=folder.parent
    monkeypatch.setattr('receipt_calendar_matcher.invoice.today',lambda:date(2026,11,5))
    monkeypatch.setattr(d.invoice,'open_word',lambda path:{'status':'requested','message':'test Word request'})
    d.auto.run_once()
    excel=d.root/'final.xlsx';write_workbook(excel,[SheetSpec('Final',['Currency','Total'],[['USD',123.45]])])
    return d,source,excel

def register(invoice_context):
    d,source,excel=invoice_context
    status=d.invoice.status('2026-07')
    return d.invoice.register_final('2026-07','final.xlsx',base64.b64encode(excel.read_bytes()).decode(),'123.45','USD',status['delivery_revision'])

def confirm(invoice_context):
    state=register(invoice_context);d=invoice_context[0]
    d.auto.save_delivery('2026-07','confirm_dext',state['delivery_revision'])
    return d.invoice.status('2026-07')

def test_period_uses_actual_month_end_and_leap_year():
    assert period('2026-11')=='Nov.01.2026-Nov.30.2026'
    assert period('2026-10')=='Oct.01.2026-Oct.31.2026'
    assert period('2028-02')=='Feb.01.2028-Feb.29.2028'
    assert period('2026-02')=='Feb.01.2026-Feb.28.2026'

def test_word_copy_updates_all_duplicates_but_keeps_other_parts():
    original=document();out,changes=render_docx(original,68,date(2026,11,5),'2026-11','monthly','123.45','USD')
    with ZipFile(io.BytesIO(out)) as new,ZipFile(io.BytesIO(original)) as old:
        doc=minidom.parseString(new.read('word/document.xml'));content=text(doc)
        assert content.count('Invoice Number: 0068')==2 and content.count('11.05.2026')==2
        assert 'Nov.01.2026-Nov.30.2026' in content and 'Marketing & Consulting service' in content
        assert content.count('$ 123.45')==2 and '11,000' not in content
        assert 'Preserve bank details and recipient' in content and new.read('word/styles.xml')==old.read('word/styles.xml')
        assert doc.getElementsByTagNameNS(W,'b')
    assert changes=={'number':2,'date':2,'service':1,'period':1,'amount':2}

def test_latest_month_then_highest_number_and_skip_used_other_folder(invoice_context):
    d,source,_=invoice_context
    (source.parent/'BK0066_reimbursement.docx').write_bytes(document(66))
    older=d.invoice.drive/'2026-09';older.mkdir();(older/'BK0068_reimbursement.docx').write_bytes(document(68))
    latest=d.invoice.latest()
    assert latest['source']==str(source) and latest['number']==69 and latest['skipped_used_numbers']
    (d.invoice.drive/'2026-11').mkdir()
    with pytest.raises(ValueError,match='2026-11'):d.invoice.latest()

def test_register_final_preserves_workbook_bytes_and_requires_dext_reconfirmation(invoice_context):
    d,source,excel=invoice_context;before=excel.read_bytes();state=register(invoice_context)
    assert state['final_dext']['amount']=='123.45' and state['final_dext']['sheets']==['Final']
    assert not state['can_create'] and excel.read_bytes()==before
    sha=state['final_dext']['sha256'];assert (d.invoice.store/'final_dext'/f'{sha}.xlsx').read_bytes()==before
    confirm_state=d.auto.save_delivery('2026-07','confirm_dext',state['delivery_revision'])
    assert confirm_state['dext_complete']
    again=register(invoice_context);assert not again['can_create']
    assert len(d.auto.delivery('2026-07')['events'])==3

def test_creation_requires_final_and_confirmation_and_never_overwrites(invoice_context):
    d,source,excel=invoice_context;before=source.read_bytes();state=d.invoice.status('2026-07')
    with pytest.raises(Conflict):d.invoice.create('2026-07','2026-11','monthly',state['revision'])
    state=confirm(invoice_context)
    result=d.invoice.create('2026-07','2026-07','reimbursement',state['revision'])
    path=Path(result['path']);assert path.name=='BK0068_reimbursement.docx' and path.parent.name=='2026-11'
    assert source.read_bytes()==before and result['amount']=='123.45'
    assert result['period']=='Jul.01.2026-Jul.31.2026' and result['output_month']=='2026-11'
    assert d.auto.delivery('2026-07')['invoice']['status']=='in_progress'
    assert d.invoice.latest()['number']==69
    with pytest.raises(Conflict):d.invoice.create('2026-07','2026-11','monthly',state['revision'])
    assert len(list(path.parent.glob('*.docx')))==1
    fresh=d.invoice.status('2026-07')
    assert fresh['history']['blocked']
    with pytest.raises(Conflict,match='기존 Invoice'):d.invoice.create('2026-07','2026-07','reimbursement',fresh['revision'])

def test_template_change_or_final_blob_change_blocks_creation(invoice_context):
    d,source,excel=invoice_context;state=confirm(invoice_context)
    source.write_bytes(document(66))
    with pytest.raises(Conflict):d.invoice.create('2026-07','2026-11','monthly',state['revision'])
    state=d.invoice.status('2026-07');sha=state['final_dext']['sha256'];(d.invoice.store/'final_dext'/f'{sha}.xlsx').write_bytes(b'changed')
    with pytest.raises(Conflict):d.invoice.create('2026-07','2026-11','monthly',state['revision'])
    assert not (d.invoice.drive/'2026-11').exists()

def test_invalid_file_amount_or_stale_final_registration_is_rejected(invoice_context):
    d,source,excel=invoice_context;state=d.invoice.status('2026-07')
    with pytest.raises(ValueError):d.invoice.register_final('2026-07','bad.xlsx',base64.b64encode(b'not excel').decode(),'12','USD',state['delivery_revision'])
    with pytest.raises(ValueError):final_amount('-1','USD')
    with pytest.raises(ValueError):final_amount('NaN','USD')
    with pytest.raises(ValueError):final_amount('1.234','USD')
    register(invoice_context)
    with pytest.raises(Conflict):d.invoice.register_final('2026-07','final.xlsx',base64.b64encode(excel.read_bytes()).decode(),'123.45','USD',state['delivery_revision'])

def test_final_excel_is_authoritative_even_without_monthly_ocr_draft(invoice_context):
    d,source,excel=invoice_context;state=d.invoice.status('2026-11')
    state=d.invoice.register_final('2026-11','final.xlsx',base64.b64encode(excel.read_bytes()).decode(),'11000','USD',state['delivery_revision'])
    delivery=d.auto.save_delivery('2026-11','confirm_dext',state['delivery_revision'])
    assert delivery['dext_complete']
    result=d.invoice.create('2026-11','2026-11','monthly',d.invoice.status('2026-11')['revision'])
    assert result['amount']=='11000' and result['output_month']=='2026-11'
    with d.connect(write=True) as con:con.execute("UPDATE transactions SET merchant='later input'");con.commit()
    assert d.auto.delivery('2026-11')['dext_complete']

def test_duplicate_detection_uses_content_period_and_internal_number(invoice_context):
    d,source,_=invoice_context
    folder=d.invoice.drive/'2026-09';folder.mkdir()
    payload,_=render_docx(document(65),65,date(2026,9,15),'2026-06','reimbursement','2355.81','USD')
    stream=io.BytesIO()
    with ZipFile(io.BytesIO(payload)) as old,ZipFile(stream,'w') as new:
        for entry in old.infolist():
            content=old.read(entry.filename)
            if entry.filename=='word/document.xml':content=content.replace(b'Jun.01.2026-Jun.30.2026',b'June.01.2026-July.31.2026')
            new.writestr(entry,content)
    (folder/'BK0064_reimbursement.docx').write_bytes(stream.getvalue())
    for month in ['2026-06','2026-07']:
        check=d.invoice.history.check(month,'reimbursement')
        assert check['blocked'] and check['matches'][0]['number']=='0065'
        assert check['matches'][0]['folder']=='2026-09'
    assert not d.invoice.history.check('2026-08','reimbursement')['blocked']
    assert not d.invoice.history.check('2026-06','monthly')['blocked']

def test_pdf_only_invoice_is_checked_and_not_assumed_sent(invoice_context,monkeypatch):
    from types import SimpleNamespace
    d,source,_=invoice_context
    (source.parent/'BK0065_reimbursement.pdf').write_bytes(b'PDF fixture')
    monkeypatch.setattr('receipt_calendar_matcher.invoice_history.subprocess.run',lambda *a,**kw:SimpleNamespace(stdout=json.dumps({'text':'Invoice Number: 65\nInvoice Date: 09.15.2026\nReimbursement\nJune.01.2026-July.31.2026'})))
    check=d.invoice.history.check('2026-06','reimbursement')
    assert check['blocked'] and check['matches'][0]['file_type']=='PDF'
    assert check['sent_confirmation'] is None and '미확인' in check['matches'][0]['evidence']

def test_user_sent_confirmation_prevents_new_copy_even_without_files(invoice_context):
    d,*_=invoice_context
    (d.invoice.store/'sent-confirmations.json').write_text(json.dumps({'2026-06':{'status':'user_confirmed_sent'}}))
    check=d.invoice.history.check('2026-06','reimbursement')
    assert check['blocked'] and check['sent_confirmation'] and not check['matches']

def test_invoice_period_parser_handles_full_month_names_and_day_first_dates():
    assert periods('June.01.2026 - July.31.2026')==('2026-06-01','2026-07-31')
    assert periods('01.SEP.2025 - 28.FEB.2026')==('2025-09-01','2026-02-28')
    assert periods('01.06.2026 - 30.06.2026')==('2026-06-01','2026-06-30')


def test_create_opens_word_only_after_recording_review_state(invoice_context,monkeypatch):
    d,source,_=invoice_context;state=confirm(invoice_context);opened=[]
    def launch(path):
        assert path.is_file()
        assert d.auto.delivery('2026-07')['invoice']['status']=='in_progress'
        opened.append(str(path))
        return {'status':'failed','message':'Word unavailable'}
    monkeypatch.setattr(d.invoice,'open_word',launch)
    result=d.invoice.create('2026-07','2026-11','monthly',state['revision'])
    assert result['word_open']['status']=='failed' and opened==[result['path']]
    path=Path(result['path']);path.write_bytes(path.read_bytes()+b'user edit')
    before=path.read_bytes()
    retry=d.invoice.open_generated('2026-07')
    assert retry['path']==result['path'] and path.read_bytes()==before
    assert len(list(path.parent.glob('*.docx')))==1
    assert d.invoice.status('2026-07')['generated']['path']==result['path']


def test_word_launch_failure_is_reported_without_raising(monkeypatch,tmp_path):
    from types import SimpleNamespace
    from receipt_calendar_matcher.invoice import InvoiceBuilder
    calls=[]
    def run(args,**kwargs):
        calls.append(args);return SimpleNamespace(returncode=1)
    monkeypatch.setattr('receipt_calendar_matcher.invoice.subprocess.run',run)
    path=tmp_path/'example.docx'
    assert InvoiceBuilder.open_word(path)['status']=='failed'
    assert calls==[['/usr/bin/open','-a','Microsoft Word',str(path)]]
    monkeypatch.setattr('receipt_calendar_matcher.invoice.subprocess.run',lambda *a,**kw:SimpleNamespace(returncode=0))
    assert InvoiceBuilder.open_word(path)['status']=='requested'


def test_reopen_rejects_missing_or_redirected_invoice(invoice_context):
    d,*_=invoice_context
    with pytest.raises(ValueError,match='없습니다'):d.invoice.open_generated('2026-07')
    state=confirm(invoice_context)
    result=d.invoice.create('2026-07','2026-11','monthly',state['revision'])
    path=Path(result['path']);path.unlink();path.symlink_to('/etc/hosts')
    with pytest.raises(ValueError,match='찾을 수'):d.invoice.open_generated('2026-07')
