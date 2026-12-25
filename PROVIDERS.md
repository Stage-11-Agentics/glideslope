# Glideslope — provider read paths

One section per provider Glideslope reports. Each answers the same four questions:
**where the numbers come from, what the units mean, what can go wrong, and what the
credential discipline is.** Every provider is normalized into the same account shape and
rendered by the same tables — nothing is a special case at the presentation layer.

Paths written `<store>/` are in the store directory: `store` in the config, default
`~/.glideslope/`, overridden by `GLIDESLOPE_HOME`.

The shared shape (`glideslope.py`):

```jsonc
{
  "provider": "Kimi",          // table column + color key
  "account":  "kimi",          // stable id for the sample store
  "display":  "Kimi",          // the call-sign; never a store alias or email
  "plan":     "Coding 15x",    // operator-declared
  "plan_raw": "LEVEL_INTERMEDIATE",  // whatever the provider itself said
  "active":   true,            // meaningful for Claude ONLY — see below
  "stale":    false,
  "dormant":  false,           // Claude ONLY, since 2026-09-11 — see below
  "dormant_since": null,       // "YYYY-MM-DD" when dormant, else null
  "observed_at": "…",          // the gauge's own observation time, not our clock
  "limits": [{ "meter_id": "session", "label": "5h session", "used_percent": 4.0,
               "window_minutes": 300, "resets_at": "…", "anchored": true }]
}
```

Two conventions the renderers depend on:

- **`meter_id: "weekly_all"` + `label: "Weekly · all models"`** is what puts a provider in
  the Weekly-status hero table. A provider whose main quota is weekly must use them.
- **`active`** means exactly *"the account Claude Code is logged into on THIS machine."* It is
  now the local half of a bigger fact: **`logins`**, the list of named satellites holding this
  account, local first. Claude is the only provider with accounts to switch between, so only
  Claude renders either — in the CLI, the Detail view, and the popup preview alike. A
  single-account subscription wearing the same badge dilutes the one signal the surfaces
  lead with.

---

## Claude — Alpha, Bravo, Charlie, Delta

| | |
|---|---|
| Source | `claude-account status --json` → `<store>/account-snapshot.json` |
| Windows | `session` (5h), `weekly_all` (7d), `weekly_fable` (7d, often the binding one) |
| Units | integer percent, 1% steps |
| Credential | **none held.** Borrows Claude Code's live access token, read-only; an operator's meter token where one is placed (see **Meter tokens** below) |
| Request | the same GET Claude Code's own `/usage` makes, sent with the CLI's `User-Agent` and `anthropic-beta` header; the endpoint is not documented and answers the CLI's identity, so a 429 is possible under a fast cadence — a rate-limited read is served from cache, marked stale, and never retried on its own |

**The 5h session is being lifted (announced 2026-10-30).** Anthropic is dropping the 5h
limit on subscription plans, rolling out per account; a new account may get it later than an
old one, or earlier. Each account is judged on its own read, never by the announcement:

- **Lifted**: a live (not stale) read carries `weekly_all` but no `session` row. On the usage
  endpoint that is the `session` limit missing from `limits[]`; on a meter token it is the
  `anthropic-ratelimit-unified-5h-*` headers missing. `mark_lifted_session()` sets
  `lifted: ["session"]` on the account, the 5h row drops from every surface, and the CLI
  prints one line naming the lifted accounts.
- **Not yet**: the `session` row is still there with a live reset clock. As of 2026-10-30
  6:21 PM Pacific, Alpha, Bravo and Delta all still reported one (Delta rolled to a fresh
  window at 6:10 PM).
- **Unknown**: a stale or failed read. Nothing is concluded from it.
- **From history**: `samples.db` shows the moment per account. `session` rows stop while
  `weekly_all` rows keep coming:
  `select display, meter, max(observed_at) from samples where provider='Claude' and meter in ('session','weekly_all') group by display, meter;`
- **Watch for**: the endpoint keeping the `session` row at 0% after the lift. That reads as
  "not yet" here. If `weekly_all` climbs for hours while `session` sits at 0% with a reset
  clock that slides forward on every read, the meter is probably vestigial; confirm before
  ruling on it.

Kimi's 5h burst window is unrelated and still tracked.

**The plan comes from the roster's tier, not from a constant.** The usage
payload never names the plan, so every Claude account used to be labelled `Max 20x` by
construction. When one account's renewal moved it to **Pro**, that constant was the reason
nobody noticed Fable had stopped being included: a Pro account has no Fable allowance, its
payload carries no `weekly_scoped` Fable limit at all, and Fable requests fail with *"out of
usage credits"*. `reconcile_plans()` reads `tier` from `~/.claude/accounts/roster.json`
(claude-account rewrites it on every status read) and maps it — `default_claude_max_20x` →
Ultra ($200), `default_claude_max_5x` → Max ($100), `default_claude_ai` → Pro; an unknown
tier keeps its raw string. The pre-2026 names (`Max 20x`, `Max 5x`) still in the store read
as today's (`PLAN_RENAMES`), so the rename is never taken for a plan change. A Claude account
with no Fable meter now renders **`none`**, never a bare dash: the plan does not include it.

**The pool weights each plan by its price.** Both halves of the pooled read are means
weighted by what each plan costs (`PLAN_PRICE_USD`), which for Claude is also its usage: a
$100 Max counts half a $200 Ultra (operator, 2026-11-03). Every priced Claude account is a
member, the row names the plans — `Claude · pooled (6 · Ultra + Max)` — and `weights` carries
each member's share so the views draw the same trail and clock. An unpriced plan sits out.

**Usage credits are a suffix, not a meter.** The same usage GET carries
`extra_usage` or `spend`: one month-to-date counter in minor units. Glideslope
journals it (`samples.meter = extra_usage`, column `credit_minor`) and shows
the rise during the current window on the cells that already exist — `💸 $18.20`
on the 5-hour cell for that window, and on the 7-day all-models cell for that
window — only when the rise is above zero. The 5-hour figure is inside the
7-day figure; they are never added, and the pool does not take them. Fable is
not marked. The amount clears when its window expires. `floor` after it means
the baseline is the first sample inside the window, so the truth is that or
higher. A meter-token read cannot see the counter and shows no suffix, and a
missing block is never stored as zero. This is prepaid usage-credit spend. It
is not the API-equivalent valuation in `spend.json`, not a percent, and not a ◆.

**Only a logged-in account is readable.** `claude-account` reads the access token Claude Code
already keeps in the keychain, and only while it is still valid — it never refreshes, never
writes the keychain, and stores no token of its own. So a read is a pure reader: no lock, no
contention, safe to run any time from anywhere.

**Login homes — a satellite can hold every account at once (added 2026-09-12).** Claude Code
keeps one login per config directory: the default home (`~/.claude` + `~/.claude.json` +
keychain item `Claude Code-credentials`) and, for each `CLAUDE_CONFIG_DIR`, that directory's own
`.claude.json` and its own keychain item `Claude Code-credentials-<sha256(dir)[:8]>`. So
`~/.claude-profiles/<name>/` is one extra home per account — every shared entry (settings,
skills, hooks, `projects/` transcripts) symlinked back into `~/.claude`, only per-install
runtime state kept local — and Claude Code stays the only writer of every token, exactly as
with a single login. `claude-account status` reads each home's token; every account with a
home here is a **live** row, with `logged_in` / `home` in its JSON beside the old `active`.
Before this, the limit was one login per machine (from 2026-08-15, each satellite held one),
and every other account was journaled.

