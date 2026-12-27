<div align="center">

# ApplyMate

**Fills in job applications from your own facts, and asks when it does not know.**

Finds jobs on LinkedIn and Naukri that match your keywords, fills in the forms,<br>
and keeps track of every application in one dashboard.

![Python: 3.10+](https://img.shields.io/badge/Python-3.10+-3776AB?style=flat-square&logo=python&logoColor=white)
![Windows: 10 | 11](https://img.shields.io/badge/Windows-10%20%7C%2011-0078D6?style=flat-square)
![browser: Playwright](https://img.shields.io/badge/browser-Playwright-2EAD33?style=flat-square)
![license: MIT](https://img.shields.io/badge/license-MIT-blue?style=flat-square)

[Get started](#get-started) · [Demo](#demo) · [How it works](#how-it-works) · [Project page](https://ankushrozra.github.io/projects/job-apply-assistant/)

</div>

> [!WARNING]
> LinkedIn and Naukri do not allow automated activity. Using ApplyMate can get your account restricted. Keep the daily
> limits low, and read [Risks](#risks) first.

## What ApplyMate does

Job applications ask for the same details again and again, on forms that are all different. ApplyMate reads each form,
matches every question to something you have told it, and fills it in. When it meets a question it can't answer, it
saves the question for you instead of guessing. By default, it stops before the final Submit on company websites.

It runs on your own computer, with your own accounts. You sign in yourself, and it never sees your passwords.

## Features

- **Reads any form.** Works with Greenhouse, Lever, Ashby, SmartRecruiters, Workable, Keka, Darwinbox and plain company
  forms, as well as LinkedIn Easy Apply and Naukri.
- **Learns your answers.** Answer a question once and it is used again next time.
- **Never makes things up.** Answers come only from your profile.
- **Hands over when needed.** Captchas, unknown questions and finished forms wait for you in an open tab.
- **Tracks everything.** Each job has a status and a reason, and you can export the list to CSV.
- **Several profiles.** Separate settings, resume and sign-in for each person or role.

## Get started

### Requirements

- Windows 10 or 11
- [Python](https://www.python.org/downloads/) 3.10 or newer, with **Add python.exe to PATH** ticked during installation
- Your resume as a PDF

### Install

1. Get the code into a folder with a **short path**. Very long paths break a library it needs on Windows.

   ```powershell
   git clone https://github.com/AnkushRozra/ApplyMate.git C:\ApplyMate
   ```

2. Double-click **`Start Dashboard.bat`**. The first time, it installs everything, which takes a few minutes.
3. The dashboard opens at <http://127.0.0.1:8765>.

### Send your first application

1. Click **+ New profile** and give it a name.
2. In **Settings**, fill in your details, skills, keywords and locations, and upload your resume.
3. On **Overview**, click **Sign in to LinkedIn & Naukri**. Sign in yourself in the window that opens, then close it.
4. Leave **Dry run** ticked and click **Start applying**. It fills in forms but submits nothing, so you can check its work.
5. When you are happy with the answers, untick **Dry run** and start with a small maximum.

## Demo

[![ApplyMate fills a job form and asks about a question it cannot answer](docs/media/demo.webp)](https://ankushrozra.github.io/projects/job-apply-assistant/)

[Watch the film and clips](https://ankushrozra.github.io/projects/job-apply-assistant/) · [Download the film (MP4)](docs/media/demo.mp4)

<sub>Recorded under the earlier name, Job Apply Bot, with an invented applicant and a practice job site.</sub>

### Screenshots

<table>
<tr>
<td width="50%"><img src="docs/media/job-overview.webp" alt="Overview: setup, daily limits, start and stop"><br><sub>Overview: setup, daily limits, start and stop</sub></td>
<td width="50%"><img src="docs/media/job-jobs.webp" alt="Every job with its status"><br><sub>Every job with its status</sub></td>
</tr>
<tr>
<td width="50%"><img src="docs/media/job-question.webp" alt="A question it could not answer"><br><sub>A question it could not answer</sub></td>
<td width="50%"><img src="docs/media/job-answered.webp" alt="The answer, saved for next time"><br><sub>The answer, saved for next time</sub></td>
</tr>
</table>

<details>
<summary><b>More screenshots</b></summary>
<br>

<table>
<tr>
<td width="50%"><img src="docs/media/job-log.webp" alt="The live log of a run"><br><sub>The live log of a run</sub></td>
<td width="50%"><img src="docs/media/job-rules.webp" alt="Fixed answers"><br><sub>Fixed answers</sub></td>
</tr>
<tr>
<td width="50%"><img src="docs/media/job-search.webp" alt="Search keywords and filters"><br><sub>Search keywords and filters</sub></td>
<td width="50%"><img src="docs/media/job-skills.webp" alt="Years of experience for each skill"><br><sub>Years of experience for each skill</sub></td>
</tr>
<tr>
<td width="50%"><img src="docs/media/job-waiting.webp" alt="Tabs waiting for you"><br><sub>Tabs waiting for you</sub></td>
<td width="50%"><img src="docs/media/job-settings.webp" alt="Profile settings"><br><sub>Profile settings</sub></td>
</tr>
</table>

</details>

## How it works

For each question, ApplyMate tries these in order:

1. **Your fixed answers,** such as a cover letter or "Why do you want to join?"
2. **Your profile:** name, contact details, salary, notice period, years for each skill
3. **Saved answers** from earlier applications
4. **You.** The question goes to a list in the dashboard, or a banner asks you during the run

| Job type | What it does |
|---|---|
| LinkedIn Easy Apply | Steps through the form, answers the questions and submits |
| Naukri Apply | Clicks Apply and answers the recruiter's questions |
| Company website | Fills in the form, uploads your resume and stops before Submit |

### Using AI for new questions (optional)

- **With Claude Code:** open the folder in Claude Code and ask it to answer the pending questions for your profile.
  [CLAUDE.md](CLAUDE.md) tells it how.
- **With a Claude API key:** save the key in Settings and set `llm.enabled: true`. New questions are then answered
  during the run. API use is billed to you.

Both use only your resume and settings.

## Configuration

Everything can be changed in the dashboard. The same settings are in `profiles/<name>/config.yaml`, and
[config.example.yaml](config.example.yaml) explains each one.

| Setting | Default | Meaning |
|---|---|---|
| `behavior.external_auto_submit` | `false` | Submit company forms without waiting for you |
| `behavior.interactive` | `true` | Pause for captchas and unknown questions |
| `behavior.auto_accept_consent` | `false` | Tick "I confirm this is accurate" and privacy boxes for you |
| `limits.linkedin_daily_cap` | `40` | Most LinkedIn applications in a day |
| `limits.delay_seconds` | 3 to 8 | Pause between actions |

## Command line

The dashboard does all of this, but you can also use the environment that the installer made:

```powershell
$py = "$env:USERPROFILE\.jobbot\venv\Scripts\python.exe"
& $py main.py new-profile priya                       # create a profile
& $py main.py -P priya login                          # sign in
& $py main.py -P priya run --dry-run --max 5          # fill in 5 forms, submit nothing
& $py main.py -P priya run -p naukri                  # one site only
& $py main.py -P priya review                         # finish the jobs that needed you
& $py main.py -P priya report                         # summary and CSV
```

## Your data

- `profiles/` holds your resume, settings, answers and job history. It is ignored by Git. Never share it.
- Browser sign-ins are kept in `%USERPROFILE%\.jobbot`, outside this folder.
- The dashboard only listens on your own computer and refuses requests from other websites.

## Risks

- **Your account can be restricted.** LinkedIn's User Agreement prohibits automated activity, and Naukri's terms are
  similar. Keep the limits and delays, and don't run it around the clock.
- **More is not better.** Applying to poorly matched jobs lowers your response rate. Use specific keywords and filters.
- **Websites change.** If LinkedIn or Naukri stops working, the selectors at the top of `bot/linkedin.py` and
  `bot/naukri.py` are the first place to look.

It does not create accounts, type passwords or solve captchas. Jobs that need those are left for you.

## Project layout

```
Start Dashboard.bat    installs on the first run, then opens the dashboard
main.py                command line
bot/dashboard.py       the dashboard's server (page in bot/static/)
bot/linkedin.py        LinkedIn search and Easy Apply
bot/naukri.py          Naukri search and questions
bot/external.py        company websites
bot/forms.py           reads and fills any form
bot/answers.py         decides each answer
tests/                 offline tests against a practice form
```

## Contributing

Bug reports and ideas are welcome: [open an issue](https://github.com/AnkushRozra/ApplyMate/issues) or send a pull request.
Good places to start:

- Other job sites
- More company form systems, in `bot/external.py`
- A launcher for macOS and Linux

## License

[MIT](LICENSE). Not affiliated with LinkedIn or Naukri.
