"""CLI boundary for scheduled Gmail and manual-file collection. No mail writes."""
import argparse
import base64
import json
from pathlib import Path
import sys

from .collection import Collection
from .config import load_config


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default="config.yaml")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("scan")
    commands.add_parser("status")
    commands.add_parser("mail-ids")
    mail = commands.add_parser("mail")
    mail.add_argument("--gmail-id", required=True)
    mail.add_argument("--raw-file", type=Path)
    mail.add_argument("--base64-stdin", action="store_true")
    mail.add_argument("--retry", action="store_true")
    file = commands.add_parser("file")
    file.add_argument("path", type=Path)
    file.add_argument("--issuer", choices=["samsung", "kb"], required=True)
    channel = commands.add_parser("channel")
    channel.add_argument("--name", choices=["samsung_gmail", "kb_manual"], required=True)
    channel.add_argument("--status", choices=["checked", "waiting_first_statement", "failed", "needs_attention"], required=True)
    channel.add_argument("--detail", required=True)
    args = parser.parse_args()
    config = load_config(args.config)
    collection = Collection(config.root_dir)
    try:
        if args.command == "scan":
            result = collection.scan(config)
            collection.backup()
        elif args.command == "mail":
            if bool(args.raw_file) == bool(args.base64_stdin):
                parser.error("Choose --raw-file or --base64-stdin")
            if args.base64_stdin:
                encoded = sys.stdin.read().strip()
                raw = base64.b64decode(encoded + "=" * (-len(encoded) % 4), altchars=b"-_", validate=True)
            else:
                raw = args.raw_file.read_bytes()
            result = collection.ingest_mail(raw, args.gmail_id, retry=args.retry)
            collection.backup()
        elif args.command == "file":
            result = collection.import_statement(args.path, args.issuer)
            collection.backup()
        elif args.command == "mail-ids":
            result = [dict(r) for r in collection.db.execute("SELECT gmail_id,status FROM emails")]
        elif args.command == "channel":
            collection.channel(args.name, args.status, args.detail)
            result = {"channel": args.name, "status": args.status}
        else:
            result = collection.snapshot()
        if args.command != "status": collection.snapshot()
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except Exception:
        collection.snapshot()
        raise
    finally:
        collection.close()


if __name__ == "__main__":
    main()