**An account is an email and an organization (added 2026-10-30).** One sign-in can hold several
subscriptions, each in its own organization with its own meters: the account picker on the web
login lists them all under one email. So the identity every join rides on is a **login id**,
`email#organization` (`login_id()` in both `glideslope.py` and `claude_account.py`), taken from
`oauthAccount.emailAddress` and `organizationUuid`. A roster entry is found by both; a login in
an organization the roster has not seen under its email becomes a new entry (with a warning),
never a correction of the old one. A bare email is a login id whose organization is unknown (an
old selection, snapshot or beacon): it matches every organization under that email, and where
that is more than one account, a reading that names no organization is skipped rather than
credited to a guess. `claude-account save <alias>` names (or renames) the account the default home
holds.

**Switching is choosing a home, not logging in.** `claude-account use <account|auto>` writes
`~/.claude/accounts/selection.json` — an email and an organization, never a token — and a shell `claude()`
wrapper (for example in `~/.zshrc`) starts every new session via `claude-account exec`, which sets
`CLAUDE_CONFIG_DIR` to the selected account's home. `CLAUDE_ACCOUNT=<account>` overrides one
launch; a session's children inherit its home (`CLAUDE_CONFIG_DIR` / `CLAUDE_ACCOUNT_HOME`), so
subagents and `claude -p` helpers stay on their parent's account. A selection whose login is
gone falls back to the default home's account, in the launcher and in Glideslope alike, so
`active` — the account new sessions here start in — can never disagree with what a fresh
`claude` actually gets. Running sessions are never moved; a switch only changes where the
next one starts.

**Two switches, on purpose (2026-09-29).** A running session holds its home for life, but not
its credential: sessions that use a home's keychain login can pick up a new credential from that home. A session started with `CLAUDE_CODE_OAUTH_TOKEN` can keep billing its token account across shared-login changes. An explicit `/login` in that session changes its current credential. The default home is the one most sessions share (anything launched
without `CLAUDE_CONFIG_DIR`, including c11's restored sessions), which makes a `/login` there the
**shared-login switch**: `tools/claude-login-pane --default <account>`, the popup's "Switch shared login".
`use` is the **new-sessions switch**. Once the default home holds the selected account, new
sessions start there too, because `home_for` checks the default home first. Verified live: 25
running sessions stuck at Bravo's weekly limit moved to Alpha on one default-home `/login`, no
restarts.

**Logged in means selected.** A satellite may hold several login homes but is logged in to one
account: its selection. `logins` names the satellites whose selection an account is (a beacon's
`login_email`); `held_on` names every satellite holding a home for it (`login_emails`). The
presumed-fresh check and `--pick` read `held_on`, because an unselected home can still be launched
into; every "logged in here" mark reads `logins`.

