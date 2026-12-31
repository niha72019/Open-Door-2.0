# Open Door: experience your website the way people with disabilities do.

- **Live app:** https://open-door-niharika.duckdns.org
- **Demo video:** [VIDEO LINK]

## The problem

Many websites lock out people with disabilities: a button with no name, a menu that only works with a mouse, text too pale to read. The people who build those websites often never find out, because the page looks fine to them.

## What it does

Choose our example, paste a link to a public website, or paste your page's HTML. Then choose who is visiting:

| Visitor | How the page is tested |
| --- | --- |
| **Screen reader** | An AI agent tries to finish a task using only a keyboard and the words a screen reader would say. |
| **Keyboard only** | Code presses Tab through the page and checks that everything can be reached and seen, in a sensible order. |
| **Low vision** | Code checks text contrast, 200% zoom and a 320-pixel-wide screen. |

- **Watch it live.** The page is on one side. On the other is what the visitor hears, presses or can't see.
- **See what to fix.** Each problem is explained in plain English, with the code before and after.
- **Ask about this report.** Ask questions in your own words, or get an email ready to send to your web developer.
- **Make the fixed page.** For a page you pasted, download a copy with the repairs made and every change listed.
- **Save and share.** Get a private link, a video with a screen-reader voice, an accessible replay that works offline, or a PDF.
- **Watch a recorded test.** See finished demos without waiting for a live one.

## For developers

Open Door also checks every pull request on GitHub, with no AI and no API key:

1. **It comments once**, listing the problems in plain words, and keeps that comment up to date.
2. **You reply `/open-door fix`**, and it commits the fixes it can make to the pull request.
3. **It checks the fixed pages again**, and the commit gets a green check when no problems are left.

**See it working in [demo pull request #3](https://github.com/niha72019/Open-Door-2.0/pull/3).**

To use it, save this as `.github/workflows/open-door.yml`, and change the last line if your pages are in one folder, such as `"docs/**/*.html"`:

```yaml
name: Open Door

on:
  pull_request:
  issue_comment:
    types: [created]

permissions:
  contents: write
  pull-requests: write
  checks: write

jobs:
  open-door:
    name: Open Door
    uses: niha72019/Open-Door-2.0/.github/workflows/open-door-pull-request.yml@main
    with:
      files: "**/*.html"
```

Only the repository's owner, members and collaborators can ask for fixes, and not on pull requests from forks. Names the fixer had to guess are marked for a person to check.

## How it works

![Diagram titled "How Open Door 2.0 works", showing two ways in: the website and a GitHub Action. On the website, the visitor's browser connects to an Amazon EC2 server in Mumbai, where Nginx and Gunicorn run the Flask app over HTTPS. The app runs one of three tests: screen reader, where an AI agent built with Strands Agents listens and presses keys; keyboard only, where code tabs through the page; and low vision, where code checks contrast, zoom and reflow. All three use a hidden Chrome browser, controlled by Playwright, to open the website or pasted page, and a rule-based fixer writes the repairs. The app also connects to Google Gemini, the AI model for the screen-reader agent and for "Ask about this report". Separately, the GitHub Action runs the same code checks on every pull request, lists the problems in one comment, commits fixes after the comment "/open-door fix", and shows a green check, with no AI.](docs/architecture.png)

- **Code finds the facts.** Plain code finds every problem and writes every fix, so the results don't depend on an AI's guess.
- **AI makes the screen-reader journey.** A Strands agent hears the page, chooses a key, presses it and listens again. AI also answers questions about a report, and does nothing else.
- **The agent doesn't give up early.** Reminders nudge it to try the buttons and links it hasn't used. A stuck detector, written in code, decides when it has truly run out of things to try.
- **Slow AI replies don't end the test.** If Gemini hangs or fails, the request is tried again after 2, 4 and 8 seconds, and then a fallback model takes over.

## Built on AWS

- **Amazon EC2** hosts the live app on a t3.small server with Ubuntu 24.04, Nginx, Gunicorn and systemd.
- **HTTPS** uses a free Let's Encrypt certificate and a DuckDNS name.
- **[Strands Agents](https://strandsagents.com)**, an AWS open-source project, runs the AI agent.

## Safety and privacy

- **Forms are never submitted** on real websites or pasted pages.
- **Private and internal network addresses are blocked**, even after a redirect.
- **Live tests are private.** Only the person who started a test can watch it.
- **Saving is your choice.** Nothing is saved unless you tick "Save this test". Saved tests have links that can't be guessed and a delete key held by your browser, and they are deleted after 30 days.
- **Daily limits** cover AI tests (15) and questions (200).
- **The chat is protected against prompt injection.** Text from the tested website is kept apart and marked as data, and the AI is told never to follow instructions in it.

## Run it locally

You need Python 3.12 or newer and a free [Gemini API key](https://aistudio.google.com/apikey).

1. Get the code and create a virtual environment:

   ```
   git clone https://github.com/niha72019/Open-Door-2.0.git
   cd Open-Door-2.0
   python -m venv .venv
   ```

2. Activate it with `.venv\Scripts\activate` on Windows, or `source .venv/bin/activate` on Mac and Linux.

3. Install what it needs:

   ```
   pip install -r requirements.txt
   playwright install chromium
   ```

4. Create a file called `.env` in the project folder, and never share or commit it:

   ```
   GEMINI_API_KEY=your-key-here
   GEMINI_MODEL=gemini-3.1-flash-lite
   GEMINI_FALLBACK_MODEL=gemini-3.5-flash-lite
   ```

5. Optional: install [eSpeak NG](https://github.com/espeak-ng/espeak-ng) to give videos a voice. Without it, they are silent.

   - **Windows:** `winget install --id eSpeak-NG.eSpeak-NG --source winget`
   - **Ubuntu:** `sudo apt install espeak-ng`

6. Run `python app.py` and open http://127.0.0.1:5000.

## Limits

- It is a quick first check, not a full accessibility audit. Testing with people with disabilities is still the best way to be sure.
- Content inside iframes and shadow DOM isn't checked.
- Some websites block automated testing. Open Door says so and doesn't try to get around it.

## What's next

- Optional AI suggestions in the fixer, for names that rules can't work out
- A browser extension to check the page you are on

## Tools used

Strands Agents, Google Gemini, Claude, Playwright, Flask, Gunicorn, Nginx, ffmpeg and eSpeak NG.

Made by **Niharika Chauhan** for **Inner Circle Hack '26**.
