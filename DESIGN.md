# AI Weekly Digest — Design

## 1. Purpose

Once a week, tell the reader which **frontier methods, models, papers, tools and
courses the industry is already seriously discussing** — useful for ML system
design and for keeping up with the field.

The goal is **not** to know about something the moment it is published. The goal
is to never be the last person to hear about something the industry is already
talking about (think *Attention Is All You Need* in 2017–2018).

## 2. Output (one email per week)

```
📌 One-line summary of the week (says so plainly when the week was quiet)
🔥 Must read      0–3 items   what it is · core idea · why it matters
📋 Worth knowing  0–5 items   one line + link
🔧 Framework updates  0–3 frameworks, 2–3 bullets each, link to release notes
```

* At most **10 items** in 🔥 + 📋 (framework updates don't count). **Zero is allowed.**
  An absolute quality bar decides inclusion, not "take the top N".
* Each item carries a type tag (`paper` / `model` / `method` / `tool` / `course`)
  and topic tags.
* No per-topic quotas. The reader's interests are a *soft preference*, never a
  filter and never a quota.
* Out of scope: interview questions, funding / IPO / policy / generic product news
  (unless it represents a change in method).

## 3. Sources

Only these sources produce candidates. Each belongs to a **category**, used for
cross-source diversity.

| Category | Sources |
|---|---|
| `lab` | Anthropic (news + engineering), OpenAI (posts tagged only Company / Global Affairs / Story / ... excluded), Google DeepMind |
| `industry` | Google Research, Meta Engineering, Meta AI, Netflix, Pinterest, Stripe (ML/risk posts only); Uber, LinkedIn (disabled: no reliable feed) |
| `media` | Latent Space (long-form, AINews daily excluded by default), Import AI, Simon Willison (everything), Interconnects |
| `adoption` | GitHub releases of vLLM, HF Transformers, PyTorch |

**Verification only (never produce candidates):** arXiv, official course pages,
the original pages that items link to.

Deliberately **not** used: Hacker News, GitHub Trending, HF Daily Papers, raw
arXiv listings. If something matters, the sources above will discuss it; these
add volume and noise without adding information.

Papers and courses have **no dedicated source**. They enter the pipeline only when
the sources above mention them.

## 4. Pipeline

```
① collect      RSS / HTML index pages / GitHub releases, last 7 days
② extract      LLM (cheap model) lists the concrete things each article discusses:
               papers, models, methods, tools, courses (+ URL if the article links it)
③ cluster      merge mentions of the same thing into a story
               (arXiv id, normalized URL, GitHub repo, name; then an LLM merge pass)
               new mentions are attached to stories from previous weeks
④ accumulate   each story keeps every mention across weeks; old mentions decay
⑤ rate         LLM (cheap model) gives each candidate story
               importance 0–10, interest 0–10 (vs. profile), is_technical
⑥ score        final = w_signal·signal + w_importance·importance + w_interest·interest
⑦ verify       resolve a primary URL (arXiv abs page, official page, GitHub repo),
               fetch it; unreachable or non-primary → dropped
⑧ write        LLM (strong model) reads the evidence, applies the absolute bar,
               confirms the page matches, writes summaries
⑨ dedup        anything already sent is never sent again
⑩ deliver      HTML email + Markdown archive (incl. rejected candidates & scores)
```

Framework releases follow a side path: a cheap model summarizes only new features
and new models (2–3 bullets); bug-fix-only releases are omitted. Releases are also
fed through ② so that "vLLM implemented method X" counts as an `adoption` mention.

### Cross-source signal

```
for each distinct source s that mentioned the story:
    w_s = category_weight[cat(s)] · decay ^ (weeks since s last mentioned it)
signal_raw = Σ w_s · (1 + diversity_bonus · (n_distinct_categories − 1))
signal     = 1 − exp(−signal_raw / scale)          # 0..1
```

* A source counts **once** per story no matter how often it mentions it
  (Simon Willison posting five notes about one thing is still one source).
* Category diversity matters more than raw count: lab + industry + media +
  adoption all discussing the same thing is the strongest signal.
* Accumulation across weeks catches things that slowly become important.

All weights and thresholds live in `config/scoring.yaml`.

## 5. Verification rules (hard)

An item is sent only if **all** hold:

1. Its link points to a **primary** source (paper page, official blog/course
   page, GitHub repo) — not a newsletter's retelling.
2. The program actually requested the link and got a successful response.
3. The strong model confirms the page matches the item (title / authors /
   institution). For courses, existence of the official course page is enough;
   released materials are not required.

## 6. State & archive (committed to the repo)

| File | Purpose |
|---|---|
| `state/stories.json` | every story and its mentions (for accumulation); pruned after `history_weeks` |
| `state/sent.json` | everything ever sent, with its keys (for dedup; never pruned) |
| `state/seen_urls.json` | URLs already seen on HTML index sources |
| `digests/YYYY-MM-DD.md` | each week's digest + all candidates with scores and decisions |

## 7. Repository & configuration

* This repo is a **template**: anyone can "Use this template" and run their own
  instance with their own profile, schedule and email. Nothing personal is hard
  coded; secrets live in GitHub Secrets.
* `config/profile.yaml` – interests (soft preference) and output language
* `config/sources.yaml` – sources, each can be enabled/disabled
* `config/scoring.yaml` – weights, thresholds, models
* `config/delivery.yaml` – delivery method, timezone, weekday and time

## 8. Running

* GitHub Actions, weekly. GitHub cron is UTC-only, so the workflow triggers at
  the UTC times corresponding to both standard and daylight time, and the program
  checks the local time in `delivery.yaml` and exits if it is not time yet.
  An existing digest file for the day prevents double sends.
  `python -m digest cron` prints the cron lines for your configuration.
* Manual runs: `run`, `dry-run` (build, don't send, don't save state),
  `check-sources` (report whether every source is reachable).
* Models: cheap model for extraction / merging / rating / release summaries,
  strong model for the final write-up. Configurable.

## 9. Phase 1 scope

Done in Phase 1: everything above, README and fork quick start.

Later: GitHub Pages archive, RSS output, email subscriptions (e.g. Buttondown),
interview-prep module.

## 10. Known limitations

* No X/Twitter (no free API); covered indirectly through newsletters.
* Accumulation needs a few weeks of history; the first issues are weaker.
* Items without a primary URL are dropped (recorded in the archive as unverified).
