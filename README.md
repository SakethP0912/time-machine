# Time Machine

An agent that reconstructs what a specific year, in a specific place, at a specific age
actually felt like — and hands you back a page you can read.

You give it four things:

```
Location : Katy, Texas
Birthday : 2001-03-14
Year     : 2011
Theme    : Saturday morning
```

(plus two optional extras: a specific memory to build around, and an exact date if you
remember one.)

It works out that you were ten, picks a real Saturday in June, and then goes and looks
things up: the temperature that morning, the Billboard chart that week, what aired on
television, what was in cinemas, what a movie ticket cost and what that is in today's
money, what the town would have been talking about. Then it writes the day back to you,
hour by hour, and shows its sources.

The point is that it **researches instead of reminiscing**. A language model asked to
describe a Saturday in 2011 will produce something warm, plausible and entirely invented.
This one calls a dozen tools first and tells you plainly what it could not verify.

---

## What you get

A single self-contained HTML page, skinned to the era, with these sections:

| Section | What's in it | Where it comes from |
|---|---|---|
| **Your time capsule** | The real weather that day, and the scene it sets | Open-Meteo ERA5 archive |
| **What was playing** | The Hot 100 for that chart week | Billboard chart dataset |
| **What was on** | The actual broadcast schedule for that morning | TVMaze |
| **At the cinema** | Films playing that month | TMDB *(optional)* or Wikipedia |
| **What everyone was talking about** | Toys, games, news, local sport | Wikipedia, TheSportsDB |
| **What things cost** | Real prices, adjusted to today | Wikipedia + BLS CPI data |
| **Your day** | An hour-by-hour reconstruction | Written by the agent, hung on the facts above |
| **What we couldn't verify** | An honest list of the gaps | The agent's own accounting |
| **Sources** | Every source it actually used | — |

The pages are static: no JavaScript, no external requests. A capsule saved today still
opens correctly in ten years, offline.

---

## How it works

### The loop

The whole agent is about fifteen lines of real logic in `timemachine/agent/loop.py`:

```
send the conversation to the model
  ├─ it returned tool_use blocks  → run them, append the results, go around again
  ├─ it called submit_capsule     → done
  └─ it just wrote prose          → nudge it, go around again
```

Everything else in that file is guardrails. There is nothing clever hiding in a framework
— it's deliberately hand-rolled so the mechanism is visible.

### Turning a theme into a date

This is the quiet piece that makes the rest work. Almost every good historical data source
answers questions about *one specific day*: the weather archive, the TV schedule, the chart
week. "Summer vacation, 2011" has to become a real calendar date before any of them can help.

`timemachine/timeframe.py` does that, with two properties that matter:

- **Plausibility.** "Saturday morning" lands on an actual Saturday. "Summer vacation" lands
  in the school break. "Middle school" lands on a term-time weekday.
- **Determinism.** The random pick is seeded from a hash of your request, so the same inputs
  always produce the same date. Re-runs are reproducible and the cache actually hits.

If you remember the actual day, pin it with `-d 2011-06-11` (or the optional date field on
the form) and that wins over everything above.

### Tool descriptions are the prompt

The model never sees the code behind a tool — only the name, the description, and the JSON
schema. So the descriptions in `timemachine/tools/` are the real prompt engineering, and each
one deliberately does four things:

1. Says what the tool **returns**, not just what it does.
2. Says **when not to use it**, so the model doesn't reach for it reflexively.
3. States its **coverage limits**, so the model can plan around gaps instead of inventing
   data to fill them.
4. Describes each **parameter's exact format**, so it doesn't have to guess.

There's a test (`test_tools.py`) that fails if any tool description drops below that bar.

### Structured output through a tool

The agent doesn't finish by writing JSON in prose and hoping. It finishes by calling a
`submit_capsule` tool whose schema *is* the output format. The API enforces the shape, the
run has an unambiguous finish line, and there's no markdown fence to strip. Pydantic then
validates the details — and if one optional section is malformed, it's dropped and noted
rather than throwing away the whole run.

