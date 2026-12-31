# Post a TESTING leaderboard built from real data by the code in this checkout, so a
# branch can be tried before it is merged. Never saves or deletes anything in DynamoDB.
#
#   python scripts/post_test_leaderboard.py --print    # show it here, post nothing
#   python scripts/post_test_leaderboard.py            # post to the live channel
#   python scripts/post_test_leaderboard.py --weekly   # include the weekly recap
#
# The "Post Test Leaderboard" GitHub Action runs this too. Needs AWS credentials that can read the two DynamoDB tables and the /leaguebot/*
# SSM parameters.

import argparse
import os
import sys
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("STEAM_TABLE_NAME", "leaguebot-steam-snapshots")
os.environ.setdefault("RIOT_TABLE_NAME", "leaguebot-riot-playtime")

import src.discord
import src.riot_api
import src.steam_api
from src.handler import handler


def mask_secrets():
    # The repo is public, so Action logs are too, and a failed request's error can contain
    # the webhook URL or an API key. GitHub only hides its own secrets, not ones read from
    # SSM, so register them. (The path alone too: connection errors omit the host.)
    webhook = src.discord._webhook_url
    for secret in (webhook, urlparse(webhook).path, src.riot_api._api_key, src.steam_api._api_key):
        if secret:
            print(f"::add-mask::{secret}", flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--weekly", action="store_true", help="include the weekly recap")
    parser.add_argument("--print", action="store_true", dest="print_only", help="print instead of posting")
    args = parser.parse_args()

    if os.environ.get("GITHUB_ACTIONS") == "true":
        mask_secrets()

    if args.print_only:
        sys.stdout.reconfigure(encoding="utf-8")  # emoji on Windows terminals
        src.discord._post = lambda content, cards=(): print(content, *(alt for _png, alt in cards), sep="\n")

    print(handler({"test": True, "weekly": args.weekly}, None)["body"])


if __name__ == "__main__":
    main()
