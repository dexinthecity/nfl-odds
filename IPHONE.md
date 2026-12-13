# Running it from your iPhone

The pipeline runs on GitHub's servers, 24/7, whether your phone is on or not. The phone gets alerts, shows the report and can start a run.

## 1. Push alerts (ntfy, free)
1. Install **ntfy** from the App Store.
2. Make up a long random topic name, like `dex-nfl-7f3k9q2m8x`. Anyone who knows the name can read it, so treat it like a password.
3. In the ntfy app, tap **+** and subscribe to that topic.
4. In GitHub, go to repo → Settings → Secrets → Actions → add `NTFY_TOPIC` with the same name.

You'll get an alert when:
- The odds feed fails (high priority, sent once, not every 30 minutes).
- The feed recovers.
- New paper bets are logged. They're labeled PAPER because they aren't a real-money signal until the gate passes.

## 2. Shortcut: "NFL Report" (read-only, no token needed if the repo is public)
Shortcuts app → **+** → add these actions:
1. **URL**: `https://raw.githubusercontent.com/dexinthecity/nfl-odds/data/REPORT.md`
2. **Get Contents of URL**
3. **Quick Look**

Name it "NFL Report", and add it to your Home Screen or say "Hey Siri, NFL Report". GitHub caches this file, so it can be up to about 5 minutes behind.

## 3. Shortcut: "Run NFL Collector" (starts a run now)
1. In GitHub, go to Settings → Developer settings → **Fine-grained tokens** → Generate. Pick only this repo, with permission **Actions: Read and write** and nothing else. Set it to expire in 90 days.
2. Shortcuts app → **+** → **Get Contents of URL**:
   - URL: `https://api.github.com/repos/dexinthecity/nfl-odds/actions/workflows/collect.yml/dispatches`
   - Method: **POST**
   - Headers: `Authorization` = `Bearer YOUR_TOKEN`, `Accept` = `application/vnd.github+json`
   - Request Body: **JSON**, key `ref` = `main`
3. Add **Show Notification**: "Collector started". GitHub returns an empty reply on success, so it won't show any data. The run finishes in about 1 minute, and any bets or failures arrive in ntfy.

The token sits inside the Shortcut, so don't share that Shortcut.

## 4. GitHub app (optional)
The official GitHub iOS app shows each run (green or red) and its logs, and you can re-run a failed job from it.
