# ApplyMate

**Finds matching jobs, fills in the forms from your own facts, and asks when it does not know.**

[![The assistant fills a job form and asks about a question it cannot answer](docs/media/demo.webp)](https://ankushrozra.github.io/projects/job-apply-assistant/)

[Watch the full film and clips on the project page](https://ankushrozra.github.io/projects/job-apply-assistant/) · [Download the film (MP4)](docs/media/demo.mp4)

The recordings show the app under its earlier name, Job Apply Bot. Filmed with an invented applicant and a practice job site.

> **Read this first:** LinkedIn and Naukri do not allow automated activity, and using this can get an account restricted.
> See [Risks you should know about](#risks-you-should-know-about).

Searches LinkedIn and Naukri with your keywords and applies on your behalf:

| Job type | What the bot does |
|---|---|
| LinkedIn **Easy Apply** | Steps through the dialog, answers every question, submits |
| LinkedIn **Apply** (company site) | Opens the company's site, fills the form, uploads your resume |
| Naukri **Apply** | Clicks Apply, answers the recruiter-question chatbot |
| Naukri **Apply on company site** | Same company-site filler as LinkedIn |

Company-site filling is generic: it reads every field on the page (including iframes, as Greenhouse uses), works out a label for each one, and fills it. That covers Greenhouse, Lever, Ashby, SmartRecruiters, Workable, Keka, Darwinbox and plain company forms.

## Screenshots

<table>
<tr>
<td width="50%"><img src="docs/media/job-overview.webp" alt="Overview: setup, daily caps, start and stop"><br><sub>Overview: setup, daily caps, start and stop</sub></td>
<td width="50%"><img src="docs/media/job-jobs.webp" alt="Every job with its status"><br><sub>Every job with its status</sub></td>
</tr>
<tr>
<td width="50%"><img src="docs/media/job-log.webp" alt="The live log of a run"><br><sub>The live log of a run</sub></td>
<td width="50%"><img src="docs/media/job-question.webp" alt="A question the bot could not answer"><br><sub>A question the bot could not answer</sub></td>
</tr>
<tr>
<td width="50%"><img src="docs/media/job-answered.webp" alt="The answer, saved for next time"><br><sub>The answer, saved for next time</sub></td>
<td width="50%"><img src="docs/media/job-rules.webp" alt="Fixed answers"><br><sub>Fixed answers</sub></td>
</tr>
<tr>
<td width="50%"><img src="docs/media/job-search.webp" alt="Search keywords and filters"><br><sub>Search keywords and filters</sub></td>
<td width="50%"><img src="docs/media/job-skills.webp" alt="Years of experience per skill"><br><sub>Years of experience per skill</sub></td>
</tr>
<tr>
<td width="50%"><img src="docs/media/job-waiting.webp" alt="Tabs waiting for you"><br><sub>Tabs waiting for you</sub></td>
<td width="50%"><img src="docs/media/job-settings.webp" alt="Profile settings"><br><sub>Profile settings</sub></td>
</tr>
</table>

## How questions get answered

For each field, the bot tries these in order:

1. **Your fixed answers** (`custom_answers`): pattern → answer pairs, including ready-made free-text answers such as the cover letter, "Why do you want to join?" and "Tell us about yourself".
2. **Profile rules**: name, email, phone, CTC (converted to lakhs, monthly or annual to match the question), notice period (matched to options like "2 Months"), years per skill, sponsorship, relocation, EEO…
3. **Saved answers** (`data/answers.json`): everything answered before.
4. **Questions for Claude Code**: anything still unanswered goes to the **Settings → Questions for Claude Code** list. Copy the prompt shown there into Claude Code. It answers from the resume and settings, and those answers are used on the next run. You can also type answers there yourself.
5. **You, live**: in interactive mode a banner asks you to fill the field in the bot's browser window, and your answer is saved for next time.

Optionally, save a Claude API key in Settings and set `llm.enabled: true`. The bot then answers new questions itself during the run instead of queuing them. API use is billed separately from Claude Code.

## Setup (Windows)

1. Put the `ApplyMate` folder somewhere with a **short path**, such as `C:\job-assistant`. Very long paths break one of Playwright's libraries on Windows.
2. Double-click **`Start Dashboard.bat`**. The first time, it installs everything (a few minutes). After that it opens the dashboard at http://127.0.0.1:8765 straight away.
3. In the dashboard, for each profile:
   1. **Settings**: check the details, skills, search keywords and locations, and upload the resume.
   2. **Overview → Sign in to LinkedIn & Naukri**: sign in yourself in the window that opens, then close it. Only needed once per profile. The bot never sees your passwords.
   3. **Start applying**. Leave *Dry run* on for the first run to see what it fills without submitting.

You never need the command line. It is still there (below) if you want it.

## Profiles (several people or roles at once)

Each profile is a folder under `profiles/` with its own settings, resume, job history, learned answers and Chrome sign-in:

```
profiles/
  priya/              config.yaml, resume.pdf, data/, logs/
  friend-fullstack/   ...
```

Each profile's LinkedIn/Naukri sign-in (its own Chrome data) is kept in `%USERPROFILE%\.jobbot\<profile>`, outside the project, so it survives restarts, reboots and moving the project folder.

* Because each profile has its own browser sign-in, every profile can use a different LinkedIn/Naukri account, and **profiles can run at the same time**. Each run opens its own Chrome window.
* A run refuses to start while name, email, phone, experience, notice period or CTC are empty, so the bot never guesses those.
* Create one from the dashboard (**+ New profile**), or with `python main.py new-profile rahul --label "Rahul — QA"` (add `--from priya` to copy settings).
* Delete one from **Settings → Delete this profile**, or with `python main.py delete-profile rahul`. You type its name to confirm. The folder is moved to `profiles/.trash/`, not wiped, so you can restore it by moving it back.
* The whole `profiles/` folder is personal data and is git-ignored.

## Dashboard

Start it with **`Start Dashboard.bat`**. Pick a profile at the top right; with two or more, the Overview shows a card per profile with its live status.

* **Overview**: setup checklist, applications today against each daily cap, Start / Stop, the sign-in button, and the live log.
* **Tabs waiting for you**: when a job needs you (a CAPTCHA, a question only you can answer, or a filled company form waiting for your Submit), the bot leaves that tab open with ⏸ at the start of its title and carries on in a new background tab. Finish it there; when you submit, the bot notices between jobs, records it as applied and closes the tab. The Overview lists every waiting tab, with *I submitted it* and *Skip* buttons. At most `max_waiting_tabs` (6) wait at once, and after the run the browser stays open until they are done. Dry runs never leave tabs open.
* **"The bot needs you" banner**: appears when the bot hits a CAPTCHA or a question it can't answer. Handle it in the bot's Chrome window, then click **Done** (or **Skip this job**).
* **Jobs**: every job with its status. Filter and search them, open the link, mark applied or skipped, export to CSV.
* **Settings**:
  * **Profile settings**: a form for everything in the profile, including fixed answers. Saving keeps the comments in `config.yaml`; the raw file is under *Advanced*.
  * **Questions for Claude Code**: the questions to answer, as described above.
  * **Saved answers**: fix or delete anything the bot learned.
  * **Resume** upload, and **Delete this profile**.

The dashboard only listens on your own machine (127.0.0.1) and refuses requests from other websites.

## Using Claude Code with it

Open Claude Code in the `ApplyMate` folder. `CLAUDE.md` tells it how the bot works, so you can ask things like:

* "Answer the pending job-bot questions for profile priya"
* "Write a cover letter for priya for this job: <paste the job>"
* "Why did the last Naukri applications fail?"

## Usage (command line, optional)

```powershell
python main.py profiles                                  # list profiles
python main.py -P priya login                           # sign in for this profile
python main.py -P priya run --dry-run --max 5           # fill everything, submit nothing - do this first
python main.py -P priya run                             # LinkedIn + Naukri
python main.py -P friend-fullstack run -p naukri         # another profile (can run in parallel)
python main.py -P priya review                          # finish jobs that needed you
python main.py -P priya report                          # summary + applications.csv
```

Every job is stored in `data/jobs.db`, so a job is never applied to twice. These are the possible statuses:

* `applied`: submitted.
* `needs_review`: the form is filled but was not submitted (review mode or dry run), or the bot couldn't see a confirmation.
* `manual_required`: the site needs an account or password, shows a CAPTCHA, or asks a question nobody answered.
* `skipped` / `already_applied` / `failed`.

## Important settings

| Setting | Default | Meaning |
|---|---|---|
| `behavior.external_auto_submit` | `false` | Company sites: stop before Submit so you can check the form. Set `true` for full auto. |
| `behavior.interactive` | `true` | Pause for CAPTCHAs and unknown questions. Set `false` for unattended runs, which skip those jobs and list them for `review`. |
| `behavior.auto_accept_consent` | `false` | Tick "I confirm the information is accurate" / privacy boxes for you. Marketing and job-alert boxes are always left unticked. |
| `limits.linkedin_daily_cap` | 40 | Keep this modest (see below). |
| `limits.delay_seconds` | 3–8 | Pause between actions. |

## What it deliberately doesn't do

* **It doesn't create accounts or type passwords.** Workday, Taleo, iCIMS and SuccessFactors usually require an account per company. Those jobs become `manual_required` with the link saved, and `python main.py review` opens them one by one.
* **It doesn't solve CAPTCHAs.** It pauses so you can solve them.
* **It doesn't invent facts.** Answers come only from your profile. Unknown skills get `default_skill_years` (0 by default).

## Risks you should know about

* **LinkedIn's User Agreement prohibits automated activity.** Accounts that apply in bulk can get restricted or temporarily banned. Keep the daily cap low, keep the delays, and don't run it around the clock. Naukri's terms are similar but enforcement is lighter.
* Mass-applying to poorly matched jobs hurts your response rate. Use `filters` and specific keywords.
* Job sites change their HTML. If LinkedIn or Naukri stops working, the CSS selectors at the top of `bot/linkedin.py` / `bot/naukri.py` are the first place to look. Company-site filling is label-based, so it breaks less often.

## Project layout

```
Start Dashboard.bat  double-click: installs on first run, then opens the dashboard
CLAUDE.md            how Claude Code answers queued questions and writes cover letters
main.py              CLI: login / run / review / report / dashboard
bot/profiles.py      profile folders: list / create / required-field check
bot/dashboard.py     local web server: API + runs the bot as a child process
bot/static/index.html  the dashboard page
config.example.yaml  everything you configure
bot/linkedin.py      search, Easy Apply dialog, hand-off to company sites
bot/naukri.py        search, Apply + chatbot, hand-off to company sites
bot/external.py      generic third-party career-site applier
bot/tabs.py          tabs left open for you: list, auto-detect when you submit
bot/forms.py         reads/fills any form (labels, radios, selects, typeaheads, uploads)
bot/answers.py       rules -> saved answers -> (Claude API) -> question queue / you
bot/llm.py           Claude call (structured JSON answers)
bot/db.py            SQLite history of every job
tests/smoke_external.py  offline test against a fake career site
```

## License

[MIT](LICENSE). Not affiliated with LinkedIn or Naukri.
