# Open Door

**Checks whether a blind person can actually use a website, starting with winter help pages.**

- **Try it live:** [http://3.110.168.75](http://3.110.168.75)
- **Watch the demo video:** [https://youtu.be/Zg2INYJZL5s](https://youtu.be/Zg2INYJZL5s)

## The problem

In winter, people go online to ask for blankets, shelter and other help. If a page has buttons with no names or choices that only work with a mouse, a blind person may not be able to ask at all. The same mistakes exist across the web, and the people who run these pages often don't know.

## The idea

Open Door is like a crash-test dummy for websites. An AI uses the page the way a blind person does, with only a keyboard and the words a screen reader would say, and shows where they would get stuck.

You can also test the page for two more visitors, using plain code and no AI:

- **Keyboard only:** Open Door presses Tab through the page and takes a picture at every step. It checks that everything clickable can be reached, that the keyboard never lands on something you can't see (such as a link behind a pop-up), that you can always see where it is, that the keyboard never gets stuck in a loop, and that the order follows the page from top to bottom.
- **Low vision:** Open Door views the page at 200% zoom, and again 320 pixels wide (the WCAG reflow test). It checks that text has enough contrast for WCAG AA (4.5 to 1, or 3 to 1 for large text), that nothing makes the page scroll sideways, and that no text is cut off or overlapping.

## How it works

1. **Choose a website and a visitor.** Use our example blanket charity, paste a link to a public website, or paste your own page's HTML. Then choose a screen reader user (with a task for the AI), a keyboard-only visitor or a visitor with low vision.
2. **Watch the test as it happens.** You see the page on one side, and on the other what a blind visitor hears, each press of Tab and whether you could see where the keyboard landed, or each low vision check as it starts and what it found. The low vision test ends with the page at normal size and at 200% zoom side by side, with the problems outlined.
3. **You see the result and what to fix.** Code checks, not the AI, find the problems, explain why they matter and how to fix them in plain words. "Show code" reveals the code before and after the repair. Open Door also says why the test ended (it finished, got stuck, hit a limit, ran out of AI quota or hit an error) and what to try next.
4. **Ask about the report.** Choose "Ask about this report" next to the result to open a panel beside it. Ask questions in your own words, or choose "Explain this simply", "Which problem should I fix first?" or "Write an email to my web developer about these problems". Gemini answers using only that report, and says when something isn't covered.

![Diagram of one Open Door test. The visitor's browser connects to an Amazon EC2 server in Mumbai, where Nginx and Gunicorn run the Flask app. The app starts an AI agent built with Strands Agents. The agent asks Google Gemini which key to press next, then presses it in a hidden Chrome browser controlled by Playwright. Chrome opens the website being tested and reports what a screen reader would say. Separate code checks find unnamed buttons, unlabelled boxes and mouse-only controls, and suggest fixes.](docs/architecture.png)

## Save and share

Tick "Save this test" before you start, and the finished test gets its own link with:

- **Download video:** a small MP4 with every step written as a caption and read aloud by a screen-reader-style voice. The voice is made offline by [eSpeak NG](https://github.com/espeak-ng/espeak-ng). If that isn't installed, the video is silent and Open Door says so. The server makes one video at a time.
- **Download accessible replay:** one HTML file with the steps as text, described pictures and the results. It works offline with a screen reader.
- **Delete:** shown only in the browser that saved the test.

Any results can also be saved with **Download as PDF**.

## Get a fixed copy of a pasted page

After testing a page you pasted, choose "Make the fixed page". The same rules as the GitHub Action repair what they can, with no AI, and the page is checked again for all three visitors. You see each change before and after, with guessed names and placeholders marked, and can then download the fixed page. Parts of the page that are hidden when it opens aren't checked or fixed. Live websites can't be changed this way, so their fixes are listed in the report.

## What it finds and fixes

| Problem | Suggested fix |
| --- | --- |
| Buttons and links with no name | Add a name that a screen reader can say |
| Text boxes with no label | Connect a label to the box |
| Controls that only work with a mouse | Make them work with a keyboard too |
| The keyboard lands on something you can't see | Make it visible, or switch it off until it is needed |
| No sign of where the keyboard is | Keep a clear focus outline |
| Tab order that jumps around the page | Follow the page order; no tabindex above 0 |
| Pale text that is hard to read | A close colour with enough contrast |
| Fixed widths that make the page scroll sideways | Let items shrink to fit |
| Fixed heights that cut text off | Let boxes grow with their text |

**Results on our example page:**

- **Screen reader:** the code check found **8 problems**: 3 unnamed buttons, 2 unlabelled text boxes and 3 mouse-only choices. The AI could not request a blanket.
- **Keyboard only:** 3 choices Tab can't reach, 3 items with no visible focus outline, and 1 place where the order jumps back up the page.
- **Low vision:** 2 pieces of text that are too faint, 1 box that makes the page scroll sideways at 320 pixels, and 1 line of text that is cut off.

On the fixed page, all three checks found **0 problems** and the AI sent the request.

Open Door is a quick first check for these problems, not a full accessibility audit. Testing with blind people is still the best way to be sure.

## Built on AWS

- **Strands Agents**, an AWS open-source project, runs the agent loop: listen, choose a key, press it, repeat.
- **Amazon EC2** hosts the live app on a t3.small server with Ubuntu 24.04, Nginx, Gunicorn and systemd.

**About the AI model:** I planned to use Amazon Bedrock, but access was blocked on my new AWS account. The model is Google Gemini, used through Strands.

## Safety

- It never submits forms on real websites or pasted pages.
- It says who it is: its browser's user agent includes `OpenDoorAccessibilityTester/2.0` and a link to this repository. If a site blocks automated testing, it says so and doesn't try to get past the block.
- Pasted pages (up to 500 KB) follow the same rules as real websites and are never saved as recordings. The page and its fixed copy are kept only in memory, for as long as the test is one of the newest 20, and only the visitor who pasted it can get them.
- It refuses private and internal network addresses, including after a redirect.
- The keyboard test only presses Tab, never Enter, so it opens and sends nothing.
- The AI stands in for a determined visitor, who tries everything before giving up. After each full trip through the page with nothing new tried, it is reminded how many reachable buttons and links are left. It gets only the number, never which ones or what they do.
- If it goes through the page three times without ever trying anything, the test ends and the results say “The AI kept exploring without trying anything”.
- An AI test ends as “stuck” only after every button and link the keyboard can reach has been tried. Then it ends when the same message is still showing after two more full trips with nothing new, or when the AI says it is stuck. Code decides this, not the AI, and the results say which message it was.
- It runs one test at a time, with up to 40 steps or 3 minutes for each AI test, and 80 presses of Tab for each keyboard test.
- If a Gemini request takes more than 15 seconds or fails, it is cancelled and sent again after 2, then 4, then 8 seconds. If that doesn’t help, `GEMINI_FALLBACK_MODEL` takes over for the rest of the test. The results say which model was used. Retries keep the same pause between requests, and never count as extra tests.
- It allows 15 live AI tests a day in total, and each visitor waits 2 minutes between them. Keyboard and low vision tests don't use the AI, so they don't count; each visitor waits 20 seconds between them. Recorded tests don't count either.
- Each visitor can ask 10 questions about each report, and the app allows 200 questions a day in total, counted apart from the live tests. Questions and AI tests share the same pause between Gemini requests.
- When answering questions, Gemini gets only the report. Text that came from the tested website is kept in a separate block marked as data, and Gemini is told never to follow instructions inside it.
- Only the visitor who started a test can watch it. Everyone else sees "A test is running", with no pictures or steps.
- Nothing is saved unless you tick "Save this test". A saved test gets a link that can't be guessed, only the browser that saved it can delete it, and it is deleted after 30 days.
- If the AI never gave its own account of a screen reader recording, the ending is written by code from the recorded steps and the code checks, and anything they don’t show is left out.
- "Watch a recorded test" shows only recordings chosen by the site's owner with `python pick_recording.py`.

## Run it locally

You need Python 3.12 or newer and a [Gemini API key](https://aistudio.google.com/apikey).

1. Get the code and create a virtual environment:

   ```
   git clone https://github.com/niha72019/Open-Door-2.0.git
   cd Open-Door-2.0
   python -m venv .venv
   ```

2. Activate it. On Windows, run `.venv\Scripts\activate`. On Mac or Linux, run `source .venv/bin/activate`.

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

   The fallback is optional. Without that line, it is `gemini-3.5-flash-lite`.

5. To give downloaded videos a voice, install eSpeak NG (optional, free, and works offline):

   - **Windows:** run `winget install --id eSpeak-NG.eSpeak-NG --source winget`, or download `espeak-ng.msi` from the [eSpeak NG releases page](https://github.com/espeak-ng/espeak-ng/releases) and run it.
   - **Ubuntu:** run `sudo apt update`, then `sudo apt install espeak-ng`.

   Restart Open Door afterwards. To check that it works on Ubuntu, run `espeak-ng "Hello" -w hello.wav`. On Windows, Open Door finds it in `C:\Program Files\eSpeak NG`, even if the command isn't found in your terminal.

6. Run `python app.py` and open [http://127.0.0.1:5000](http://127.0.0.1:5000).

To try the questions without using Gemini, start the app with `OPEN_DOOR_STAND_IN=1` and a scripted stand-in answers instead.

Videos use `ffmpeg` if it is installed, or else the copy that comes with `imageio-ffmpeg`.

The demos under "Watch a recorded test" are in `featured/`. To change one, test one of our examples with "Save this test" ticked, choose it with `python pick_recording.py`, then commit `featured/`.

You can also run each code check on its own, with a file or a link: `python checks.py`, `python keyboard.py` and `python low_vision.py` (each checks `pages/broken.html` unless you give it another page).

## Check pages automatically on GitHub

Open Door is also a GitHub Action. It runs the code-only checks for all three visitors on your HTML files, writes each problem, why it matters and how to fix it in the job summary, and fails the job if it finds any. It uses no AI and needs no API key.

```yaml
- uses: actions/checkout@v7
- uses: niha72019/Open-Door-2.0@main
  with:
    files: site/**/*.html
```

Put more than one pattern on separate lines. If nothing matches, or a check can't finish, the job fails instead of passing quietly. The keyboard check stops after 80 presses of Tab, and the summary says so if a page has more.

This repository uses the checks on `demo-site/`, a small accessible page for a made-up charity ([workflow](.github/workflows/open-door.yml)). To run the same checks yourself, use `python check_files.py "demo-site/**/*.html"`.

### Fix them with a comment

Comment `/open-door fix` on a pull request in this repository and Open Door opens a second pull request into the same branch, with the problems in `demo-site/**/*.html` fixed. It uses rules only, never AI. It can:

- show the keyboard focus again
- turn mouse-only items into real buttons
- connect text boxes to the words beside them
- remove tabindex values above 0
- change the colour of faint text until it passes WCAG AA
- name buttons, links and images from clues such as emoji, icon classes, ids and file names

The description lists every fix with its code before and after, and the check results before and after. Names worked out from clues are marked "Guessed: please check". Where there is no reliable clue it adds a placeholder such as "TODO: describe this button", which a person has to replace: the checks can't tell it from a real name. Problems it has no rule for are listed too.

- **Who can use it:** the repository's owner, members and collaborators, and only on branches in this repository, not forks.
- **How it stays safe:** Open Door's own code always comes from this repository's main branch. The pull request's pages are opened in a browser by a job that can only read. A second job, which never opens them, makes the new branch and pull request.
- **In your own repository:** use [this workflow](templates/workflow.yml), which runs the checks on every pull request and answers `/open-door fix`. Change `site/**/*.html` to where your pages are.
- **To set it up:** in Settings, Actions, General, tick "Allow GitHub Actions to create and approve pull requests". Without it, Open Door still makes the branch and comments with a link to open the pull request yourself.

The rules are in `fix_files.py` and `clues.py`, and the workflow is [open-door-fix.yml](.github/workflows/open-door-fix.yml).

## What's next

- A browser extension to check the page you are on

## Tools used

Strands Agents, Amazon EC2, Google Gemini, Claude, Playwright, Flask, Nginx and Gunicorn. 

The blanket charity in the example is made up.

Made by **Niharika Chauhan** for **Winter Hacks 2026**.
