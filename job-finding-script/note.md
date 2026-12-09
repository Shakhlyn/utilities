Found and confirmed one ordering risk in the dry run: a board promoted in step 2 gets scanned in step 3, and if it fails once, step 4 could drop it immediately. It's guarded — audit --drop-broken requires scans >= min_scans (default 3) and every scan failed — so a new board gets three chances across three syncs before removal. Verified with the trace above.

Rewriting the README as the complete guide:

Ran a command, read a file

Three files, self-maintaining, no manual list work.

Setup
bash
mkdir -p ~/eu_hunt && cd ~/eu_hunt
# put eu_hunt.py and companies.json here

python3 eu_hunt.py sync                # 15-25 min the first time, leave it

python3 eu_hunt.py install-timer
systemctl --user daemon-reload
systemctl --user enable --now eu-hunt-scan.timer eu-hunt-sync.timer
sudo loginctl enable-linger $USER

Done. Two timers now run: a daily weekday scan at 08:00, and a full sync Monday and Thursday at 07:00.

What sync does unattended
Repair — hits every tracked board. On failure it searches slug variants across all five ATS platforms to find where the company moved, and rewrites the token. Three consecutive unrepairable syncs and the entry is dropped.
Discover — five aggregators plus the current HN "Who is hiring?" thread. When a posting's apply link resolves to a real ATS board, that company is appended to companies.json and polled directly from then on.
Scan — all tracked boards, writes the digest.
Prune — drops boards broken across three syncs, reports empty and off-lane ones.
Report — regional split of the list and of your applications.

The list grows by two or three per sync and sheds the dead. It won't sit at 122.

Your only manual step
bash
cat ~/eu_hunt/digest-daily.md
python3 eu_hunt.py mark "Pipedrive" applied

mark is the one thing the code genuinely can't do for itself — it has no way to know what you sent. Skip it and quota can still show the board-list split, but not where your applications actually went, which is the half that matters. Two seconds each.

First sync is slow because the seed tokens are name-derived guesses and the repair phase fixes them one at a time. Subsequent syncs run in 5–8 minutes.

Check it's alive with systemctl --user list-timers 'eu-hunt*' and tail -50 ~/eu_hunt/eu_hunt.log.