**Switching from the popup.** Clicking a Claude row in the popup opens a confirm dialog; only its
confirm button sends the host a manifest action label, `Use <Account>` or `Log in <Account>`, over
the same `runAction` bridge as Refresh. The host maps each label to a command (for example
`tools/switch-account alpha`, which switches and then rebuilds the views from the cached gauge in
about 2 s so the popup redraws at once, or `tools/claude-login-pane alpha`, which opens claude.ai in the
browser with that account's email filled in and signs its home in, with a banner when it lands). The page never holds a command. Without a host the
dialog says which command to run instead.

**`auto` asks Glideslope.** `glideslope.py --pick --json` → `pick_account()`: sticky — stay on
the selected account while its 5h session and both weeklies sit under `NOTIFY_PERCENT`
(moving costs a rebuilt prompt cache on every resumed conversation); past the line, move to
`best_alternative()` among the accounts *this machine holds a login for* (a pick you cannot
launch into is no pick), skipping any whose own 5h session is already over. With no refuge,
stay and say so. `--pick` reads only Claude — a launch is waiting on the answer.

**A login change refreshes the board by itself (added 2026-09-13).** Two layers:
`load_claude_snapshot()` expires its cached gauge the moment it no longer describes this
machine's logins (`snapshot_matches_logins()`: the selected account must be the snapshot's
`active` one, and the logged-in set must match), so any read after a `/login` or
`claude-account use` fetches the new account's numbers instead of waiting out
`CLAUDE_CACHE_SECONDS`. And `tools/login_watch.py` runs under launchd `WatchPaths`
(`tools/install-login-watch.sh`: `~/.claude.json`, each home's `.claude.json`, the selection)
— those files churn constantly, so it compares a login fingerprint
(`<store>/login-fingerprint.json`) and only on a real change `kickstart -k`s the sampler.
Measured: selection change → fresh sample + rebuilt deck in ~20s. The sampler itself reads
with `--max-age-seconds 170`, so Claude usage is read about every 3 minutes while other providers
read every tick; a login change still forces a fresh read at once.

**The usage endpoint throttles, and the limit is shared.** At one read a minute, some 40% of
reads came back HTTP 429 (measured 2026-09), and a refused run refused every account at once.
So `claude-account` treats a 429 as a pause for the whole machine: it records
`~/.claude/accounts/.usage-backoff.json` (Retry-After seconds, bounded to 1 to 30 minutes, else 5), sends
no usage request until it passes, and serves the last good numbers marked stale with the time
of the next read. Reads within one run are spaced a couple of seconds apart.

Each satellite publishes every home's login (`login_emails`, beacon schema 3) beside the
selected one (`login_email`), and Glideslope folds them together — see **Satellites** below.

The other accounts are not a blind spot. Every read is journaled per account while an account
IS the live one, and `roll_forward_windows()` advances a journaled window whose reset has
since passed. A logged-out account therefore shows either its last-known position inside a
still-running window, or a **presumed**-fresh one past the reset (marked, never bare), or
**unread** where the burn is genuinely unknowable.

Each live account read is journaled per account as limits and observation time only. When a
later read cannot reach an account, Glideslope serves that account's last-known state,
advancing reset clocks arithmetically and marking burn presumed or unread according to the
rules above. No credential is stored or refreshed.

Who is logged in is read separately from `~/.claude.json`, which is free, instant, and needs
no API call, so a fresh login shows up immediately even on a warm gauge.

**Dormant accounts (added 2026-09-11).** `claude-account` now writes `"dormant": true,
"dormant_since": "YYYY-MM-DD"` onto a roster entry (`~/.claude/accounts/roster.json`) once its
subscription is no longer active. Glideslope joins this onto each
Claude account by its roster alias and folds it into the shared shape as `"dormant": bool` /
`"dormant_since": str | None`, the read-only half of the `--json` contract every surface
builds against.

**A live login always outranks the roster.** If any satellite is actually logged into a
dormant account, dormancy is refused (`dormant` stays `False`) and a warning names which
satellite — inventing dormancy over a login in progress would be the same lie
`roll_forward_windows()` already refuses to tell about a presumed-fresh window. This is the
seamless path back: resubscribe and log in, and every surface un-dims itself with no roster
edit at all.

**What it excludes.** A dormant account has no position, not a low one, so it is dropped
rather than zeroed: out of the pooled weekly (`claude_pool`), out of `best_alternative`'s
candidates, out of `notifiable_windows`, and `roll_forward_windows` gives its rolled-over
windows the unread treatment (`used_percent: None`, no `presumed` marker) rather than
presuming them fresh. It keeps exactly one row in **Weekly status** — dressed down, `—` in
every numeric column — and is omitted entirely from **All windows**, where a dead account's
windows would just be noise.

---

## Reset banks — Claude and Codex (added 2026-11-09)

A banked reset clears a meter on demand, so a weekly cap is effectively higher by what is
banked. Both providers keep a bank per account; every account lands with `banked_resets`
in one shape (`count`, soonest `expires_at`, one `credits[]` entry per grant with `title`,
`left`, `clears`, `expires_at`, `usable`), and **Weekly status** gives it a column and
**Reset banks** a table, one row per grant, every provider together.

| | Claude | Codex |
|---|---|---|
| Read | the usage GET with `?cedar_ember=1` (Claude Code's own codename for the bank) | `rateLimitResetCredits` on the app-server's rate-limit read |
| Gate | answered only for a current client identity: under an old `User-Agent` it says `eligible: false, ineligible_reason: "cli_version"`, so the read sends the installed CLI's version | none |
| Credential | a login's token. A meter token is refused (`user:profile` scope), so a bank is never read through one | the app-server's login |
| Grant | `grants[]`: `id`, `label`, `resets_left`/`resets_total`, `clears` (meter keys: `seven_day`, `seven_day_overage_included` = Fable, `five_hour`), `starts_at`, `ends_at`, `usable_now`, `paused`; plus `next_grant_id` (spent first), `cooldown_until`, `event_props.tenure_bucket` | `credits[]` with `status`, `grantedAt`, `expiresAt`; each clears the weekly meter |
| Absent | **unread**, never 0: an older read, a refused identity, or no login since the bank existed | **none**: the protocol marks the field optional and nullable on every read |

The first Claude grants (2026-11-09, ending 2027-03-09) were tenure-based: one Fable reset
per Max account, one more at 6 months' tenure, one more at 12. The server, not this program,
applies the tenure rule; `tenure` is shown so a count can be checked against it.

- **Journal.** `claude-account` stores the bank beside the usage numbers, dated by its own
  `read_at`, and a read that cannot see it (a meter token) carries the last one forward for
  the same organization. A satellite's bank wins when its `read_at` is newer.
- **Honesty.** A bank read over an hour ago, or on a stale account, is `stale`: a ceiling,
  since a reset may have been spent since. A pooled cell sums the read banks and says
  `floor` when any account's bank is unread. Expired grants drop out by `ends_at`.
- **Spending one is not this program's job.** Both providers expose a redeem call
  (Claude: `POST /api/organizations/{org}/reset_rate_limits` with
  `{"program": "cedar_ember", "grant_id", "request_id"}`; Codex: JSON-RPC
  `account/rateLimitResetCredit/consume` with `{"idempotencyKey", "creditId"}`, both found
  in the clients, never called here). Glideslope reads and never redeems; spend a reset from
  Claude Code's rate-limit menu or the Codex client.

---

## Satellites — one live account per machine (added 2026-08-15)

| | |
|---|---|
| Source | `ssh <host> cat ~/.glideslope/satellite.json` — a file the satellite wrote for itself |
| Publisher | `tools/satellite_beacon.py` under launchd, every 300s (`tools/install-satellite.sh`) |
| Join key | **login id** (email and organization) — store aliases are per-machine (`personal` on one satellite, `personal-2` on another). The beacon carries `login_id` / `login_ids` beside the older `login_email` / `login_emails`, which a reader uses only when the ids are absent |
| Credential | none crosses the network; the beacon carries numbers, reset clocks, and login ids only |
| `holds` | single-account providers the satellite is also signed into (`{"Codex": "<email>", "Google": "<email>"}`) — email decoded from the cached login record, no token read past that |

**Shared single-account meters (Codex).** Codex's windows are server-side and account-global:
the same account signed in on two machines reports the same numbers from either, so the fleet's
whole burn is already inside the one local read (verified across two satellites, 2026-08-29).
The beacon's `holds` is what makes this legible — a Codex row whose holders match wears every
machine's mark (on a two-machine setup, say a laptop and a studio desktop:
`Codex ● laptop ◦ studio`), and a satellite holding a *different* Codex
account warns that its burn is NOT in these numbers. Accounts held only elsewhere render
italic (dim in the terminal): real burn, in the pool, not driven from this keyboard.

**Why a beacon and not an SSH pull.** macOS will not release a keychain secret to an SSH
session — `security find-generic-password -w` returns `errSecInteractionNotAllowed` (exit 36)
because the ACL prompt has no session to draw in. The gauge can therefore only be taken *on*
the satellite, inside its GUI session. A LaunchAgent bootstrapped into `gui/<uid>` is exactly
that session and reads the keychain with no prompt once Claude Code has been logged in there
(verified on a remote satellite, 2026-08-15). So the satellite reads itself and leaves the answer where a
plain `cat` can collect it.

**The merge rule is one line: a remote reading only ever replaces a local one that is older.**
That keeps it safe in both directions — a stale beacon cannot overwrite a fresh local gauge,
and a fresh beacon always beats a floor journaled hours ago. Only the account a satellite is
*on* is taken as a reading; its other rows are its own journal, second-hand, and ignored.

**The presumption this fixed.** `roll_forward_windows()` zeroes a rolled window only where
nothing could have spent it, and that test used to read *"not logged in here."* The day a second
satellite took a login of its own that became false, and the board showed that account's rolled 5h
session as a calm `0% presumed` while the other satellite was free to burn it. The test is now *"no satellite is logged
into it"*; an account held elsewhere reads **unread**, never a presumed zero. Adding a
satellite is therefore an honesty fix before it is a feature.

Failure is soft and local: an unreachable satellite costs its own row and a warning, never the
position. A beacon older than an hour stops being a reading at all, but its **login** still counts,
marked `last seen 5h ago`: forgetting who was signed in there would let that account's next window
be presumed unspent. The same goes for the meter-token keeper: while it is silent, the setup card
repeats which accounts it last said it reads, and says it is not answering.

**A machine that runs on a token (added 2026-12-21).** Some machines never sign in: a launcher
starts their agents on a setup-token kept in an env file. `token_env = "<path>"` on the
`[[satellites]]` entry reads that instead of a beacon, with nothing installed there. The remote
shell hashes the token and prints a 10-character fingerprint; `.meter-orgs.json` here, or the
`token_orgs` map another satellite's beacon carries, names the organization it bills. It says what
the machine's **next** session bills; a running one keeps the token it started on. A fingerprint
nothing has named is a warning, never a guess.

**The phone (added 2026-12-21).** Nothing can read which account the Claude app is signed in to, so
it is declared: `glideslope --mobile <account>` (`none` forgets it), or "On my phone" in the popup's
account dialog where the host's manifest declares a `Mobile <Account>` action running
`tools/set-mobile <account>`. It is stored with its date in `<store>/mobile.json` and always shown
as declared. A declared account is never presumed unspent.

---

## Meter tokens — every account, logged in or not (added 2026-09-28)

| | |
|---|---|
| Source | `claude-account status` / `whose`, on the satellite that keeps the tokens |
| Credential | operator-minted setup-tokens, `~/.claude/accounts/meter-tokens/*.token`, `0600`, read only |
| Request | `POST /v1/messages`, 1 output token, a Fable model first (Haiku only if that model is refused: 400/403/404), the CLI's `User-Agent` at the installed Claude Code's version, no redirects, 10 s timeout, 25 s for all probes in a run |
| Read | response headers: `anthropic-ratelimit-unified-{5h,7d,7d_oi}-{utilization,reset}` and `anthropic-organization-id` |
| Join key | **organization ID** → the roster's `org_uuid` → email |

**Why.** A login is only readable while some machine holds it and Claude Code keeps its token
fresh. Anything else that spends an account under a token (a cloud sandbox, a CI job, a VM
fleet) is invisible: the account reads **unread** everywhere while its weekly climbs. It
happened (2026-09-26): two days of remote agent seats on a token labelled for one account
that billed another, with the board showing neither.

**What a meter token is.** `claude setup-token` mints a year-long, inference-only token for
whichever account the approving browser is signed in to. It cannot read `/usage` (403,
`user:profile` scope missing) and nothing in it names its account. But every inference
response carries the billed account's own unified rate-limit headers and its organization ID,
so one 1-token request reads all three meters exactly: `5h` is the session, `7d` the weekly,
`7d_oi` the Fable weekly (verified against `/usage` on the same account, same minute). An
absent claim is unknown, never zero; a Haiku fallback has no `7d_oi`.

**The account is read, never believed.** File names and comments are typed by hand, and the
approving browser decides the account, so neither is evidence. The roster's `org_uuid` is
learned from Claude Code's own login record (`oauthAccount.organizationUuid`) whenever a home
holds that account; for an account no home here holds, `claude-account note <email> --org
<id>` records it, and a later login that disagrees corrects it with a warning. An account nobody
has signed in anywhere has no known organization: `claude-account note <email>` lists it as **not
read**, and its first sign-in fills the organization in. A token whose
org the roster does not know is reported and its reading dropped. A token whose file name
names one account and bills another is reported by name.

**Where it runs.** Keep the tokens on one always-on satellite. `status` reads every login
home first and probes a token only for an account those reads left unread; a token already
known (by hash, `.meter-orgs.json`) to bill a live-read account is not sent at all. The
satellite's beacon then carries a fresh row per such account with `"source": "meter-token"`,
and the reader takes that row for an account it holds no live read of, even though no
satellite is logged in to it. **A meter row never displaces a live login read**, on either
machine; it only fills a stale or unread one. The beacon forwards `claude-account`'s warnings
(`warnings` in the beacon) and its log line counts rows by login, by meter token and stale,
so a stale publish is never logged as a success.

**Failure.** A dead token (401) says so. A 5xx, a network failure or a 429 without meter
headers is a failed read: nothing more is sent this run and the cached read serves, marked
stale. A bad token file (not UTF-8, invisible characters) costs only its own account. A Fable
refusal that falls back to Haiku leaves the Fable weekly out of that reading and says so; it
never reads as zero.

**Cost and side effects.** At most one request per token per `status` call (two when the Fable
model is refused), only for accounts no login read: a few dozen input tokens and one output
token. On a satellite with no live logins that is one per account per beacon tick (300 s). A
probe starts a 5h window if none is running, so an otherwise idle account's session clock
rolls continuously; its weekly reset is unaffected. A probe presents Claude Code's identity to
the Messages API, as the `/usage` read already does; weigh that before running it at a
faster cadence.

**Team plans.** Seats on one Team plan share an organization, so an org ID cannot tell them
apart. Two roster entries with the same org are ambiguous and are never credited.

**Adding one.** `tools/add-meter-token <account>` runs `claude setup-token` with the account's
email filled in on claude.ai (`login_hint`, as `claude auth login --email` sends it), captures the
token from its output without echoing it, verifies it bills that account, places it on the first
configured satellite (`--to <host>` or `local` for another), teaches that satellite's roster the
account (`note`), and copies it to Bitwarden when the vault is unlocked (`--backup` does that later).
A token that bills another account is dropped, not placed.

**Who has one.** A machine that keeps meter tokens adds `meter_token: true|false` to every row of
`claude-account status --json` (by the hash map above; no request); a machine with none omits the
field. The reader joins that by login id into `meter_on` and `meter_token` per account: false when
some satellite keeps tokens and none reads this account, None when no satellite keeps any. The
popup marks an account that lacks one with its setup ⓘ.

**Verifying a token before trusting it with work.** `claude-account whose <file> --expect
<account> --json` reports the org, email, call-sign and meters for a token and exits `0` when
it bills the expected account, `3` when it bills another, `4` when its org is unknown, `2`
when the probe fails. A launcher that hands tokens to remote agents should refuse to launch
on anything but `0`, and record the verified account with the job so its spend can be
credited to the account that paid it.

---

## The pooled Anthropic weekly

Several Claude quotas on the same plan, each on its own separately-anchored clock, read as
one budget:

    used = Σ usedᵢ / n        ◆ = Σ phaseᵢ / n

`phaseᵢ` is how far account *i* is through its own window, which is exactly what even burn
predicts `usedᵢ` to be — so the mean of the phases *is* the pool's even-burn mark, offset
windows and all, and the ◆ vocabulary carries over untouched. Both coordinates being means is
also why the pool lands on the approach plot's existing `y = x` beam with no new axes. (It
would generalize to unequal plans by weighting each term by its cap; today the pool only
averages equal plans, as above.)