### Arithmetic in Python, not in the model

Every price the agent puts on the page goes through `convert_to_todays_dollars`, which does
the inflation maths in Python against a local table of official BLS CPI figures. Models are
unreliable at arithmetic, and "$1.25 then is $3.42 now" is exactly the kind of number a
reader will check.

---

## Security

This is an agent that fetches things from the open internet and shows the results to a
language model, which then produces HTML you open in a browser. That's three separate
trust boundaries, and each one has a guard.

**Outbound requests (SSRF).** The agent decides what gets fetched, so a prompt injection
buried in a Wikipedia article could otherwise point it at `169.254.169.254` or your router.
Every request goes through one function (`timemachine/http.py`) which enforces:

- a strict **host allowlist** — exact hostnames only, no wildcards, no subdomain matching
- HTTPS only, no embedded credentials
- **DNS rebinding protection** — every resolved IP is checked, and private, loopback,
  link-local, and reserved addresses are rejected
- redirects are **not followed automatically**; the target is re-validated through the same guard
- a response size cap enforced while streaming, not just from `Content-Length`

There is deliberately **no general-purpose "fetch this URL" tool**. The archive tool takes a
bare domain and rejects anything with a scheme, a path, a port, or a bare IP address.

**Prompt injection.** Everything a tool returns is Unicode-normalised, stripped of control
characters, size-capped, defanged of fake turn markers, and wrapped in a labelled
`<untrusted_data>` envelope. The system prompt states that envelope contents are data and
never instructions. The user's own free-text "memory" field gets the same treatment. The
label isn't a complete defence on its own — the allowlist is what actually holds the line —
but it costs nothing and measurably helps.

**Untrusted content in the browser.** Jinja2 renders with autoescaping on, so every value is
HTML-escaped. Link URLs additionally pass a filter that returns empty for anything that isn't
plain `http(s)`, so a `javascript:` URL can never become a clickable link. Both pages ship a
strict Content-Security-Policy, and the progress feed builds DOM nodes with `textContent`
rather than `innerHTML`.

**Your API key.** Read from the environment only. The logger runs a redaction filter over
every record, so a careless debug line can't leak it. Error messages report hostnames rather
than full URLs. The server binds to `127.0.0.1`, exposes no OpenAPI schema, rate-limits the
one endpoint that costs money, and returns deliberately vague errors to the browser while
logging the detail server-side.

**Runaway cost.** Three independent ceilings — turns, tool calls, wall-clock — plus a
per-tool output cap and a concurrency limit. A confused agent stops; it doesn't spend.

---

## File structure

```
time-machine/
├── README.md
├── requirements.txt
├── pyproject.toml
├── .env.example              ← copy to .env and add your key
├── run.py                    ← python run.py  starts the web interface
│
├── timemachine/
│   ├── __init__.py           public API: CapsuleRequest, generate_capsule, render
│   ├── __main__.py           the CLI
│   │
│   ├── config.py             every tunable setting, loaded from env
│   ├── errors.py             typed exceptions
│   ├── models.py             Pydantic input validation + the capsule schema
│   ├── timeframe.py          theme → a real calendar date, deterministically
│   ├── security.py           SSRF guard, sanitisation, input cleaning
│   ├── http.py               the one hardened HTTP client everything uses
│   ├── cache.py              disk cache for upstream responses
│   ├── logging_setup.py      logging with automatic secret redaction
│   │
│   ├── agent/
│   │   ├── loop.py           the tool-use loop and its guardrails
│   │   ├── prompts.py        system prompt + the submit_capsule schema
│   │   └── events.py         progress events for the live feed
│   │
│   ├── tools/                one module per data source
│   │   ├── base.py           the registry: schemas, dispatch, error handling
│   │   ├── geo.py            place name → coordinates
│   │   ├── weather.py        historical weather for one exact day
│   │   ├── music.py          Billboard Hot 100 + track metadata
│   │   ├── television.py     broadcast schedules + show lookup
│   │   ├── movies.py         films in cinemas (optional TMDB key)
│   │   ├── sports.py         game results (optional free key)
│   │   ├── reference.py      Wikipedia search + year-in-review
│   │   ├── prices.py         inflation maths, in Python
│   │   └── archive.py        Wayback Machine snapshots
│   │
│   ├── data/
│   │   └── cpi_us.json       BLS CPI-U annual averages (public domain)
│   │
│   ├── render/
│   │   ├── capsule.py        capsule → standalone HTML, era-themed
│   │   └── templates/
│   │       ├── index.html    the homepage form
│   │       └── capsule.html  the capsule page
│   │
│   └── server/
│       └── app.py            FastAPI: form, SSE progress stream, capsule pages
│
├── tests/                    117 tests, no network, no API key needed
└── examples/                 a worked example capsule (HTML + JSON)
```

