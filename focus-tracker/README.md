# Focus Tracker

Persian Windows widget built with pywebview on Microsoft Edge WebView2, alongside a private web dashboard for personal focus. The Windows application writes to a local SQLite database. The web dashboard shows synchronized history and analytics. Create or edit sessions in the widget or its local dashboard.

## Use

- Pick a countdown or stopwatch and start. Add optional details from **جزئیات فعالیت**. Starting a session opens a movable floating timer with pause, stop and expand controls. Minimize keeps the window on the taskbar. Close sends it to the system tray, whose menu also contains Exit.
- Enter past sessions with either both Tehran times or a duration. When the end time precedes the start time, the session crosses midnight. Without times, the record contributes to totals and stays out of time-of-day charts.
- Open the local dashboard for history, editing, categories, timelines and exports. Clipboard reports use the selected period's end date.
- Open [the private web dashboard](https://amirhossein-danesh.ir/focus) and use **کپی کلید داشبورد وب** in Windows settings to sign in. The browser keeps the access key for the current tab session. The app retries pending session changes while it runs, typically every 20 seconds when disconnected. The sync switch controls the previously authorized focus history. The new data center has no remote upload path, and session notes and energy are omitted from new sync payloads.
- Backups and restores are in Windows settings. Restoring a version 1 backup restores completed sessions and private performance records and keeps the current sync configuration. A version 0 backup restores legacy history and keeps surviving private links. A verified rollback snapshot is taken before restoring. The backup excludes the sync key. Store the key separately if you need to decrypt hosted backups after losing this Windows account.

## Performance and export center

- **ثبت وضعیت** records an optional daily check-in. The Windows settings offer optional forms before and after a session. The data center also supports retrospective session check-ins.
- **رویداد** records an exact timestamp and an optional intensity, description or duration. Create a custom category in the data center.
- Create projects, phases, work packages and tasks in the data center. Connect a focus session to any level. Track planning, dates, status and ownership at each level.
- Record Codex runs manually. Only focus sessions contribute to personal focus totals. Human effort recorded on a run is reported separately so overlapping effort is counted once in personal focus. Independent runtime stays in the Codex lane.
- The independent export center provides a ZIP of selected Persian UTF-8 CSV files, a full versioned JSON export, daily/weekly/monthly/custom Markdown, and a verified SQLite snapshot. Sensitive exclusions default on for sharing. SQLite backups include the original records and should be kept private.
- Dates and day boundaries use Asia/Tehran. Exact timestamps export in UTC. Data without an exact time does not appear on the timeline. Unknown observations are empty in CSV and null in JSON. Analyses are descriptive, with sample counts and period coverage.

## Files and installation

- Executable at %LOCALAPPDATA%\Programs\Focus Tracker\Focus Tracker.exe
- Local database at %LOCALAPPDATA%\Focus Tracker\focus.sqlite
- [Legacy SQLite schema](schema.sql)
- [Version 1 migration](performance_schema.sql)
- [Synthetic sample for the program manager](sample-report.md)

On Windows, install the pinned packages in an isolated Python 3.13 environment and use these commands.

    python -m pip install -r focus-tracker/requirements.txt
    pwsh -File scripts/install-focus.ps1 -Startup -Open

Microsoft Edge WebView2 Runtime must be installed. To use licensed local copies of Peyda, pass their containing directory as the -PeydaFontDirectory option. The installer uses only the Regular, SemiBold, and Bold TTF files. These font files are installed on the current device and are outside the repository and web deployment.

Exit the widget from its tray menu before upgrading. An upgrade from version 0 first creates and verifies a dated SQLite backup under the local data folder's backups directory. Startup is a current-user Run entry and can be changed in the app. A Start menu shortcut points to the installed executable.

The existing Astro release deploys the static dashboard. The loopback service uses Python 3.12 and SQLite, with a persistent database under /var/lib/focus-tracker. On the configured Windows laptop, run focus-tracker/provision.py with Python to provision or verify the server signing key. The access key stays protected by Windows DPAPI. The origin only receives authenticated AES-GCM ciphertext and opaque record IDs and revisions. Use the existing deployment script with -StaticOnly to update Focus Tracker and the static release without restarting Hamnava.

## Verification

    python -m unittest discover -s focus-tracker -v
    node focus-tracker/test_analytics.mjs
    node focus-tracker/smoke_center.mjs
    npm run build

For the Chrome test, install Playwright locally or set FOCUS_PLAYWRIGHT to the existing Playwright module directory. The analytical tests use fixed dates. The desktop controller, UI, and sync smoke tests use temporary databases. Coverage measures recorded sessions and days only. Intervals that overlap are merged for totals, and an untimed record is included by its entered local date. Windows lock and power notifications stop tracking between confirmed checkpoints. When a session needs review, the user decides whether to resume it, save the confirmed duration, or discard it.
