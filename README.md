# AI Weekly Digest

A weekly email of the AI/ML **methods, models, papers, tools and courses the industry is actually
discussing**, so you are never the last one to hear about them. Runs for free on GitHub Actions;
you bring an Anthropic API key and an email account.

[中文说明](README.zh-CN.md) · [Design](DESIGN.md)

```
📌 One-line summary of the week
🔥 Must read      0–3 items
📋 Worth knowing  0–5 items
🔧 Framework updates (vLLM, Transformers, PyTorch): 2–3 bullets each
```

At most 10 items a week, and **zero is fine**: a quiet week gets a short email.

## How it picks things

1. **Reads ~17 trusted sources**: frontier labs (Anthropic, OpenAI, DeepMind), engineering
   blogs (Google Research, Meta, Netflix, Pinterest, Stripe, ...), newsletters (Latent Space,
   Import AI, Simon Willison, Interconnects) and framework release notes.
2. **Extracts the concrete things** each post discusses (papers, models, methods, tools, courses).
   Papers and courses have no dedicated source; they show up only when these sources talk about them.
3. **Merges mentions of the same thing** across sources and across weeks.
4. **Scores** by cross-source signal (how many *different kinds* of sources discuss it, with older
   mentions decaying), the model's judgement of importance, and a small boost for your interests.
5. **Verifies** every item against its primary page (arXiv, official blog or course page, GitHub)
   and drops anything that cannot be verified.
6. A stronger model applies an **absolute bar** and writes the summaries. Anything sent once is
   never sent again.

Every week's digest is committed to `digests/`, including all rejected candidates and their
scores, so you can see why something did or didn't make it.

## Quick start (your own copy, ~10 minutes)

1. **Create your repo**: click **Use this template → Create a new repository**.
2. **Edit `config/profile.yaml`**: describe yourself, list your interests (soft preference),
   pick the output language (`en`, `zh`, ...). See `examples/profiles/` for an example.
3. **Edit `config/delivery.yaml`**: timezone, weekday and time. Then update the two `cron:` lines
   in `.github/workflows/weekly.yml` with the output of:
   ```bash
   pip install . && python -m digest cron
   ```
4. **Add secrets**: repo **Settings → Secrets and variables → Actions → New repository secret**:

   | Secret | Value |
   |---|---|
   | `ANTHROPIC_API_KEY` | from [console.anthropic.com](https://console.anthropic.com) (pay-as-you-go, separate from a Claude subscription) |
   | `SMTP_USER` | the Gmail address that sends the email |
   | `SMTP_PASSWORD` | a Gmail **App Password** (not your normal password; see below) |
   | `EMAIL_TO` | where the digest goes (any address; comma-separate several) |

   Gmail App Password: turn on 2-Step Verification for the Google account, then create one at
   [myaccount.google.com/apppasswords](https://myaccount.google.com/apppasswords) and use the
   16-character password. Other providers work too: also set `SMTP_HOST` and `SMTP_PORT`
   (465 for SSL, 587 for STARTTLS). To use [Resend](https://resend.com) instead, set
   `method: resend` and the secrets `RESEND_API_KEY`, `EMAIL_FROM`, `EMAIL_TO`.

5. **Test it**: **Actions → Weekly digest → Run workflow**:
   - `check-sources`: confirms every source is reachable
   - `dry-run`: builds the digest without sending; download the `digest-preview` artifact to see it
   - `run`: builds and sends it for real, and commits the digest and state

From then on it runs every week by itself. The first email may land in junk; mark it "not junk".

## Configuration

| File | What |
|---|---|
| `config/profile.yaml` | who you are, interests (soft preference), output language |
| `config/sources.yaml` | sources, each can be disabled; `check-sources` validates them |
| `config/scoring.yaml` | weights, thresholds, number of items, models |
| `config/delivery.yaml` | `smtp` / `resend` / `none`, timezone, weekday, time |

## Running locally

```bash
pip install -e ".[dev]"
python -m pytest                      # tests use mocked HTTP and a fake model
python -m digest check-sources        # needs internet
ANTHROPIC_API_KEY=... python -m digest run --dry-run   # writes preview/<date>.html
```

## Notes

* **Cost**: a cheap model handles extraction and rating; a stronger one only reads the top ~20
  candidates. Token usage is printed in each run's log and stored in the digest archive.
* **History**: cross-week accumulation needs a few weeks of state; the first issues are weaker.
* **GitHub scheduler**: runs can start late; the program accepts a run up to `window_hours`
  after the configured time and never sends twice on the same day. GitHub may disable
  scheduled workflows in repos with no activity for 60 days; the weekly commit of the digest
  counts as activity.
* No X/Twitter: there is no free API; newsletters cover it indirectly.

## License

MIT
