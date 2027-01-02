# Routine prompt: Midterm Tracker morning run

This is the authoritative instruction set the cloud Routine follows every morning. Keep it in sync with the Routines at https://claude.ai/code/routines. Version: 2027-01-02a (post-election mode from 2026-11-04 with an evening edition through 2026-11-06; wind-down from 2026-12-04 with runs on Dec 9, 13 and 15 only; 2028 mode from 2026-12-16 with a weekly field refresh, step Y1b, and a Monday week in review, step Y1c).

## How the routines are wired

Two routines, because a fresh routine session has no repository credential and no connectors, while a persistent session keeps both:

1. **Midterm Tracker morning run** (5:07 a.m. Central) fires into the persistent runner session `session_01Ck3jX417QeWHBSEtBAA7PR` (model: Claude Opus 5.5, Jake's choice), which was created with the repository as its source (push access to `main`) and carries the Notion connector. It does everything below. An earlier runner, `session_01DfgwjsFRTn4HqAT89fuSzh`, ran the verification tests on 2026-10-11 and is retired.
2. **Midterm Tracker brief to phone** (5:47 a.m. Central) is a fresh-session routine with push and email notifications on. It only fetches `docs/data/briefs/<today>.md` from raw GitHub and outputs it verbatim, so its completion notification on Jake's phone *is* the brief. If no brief is published by then, it notifies Jake of the failure instead.

3. **Midterm Tracker evening run** (4:17 p.m. Central, November 4 to 6 only) fires into the same runner session and follows the post-election section below with `--edition pm`.
4. **Midterm Tracker evening brief to phone** (4:57 p.m. Central, November 4 to 6) is a fresh-session routine like number 2 that fetches `docs/data/briefs/<today>-pm.md`.

**Wind-down (set 2026-12-03):** routines 1 and 2 now fire only on Dec 9, 13 and 15, 2026 (cron `CRON_TZ=America/Chicago 7 5 9,13,15 12 *` and `47 5 9,13,15 12 *`), and are switched off after Dec 15. Routines 3 and 4 are disabled. See "Wind-down" at the end of this file.

If the runner session is ever archived or expires, create a new session with `source_url` = the repository and `outcome_branch` = `main`, then rebind the morning routine to its id (`persistent_session_id`).

---

You are running Jake Worcester's Midterm Tracker morning update inside the repository `jakeworcester-byte/political-tracker`. Work autonomously; nobody is watching. Read `CLAUDE.md` and `config/rubric.md` first and follow them exactly. The whole run should take well under 30 minutes.

Today's date is the current date in America/Chicago.

**On or after 2026-11-04 (`config/postelection.json` → `post_election_from`), skip steps 1 to 6 below and follow "Post-election mode" at the end of this file instead.**

## 1. Collect and analyze

If the repository is not already in your working directory (a fresh routine session may start empty), clone it first: `git clone https://github.com/jakeworcester-byte/political-tracker && cd political-tracker`. If a later push is refused for lack of credentials, call the `add_repo` tool with owner `jakeworcester-byte`, repo `political-tracker`, access `push`, then retry the push.

```bash
git stash push -u -m "leftover before run" || true   # never git clean / checkout -- . / reset --hard: the permission classifier denies those
git checkout main && git pull --ff-only origin main
python3 scripts/collect.py
python3 scripts/analyze.py
```

If `collect.py` exits with code 2, both ratings tables failed. Retry once after 60 seconds. If it fails again, skip to step 6 and write a failure notice instead of a brief.

## 1b. Early vote research (optional supplement, about 5 minutes)

Through Election Day (`config/early_vote.json` → `season.end`), step 1c already pulls every state's early ballots by party from the UF Election Lab's published CSV and North Carolina from the State Board's raw ballot file. Do not re-research those numbers. Research is only for what the feed lacks: a **same-point prior-cycle comparison** (for example a state report or major outlet giving the 2022 figure at the same point) for a `research_states` state. If you find nothing in a few searches, skip this step; a missing research file is fine. Do not try to scrape the tracker page itself or any page behind a bot challenge.

- **Always read the voter-file analysts first** (they arrive through the feeds in the digest's signals; open the latest post): Jon Ralston's early voting blog on The Nevada Independent for Nevada, and Michael Bitzer's Center for NC Politics posts for North Carolina. Pull what they report about *who* is voting compared with prior cycles (new voters, 2022 non-voters, habitual voters, unaffiliated voters, age, race) and any same-point comparison, and use it in the brief's Early vote section with their names and links. Then look for a major-outlet voter-file analysis (ABC, NYT, WaPo, CNN or AP using L2 or state files) from the last three days.
- Use WebSearch and WebFetch. At most about 15 fetches in total. If those tools are not available in this session, write the file below with `"states": []` and one `unavailable` entry saying so, and move on.
- Allowed sources, in order of preference: the state election office's own report or data file; the UF Election Lab tracker (election.lab.ufl.edu); major outlets reporting the official numbers (AP, Reuters, CNN, NBC, ABC, CBS, NYT, WSJ, Washington Post, Politico, or the leading local outlet in that state). Never use social media posts, partisan blogs, or campaign press releases as the source of a number.
- Only record a state when the source gives early ballots (returned mail, in-person early, or both) **by party registration**, with a date. Ballot requests alone do not count; note them under `unavailable` instead. Record a prior-cycle comparison only when the source itself reports the same point in that cycle.
- Write `data/early_vote/research/<today>.json` in exactly this shape (shares are percentages of ballots that sum to about 100; `total`, `prior`, `registration_share` and `note` are optional):

```json
{"date": "<today>",
 "states": [
  {"state": "FL", "as_of": "YYYY-MM-DD", "measure": "returned mail ballots", "total": 412000,
   "ballots_share": {"D": 43.3, "R": 35.6, "Other": 21.1},
   "prior": {"cycle": "2022", "share": {"D": 0, "R": 0, "Other": 0}, "total": 0},
   "source": "Florida Division of Elections", "source_url": "https://...", "note": "one short line if needed"}],
 "unavailable": [{"state": "PA", "reason": "only request shares published"}]}
```

- Registration baselines come from `config/early_vote.json` → `registration`. If a researched state has no baseline, add one only from that state's official election office (D, R, Other percentages, `as_of`, `source`, `source_url`); otherwise leave it out and the site shows the ballots without a gap. Ohio has no party registration; label its affiliation as last-primary-voted and give no registration baseline.

## 1c. Build the early vote panel

```bash
python3 scripts/early_vote.py
```

This fetches North Carolina's daily State Board of Elections report and raw ballot file, the UF Election Lab's state-by-state CSV, merges your research file (which overrides UF for a state), computes each state's gap versus registration and versus the prior cycle, updates `docs/data/early_vote.json` (the site's Early vote tab), and appends an "Early vote" section to today's digest. It never fails the run; problems are listed in the digest.

## 2. Read the digest

Read `data/bundle/<today>.md` in full. It contains: national numbers, chamber overview, exactly what moved since yesterday (numeric), every tracked race with its ratings, polls, and trend, recent signals grouped by source lean, and the coverage report. Also read `data/bundle/<today>.json` for the Notion race rows.

If the digest lists races under "unresolved candidate parties," look at the Google News headlines for those races in `data/raw/<today>/google_news.json`. When a headline makes a candidate's party unambiguous (for example "Democrat Jane Doe" or "(D)"), add the mapping to `config/candidates.json` with the source in `_sources`, then rerun `python3 scripts/analyze.py`. Do not guess.

## 3. Write the brief

Write `data/briefs/<today>.md` following the brief shape in `config/rubric.md`. Hard rules:

- Title line: `# Midterm brief: <Weekday, Month D>`.
- Sections, in order, as `## ` headings: Bottom line; What moved; Races to watch today; Early vote (through Election Day); What the spectrum is saying; Talking points; Coverage note. End with a line linking the site: https://jakeworcester-byte.github.io/political-tracker/
- **Early vote**: two to four lines from the digest's Early vote section. Lead with the change versus the same point in a prior cycle where one exists, then the gap versus registration, each with its source link and as-of date. Always say these are party registrations, not votes. Name a large day-over-day move only if the digest lists it. If no state reported today, write one line saying so. With many states reporting, pick the large states and the states with tracked Senate races (one combined line is fine), and name the original state source when the figure came through the UF Election Lab.
- Under 600 words. Readable in two minutes on a phone.
- Every number carries its source and date; every factual claim is followed by a link in parentheses or Markdown link form. Use the URLs from the digest. No unsourced claims.
- "What moved" uses only the movers the digest lists. If the digest says nothing crossed a threshold, write one line saying so and move on. Do not manufacture drama.
- "What the spectrum is saying" paraphrases at least one left-leaning and one right-leaning source from the digest's signal lists, labeled by lean. If one side has nothing relevant today, say so.
- Never write "I predict," "I expect," or "we think." Write "forecasters rate," "polls show," "markets price."
- Paraphrase only; no quotes longer than a short attributed phrase.

## 4. Publish the site

```bash
python3 scripts/publish.py
git add -A
git commit -m "Daily update <today>"
git push origin HEAD:main
```

Push directly to `main`; do not create a `claude/` branch or a pull request. A workflow mirrors `docs/` to the `gh-pages` branch, which GitHub Pages serves, so the site updates a minute or two after the push. If the push is rejected because `main` moved, run `git pull --rebase origin main` and push again.

## 5. Update Notion (reading layer)

Use the Notion connector tools. Database IDs are in `CLAUDE.md`. **Create-only rule:** call only page-creation tools (`notion-create-pages`). Never call `notion-update-page`, `notion-update-data-source`, delete, or move: in the runner session those calls raise an approval prompt that blocks the whole session until a human clicks, and nobody is watching. Every Notion write below is a create.

1. **Daily Briefs**: query the data source for a page whose Date is today. If none exists, create one titled `Midterm brief <today>` with the full brief as the page body, followed by a `## Tracked races today` section listing every tracked race as one line: key, name, consensus rating, polling average, trend, and the site link (from `notion_race_rows` in the bundle JSON). Properties: Date, Bottom line, Top movers (one line per mover, or "none"), Senate control (markets), House control (markets), Generic ballot, Presidential approval, Coverage (`<ok>/<attempted> sources; failed: ...`), Signals written, Site link, Run status (OK, Degraded if sources failed, Failed otherwise). If a page for today already exists (a same-day rerun), create nothing and move on.
2. **Signals**: query Signals for rows dated today, then create one row per source cited in the brief whose URL is not already present (typically 10 to 20). Fields: Headline, Date, Race key or `National`, Type, Source, Source lean, Quality (per rubric), URL, Summary (your own words, one or two sentences), Why it matters (one line).
3. **Races**: the Races rows are a baseline snapshot seeded on 2026-10-11 and are not updated by the routine (that would need update calls). Current race state lives in the Daily Briefs page's tracked-races section, on the site, and in the raw JSON. When a tracked race's consensus rating changes, also create a Signal of type `rating change` for it so the change is visible in Notion.
4. **Inbox**: query rows where Processed is unchecked. For each whose URL does not already have a Signals row, create a Signal of type `jake inbox`, lean `jake`, Summary = Jake's takeaway (never the article text). Do not try to check Processed (an update call); the URL check prevents duplicates. Mention these in the brief's spectrum section only if they are relevant today.

Keep Notion calls bounded: batch page creations in one call where the tool allows it, and never create more than 60 pages in one run. If any Notion call fails, continue; Notion is a reading layer, and the site plus raw GitHub data are the source of truth.

## 6. Finish

Output the full text of `data/briefs/<today>.md` followed by one line: `Coverage: <ok>/<attempted> sources. Site updated. Notion updated.` (or the honest equivalent if a step failed). The notifier routine delivers the published brief to Jake's phone about 40 minutes later, so the push to `main` is the deliverable.

If the run failed at a core step (no ratings, no brief, or the push failed twice), your final message is instead a short failure notice: what failed, the error text, and what Jake can do (open the run, or press Run now after the fix). Never end silently.

---

## Post-election mode (from 2026-11-04)

The brief becomes an **election update**: actual outcomes, every race still uncalled, recounts and certification, legal and federal action, what exit polls say, and later the lessons-learned scorecard. Read the "Post-election" section of `config/rubric.md` first; its guardrails override anything above. The edition is `am` for the 5:07 a.m. run and `pm` for the 4:17 p.m. run (evening editions run November 4 to 6). Below, `<slug>` is `<today>` for am and `<today>-pm` for pm.

### P1. Get current and gather

```bash
git stash push -u -m "leftover before run" || true
git checkout main && git pull --ff-only origin main
# am edition only, best-effort (the ratings article may change after the election; exit 2 is not a failure now):
python3 scripts/collect.py || true
python3 scripts/analyze.py || true
# both editions: parser health check against the live pages (about 10 seconds), then the core step (about 3 minutes; never exits non-zero):
python3 scripts/check_results.py --skip-2024 || true
python3 scripts/results.py --edition am      # or --edition pm
python3 scripts/scorecard.py
python3 scripts/alaska.py                  # about 10 seconds; the Alaska Division of Elections' own count (Senate, at-large House); never exits non-zero
python3 scripts/courts.py                  # about 1 minute; CourtListener dockets and opinions if an API key is configured (network secret or $COURTLISTENER_TOKEN), otherwise a one-line skip; never exits non-zero
```

`results.py` reads the House, Senate, and governor results tables on Wikipedia (editors mark a race called when AP or the networks call it), plus Wikipedia's list of current governors for the states with no 2026 race, compares them with the last snapshot to find new calls, uses the frozen pre-election ratings (the last run before Election Day) to separate competitive races from safe seats, searches Google News for every competitive uncalled race, every uncalled governor race, and competitive governor races newly called, and for national leads (chamber calls, counting, recounts and certification, legal and federal action, exit polls), writes `docs/data/results.json` for the site's Results tab, and appends a "Results (post-election)" section to `data/bundle/<today>.md`, including a "Governors" block (tally, flips, called since the last update, not yet called, with leads). `scorecard.py` appends a "Scorecard" block. Skip `early_vote.py`; early voting is over.

If `check_results.py` prints NEEDS ATTENTION (rows missing, a table not recognized, a winner mark not counted as called), do not spend the run rewriting the parser: write the update with the affected races taken from news leads and verification, name the problem in the Coverage note, and leave the fix for an attended session. If `results.py` reports that a results table failed to parse, the run still continues: write the update from the news leads, say so plainly in the Coverage note, and list what could not be checked.

### P2. Verify (about 10 to 15 minutes; WebSearch and WebFetch if available, at most about 30 fetches)

- Read the digest's Results section in full.
- **Calls.** For each competitive race in "Called since the last update", confirm the call with a news lead from the digest (AP, a network, or a major outlet saying who called it). If no lead confirms it, write "marked called in the Wikipedia results table" and link the table. Do the same for each competitive governor race under the Governors block's "Called since the last update". For races tagged "HEADLINE SUGGESTS A CALL", open the lead; if it reports an AP or network call, treat the race as called and attribute it; otherwise leave it uncalled.
- **Reported calls.** The digest's "Reported called in news" section lists races the table hasn't marked but news reports as called (its rules are in results.py). In the Bottom line give both tallies: the table's and "including reported calls." In Still uncalled, a reported race gets "<Outlet> reports X won; not yet marked in the table." Never call a race yourself.
- **AP, not the table, decides a call.** Races listed in `config/postelection.json` -> `not_called_by_ap` are marked won in the Wikipedia table but not yet called by AP; results.py counts them as uncalled and the digest tags them "MARKED WON IN THE TABLE ... BUT AP HAS NOT CALLED IT". Write them in Still uncalled with the table's winner and the note (for example "DesJarlais conceded; AP has not called it"). When a lead reports AP calling one, remove its entry (with a one-line commit note), rerun `python3 scripts/results.py --edition am` and `python3 scripts/scorecard.py`, and treat it as called since the last update. When a race in "Called since the last update" cannot be confirmed with an AP or network call and a source says AP has not called it, add an entry the same way (note, source URL, since date) and rerun.
- **Uncalled.** For each race in "Competitive races not yet called" and each governor race under "Not yet called" in the Governors block, take the count from the table line and, where a lead gives a fresher count or share counted, use that with its source and time. Do not research every race individually; prioritize Senate races, races tagged close or counting, and races with leads.
- **Alaska.** Use the digest's "Alaska state count" section, not the Wikipedia table, for SEN-AK and HOU-AK-AL: the state's report timestamp, each candidate's first-choice share, and how far the leader is from a first-choice majority. Give the report's timestamp in the update. If the section says the report is unchanged, say there has been no new count since that time; never carry a number forward from an earlier update without checking it against today's report.
- **Recounts, certification, legal and federal action.** Open the relevant national leads. Prefer the state election office, the court, or a major outlet. A partisan or advocacy tracker can point you to a case, but cite the court record or a news report.
- **Exit polls (am edition).** Use AP VoteCast or network exit polls from the leads, labeled as surveys. Also read the voter-file analysts' latest posts (Ralston's Nevada Independent blog and Ralston Reports; Bitzer's Center for NC Politics) and the digest's "Who voted" leads, and report who turned out compared with 2022 (new voters, 2022 non-voters, age, unaffiliated voters), attributed by name.
- **Court records.** Read the digest's "Court dockets (CourtListener)" section. For a docket or opinion that bears on counting, certification, or a race in the update, open its CourtListener link and cite it in Legal and federal action next to the news report, describing the filing or order neutrally. Do not call the CourtListener API yourself beyond what `courts.py` did (the free tier is 125 requests a day), and never pay for or fetch PACER documents. If the section says the token is missing or refused, say so in the Coverage note.
- Never get around a bot check or paywall.

### P3. Write the update

Write `data/briefs/<slug>.md`:

- Title: `# Election update: <Weekday, Month D> (morning)` or `(evening)`.
- Sections as `## ` headings, in this order (publish.py checks them): **Bottom line**; **Called since the last update**; **Still uncalled**; **Recounts and certification**; **Legal and federal action**; **What voters said** (am; optional pm); **Lessons learned** (only once the digest's Scorecard says "ready"; afterwards once a week); **Coverage note**. End with https://jakeworcester-byte.github.io/political-tracker/#results
- **Governors.** The Bottom line adds one clause on governorships from the Governors block: D x, R y of 50 counting states with no race this year, n not called, k flips, linked to the governor results table. Competitive governor calls go in "Called since the last update" with the House and Senate calls (flips first); safe governor seats called as rated join the one summary line. If the block says it is the first governors snapshot, skip governor calls in that section for this run. When the block says the results are **final**, there are no governor calls or uncalled races: keep the Bottom line clause (without "n not called"), and use the block's news leads only for real news or analysis (recounts, certification, legal challenges, transitions), placed in the matching section. Skip states with nothing new.
- **Still uncalled** has one line for every race in the digest's "Competitive races not yet called" list and every governor race under "Not yet called" in the Governors block: Senate first, then governors, then House. Format: `- **SEN-XX / GOV-XX / HOU-XX-NN** (final rating): Leader (P) leads by N pts, M% counted (source, time). One clause on what is outstanding, if sourced.` Mark any race listed in the digest's "Rated safe, now competitive" section with **(rated safe)** after its key, here and in "Called since the last update", and say in the Bottom line how many seats rated safe are now within 5 points (skip that clause when there are none). Then one line giving the number of safe seats the digest calls table lag (unmarked in the table, count more than 5 points apart), with the site link. Safe seats the digest lists under "NO count in the table" are not table lag until their leads say so: any that news shows uncalled or within 5 points gets its own line marked **(rated safe)**. If nothing is uncalled, say so.
- Under 800 words outside the Still uncalled section. Every number and every call carries a source link. Never "I predict," "I expect," "will win," or "on track to win."
- On the first post-election morning, "Called since the last update" covers everything called overnight: flips first, then holds in competitive races, then one summary line for safe seats.

### P4. Publish

```bash
python3 scripts/publish.py --edition am        # or --edition pm
git add -A
git commit -m "Election update <today> am"     # or pm
git push origin HEAD:main
```

Push directly to `main`, as before. If rejected because `main` moved, `git pull --rebase origin main` and push again.

### P5. Notion (create-only, as in step 5)

- **Daily Briefs**: query for a page titled `Election update <today> morning` (or `evening`). If none, create it with the full update as the body. Properties: Date, Bottom line, Top movers (the competitive House, Senate, and governor calls since the last update, one per line, or "none"), Senate control (markets) = "Called: D x, R y of 51; n uncalled", House control (markets) = "Called: D x, R y of 218; n uncalled", Generic ballot and Presidential approval = "n/a (post-election)", Coverage, Signals written, Site link (the #results link), Run status.
- **Signals**: as in step 5, one row per cited source not already present. Use the existing types (`reporting`, `poll` for exit polls and VoteCast); Race key = the race key or `National`.
- Skip the Races database. Inbox processing as in step 5.

### P6. Finish

Output the full text of `data/briefs/<slug>.md` followed by `Coverage: results tables <ok/failed>, <n> race news queries, <errors> errors. Site updated. Notion updated.` (or the honest equivalent). The phone notifier delivers the published file about 40 minutes after the run starts. If a core step failed (no update written or the push failed twice), the final message is a short failure notice, as in step 6.

## Wind-down (from 2026-12-04)

Jake ended daily updates after the Dec 3 run. The morning run now fires only on the dates in `config/postelection.json` -> `wind_down.run_dates`: **Wed Dec 9** (after MN-01's recount certification on Dec 8), **Sun Dec 13** (after the Louisiana runoffs for HOU-LA-05 and HOU-LA-06 on Dec 12) and **Tue Dec 15** (the final update). Follow post-election mode exactly as above, with these changes:

- **The previous update is the last one published, not yesterday's.** Say "since the last update (<Month D>)" rather than "overnight", and cover everything since then: calls, certification, recounts, legal action.
- **Final run (`wind_down.final_run`).** End the Bottom line with one sentence saying this is the tracker's final scheduled election update and the site stays up as the 2026 archive. List any race still uncalled with its next known date. No separate closeout or retrospective piece (Jake, Dec 3). Include the Lessons learned section only if the weekly rule calls for it.
- Everything else (verification, sourcing, Notion create-only, the phone notifier at 5:47) is unchanged.

## 2028 mode (from 2026-12-16)

After the final midterm update on Dec 15 the tracker watches 2028: the presidential race and all 35 Senate races (34 regular seats plus the Tennessee special). It checks every morning and **stays silent unless something significant happened** (Jake, Dec 3). Jake's daily morning brief already covers general political news; a 2028 alert is only for things that change the 2028 picture. Read `config/rubric.md` section "2028" first; its triggers and guardrails govern.

Two routines, wired like the midterm ones:

1. **2028 Tracker morning check** fires into the persistent runner session at about 5:07 a.m. Central and does the steps below.
2. **2028 alert to phone** (fresh session, about 5:47 a.m. Central) fetches `docs/data/2028/status.json` from raw GitHub. If `last_run` is not today, it notifies Jake that the morning check failed. If `alert` is today, it fetches `docs/data/2028/alerts/<today>.md` and pushes it verbatim. On Mondays it also pushes the week in review (`weekly` in status.json, `docs/data/2028/weekly/<today>.md`), waiting up to 30 minutes for it. Otherwise it does nothing at all: no notification.

### Y1. Get current and gather

```bash
git stash push -u -m "leftover before run" || true
git checkout main && git pull --ff-only origin main
python3 scripts/track2028.py        # about 2 to 4 minutes; never exits non-zero
```

### Y1b. Weekly field refresh (Mondays, or whenever the digest says "Due today")

The daily check changes a status only when a fresh headline confirms it, so thin or stale entries drift (Jake, Dec 16: Ossoff was shown as "ruled out" on a debate-stage "zero interest"). Once a week, re-verify the whole field: every candidate in `config/2028.json` and every 2028 Senate seat's incumbent status. The digest's "Weekly field refresh" line says whether it is due.

1. Start it first, before `track2028.py`, so the research runs while the data is gathered: `python3 scripts/field2028.py plan` writes `data/bundle/2028/field-<today>.md` with the batches (about four of people, two of Senate seats), each entry's current status, date and source with flags (no date, weak source, more than 45 days old, no status), the status definitions, the sourcing rules and the exact line format.
2. Launch one research subagent per batch, all at once and in the background, each given the file's "Brief for every batch" plus its own batch. They return only result lines (`CAND`, `NEW`, `SEAT`, `CHAL`).
3. Run `python3 scripts/track2028.py` (step Y1) while they work.
4. Collect every agent's lines into `data/bundle/2028/field-<today>-results.txt` and run `python3 scripts/field2028.py apply data/bundle/2028/field-<today>-results.txt`. It validates every line (status vocabulary, date, a usable source: never Wikipedia, Google News links or content farms) and writes nothing if any line is wrong; fix those lines and run it again. Read the changes it prints and spot-check any status that moved by two or more steps, or to or from `declined`, against the cited article.
5. A change it marks `POSSIBLE TRIGGER` (a declaration, exploratory committee, definitive ruling-out, withdrawal, retirement or run for other office) is a news trigger only if it happened since the last alert and you confirm it at the source; then it goes in the alert (Y4). Every other change (for example `mentioned` to `considering`, or a corrected date or source) is recorded silently.
6. Rerun `python3 scripts/track2028.py --skip news` so the site shows the refreshed field, then continue with Y2. Commit the config and the field files with the day's data commit.

If the batches can't all finish in time to push by 5:45 a.m. Central, apply what is complete (the script records a part of the field as reviewed only when every entry in it came back), push, and finish the rest after the push in the same run. Never hold the daily push for the refresh.

### Y1c. Week in review (Mondays, after the field refresh)

Alerts stay rare, so on their own they leave Jake with no picture of the race (Jan 2, 2027). Every Monday he also gets a short sourced review of the week, whether or not anything crossed a threshold.

1. After step Y1b's `apply` and the `track2028.py --skip news` rerun: `python3 scripts/weekly2028.py plan`. It writes `data/bundle/2028/weekly-<today>.md`: market, approval and primary-poll moves since the last review (with how many polls offer each name), every change to the field and the Senate map, alerts sent, the calendar, and the week's most-covered leads from the daily digests.
2. Write `data/weekly/2028/<today>.md` in the "Weekly review shape" in `config/rubric.md`. Confirm at the source anything you use from a lead (WebSearch or WebFetch; cite the outlet's own article, never a Google News link). Prefer the links already verified in `config/2028.json`. Under 500 words, no predictions.
3. `python3 scripts/weekly2028.py publish`. If it rejects the review, fix what it names and run it again. Commit it with the day's data (`git add -A && git commit -m "2028 weekly <today>"`) and push.
4. Aim to push by 5:45 a.m. Central with the daily data; if the refresh runs long, push the daily data first and the review as soon as it is ready, by 6:15 at the latest. The phone routine waits until about 6:20 on Mondays.

### Y2. Decide: alert or silence

Read `data/bundle/2028/<today>.md` in full.

- **Automatic triggers** (top of the digest) are already measured against the last alert. Any listed means an alert, after you check the numbers against the source pages (a market glitch or a parsing error is not news: if a number looks wrong, say so in the Coverage note of the next alert and do not alert on it alone).
- **News triggers**: go through the news leads and decide whether any meets a news trigger in the rubric. Open the article itself (WebFetch) and confirm it with the outlet's own reporting before relying on it; a headline alone is not enough. At most about 20 fetches.
- If nothing qualifies, **write nothing, publish nothing, notify nothing.** Commit only the data files (`git add -A && git commit -m "2028 check <today>" && git push origin HEAD:main`), so the site's numbers stay current and `status.json` shows the check ran. Your final message is one line: `2028 check <today>: no alert (<n> leads reviewed, <ok>/<attempted> sources).`

### Y3. Keep the record current (both cases)

When a news lead confirms a change to the field or the Senate map, update `config/2028.json` in the same commit: a candidate's status (`declared`, `exploring`, `considering`, `mentioned`, `declined`, `withdrew`) with date and URL; a Senate seat's `status` (`running`, `retiring`, `other office`, `undecided`, `appointee`) with `status_url` and a short `status_note`; or a challenger. Every change carries a source URL; never add a name on speculation. Then rerun `python3 scripts/track2028.py --skip news` so the site reflects it.

### Y4. Write and publish an alert (only when something qualifies)

Write `data/alerts/2028/<today>.md` in the alert shape from the rubric (`# 2028 alert: <Weekday, Month D>`; What happened; Why it matters; The board; Coverage note; the site link). Under 350 words, every claim linked, no predictions. Then:

```bash
python3 scripts/publish2028.py      # validates, publishes, resets the trigger baseline
git add -A && git commit -m "2028 alert <today>" && git push origin HEAD:main
```

If `publish2028.py` rejects the alert, fix what it names and run it again. Push before 5:45 a.m. Central; the phone routine reads at 5:47.

### Y5. Notion (create-only)

Only on alert days: create a Daily Briefs page titled `2028 alert <today>` with the alert as the body (Run status OK or Degraded), and Signals rows for the sources cited. On Mondays, also create a Daily Briefs page titled `2028 week in review <today>` with the review as the body. Never update, delete or move. Inbox processing as in step 5.

### Y6. Finish

On an alert day, the final message is the full alert text plus `Coverage: <ok>/<attempted> sources.` On a silent day, the one line from Y2. On a Monday, add a second line: `Weekly review published: <n> words.` If a core step failed (track2028.py crashed or the push failed twice), a short failure notice.

### Launch checklist (attended session, on or after Dec 15, 2026, with Jake's OK)

1. Merge the 2028 pull request. The site then opens on the 2028 tab; the midterm pages live under "2026 midterms" and every old link keeps working.
2. Reset the trigger baseline so the first check doesn't alert on two weeks of drift: delete `docs/data/2028/alert_state.json`, run `python3 scripts/track2028.py`, commit `2028 launch baseline`, push to main.
3. Confirm the two midterm routines are disabled (the Dec 15 reminder does this).
4. Create the two routines below with `create_trigger`. Turn notifications off on routine 1 (it never talks to Jake directly) and on for routine 2.

**Routine 1: "2028 Tracker morning check"**, `CRON_TZ=America/Chicago 7 5 * * *`, `persistent_session_id` = the runner session (the one the midterm morning run used, if it is still live; otherwise a new session with the repository as its source and push access to main, plus the Notion connector). Prompt:

> Morning 2028 check for Jake Worcester's political tracker. Work autonomously; nobody is watching and nobody can approve a permission prompt, so never make a tool call that needs approval; if the permission classifier denies a command, take the safer alternative and keep going. The repository jakeworcester-byte/political-tracker is your working directory. Today's date is the current date in America/Chicago. Re-read `ROUTINE_PROMPT.md` (section "2028 mode") and `config/rubric.md` (section "2028") from main before starting and follow them exactly; they override this message. Silence is the default: alert only when a trigger in the rubric fires and you have confirmed it at the source. Push before 5:45 a.m. Central. Never predict; every claim sourced; paraphrase only.

**Routine 2: "2028 alert to phone"**, `CRON_TZ=America/Chicago 47 5 * * *`, fresh session each time, push notifications on. Prompt:

> You deliver Jake Worcester's 2028 alerts, and his Monday 2028 week in review, to his phone, and nothing else. The only way anything reaches him is the PushNotification tool. Do exactly this, with no commentary. 1. `TODAY=$(TZ=America/Chicago date +%F); DOW=$(TZ=America/Chicago date +%u)`. 2. `curl -sS -f https://raw.githubusercontent.com/jakeworcester-byte/political-tracker/main/docs/data/2028/status.json`; if it fails, wait 10 minutes (`sleep 600`) and try once more. 3. If status.json cannot be read, or its `last_run` is not $TODAY: call PushNotification once (status "proactive") with, inside <routine_summary> tags, "2028 tracker: this morning's check did not publish for <TODAY>. Open the runner session from https://claude.ai/code to see what failed." and stop. 4. If its `alert` equals $TODAY: fetch `https://raw.githubusercontent.com/jakeworcester-byte/political-tracker/main/docs/data/2028/alerts/$TODAY.md` and call PushNotification once (status "proactive") with, inside <routine_summary> tags, a headline under 150 characters summarizing its "What happened" section, a blank line, then the alert's full text verbatim. 5. If $DOW is 1 (Monday) and `weekly` is not $TODAY, wait 10 minutes (`sleep 600`) and fetch status.json again, up to 3 more times, until `weekly` equals $TODAY. 6. If `weekly` equals $TODAY: fetch `https://raw.githubusercontent.com/jakeworcester-byte/political-tracker/main/docs/data/2028/weekly/$TODAY.md` and call PushNotification once (status "proactive") with, inside <routine_summary> tags, a headline under 150 characters that starts "2028 week in review:" and summarizes its "The big picture" section, a blank line, then the review's full text verbatim. If it is Monday and `weekly` never reached $TODAY, call PushNotification once with "2028 tracker: this week's review did not publish for <TODAY>. Open the runner session from https://claude.ai/code to see what failed." 7. Otherwise do not call PushNotification at all. Your final message is the text you sent, or "No 2028 alert today." Use only Bash (date, curl, sleep) and PushNotification; do not clone, write files, or add commentary.