## The flight path

Hovering any mark on the approach plot draws where that window ends up if nothing
changes: a red dotted ray forward from the mark, and — when it reaches the ceiling
before the reset — a dot on the 100% line labelled with the time until it lands
there. When it does not reach the ceiling the same ray runs to the reset edge and
says what it finishes at, because leaving 46% unspent is the other half of the
thesis, not an absence of news.

The geometry falls straight out of the axes. Constant rate means used ∝ elapsed,
so on (elapsed %, used %) the projection is exactly the ray from the window's own
origin through the mark. It is drawn **forward only** — the stretch behind the mark
is the trail, which is a reading, and redrawing it as a projection would dress
measurement up as a guess.

**Only a live reading is projected.** A presumed zero has no rate, an unread window
has no number, and a stale floor's rate stopped being true when the read did — a
countdown to 100% drawn from any of them is a confident time-of-death with nothing
behind it. `exhausts_at()` in `glideslope.py` is the one implementation; the Detail
view, the popup and the notifier all call it, so they cannot disagree about when a window
dies.

---

**A pooled read is a floor whenever any component is.** A stale account's used can only have
risen since it was read, and an unread window contributes at least zero, so the sum
understates and never overstates. That asymmetry buys one verdict for free — a floor already
above the mark is ahead of budget, certainly — and refuses the other: a floor *below* the mark
decides nothing, and the row says `undecided` rather than a comfortable "trailing."

---

## Threshold alerts (added 2026-08-15)

`notify.py`, run by the sampler on the position it already holds — no second read,
no second token. A window on **the account this machine is logged into** crossing
`NOTIFY_PERCENT` (`[notify] percent`, default 90) fires one banner through the configured
sink.

| | |
|---|---|
| Windows watched | `session`, `weekly_all`, `weekly_fable` |
| Delivery | `[notify] sink`: `macos` (an `osascript` banner, no image), `url` (`POST` one JSON object — `title`, `body`, `tenant`, `image` as a path — to `[notify] url`), or `none` |
| Dedup state | `<store>/notified.json` |
| Manual | `python3 notify.py --dry-run` prints what would be sent, and what already was |

Four rules it exists to keep:

1. **Local account only.** A notification is for the person at this keyboard, and
   the only account they can act on without a web login is the one they are on.
   A remote satellite crossing 90% is news nobody here can use, and nobody may be
   watching its screen.
2. **Once per window instance.** The sampler runs every five minutes; a naive
   threshold test would fire twelve banners an hour for as long as you stayed over
   the line. The dedup key is account + meter + **that window's own reset
   instant**, so the next window is free to warn again on its own merits.
3. **Undelivered is not sent.** State is written only after the sink accepts the
   banner, so a sink that was down postpones the warning instead of cancelling it.
4. **It ends in an action.** "Charlie is at 92%" is a fact you already had a
   dashboard for. The third clause — *"Bravo has the most room — 18% against a
   ◆ 33%"* — is the reason to read a banner instead of opening one.
   `best_alternative()` ranks by slack against each account's **own** beam, not by
   raw percent: 60% six days into a week is capacity about to expire, and 20% one
   day in is already behind budget.

**The attachment is the approach plot for that one window** — the beam, the real
track from `samples.db`, the mark, and the red flight path to the ceiling, in the
deck's own palette. A banner that says "92%" makes you open something to find out
what it means; a banner shaped like the instrument does not. Drawn with Pillow at
512px (`draw_approach`), with the percent set in whichever corner the drawing left
empty. The image travels only on the `url` sink, as an additive field: a receiver that
ignores keys it does not know still delivers the words and simply shows no picture.

---

## Codex

| | |
|---|---|
| Source | the Codex **app-server protocol**, read-only |
| Windows | every native meter, discovered — never a fixed bucket list |
| Units | `usedPercent`, coarse (an active new window can still round to 0%) |
| Credential | never read, copied, or refreshed by this project |