---

## Setup

### 1. Install

```bash
git clone <your-repo> time-machine
cd time-machine

python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate

pip install -r requirements.txt
```

Python 3.10 or newer.

### 2. Get your API key

**Anthropic — required, and the only paid key.**

1. Go to **https://console.anthropic.com/settings/keys**
2. Sign in, click **Create Key**, copy it (it starts `sk-ant-`)
3. Add credit under **Billing** — $5 goes a long way; a capsule costs roughly **3–8 cents**

```bash
cp .env.example .env
```

Open `.env` and paste your key into `ANTHROPIC_API_KEY`. That's the only edit you need.

### 3. Optional free keys

Everything below is free and optional. Skip this section entirely and the app still works —
a tool with no key is never offered to the agent, and it routes around the gap.

**TMDB** — what was in cinemas. Meaningfully better than the Wikipedia fallback.

1. Create a free account at **https://www.themoviedb.org/signup**
2. **Settings → API → Request an API key →** choose *Developer*
3. Fill in the form (a personal project is a valid answer)
4. Copy the **API Key (v3 auth)** or the **API Read Access Token** into `TMDB_API_KEY`

**TheSportsDB** — game scores. The public test key `3` is the default and needs no signup.
For better rate limits, register at **https://www.thesportsdb.com/** and put your key in
`SPORTSDB_API_KEY`.

No key is needed for Open-Meteo, Wikipedia, TVMaze, the Billboard dataset, iTunes, or the
Internet Archive.

---

## Running it

### The web interface

```bash
python run.py
```

Open **http://127.0.0.1:8000**. Fill in location, birthday, year, and theme, and watch the
progress feed as it works — it streams each research step live over Server-Sent Events.

### The command line

```bash
# The example from the sketch
python -m timemachine "Katy, Texas" -b 2001-03-14 -y 2011

# A different theme, opened in your browser when it's done
python -m timemachine "Portland, Maine" -b 1985-11-30 -y 1996 -t summer_vacation --open

# Build it around a specific memory
python -m timemachine "Katy, Texas" -b 2001-03-14 -y 2011 \
    -m "Playing Beyblade with friends in the driveway"

# Pin the exact day, if you remember it
python -m timemachine "Katy, Texas" -b 2001-03-14 -y 2011 -d 2011-06-11

# Every option
python -m timemachine --help
```

Output lands in `output/` as both `.html` and `.json`.

Themes: `saturday_morning`, `summer_vacation`, `middle_school`, `school_night`,
`holiday_break`, `birthday`, `custom` (with `--custom-theme "..."`).

### As a library

```python
from datetime import date
from timemachine import CapsuleRequest, generate_capsule, render_capsule_html

request = CapsuleRequest(
    location="Katy, Texas",
    birthday=date(2001, 3, 14),
    year=2011,
    theme="saturday_morning",
    exact_date=date(2011, 6, 11),   # optional -- omit to let the theme choose
)
capsule, usage = generate_capsule(request)
print(capsule.headline, "-", usage["tool_calls"], "tool calls")

open("capsule.html", "w").write(render_capsule_html(capsule))
```

