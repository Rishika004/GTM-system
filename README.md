# GTM System: account mode

An account-based GTM agent for any company that sells to other companies. It finds, checks and ranks
buyers, investors and partners that have a recent reason to talk, finds two or three people per account,
and writes a brief plus outreach drafts for a person to approve. Nothing in the code is tied to one
industry: who to look for, which signals count and how accounts are scored all live in profile files. The company it works for (the client) is set in one file, `profiles/client.yaml`: its name and
the only facts a message may say about it, copied from its own website. Change that file and the lane
profiles to run it for another company.

The earlier shop mode (Human Archive, Repair and Servicing) was removed from this copy. It lives on
GitHub at https://github.com/Rishika004/Human-archive-AssignmentBD.

## Account mode

### The three lanes

Every lane is a profile, `profiles/<lane>.yaml`: the account types, the signals and their searches, the
roles to reach, the score weights and what each role hears. The profiles in this repo are a worked
example, set up for one client that sells GPU cloud capacity:

| Lane | Who (in the example) | Searched from | Scored on |
|---|---|---|---|
| buyers | U.S. neoclouds, AI labs, inference companies | United States | demand signals .30, fit .25, timing .20, contact .15, reach .10 |
| investors | infrastructure funds, private-credit lenders | United States | deal history .35, fund .25, India exposure .15, contact .15, reach .10 |
| partners | Indian data-centre operators and power providers | India | capacity .35, readiness .25, location .15, contact .15, reach .10 |

To use it for another company, rewrite these three profiles and `profiles/client.yaml`; a signal whose
queries are job titles is marked `hiring_signal` and is looked up in each account's job posts instead of
the news. You can also narrow or extend a lane per search from the web app's New search form. What a draft may say about the client is in `profiles/client.yaml`, copied from
its site: nothing else about the client can be claimed.

### Setup

```
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[dev]"
copy .env.example .env
```