The display plan is operator-declared in `[codex] plan`. Set `"Pro $500"` for
the $500/month Pro tier ([official pricing](https://learn.chatgpt.com/docs/pricing),
2026-10-01); its total-pool weight is $500. The legacy `"20x"` label keeps its
$200 weight. Plan labels do not scale usage: percentages come from the live meter.

Two Codex-specific subtleties: `usedPercent: 0` is ambiguous between *not started* and
*just started*, so the live reader probes the reset clock to decide whether the window is
anchored; and banked **full-reset credits** (`rateLimitResetCredits`) mean the weekly cap is
effectively higher on demand (see **Reset banks**).

---

## Kimi — coding plan (added 2026-07-27)

| | |
|---|---|
| Source | `GET https://api.kimi.com/coding/v1/usages` |
| Auth | `Authorization: Bearer sk-kimi-…` · `Accept: application/json` |
| Windows | plan quota (7d cycle) → `weekly_all`; burst window (300 min) → `session` |
| Units | **normalized quota units, `limit` is always `100`** — percent, not tokens or calls |
| Credential | static platform key. Nothing rotates, nothing to serialize |
| Probe | `python3 tools/kimi_probe.py` |

Verified live 2026-07-27. Response shape:

```jsonc
{
  "user": { "membership": { "level": "LEVEL_INTERMEDIATE" }, "region": "REGION_OVERSEA" },
  "usage":  { "limit": "100", "remaining": "93", "resetTime": "…" },   // the plan quota
  "limits": [{ "window": { "duration": 300, "timeUnit": "TIME_UNIT_MINUTE" },
               "detail": { "limit": "100", "used": "4", "remaining": "96",
                           "resetTime": "…" } }],                       // the burst window
  "parallel": { "limit": "20" },
  "authentication": { "method": "METHOD_API_KEY", "scope": "FEATURE_CODING" }
}
```

Four things about this payload that the reader must not get wrong:

1. **Every figure is a decimal *string*.** `"100"`, not `100`.
2. **`used` is omitted entirely while it is zero.** It is derived from `limit - remaining`,
   never defaulted to 0 — a missing field must not render as a calm 0% when the truth is
   unknown. (`used` wins when both are present.)
3. **`limits[]` is unordered and may grow.** The burst window is matched by *duration and
   time unit*, never by list position. Third-party trackers index `[0]`; a new window would
   silently be mislabeled the 5h session. Unknown windows are still reported, labeled by
   their own length (`1h · burst`).
4. **The plan name is not in the payload.** Only a coarse `LEVEL_*`. The multiplier in
   `KIMI_PLAN` is operator-declared, exactly like the Claude and Codex plan strings; the raw
   level travels as `plan_raw` so the two never get confused.

**Window semantics.** The plan quota cycles every 7 days from the subscription date (fixed,
not rolling) and is mapped onto `weekly_all` so it sits beside Claude's and Codex's weekly
rows. The 300-minute window is rolling and **bites even with plan quota left** — the same
throttle-vs-budget distinction as Claude's 5h session.

**Not the same thing as the Moonshot open-platform balance.** That is a separate prepaid
account (`https://api.moonshot.ai/v1/users/me/balance`, a different key) and its numbers do
not reconcile with the coding plan's. Glideslope reads only the coding plan. Do not mix them
into one column.

**`/coding/v1/usages` is the whole surface.** `/coding/v1/me`, `/subscription`, and
`/memberships` all 404 (probed 2026-07-27). There is nothing else to ask.

---

## Grok — weekly compute pool (added 2026-09-13)

| | |
|---|---|
| Source | `GET https://cli-chat-proxy.grok.com/v1/billing?format=credits` — the weekly percent. This body no longer names the plan |
| Plan | `GET https://cli-chat-proxy.grok.com/v1/user?include=subscription` → `subscriptionTier`, copied onto the billing payload. `SuperGrokPlus` → SuperGrok Plus, `SuperGrokLite` → SuperGrok Lite, `SuperGrokHeavy` → SuperGrok Heavy. The record itself says `GrokPro` for the $30 SuperGrok and `SuperGrokPro` for the $300 Heavy (read either side of an upgrade, 2026-12-21). An unknown string is kept. `[grok] plan` is the fallback when neither this read nor a previous cached payload names a tier |
| Prices | SuperGrok $30/mo and SuperGrok Plus $100/mo (x.ai/pricing, 2026-10-01), and SuperGrok Heavy $300/mo (operator's bill, 2026-12-21), the weights in `PLAN_PRICE_USD`. Lite is named and left out of the pool |
| Auth | Grok Build OIDC session in `~/.grok/auth.json`. Access token under `key`; refresh in place when expired. The user GET uses the same token as billing |
| Windows | plan quota (7d cycle, `USAGE_PERIOD_TYPE_WEEKLY`) → `weekly_all`. No 5h session is published today |
| Units | `creditUsagePercent`, 0–100. The body is proto3 JSON, which omits zero values: a missing percent beside a named period reads as 0% (a fresh period arrives with no percent and no `productUsage`, seen 2026-10-06). Missing with no period is rejected |
| Credential | the Grok CLI's own session. This program refreshes it the same way Grok does (OIDC `refresh_token` grant against `auth.x.ai`), atomically, under flock, never copying the token elsewhere |
| Probe | `python3 tools/grok_probe.py` |
| In-session boost | `~/.grok/hooks/glideslope-usage.json` → `tools/grok_hook.py` on `SessionStart` and `Stop` only |

Verified live 2026-09-13. Response shape:

```jsonc
{
  "config": {
    "currentPeriod": {
      "type": "USAGE_PERIOD_TYPE_WEEKLY",
      "start": "…",
      "end": "…"
    },
    "creditUsagePercent": 2.0,
    "productUsage": [
      { "product": "GrokBuild", "usagePercent": 1.0 },
      { "product": "GrokChat", "usagePercent": 1.0 }
    ]
  }
}
```

Four things about this payload that the reader must not get wrong:

1. **The percentage is of the included weekly compute pool, not a message count.**
   xAI does not publish the absolute size. A chat is cheap; a long Build turn or a
   video is not. Product rows are shares of that same pool, not separate meters.
2. **There is no 5h session.** Daily per-product limits ended in June 2026. If a
   later payload grows a 300-minute period it is mapped onto `session` by duration,
   never invented.
3. **The weekly clock is account-specific**, shown as `currentPeriod.end`. It is
   not a global Monday midnight.
4. **The pool is account-global.** Chat, Imagine, Voice and Build all draw from
   it. A Grok Build hook cannot see phone/web burn by itself, which is why the
   sampler live-reads even when Build is closed.

**Token refresh.** Access tokens last ~6 hours. Grok refreshes them in the
background while a Grok process is running. The sampler does the same operation
when it ticks against an expired token, so the position stays current for grok.com /
mobile usage too. Only the first-party issuer `https://auth.x.ai` is driven;
a custom IdP is refused rather than guessed. Persist is temp-file + rename under
`auth.json.lock`, and the file is re-read under the lock so a concurrent Grok
refresh is not clobbered.

**The Stop hook is a boost, not the backbone.** It writes
`<store>/grok-billing.json`, with the tier attached the same way the sampler attaches it. `query_grok()`
prefers that file when it is under 90 seconds old, then falls back to a live
billing GET. The hook prints nothing on stdout (Stop stdout is a decision) and always
exits 0. The hook and the sampler share one tier cache, so a Stop event costs one
billing GET, and the user record is fetched at most once an hour, plus once whenever the meter falls inside its period, which is what a plan change does.

**The tier is attached, and a miss does not fail the percent.** When the
billing payload has no `subscriptionTier`, `query_grok` reuses the tier in
`<store>/provider-cache/grok-tier.json` while it is under an hour old, and
otherwise makes one user GET and refreshes that file. Only the field is copied
onto the payload that gets cached. A user-record failure
keeps the percent. If a previous cached Grok payload already named a tier, that
tier is reused, so a blip does not relabel the row with the config fallback. A
snapshot that cannot be signed for (no login) is returned as stored. The
session settings cache and the JWT `tier` claim are not the plan.

**The sample journals the display plan.** `samples.plan` is the name the row
was wearing (`SuperGrok Plus`, not the raw `SuperGrokPlus`). Rows from before
the column are NULL and are not backfilled. An early reset records `from_plan`
and `to_plan` only when both sides are non-empty and differ, and the plot and
the reset banner say so: a plan change is drawn as a plan change (`⇄`), not as a
reset someone spent. When the new name arrives after the fall, the change is dated to
the largest fall to the floor in the six hours before it, however small. A clear whose samples have no plan stays a plain RESET.

**Not the developer API.** Console prepaid credits, RPS/TPM tiers, and
`XAI_API_KEY` are a different meter. Glideslope reads the weekly compute pool.

---

## Google — AI Ultra plan (added 2026-12-12)

| | |
|---|---|
| Source | `omp usage --provider google-ai-ultra --json` (`GET https://generativelanguage.googleapis.com/v1alpha/models/{model}:getUsagePerUserQuota`) |
| Plan | `[google] plan` (default `AI Ultra`, $100/mo in `PLAN_PRICE_USD`) |
| Windows | shared monthly allowance (`30d`, 43,200 min) mapped onto `weekly_all` so it sits in the hero read and approach plot alongside the other flat-fee subscriptions |
| Units | percent (`100 - remainingPercentage`). Google's proto3 JSON omits `quotaItems` (`{}`) when an eligible account has not yet consumed a countable percentage of its allowance; `omp` reports the authenticated account under `accountsWithoutUsage`, which normalizes to `0%` unanchored (`not started`) |
| Credential | none held or refreshed by Glideslope; `omp` owns its OAuth + DPoP grant in `~/.omp/agent/agent.db`, and Glideslope reads `omp usage` output (plus the login email for satellite `holds`) |
| Probe | `python3 tools/google_probe.py` |
| omp | The `google-ai-ultra` provider needs an omp that has it (19.x; 16.x lists the login but never queries). `[google] omp_command` names another omp (argv prefix), `agent_dir` the omp home holding the login (sets `PI_CODING_AGENT_DIR` and the store read for login status), `omp_env` extra environment, and `session_dirs` extra transcript roots for spend |

Response shape from `omp usage --provider google-ai-ultra --json`:

```jsonc
{
  "reports": [
    {
      "provider": "google-ai-ultra",
      "limits": [
        {
          "id": "google-ai-ultra:default:allowance",
          "label": "Google AI Ultra allowance",
          "window": {
            "id": "allowance",
            "label": "Monthly allowance",
            "durationMs": 2592000000,
            "resetsAt": 1799625600000
          },
          "amount": {
            "used": 14,
            "remaining": 86,
            "limit": 100,
            "unit": "percent",
            "usedFraction": 0.14,
            "remainingFraction": 0.86
          }
        }
      ]
    }
  ],
  "accountsWithoutUsage": [],
  "errors": []
}
```

Three things about this payload that the reader must not get wrong:

1. **One shared allowance across plan models.** `omp` queries the quota endpoint across the
   Google AI Ultra models and reports the allowance; when multiple limit rows appear,
   `normalize_google()` takes the highest `used` percentage.
2. **Zero usage arrives under `accountsWithoutUsage`.** Google's `getUsagePerUserQuota`
   returns proto3 JSON, which omits `quotaItems` and `resetTime` (`{}`) when an eligible
   account has 0% burn on its allowance. `omp` lists that authenticated account in
   `accountsWithoutUsage` with `reports: []`, which normalizes to `0%` with `resets_at: None`
   and `anchored: False` (`not started`).
   omp files a failed quota request the same way (it logs a warning and reports nothing),
   so an empty read is `0%` only while omp's store holds a live AI Ultra login (status columns
   only: a row with no `disabled_cause`). Without one the allowance is unread, with a warning to
   sign in again. Google asks for a new sign-in every 7 days.
3. **Reset timestamps in `omp` are epoch milliseconds.** When `window.durationMs` is absent on
   the allowance window, the window duration defaults to `GOOGLE_ALLOWANCE_MINUTES` (43,200 minutes,
   30 days); when `durationMs` is present, `round(durationMs / 60_000)` is used.
---

## OpenRouter (metered, not a subscription)

| | |
|---|---|
| Source | `GET https://openrouter.ai/api/v1/key` |
| Units | **dollars**, rolling 7-day (`usage_weekly`) — no percent, so no ◆ mark |
| Credential | static API key |

Reported as spend, plus, optionally, a per-harness attribution table read from a local
telemetry DB (`<store>/telemetry/telemetry-<host>.db`) whose collector is not part of this
repo; without it the table is simply absent. The attribution is **not** reconciled against the `/key`
gauge — observed spend does not cleanly match it (the harnesses appear to bill a different
key), and a residual would mislead.

---

## API-equivalent spend

This is a valuation of local Claude Code, Codex, Grok Build and Google AI Ultra (`omp`) request
records. Claude Code, Codex and Google dollars use API list rates. Grok Build dollars use the
`costUsdTicks` supplied by its local CLI, not the LiteLLM rate table. The totals are not
subscription charges or an invoice. The producer covers this machine only. It does not collect
Kimi or remote-machine requests.

After installing the package, run the console command:

~~~bash
glideslope-spend --print
glideslope-spend --no-collect --print
glideslope-spend prices
glideslope-spend prices --refresh
~~~

From a repository clone, use `python3 spend.py`:

~~~bash
python3 spend.py --print
python3 spend.py --no-collect --print
python3 spend.py prices
python3 spend.py prices --refresh
~~~

`--print` collects requests, prices them, writes `<store>/spend.json` and prints the combined
24-hour, 7-day, 30-day and all-time totals plus 7-day, 30-day and all-time rows for each Claude
account, Codex, Grok, Google and unattributed spend. `--no-collect` rebuilds the latest collection
from matching per-file cache entries under `<store>/spend-cache/`, using
the collection time in `<store>/spend/collection-state.json`. It prices the records and writes
`<store>/spend.json`; include `--print` to also display the totals. It does not reread transcript
files or write a full-collection dump. It checks the parser version and cached payload, but
cannot detect source file changes since the last normal collection. It may still refresh the
price table when needed.
`prices` lists the current rates; `prices --refresh` forces a price-table fetch. If collection
fails, the producer reuses the per-file cache when available. A producer failure leaves the
prior spend file in place.

When enabled, the sampler starts this optional producer after saving the provider sample, no
more than once every 15 minutes. It runs separately. A failed or slow spend run does not fail
the sample.
The Detail view and popup read `<store>/spend.json`. If it is absent or malformed, they draw an
empty spend panel and continue the rebuild.

### Who paid for a Claude request

Each Claude request is credited by the strongest evidence it has. `attribution_basis` in
`spend.json` counts dollars and requests per basis, and `--print` shows the 7-day line.

| Basis | Evidence | Reach |
|---|---|---|
| `transcript` | The latest `credential_org` attachment at or before the request in its own transcript, joined to the roster's `org_uuid`. A subagent inherits its parent session's organization at the request's time. | Sessions on a login, across any `/login` switch. |
| `unowned org` | The transcript names an organization no single roster seat owns: Team seats sharing one, or an account the roster lacks. The request stays `unattributed`, never the machine's login, which the record proves did not pay. | |
| `token` | The beacon saw the session running under `CLAUDE_CODE_OAUTH_TOKEN`, and that token's account is known. | Sessions launched with an env token. They write no `credential_org`. |
| `unseen token` | No organization, from Claude Code 2.1.281 or later, which records one in every transcript it bills through a login. The request ran under a token nothing identified, and stays `unattributed`. | Token sessions that ended before a beacon tick, or before the beacon was installed. |
| `timeline` | The account most recently seen logged in on the machine, from the switch log and samples. | Older Claude Code versions with no other evidence. |
| `none` | No evidence, or evidence older than 24 hours. The request stays `unattributed`. | |

`timeline` is the only basis that can name the wrong account, and it now applies only to
versions before 2.1.281. On a machine whose sessions all run under tokens, no transcript records
`credential_org`, so `token` is the only basis that names an account there. Everything it misses
is `unseen token`.

**The token join.** `tools/satellite_beacon.py` reads each live session from
`~/.claude/sessions/<pid>.json`, takes the fingerprint of `CLAUDE_CODE_OAUTH_TOKEN` in that
process's environment (`ps -E`), and drops the value. It writes `<store>/session-tokens.json`,
mode `0600`: one span per session and process, `{fp, start, first_seen, last_seen}`, plus a
`tokens` map of fingerprint to organization. A span is one process: keyed by its start, or by its
pid when the session file gives no start. A request binds to a span between its process start and
15 minutes past its last sighting. Spans are only ever extended or merged, never dropped, and a
token named late still credits sessions seen earlier.

**Never a token, never a third credential path.** The beacon hashes the value in memory. It
never stores, logs or sends it, and it makes no request with it, so the account behind a
fingerprint cannot come from the process. It comes from `.meter-orgs.json`, the fingerprint map
`claude-account` already keeps, which `claude-account whose <file>` now also fills from a token
file the operator names. A fingerprint nothing has named credits nothing, and the beacon warns
with the fingerprint and the command to run. The `env_tokens` key in `satellite.json` counts
running sessions per fingerprint.

### What woke the agent

`turn_trigger.py` names the transcript row that opened each turn, and every request in the turn
carries that label. Claude Code marks the row that opens a turn with `turnOrigin` and
`turnPosition`. That row can be a meta row: a peer message or a scheduled wakeup at idle is one.
A marked row opens a turn and is labelled by its `turnOrigin`; an unmarked meta row is a system
insert and opens nothing. A notification, prompt or mail that arrives while the agent is working is
a `queued_command` attachment folded into the running turn, so it wakes nothing. Transcripts too
old to carry the marks are labelled from the row's text. `spend.json` `triggers` lists dollars, turns and requests per label for
`d1`, `d7`, `d30` and `all`, heaviest first, with each label's five costliest sessions.

| Label | Row |
|---|---|
| `typed prompt` | A prompt typed at the terminal. |
| `c11 send` | A typed prompt whose text matches a `panel.input_sent` event. c11 keeps those events about 14 days, so an older send reads `typed prompt`. |
| `c11 launch` | A launch prompt file. |
| `background shell`, `agent finished`, `monitor event` | A task notification, by its summary. |
| `mailbox doorbell`, `peer message` | A c11 mail doorbell, or another session's message. |
| `scripted prompt` | A `claude -p` or SDK prompt. |
| `compaction`, `slash command`, `stop hook`, `scheduled wakeup` | The row of that kind. |
| `inside subagent` | Any request in a subagent transcript. Its cost is not rolled up to the wake that spawned it. |
| `session start` | A request with no earlier wake in its transcript. |

### Sources and request records

| Source | Local files and evidence |
|---|---|
| Claude Code | `~/.claude/projects/**/*.jsonl` and real profile project roots under `~/.claude-profiles/*/projects/`. Requests are deduplicated by message id and request id; the copy with the largest output count wins. Speed comes from the request usage record. |
| Codex | `~/.codex/sessions/` and `~/.codex/archived_sessions/`. Per-request usage records are preferred; cumulative token-count deltas are the fallback. Service tiers come from rollout state and read-only feedback-tag logs. A store-local speed ledger preserves log evidence past Codex's roughly ten-day log retention. |
| Grok Build | `~/.grok/sessions/*/*/updates.jsonl`. The producer reads the CLI's per-model token counts and `costUsdTicks`; it uses those dollar ticks directly instead of applying the LiteLLM rate table. |
| Google AI Ultra | `~/.omp/agent/sessions/**/*.jsonl`. The producer reads assistant `message` rows and `model_usage` rows where `provider` is `google-ai-ultra` (or `google-antigravity` / `antigravity-cli`) and values their token counts at API list rates. |

The collector reduces each request to this record. It does not retain transcript prose or raw
transcript paths:

~~~json
{"tool":"claude|codex|grok|google","model":"...","ts":...,"in":...,"out":...,"cr":...,"cw5":...,"cw1":...,"think":...,"speed":"...","speed_src":"...","tier":"...","prompt":...,"key":"opaque id","machine":"display name"}
~~~

`ts` is the request time in milliseconds. `in` is uncached input; `out` is output;
`cr` is cached input read; `cw5` and `cw1` are cache writes; `think` is
reasoning output where the source reports it. `prompt` is the prompt size used for long-context
pricing. `key` supports deduplication and tier history. `speed_src` records how speed was
established, and `tier` keeps the source service tier.

Claude attribution combines active-login observations in this machine's samples with account
switch events from the local switch log. Aliases are resolved through `glideslope.call_sign`.
Attribution starts at the earliest login evidence from either source. Each request uses the
latest evidence at or before its timestamp; requests before that earliest evidence, or when the
latest evidence is more than 24 hours old, stay `unattributed`. Codex, Grok and Google requests
are credited to their provider.

### Speed and pricing evidence

The normalized speed values are `standard`, `flex`, `fast`, `ultrafast` and
`unknown`. Claude speed is read from request usage. Codex tiers are accepted from rollout
state or from a feedback-tag log only when the rollout evidence agrees; confirmed log tiers are
kept in `<store>/pricing/speed-ledger.json`. Grok cost ticks are provider-supplied.

The `pricing` object in `spend.json` contains counters, not pricing status labels. Run
`glideslope-spend prices` after package install, or `python3 spend.py prices` from a clone, to
see rate labels in the command's `status` column. The `standard` fallback status is omitted
from that column; affected tokens appear in `pricing.underpriced_tokens`. The rate list has no
`flex` row, so a missing flex rate is represented by that counter rather than a displayed rate.

| Pricing label or counter | Meaning |
|---|---|
| `list` | A list rate is available and used. There is no separate `list_tokens` counter. |
| `standard` | A tiered speed has no separate rate, so its tokens use the standard rate. This includes `flex`; affected tokens are counted under `underpriced_tokens`. For a cheaper tier such as `flex`, the counter name does not mean the estimate is below the actual cost. |
| `derived` | A missing tier-specific input, output or cache rate can be derived by applying the tier-to-base input-rate ratio to the base rate. Its tokens appear under `derived_tokens`. |
| `estimated` | An explicit model-and-speed multiplier is used where a premium rate is not published. Its tokens appear under `estimated_tokens`. |
| `unpriced_tokens` | No usable model rate exists. Token counts remain; their dollars are omitted. Up to ten model entries are reported. |

The `pricing` object also reports `litellm_age_h`, the hours since the cached LiteLLM
table was fetched, `speed_evidence` counts by provider, speed and evidence source, and
`fast_mode_armed`. `speed_evidence` counts requests, or Grok model calls, not tokens. The
`fast_mode_armed` object lists positive detections of premium-speed defaults in local Claude
Code or Codex settings; an absent provider is inconclusive because settings may be unarmed,
missing or unreadable. It does not say that a request used premium speed. LiteLLM table age
does not describe Grok's cost ticks. A missing or old API price table can make those rate-based
totals a floor.

### Price refresh and local cache

The price table is fetched from the public LiteLLM model-price file when it is missing or more
than 24 hours old. That GET sends no Glideslope data. A failed fetch keeps the last table. Price
data and the change log live under `<store>/pricing/`.

Parsed transcript records are cached per file under `<store>/spend-cache/`. Cache filenames use
an opaque SHA-256 hash of each resolved source path. Entries include a SHA-256 hash of the
collector source as the parser version, plus file size and modification time. A cached file is
reused only when all three match; changed files and parser versions are reparsed, and entries
for removed sources are pruned. There is no full-collection dump. In one Python 3.11 benchmark,
cold initial collection took about 100 seconds and reached 1,059 MiB maximum resident memory.
A separate warm full-producer run took about 18 seconds and reached 653 MiB maximum resident
memory. These measurements used one collection and different run scopes; results vary with
transcript history and machine. The collector uses two workers by default;
`GLIDESLOPE_SPEND_WORKERS` sets a positive-integer worker count.

### spend.json

`<store>/spend.json` is the producer output. Its top-level keys are:

| Key | Contents |
|---|---|
| `generated_at`, `collected_at`, `first_request_at` | Build time, per-machine collection time and earliest request time. |
| `attribution`, `accounts[]`, `machines` | Claude account attribution and spend, plus machine totals. |
| `attribution_basis` | Claude dollars and requests per basis (`transcript`, `unowned org`, `token`, `unseen token`, `timeline`, `none`) for `d1`, `d7`, `d30` and `all`. |
| `triggers` | What woke the agent, per label, for the same horizons. |
| `totals`, `providers`, `meters`, `leverage` | Combined, provider, anchored meter-window and subscription comparison buckets. |
| `daily` | 60-day date list and daily spend series. |
| `model_tokens[]` | Per-provider and per-model token rows for `d1`, `d7`, `d30` and `all`. These rows retain token counts even when a model is unpriced. |
| `pricing` | Price-table age, pricing counters, speed evidence and armed-speed settings. |

Spend buckets include `usd`, `tokens`, `requests`, input/output/cache token
breakdowns, reasoning output, a `speed` breakdown and `premium_usd`. The reasoning
count is part of output, not extra tokens. Each speed bucket has its own dollars, tokens,
requests and premium-price difference.

**$ / 1%** divides the spend in a meter's current window by the used percentage from its last
read. A stale meter is never divided into spend it did not see. Multiply by 100 for the
list-price value of the full window represented by that meter.

---

## Remote agent seats

Not a provider: attribution. Coding agents running on cloud sandboxes bill the operator's
accounts, and their burn is already inside each account's own meters (a Claude seat's
spend shows up in that account's weekly, a Grok seat's in the Grok pool). This says
**who** is spending, never how much: a seat is never added to a meter, a pool or a verdict.
Glideslope does not launch seats or produce the file; it reads a JSON file of remote agent
seats written by whatever launches them.