### The tests

```bash
pytest                    # 117 tests, ~1 second
pytest -v tests/test_security.py
```

The whole suite runs **offline and without an API key** — the Anthropic client is faked and
nothing touches the network. Safe for CI, and free to run as often as you like.

---

## Test cases

### Test 1 — the sketch example

```bash
python -m timemachine "Katy, Texas" -b 2001-03-14 -y 2011 -d 2011-06-11 \
    -m "Playing Beyblade with friends"
```

`-d` pins the exact day. Drop it and the theme picks a plausible one for you — a real
Saturday somewhere in 2011 — which is the normal way to run it. It's pinned here so the
trace below is reproducible.

Progress trace:

```
Winding the clock back to 2011...

  > Travelling to Saturday, June 11, 2011 in Katy, Texas
  > Finding Katy, Texas on the map
  > Checking what the weather actually did that day
  > Pulling the Billboard Hot 100 for that week
  > Reading the TV listings for that morning
  > Getting a feel for the year
  > Researching Beyblade Metal Fusion
  > Researching movie ticket price 2011
  > Adjusting prices for inflation
  > Adjusting prices for inflation
  > Digging katytimes.com out of the web archive
  > Checking the scores from that day
  > Assembling your time capsule

Saturday, June 11, 2011 — Katy, Texas, and it was already ninety-four degrees
  6 sources · 3 noted gaps · 12 tool calls · 41,308 in / 3,914 out tokens

  html  output/katy-2011.html
  json  output/katy-2011.json
```

The rendered page is in **`examples/katy-texas-2011.html`** — open it in a browser. The
chart data in it is the genuine Hot 100 for the week of 11 June 2011 (Adele at #1 in her
21st week, which is the sort of detail that makes a year land).

Note the `gaps` section, which is the point of the whole design:

```json
"gaps": [
  "No local Katy news for that week is available online — the Katy Times archive
   is not digitised that far back.",
  "TVMaze's index for June 2011 covers broadcast and general cable well but is thin
   on the kids' cable morning blocks, so the exact Cartoon Network line-up for that
   morning could not be confirmed.",
  "The Wayback Machine had no snapshot of katytimes.com near this date."
]
```

That second gap is real and worth knowing about: TVMaze's US schedule for 11 June 2011
returns NBC, Food Network, and Magnolia, but no Cartoon Network or Nickelodeon morning block.
A model left to itself would have happily invented one.

### Test 2 — an era where the sources thin out

```bash
python -m timemachine "Boise, Idaho" -b 1972-04-08 -y 1981 -t summer_vacation -d 1981-07-16
```

```
Winding the clock back to 1981...

  > Travelling to Thursday, July 16, 1981 in Boise, Idaho
  > Finding Boise, Idaho on the map
  > Checking what the weather actually did that day
  > Pulling the Billboard Hot 100 for that week
  > Reading the TV listings for that morning
  ! no luck there
  > Getting a feel for the year
  > Researching 1981 in video games
  > Adjusting prices for inflation
  > Assembling your time capsule

Thursday, July 16, 1981 — Boise, Idaho, ninety-one and cloudless
  5 sources · 4 noted gaps · 9 tool calls · 28,441 in / 3,102 out tokens
```

The behaviour to check here is the `!` line. TVMaze has no schedule data for 1981, the tool
returned an error, and the run **carried on** — it noted the gap, leaned harder on Wikipedia
and the chart data, and still produced a capsule. A failing data source is not a failing run.

### What the automated tests cover

