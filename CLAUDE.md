# ApplyMate: notes for Claude Code

The user runs everything from the dashboard (`Start Dashboard.bat`, http://127.0.0.1:8765).
Claude Code is their AI: the bot does not call the Claude API unless a profile sets
`llm.enabled: true` and a key is saved in the dashboard. Questions the bot couldn't
answer are queued for you.

Each profile lives in `profiles/<id>/`:
- `config.yaml`: the person's facts (`profile:`), fixed answers (`custom_answers:`), search settings
- `resume.pdf`, optionally `cover_letter.pdf`
- `data/questions.json`: questions waiting for an answer
- `data/answers.json`: answers the bot reuses (it checks these before asking anyone)

## "Answer the pending job-bot questions for profile X"

1. Read `profiles/X/config.yaml` and `profiles/X/resume.pdf`. Use only facts found there.
   Never invent employers, degrees, certifications, numbers or skills.
2. Read `profiles/X/data/questions.json`. It is `{key: {question, type, options, required, jobs, example_job}}`.
3. For each question you can answer truthfully, add `key: "answer"` to
   `profiles/X/data/answers.json` (create it as `{}` if missing), keeping the **key exactly
   as it is**, then remove that key from `questions.json`. Keep both files valid JSON (UTF-8, `indent=1`).
   - `select` / `radio`: the answer must be copied exactly from `options`. `checkbox_group`: join several with ` | `.
   - `number`: digits only. Yes/no questions: `Yes` or `No`.
   - `textarea` / free text: 2 to 4 sentences, first person, no placeholders. These are reused
     for every job that asks the same question, so keep them general, not company-specific.
   - Years with a skill not in `skills_experience`: use `default_skill_years` unless a listed skill clearly covers it.
4. Leave questions you can't answer honestly (salary history details, personal preferences,
   legal matters) in `questions.json` and list them for the user to answer in the dashboard.
5. Report what you answered in a short table. The dashboard picks the changes up on its own.

A question that will come up in many variants (e.g. any "why do you want to join" wording) is
better as a regex in `custom_answers:` in `config.yaml`, which matches by label text across
all forms. Keep the file's comments when editing it.

## Other requests

- **Cover letter**: write it from the resume; save a PDF as `profiles/X/cover_letter.pdf` (render
  HTML with Playwright's `page.pdf`) and set `profile.cover_letter_path: "cover_letter.pdf"`.
  For a specific job, use the job's text from `data/jobs.db` (table `jobs`) or from what the user pastes.
- **Explain a job / why it failed**: `data/jobs.db` has status and reason per job; logs are in `profiles/X/logs/`.

## Rules the code keeps; keep them too

- Never enter passwords, create accounts on job sites, or solve CAPTCHAs; the user does those.
- Never commit or share `.app_settings.json`, `profiles/`, resumes or answers: they hold personal data.
