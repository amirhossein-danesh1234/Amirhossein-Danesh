# Focus Tracker

Persian Windows widget and private web dashboard for personal focus. The Windows application writes to a local SQLite database. The web dashboard shows synchronized history and analytics. Create or edit sessions in the widget or its local dashboard.

## Use

- Pick a countdown or stopwatch and start. Add optional details from **جزئیات فعالیت**. Closing or minimizing the widget sends it to the system tray. Exit from the tray menu.
- Enter past sessions with either both Tehran times or a duration. When the end time precedes the start time, the session crosses midnight. Without times, the record contributes to totals and stays out of time-of-day charts.
- Open the local dashboard for history, editing, categories, timelines and exports. Clipboard reports use the selected period's end date.
- Open [the private web dashboard](https://amirhossein-danesh.ir/focus) and use **کپی کلید داشبورد وب** in Windows settings to sign in. The browser keeps the access key for the current tab session. The app retries pending changes while it runs, typically every 20 seconds when disconnected.
- Backups and restores are in Windows settings. A restore replaces completed history, preserves the current sync configuration, and queues replacements and deletions. The backup excludes the sync key. Store the key separately if you need to decrypt hosted backups after losing this Windows account.

## Files and installation

- Executable at %LOCALAPPDATA%\Programs\Focus Tracker\Focus Tracker.exe
- Local database at %LOCALAPPDATA%\Focus Tracker\focus.sqlite
- [SQLite schema](schema.sql)
- [Synthetic sample for the program manager](sample-report.md)

On Windows, install the pinned packages in an isolated Python 3.13 environment and use these commands.

    python -m pip install -r focus-tracker/requirements.txt
    pwsh -File scripts/install-focus.ps1 -Startup -Open

Exit the widget from its tray menu before upgrading. Startup is a current-user Run entry and can be changed in the app. A Start menu shortcut points to the installed executable.

The existing Astro release deploys the static dashboard. The loopback service uses Python 3.12 and SQLite, with a persistent database under /var/lib/focus-tracker. On the configured Windows laptop, run focus-tracker/provision.py with Python to provision or verify the server signing key. The access key stays protected by Windows DPAPI. The origin only receives authenticated AES-GCM ciphertext and opaque record IDs and revisions. Use the existing deployment script with -StaticOnly to update Focus Tracker and the static release without restarting Hamnava.

## Verification

    python -m unittest discover -s focus-tracker -v
    node focus-tracker/test_analytics.mjs
    python focus-tracker/smoke_desktop.py
    npm run build

The analytical tests use fixed dates. The desktop and sync smoke tests use temporary databases. Coverage measures recorded sessions and days only. Intervals that overlap are merged for totals, and an untimed record is included by its entered local date. Windows lock and power notifications stop tracking between confirmed checkpoints. When a session needs review, the user decides whether to resume it, save the confirmed duration, or discard it.
