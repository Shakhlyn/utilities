# eu_hunt

Polls ATS job boards directly, scores roles against a backend/Python/auth lane, keeps its
own company list current, and tells you where your applications are drifting.

Stdlib only. Python 3.9+. No pip install, no API keys, no accounts.

## Files

| File | What it is |
|---|---|
| `eu_hunt.py` | Everything — scraper, scorer, tracker, list maintenance |
| `companies.json` | 122 seed companies, weighted to the regional split |
| `eu_hunt.db` | Created on first run — SQLite state |
| `digest-YYYY-MM-DD.md` | Written by each scan — the roles to actually apply to |
| `eu_hunt.log` | Written by the systemd timers |

---

## Install (five minutes, once)

```bash
mkdir -p ~/eu_hunt && cd ~/eu_hunt
# put eu_hunt.py and companies.json here
python3 eu_hunt.py sync
```

That first `sync` takes 15–25 minutes because it repairs every bad token in the seed list.
Later syncs take 5–8 minutes. Leave it running.

Then install the timers:

```bash
python3 eu_hunt.py install-timer
systemctl --user daemon-reload
systemctl --user enable --now eu-hunt-scan.timer eu-hunt-sync.timer
sudo loginctl enable-linger $USER      # so timers fire when you're not logged in
```

Two timers get installed:

| Timer | Schedule | What it does |
|---|---|---|
| `eu-hunt-scan` | Mon–Fri 08:00 | Scan tracked boards, write the daily digest |
| `eu-hunt-sync` | Mon + Thu 07:00 | Full maintenance — repair, discover, scan, prune, report |

Change the sync days with `--sync-schedule "Tue,Sat 06:30"` (systemd `OnCalendar` syntax).

That's the whole setup. From here your only manual action is reading the digest and
applying.

---

## What `sync` does

One command, five phases, no input required:

1. **Repair** — hits every tracked board. If one fails, it tries slug variants across all
   five ATS platforms to find where the company moved. Fixes the token silently. If it
   can't be found for three consecutive syncs, the entry is dropped.
2. **Discover** — pulls five aggregators (arbeitnow, remotive, himalayas, remoteok, and the
   current HN "Who is hiring?" thread), scores them with the same rules, skips companies
   already tracked. When a posting's apply link resolves to a real ATS board, that company
   is added to `companies.json` and polled directly from then on.
3. **Scan** — every tracked board, writes the digest.
4. **Prune** — drops boards that failed every scan for three syncs; reports boards that are
   empty or consistently off-lane.
5. **Report** — regional split of the board list and of your applications.

Net effect: the list grows by two or three companies per sync and sheds the dead ones. It
does not stay at 122.

---

## Your actual weekly loop

```bash
cat ~/eu_hunt/digest-daily.md          # each morning; apply to what's flagged
python3 eu_hunt.py mark "Pipedrive" applied
python3 eu_hunt.py quota               # Friday
```

`mark` is the one thing the code can't do for itself. Skip it and `quota` goes blind — it
can still show the board-list split but not where your applications actually went. Two
seconds per application.

Roles under two days old are flagged `<<< APPLY TODAY`. That's the window where you're
ahead of the aggregators and competing against a much smaller pool.

---

## Command reference

| Command | Use |
|---|---|
| `sync` | Everything, unattended. This is what the timer runs |
| `run --md digest.md` | Scan tracked boards only |
| `scout --in-region --promote` | Discovery pass on its own |
| `guess "Legora" "Tacto" --region Nordics` | Find boards for named companies |
| `add "Ory" https://jobs.ashbyhq.com/ory --region Germany` | Add from a known URL |
| `audit` | Broken / empty / off-lane / live breakdown |
| `drop "Northvolt"` | Remove one company |
| `quota --days 30` | Regional drift |
| `mark <name> applied\|skipped\|closed` | Track status |
| `list --days 7` | Everything seen recently |
| `export jobs.csv` | Dump the database |
| `stats` | Counts |

---

## The seed list

122 companies matching a 40/20/15/15/10 split:

| Region | Count | Share |
|---|---|---|
| UK | 48 | 39% |
| Nordics | 26 | 21% |
| Baltics | 18 | 15% |
| Netherlands | 18 | 15% |
| Ireland | 6 | 5% |
| Germany | 6 | 5% |

Skewed to distributed 20–200 person companies in fintech, dev tools, and infrastructure.
Several are direct lane matches: Ory (identity, DE), Cerbos (authorization, UK), Veriff and
Salv (identity/AML, EE), Form3 and TrueLayer (auth-heavy fintech, UK).

The tokens are best-guess slugs derived from company names — the first `sync` repairs or
drops the wrong ones automatically, which is why it takes 20 minutes.

---

## Tuning

`SCORING` at the top of `eu_hunt.py` is the whole brain:

- **title** — `fastapi` +5, `backend` +4, `python` +4, `identity/auth/iam` +4
- **title rejects** — manager, staff, principal, intern, mobile, non-engineering: −100
- **body** — stack matches, plus `contractor|b2b|freelance` +4
- **body rejects** — US citizenship, clearance, onsite-only, no-contractors: −100
- **location** — `anywhere/worldwide` +5, `remote` +4, `europe/emea` +3
- **freshness** — ≤2 days +3, ≤7 days +1

Threshold defaults to `--min-score 5`. Too many hits: raise it to 8. Too few: the board
list is the problem, not the threshold — let `sync` run a few more times.

`REGION_HINTS` (same area of the file) maps location text to regions, and `target_split` in
`companies.json` sets the percentages `quota` measures against. Both are plain data.

---

## Checking it's working

```bash
systemctl --user list-timers 'eu-hunt*'    # next fire time
tail -50 ~/eu_hunt/eu_hunt.log             # last run output
journalctl --user -u eu-hunt-sync -n 50    # if a run didn't happen
```

A per-company failure never kills a pass — errors go to stderr and the scan continues.

---

## Known limits

- **SmartRecruiters** returns no description in the list response, so those roles score on
  title and location only and land artificially low.
- `--promote` only fires when an aggregator posting links to a real ATS board. Roughly half
  link to the aggregator's own page; those companies get picked up later by the repair
  phase's slug search, or not at all.
- Boards are polled unauthenticated with a 0.7s delay. Don't lower that below ~0.5s.
- HN discovery depends on the monthly thread, so it contributes in bursts, not evenly.