| File | Tests | What it proves |
|---|---:|---|
| `test_security.py` | 24 | The SSRF allowlist blocks metadata IPs, loopback, private ranges, suffix tricks, and non-HTTPS schemes; injection markers are defanged; secrets are redacted from logs |
| `test_agent_loop.py` | 14 | The loop terminates under every budget; tool results pair correctly with their calls; a failing tool, a forgotten submission, and a malformed section all degrade instead of crashing |
| `test_tools.py` | 19 | Every tool description meets the four-point bar; bad arguments and unexpected exceptions become tool results, not exceptions; the archive tool rejects bare IPs and URLs |
| `test_render.py` | 14 | `<script>` tags render as text; `javascript:` URLs never become links; empty sections are omitted |
| `test_server.py` | 15 | Security headers are set; oversized and malformed bodies are rejected; path-traversal capsule IDs 404 |
| `test_timeframe.py` | 16 | Saturday themes land on Saturdays; date resolution is deterministic; a pinned date overrides the theme; leap-day birthdays don't crash |
| `test_models.py` | 9 | A year before your birth, a future year, and an empty location are all rejected with readable messages |
| `test_prices.py` | 6 | Inflation conversions match published CPI figures |

---

## Next steps

Roughly in order of how much they'd add.

**Make it remember.** Capsules currently live in memory and vanish on restart. SQLite plus a
stable ID derived from the request hash would give you a real "share this memory" link and
free deduplication — the same request would return the existing capsule instantly instead of
regenerating it.

**Better local news.** This is the biggest genuine gap, and the one the agent complains about
most. `chroniclingamerica.loc.gov` (Library of Congress) is free, keyless, and has digitised
US newspapers through 1963. For anything more recent, most local archives are paywalled — but
a Wayback snapshot of the local paper's homepage on that date gets surprisingly close.

**Images.** A period-accurate visual would do more for the feel of the page than any amount of
prose. Wikimedia Commons has a free API and permissive licensing; TMDB gives you poster art if
you've added the key. Both need care about attribution.

**A verification pass.** Run a second, cheaper model over the finished capsule with the tool
transcript, asking only "which claims here are not supported by the transcript?" Anything it
flags moves into `gaps`. This is the highest-leverage accuracy improvement available and it
costs about a cent per run.

**Parallel tool calls.** The loop currently runs tool calls sequentially. Weather, charts, TV,
and Wikipedia are independent — running each turn's calls concurrently would roughly halve
wall-clock time.

**Prompt caching.** The system prompt and tool schemas are ~4,000 tokens and are resent on
every turn. Anthropic's prompt caching would cut input cost substantially on a twelve-turn run.

**Two people, one year.** Generate capsules for two different people in the same year and
diff them. What a ten-year-old in Katy and a sixteen-year-old in Leeds each remember about
2011 is a genuinely interesting artefact.

---

## Data sources and licensing

The design rule is **link, don't copy**. The capsule carries facts — chart positions, air
times, temperatures, scores, prices — and links back to the source for anything substantial.
No lyrics, no article text, no reproduced passages.

| Source | Key | Licence / terms |
|---|---|---|
| [Open-Meteo](https://open-meteo.com/) | none | CC BY 4.0, free for non-commercial use |
| [Wikipedia](https://en.wikipedia.org/) | none | CC BY-SA — summarised and linked, never copied |
| [TVMaze](https://www.tvmaze.com/api) | none | Free API, attribution appreciated |
| [Billboard Hot 100 dataset](https://github.com/mhollingshead/billboard-hot-100) | none | Public dataset; chart positions are facts, and we link to Billboard |
| [iTunes Search](https://performance-partners.apple.com/search-api) | none | Free, rate-limited |
| [Internet Archive](https://archive.org/) | none | Links to snapshots only |
| [BLS CPI-U](https://www.bls.gov/cpi/) | none | US Government, public domain; bundled locally |
| [TMDB](https://www.themoviedb.org/) | free | *This product uses the TMDB API but is not endorsed or certified by TMDB.* |
| [TheSportsDB](https://www.thesportsdb.com/) | free | Free tier |

---

## Licence

MIT. The bundled CPI data is US Government work and in the public domain.