| | |
|---|---|
| Path | `[seats] file` in the config; none by default |
| Beacon | a satellite with `[seats] file` set carries the file's rows and its `generated_at` as `seats` in `satellite.json`: live rows (at most 500), then rows that ended within the last day (at most 500), plus `live_total`, `ended_total` and, when either list hit its cap, `truncated: true` |
| Output | one line after the login banner, `remote_seats` in `--json`, and the same line under Weekly status in the Detail view |
| Credential | none. Glideslope only reads the file |

```jsonc
{
  "generated_at": "2026-10-01T10:00:00Z",  // the file's own clock; absent → the file's mtime; unreadable → stale
  "source": "<launcher name>",              // ignored
  "seats": [{
    "agent": "grok",          // claude, codex, grok, opencode, or any other string (required)
    "account": "Grok",        // the billed account's call-sign (required); a roster alias maps to its name
    "model": "grok-4.7", "effort": "high",
    "project": "<project>", "ticket": "<ticket>", "role": "owner", "run": "<run id>",
    "started": "2026-10-01T09:57:00Z",
    "deadline": "2026-10-01T12:00:00Z"      // or null; a seat past it is over
  }]
}
```

Times are ISO-8601 or epoch seconds; a time with no zone is UTC, on the reader and the beacon
alike. Other row keys (a sandbox id) are dropped, and text is cut to one 80-character line.
A row without `agent` or `account` is skipped and counted in a warning; a row whose deadline
cannot be read is kept (nothing proves it ended) and counted in a warning. An email in
`account` never renders.

