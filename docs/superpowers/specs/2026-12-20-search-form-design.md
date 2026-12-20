# Sign-in and search form — short design

## Why

Rishika demos GTM System from her own laptop. Today the app opens straight onto results from runs made in
advance; she wants it to start like a product: sign in, say what to look for, watch the results come in.
Only she uses it, on 127.0.0.1, so sign-in is for the demo flow, not for protecting data from other people.

## Goals

- A sign-in screen before anything else.
- A **New search** form that turns plain choices into a run, then shows that run filling in.
- A list of past searches, each opening its own results (accounts, evidence, people, drafts, timeline).
- Replies, Funnel and the old Runs tools keep working.

Non-goals: several users, hosting online, free-text searches written by an LLM, a new search engine.
Anti-goals: anything that sends messages, or spends searches without a clear Run click.

## Approaches considered

1. Free text, turned into a search plan by Gemini, checked by her, then run. Flexible, but plans vary.
2. **Structured form (chosen by Rishika).** Fields map onto one of the existing lane profiles. Predictable,
   no extra LLM step; a search must fit the fields.
3. Only a start button for the three fixed lanes. Fastest, but nothing new can be searched.

## Design

**Sign-in.** `UI_PASSWORD` in `.env`. The sign-in page asks for it; a signed session cookie (Starlette
`SessionMiddleware`, secret generated per start) keeps her in until she signs out or stops the app. Every
page and API route except the sign-in page and its static files needs the session. If `UI_PASSWORD` is not
set, `bdagent ui` stops with a message saying to set it.

**The form** (page "New search"). Each field starts from the chosen lane's profile, so the defaults are
the tested settings:

| Field | Values | Maps to |
|---|---|---|
| Looking for | Buyers / Investors / Partners | which profile is the base |
| Search name | text, optional | shown in the list; default "Buyers, United States, 20 Dec" |
| Where | United States / India | `region`, `gl` |
| Account types | checkboxes from the profile's `fit_tiers` (at least one) | keeps only those tiers |
| Signals | checkboxes from the profile's `signal_queries` (at least one) | keeps only those queries and the demand component's signals |
| Extra words | text, optional, e.g. "robotics" | appended to every signal query and to `lane_words` |
| People to reach | checkboxes from the profile's `roles` (at least one) | keeps only those roles and angles |
| How many accounts | 5 / 10 / 15 / 25 | `target` |
| Known companies | optional lines "name, domain" | the seed list for this run |

Below the form: about how many web searches it will use (the system does not know the Serper balance, so
only the estimate is shown) and one **Run search** button. Nothing is spent before that click.

**Saving the search.** The form's choices are stored on the run (`counters["search"]`) and in
`output/<run>/search.json`. A resume rebuilds the narrowed profile from them, so it uses the same settings.
(Built this way instead of saving the merged profile as `lane.yaml`: one source of truth, the form.) Runs keep the `gtm-<lane>` name, so Funnel, Excel and the
Instantly export work unchanged.

**After Run.** The app starts the same `bdagent accounts` job it starts today and opens the search's page:
a progress strip (found → checked → ranked → drafted, from the run's counters and stage markers, polled
every 3 s) above the account list, which fills in as stages finish. A stopped search shows the reason from
the log and a **Continue** button.

**Navigation.** Rail: New search, Searches (each past search, newest first, with lane, count and status),
Replies, Funnel, Runs. The three lane links go; the existing runs appear in Searches, named after their lane.
Account pages move to `#/search/<run>/<account>`.

## Left to the builder

Layout details within the existing design (palette, type, the sequence timeline); the exact search-cost
estimate formula; error wording.
