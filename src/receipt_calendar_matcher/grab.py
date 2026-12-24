"""Parse Grab ride receipts locally. Never use the forwarding timestamp."""
import argparse
import base64
import fcntl
import re
import sys
from datetime import datetime
from decimal import Decimal
from email import policy
from email.parser import BytesParser
from html.parser import HTMLParser
from pathlib import Path

from .models import ReceiptFields


def parse(text):
    body = '\n'.join(line.lstrip('> ').strip() for line in text.splitlines() if line.lstrip('> ').strip())
    if not re.search(r'(?i)Grab E-Receipt|JustGrab|Grab Thailand|no-reply@grab\.com', body):
        return None
    if 'Picked up on' not in body and 'Booking ID' not in body:
        return None
    ids = re.findall(r'Booking ID:\s*([A-Za-z0-9-]+)', body)
    days = re.findall(r'Picked up on\s+(\d{1,2} [A-Za-z]+ \d{4})', body)
    totals = re.findall(r'Total Paid\s*:?\s*(฿|THB)\s*(\d{1,3}(?:,\d{3})+|\d+)(\.\d{1,2})?(?=\s|$)', body)
    fields = ReceiptFields(merchant='Grab')
    try:
        if len(ids) != 1 or len(days) != 1 or len(totals) != 1:
            raise ValueError
        day = datetime.strptime(days[0], '%d %B %Y').date()
        total = Decimal(totals[0][1].replace(',', '') + totals[0][2])
        paid = re.search(r'Paid by\s+(?:\[image: ([^]]+)\]|([A-Za-z ]+))\s+[*•]*(\d{4})\s+([\d,.]+)(?=\s|$)', body)
        if paid:
            if Decimal(paid[4].replace(',', '')) != total:
                raise ValueError
            fields.card_name = (paid[1] or paid[2]).strip() + ' ' + paid[3]
        trip = body.partition('Your Trip')[2]
        times = re.findall(r'(?im)^(\d{1,2}:\d{2})\s*(AM|PM)$', trip)
        if times:
            fields.receipt_time = datetime.strptime(''.join(times[0]), '%I:%M%p').time()
        fields.receipt_date, fields.currency, fields.amount = day, 'THB', float(total)
        return fields, ids[0]
    except (ValueError, ArithmeticError):
        fields.issues = ['grab_receipt_needs_review']
        return fields, None


class Body(HTMLParser):
    def __init__(self):
        super().__init__()
        self.lines = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in ('head', 'script', 'style'):
            self.hidden += 1
        if tag == 'img' and not self.hidden and dict(attrs).get('alt'):
            self.lines.append('[image: ' + dict(attrs)['alt'] + ']')

    def handle_endtag(self, tag):
        if tag in ('head', 'script', 'style'):
            self.hidden -= 1

    def handle_data(self, data):
        if not self.hidden and data.strip():
            self.lines.append(data.strip())


def ingest(collection, raw, mid):
    if not re.fullmatch(r'[A-Za-z0-9_-]+', mid):
        raise ValueError('Invalid message ID')
    msg = BytesParser(policy=policy.default).parsebytes(raw)
    if 'grab e-receipt' not in str(msg['Subject']).lower():
        raise ValueError('Unexpected subject')
    origin = 'grab-mail:' + mid
    sha = collection.asset(raw, mid + '.eml', 'email', origin, 'gmail')
    status = _register(collection, msg, mid)
    if status == 'needs_attention':
        collection.mark(sha, status, 'grab_format_or_conflict')
    else:
        collection.mark(sha, 'inventoried')
    return status


def _register(collection, msg, mid):
    part = msg.get_body(preferencelist=('plain', 'html'))
    if not part:
        return 'needs_attention'
    text = part.get_content()
    if part.get_content_type() == 'text/html':
        parser = Body()
        parser.feed(text)
        text = '\n'.join(parser.lines)
    result = parse(text)
    if not result or not result[1]:
        return 'needs_attention'
    fields, booking = result
    with (collection.data / 'grab.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        for row in collection.db.execute("SELECT archive_path FROM assets WHERE kind='receipt' AND archive_path LIKE '%.txt'"):
            old = parse((collection.root / row[0]).read_text(errors='replace'))
            if old and old[1] == booking:
                return 'duplicate' if old[0] == fields else 'needs_attention'
        day = fields.receipt_date.isoformat()
        sha = collection.asset(text.encode(), f'Grab_{day}_{mid}.txt', 'receipt',
                               'grab-booking:' + booking, 'gmail', day[:7])
        collection.mark(sha, 'inventoried')
        return 'added'


if __name__ == '__main__':
    from .collection import Collection
    args = argparse.ArgumentParser()
    args.add_argument('--gmail-id')
    options = args.parse_args()
    db = Collection(Path(__file__).resolve().parents[2])
    try:
        if options.gmail_id:
            encoded = sys.stdin.buffer.read().strip()
            raw = base64.b64decode(encoded + b'=' * (-len(encoded) % 4), altchars=b'-_', validate=True)
            print(ingest(db, raw, options.gmail_id))
            db.snapshot()
            db.backup()
        else:
            for row in db.db.execute("SELECT origin_key FROM origins JOIN assets USING(sha256) WHERE origin_key LIKE 'grab-mail:%' AND status IN ('inventoried','needs_attention')"):
                print(row[0].split(':', 1)[1])
    finally:
        db.close()