**Merge rule.** Seats come from this machine's own file and from each satellite's beacon,
so the same seat can arrive twice. Copies are settled on `(ticket, role, started, agent, run)`,
the one from the source with the newest `generated_at` winning, and only then is a seat past
its deadline dropped. That order matters: an older copy with a later deadline must never
outlive a newer copy that says the seat is over, which is why the beacon carries rows that
ended in the last day instead of dropping them. A row with neither `ticket` nor `started` has
nothing to match on and is never merged.

**Caps.** One rule: if any source is marked `truncated` (a beacon past its 500-row cap on
live rows or on ended rows), the whole result is incomplete. A cut live row undercounts, and a
cut ending can leave an older live copy standing; neither can be pinned to one group. `--json`
says `"incomplete": true`, the line reads `On remote seats (incomplete): …`, and a warning
names the source.

**Staleness.** A source whose `generated_at` is more than an hour old is stale: its rows
stay in `--json` with `"stale": true`, are counted under `stale_counts` rather than
`counts`, and render dim after the word `stale` with their age. A source more than a day
old is dropped with a warning. A `generated_at` that is present but unreadable, or more than
five minutes in the future, is a clock nobody can trust: the source reads as stale, age
unknown, with a warning. The file's mtime stands in only when `generated_at` is absent, since
a freshly copied file of old seats has a fresh mtime. An absent or unreadable file (any
failure at all, on the beacon) costs only the seats and a warning; it never fails the beacon
or the position.

