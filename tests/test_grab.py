from email.message import EmailMessage
from receipt_calendar_matcher.collection import Collection
from receipt_calendar_matcher.grab import ingest
from receipt_calendar_matcher.parser import parse_receipt

TEXT = """Forwarded message
Date: 2030-06-01
Subject: Your Grab E-Receipt
Picked up on 31 May 2030
Booking ID: A-EXAMPLE
Total Paid
฿1,020.50
Fare
990
Paid by
[image: Amex] 0000
1020.50
Your Trip
12:09AM
1:00AM"""


def mail(text, html=False):
    m = EmailMessage()
    m['Subject'] = 'Fwd: Your Grab E-Receipt'
    if html:
        m.set_content('<div>' + text.replace('\n', '</div><div>') + '</div>', subtype='html')
    else:
        m.set_content(text)
    return m.as_bytes()


def test_forwarded_ride(tmp_path):
    f = parse_receipt(TEXT)
    assert (str(f.receipt_date),str(f.receipt_time),f.amount,f.currency,f.merchant,f.card_name) == (
        '2030-05-31','00:09:00',1020.50,'THB','Grab','Amex 0000')
    db = Collection(tmp_path)
    try:
        assert ingest(db,mail(TEXT,True),'first') == 'added'
        assert ingest(db,mail(TEXT),'forward') == 'duplicate'
        assert ingest(db,mail(TEXT.replace('1020.50','999')),'conflict') == 'needs_attention'
        assert db.db.execute("SELECT count(*) FROM assets WHERE kind='receipt'").fetchone()[0] == 1
        assert db.db.execute("SELECT folder_month FROM origins WHERE origin_type='gmail' AND folder_month IS NOT NULL").fetchone()[0] == '2030-05'
    finally:
        db.close()


def test_no_forward_date_or_wrong_currency():
    for bad in (TEXT.replace('฿','USD'), TEXT+TEXT, TEXT.replace('31 May','32 May')):
        f = parse_receipt(bad)
        assert f.amount is None and f.receipt_date is None
