# LeagueBot

A serverless Discord bot that tracks daily gaming playtime for a group of friends
across **multiple sources** (Steam and League of Legends via Riot) and posts a single
**unified leaderboard** to a Discord channel.

## How it works

An AWS Lambda runs daily at 9 AM EST (via EventBridge). It collects each person's
playtime from every source, **merges it per person** (so someone's League and Steam
hours combine into one entry), regroups it **by game**, and posts to Discord via webhook:

- **Daily leaderboard** — every day, listing every game anyone played, ranked by the
  group's total hours, with each player's time underneath.
- **Weekly recap** — additionally on Sundays, the same thing over the whole week.

Each source derives period totals differently but produces the same normalized shape
(`src/models.py::PlayerPlaytime`):

- **Steam** only exposes lifetime per-game totals, so we store a daily snapshot in
  DynamoDB and diff it (today vs. yesterday for daily, today vs. the previous Sunday for weekly).
- **Riot** exposes exact match durations for a time window, so daily is a live query;
  each day's computed hours are persisted so the weekly recap sums the week instead
  of re-querying Riot (which would exceed the dev-key rate limit / Lambda timeout).

Players live in one roster, `config.PLAYERS` — one row per person, keyed by a
source-neutral `player_id`. Each person's source handles are just fields on their row
(`steam_id`, and/or `riot: {game_name, tag_line}`); include whichever apply. Both
sources emit playtime keyed by `player_id`, so a person's Steam and League hours merge
into one leaderboard row automatically.

## Project structure

```
src/
  config.py             - Region, base URLs, and the unified player roster (PLAYERS)
  models.py             - PlayerPlaytime: the normalized per-person, per-game unit
  riot_api.py           - Riot API calls (PUUID lookup, match history, duration)
  steam_api.py          - Steam API calls (persona name, owned games / playtime)
  riot_snapshot.py      - DynamoDB store for computed daily League hours
  steam_snapshot.py     - DynamoDB store for daily Steam lifetime snapshots
  sources/
    riot.py             - League source: daily/weekly -> list[PlayerPlaytime]
    steam.py            - Steam source: daily/weekly -> list[PlayerPlaytime]
  unified_leaderboard.py- Merges every source per person, then regroups by game
  discord.py            - Posts the unified leaderboard to Discord via webhook
  handler.py            - Lambda entry point
cdk/
  stacks/               - CDK infrastructure (Lambda, DynamoDB, EventBridge, IAM)
tests/                  - Unit tests
```

## Secrets

API keys are fetched at runtime from AWS SSM Parameter Store:

- `/leaguebot/riot-api-key` - Riot Games API key
- `/leaguebot/steam-api-key` - Steam Web API key
- `/leaguebot/discord-webhook-url` - Discord webhook URL

## Development

```bash
pip install -r requirements.txt
pip install -r requirements-test.txt
python -m pytest tests/ -v
```

Or run `bash build.sh` to install deps and run tests in one step.

### Test posts

Post a leaderboard labelled **TESTING**, built from real data, without changing anything
in DynamoDB:

- **From GitHub**: Actions tab → *Post Test Leaderboard* → *Run workflow*, then pick the
  branch to try. The branch must already contain that workflow file.
- **From your computer**, on the branch you want to try (needs AWS credentials):
  `python scripts/post_test_leaderboard.py`. Add `--print` to only show it in the
  terminal, or `--weekly` to include the weekly recap.
- **After deploying**, run the Lambda with the event `{"test": true}`, or
  `{"test": true, "weekly": true}`.

Running the Lambda without `"test": true` is a real run: it posts unlabelled and
overwrites that day's snapshots. On Sundays after the 9 AM run there is no earlier
snapshot left to compare against, so a test posts nothing.

## Deployment

Merging a PR to `main` triggers a GitHub Actions workflow that runs `cdk deploy` to
update the Lambda and infrastructure on AWS.