`--json` carries `remote_seats`: `rows` (live seats only, each with its `source` satellite,
and `stale`), `counts` and `stale_counts` per billed
account, `stale`, `incomplete`, `stale_age_seconds`, `sources` (name, `generated_at`, age,
`truncated`, live row count), and `line`, the plain-text line. `null` when no
source is configured. `--skip-seats` leaves it out.

---

## Credentials

Static keys come from the environment first, then from the configured `keys_file`
(default `<store>/keys.txt`, `KEY=value` lines, mode `0600`): `OPENROUTER_API_KEY`,
`KIMI_API_KEY`. The file fallback is what lets the launchd sampler work at all — it carries
no shell environment. **Only static keys are ever read this way.** Claude's OAuth blob is
read by `claude-account` alone, and only ever read; so are meter tokens (see **Meter
tokens** above), which are files the operator placed. The beacon hashes the env token of a
running session in memory and never uses it (see **Who paid for a Claude request**). Grok is the
other exception: its consumer
meter has no static key, so the sampler refreshes the Grok Build session in
`~/.grok/auth.json` in place — see **Grok** above.

## Adding the next provider

1. `query_x()` → raise `PositionError` on every failure mode; never let one provider's
   outage break the others (`gather()` turns each into a warning row).
2. `normalize_x()` → the shared shape. Use `weekly_all` / `session` meter ids when the
   windows mean the same thing, so the hero read and the deck trails pick them up free.
3. `x_accounts()` → wrap it, and add `--skip-x` / `--x-snapshot` to the CLI.
4. Colors: add `--x` / `--x-hot` and a `COLOR_KEYS` entry in **both** `deck.tmpl.html` and
   `popup.tmpl.html`, plus a legend swatch in the deck. Without them the provider silently
   borrows OpenRouter's violet.
5. If the key is static, add its name to `sampler.py`'s `KEY_NAMES`.
6. Tests (`python3.11 -m pytest tests -q`), then rebuild and look: `python3.11 views/deck-src/build.py`
   and open the two pages. The popup is a fixed 364 × 560
   panel: every provider costs rows out of the same budget, so open the rebuilt page and
   check that the last window still clears the footer.
