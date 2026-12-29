# Daily Show ticket checker

Read-only watcher of the public 1iota event feed for The Daily Show audience tickets.
Checks once a minute: each GitHub Actions run loops for about 50 minutes and then starts the next run itself, until the taping. The cron is only a backup.

- `data/transitions.csv`: every status change of every Daily Show date, with the window it
  happened in (New York and Amsterdam time). Used to learn when closed dates reopen.
- `data/latest.json`: current status per date.
- Alerts (target date only): a GitHub issue, plus a Signal message via CallMeBot when the repo
  secrets `SIGNAL_ID` and `SIGNAL_APIKEY` are set (and WhatsApp when `CALLMEBOT_PHONE` and
  `CALLMEBOT_APIKEY` are set).
- When 25 Jan opens, the Signal message repeats every 2 minutes until the alert's GitHub issue is closed.
  Test: Actions → check → Run workflow → tick "Test the repeating alert".
- Daily heartbeat: one Signal message after 11:00 Amsterdam time with the 25 Jan status.
- Test the alert: Actions → check → Run workflow → tick "Send a test alert only".

It never writes to 1iota and holds no account data.