Put keys in `.env` only (it is git-ignored). Needed: `SERPER_API_KEY` (https://serper.dev) and one of
`GEMINI_API_KEY` / `ANTHROPIC_API_KEY`. Optional: `THEIRSTACK_API_KEY` (hiring signals from job
posts; without it job boards are searched through Serper), `HUNTER_API_KEY`, and a Google service account
for the sheet. Set `SENDER_NAME` to your own name: drafts are written from you, with the client in the
third person. Check the setup with `bdagent doctor`.

### Demo run

Review the seed lists in `seeds/` first (name,domain per row), then:

```
bdagent accounts --lane buyers --seeds seeds/buyers.csv --target 15
bdagent accounts --lane investors --seeds seeds/investors.csv --target 15
bdagent accounts --lane partners --seeds seeds/partners.csv --target 15
bdagent sheet --runs <buyers id>,<investors id>,<partners id>     # Google Sheet, or:
bdagent excel --runs <buyers id>,<investors id>,<partners id>     # one Excel file, no Google account
```

If a run stops (out of credits, network, LLM limit), the error prints the exact command to continue:
`bdagent accounts --resume <run id>`. Nothing already found is lost. `--offline` reruns from the cache.

### The web app

```
bdagent ui          # set UI_PASSWORD in .env first; then open http://127.0.0.1:8510 and sign in
```

- **New search**: say who you are looking for (buyers, investors or partners), where (United States or
  India), which account types and signals (tick the profile's, or type your own), extra words, which people
  to reach, how many accounts, and any companies you already know. It shows about how many web
  searches the search will use; nothing is spent until you click Run search. The search's page then shows
  each step (find, read, people, check, rank, draft, follow-ups) and fills in as they finish; a stopped
  search shows why, with a Continue button. The same search from the command line:
  `bdagent accounts --search output/searches/<id>.json`.
- **Searches**: every search, newest first. Open one for its ranked accounts with their "why now" signal
  and status. Open
  one to see the score breakdown, every checked signal with its quote and source, and each person's
  sequence as a day 0 / 3 / 6 / 10 timeline. Edit any unsent step, and approve or un-approve the account's
  sequence with one button. "Needs review" accounts are listed under the ranked ones.
- **Replies**: each reply with its kind, what they said, and the drafted answer to edit and approve; mark a
  meeting booked.
- **Funnel**: found to meeting booked, per lane, with reply and meeting rates; download everything as Excel.
- **Runs**: start a lane run with its full profile, continue a stopped one, or run follow-ups, and watch the log.

It listens on this computer only (127.0.0.1). Follow-ups started from it always run in safe mode; live
sending stays on the command line behind typed confirmation.

### What happens to each account

1. **Find**: the seed list plus recent news for the lane's signals (for example funding rounds, deals,
   launches, expansion, fund closes). An LLM names the companies in the news; each one's site is found
   by search.
2. **Read**: the home page, up to three useful pages (about, news, careers) and the articles the signals
   came from. Every fact needs a page and an exact quote. A lane with a `hiring_signal` also gets matching
   job posts.
3. **People**: one LinkedIn search per role (for example CEO/founder, CTO, CFO). One
   person per role, up to three. The economic buyer is the primary contact.
4. **Check**: each quote must be on its page; an article must name this company in full (Lambda Labs is
   not AWS Lambda); a signal with no second source counts half and is labelled "(1 source)"; signals
   older than two years count for nothing; undated ones are labelled "date not found". A person whose
   only sources are old pages is never the primary contact.
5. **Rank**: the lane's weights. High priority = top five with a checked contact.
6. **Brief and drafts**: `output/<run id>/briefs/NN-<account>.md` (who they are, why now, what to offer,
   people), and per person an email (120 words at most) and a LinkedIn note (280 characters at most).
   Any number or name in a draft that is not in a checked fact or the client's allowed facts gets one
   redraft; if it is still there, the draft is dropped and logged.
7. **Sequence**: per person, a day-3 email bump, a day-6 LinkedIn message and a day-10 last email, under
   the same claims check.

### From approval to booked meeting

```
bdagent approve --run <id> --file output/gtm-system.xlsx      # every row you marked "Checked by you"
bdagent followup --run <id>                                     # safe mode: sends to TEST_EMAIL / TEST_LINKEDIN_URL
bdagent replies --run <id>                                      # who replied, what kind, the drafted answer
bdagent approve --run <id> --reply <message id>                 # approve one answer, then followup sends it
bdagent booked --run <id> --account "Gimlet Labs"               # a meeting booked outside Gmail
bdagent stats --run <id>                                        # includes the funnel
```

- `followup` checks replies (Gmail and LinkedIn), sorts each one (interested, question, referral, not now,
  not interested, out of office) and drafts an answer. Interested people get your `BOOKING_URL`; until it
  is set the draft holds `[BOOKING LINK]` and will not send. "Not interested" is suppressed for good; an
  out-of-office reply does not stop the sequence.
- A meeting counts as booked when a calendar invite or booking confirmation (Google Calendar, Cal.com,
  Calendly) in your Gmail names someone who replied.
- The **Funnel** tab counts accounts at each stage: found, passed every check, ranked, drafted, approved,
  contacted, replied, interested, meetings booked, plus reply and meeting rates.

### Instantly and Clay

- `bdagent instantly --run <id>` writes `instantly-leads.csv` (one lead per approved person with an email,
  the three emails as custom variables) and `instantly-sequence.txt` (how to set up the campaign steps).
  `--push` uploads one test lead to your `INSTANTLY_CAMPAIGN_ID`, addressed to `TEST_EMAIL`; `--push --live`
  uploads the real leads after typed confirmation. The campaign only sends when you start it in Instantly.
- `docs/clay-buyers-lane.md` rebuilds the buyers lane as a Clay table, step by step, for comparison.

### Outputs

`output/<run id>/`: `accounts.csv`, `funnel.csv`, `evidence.csv`, `needs_review.csv`, `rejected.csv`,
`drafts.csv`, and `briefs/`. `bdagent sheet` puts all three lanes in one Google Sheet with "Checked by you" and "Edited by
hand" columns for the hand check.

### Safety rules

- Drafts only. Nothing is sent by `bdagent accounts`; sending stays behind the separate, safe-mode
  `followup` command and needs typed confirmation for real recipients.
- Keys live only in `.env`. Never commit `.env`, `credentials.json` or `token.json`.
- No claim about the client beyond `profiles/client.yaml`.
- `bdagent suppress <email or URL>` makes sure an address is never contacted again.

## Run the tests

```
.venv/Scripts/python.exe -m pytest -q
```
