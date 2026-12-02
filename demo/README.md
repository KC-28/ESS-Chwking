# Demo data

Ready-made data for presenting Team Desk. Every name in it is made up.

- **40 staff**: 20 Dining (cashier, service crew, dining crew, shift leader, utility) and 20 Kitchen (cook, kitchen crew, food prep, dishwasher)
- **Schedules** for Nov 23–29 and Nov 30–Dec 6, 2026, made with Auto-rotate. Dec 7–13 is empty, so you can show **Auto-rotate week** live.
- **Logbook DTR** filled in up to Dec 2, including a few absences and a few entries with no time out yet. Dec 3 is empty, so you can show the **IN / OUT** buttons live.
- **Requests**: 4 pending (to approve or decline live) and 3 already decided.

The full staff list and usernames are in [demo-staff-list.txt](demo-staff-list.txt).

## Logins

| Who | Username | Password |
|---|---|---|
| Admin | `admin` | `admin123` |
| Any employee | see the staff list (e.g. `maria.santos`) | `Chowking2026` |

## How to load it

Loading the demo **replaces** that computer's data; it does not add to it. Keep a backup as shown below. Always close the app first.

**Windows desktop app (Chowking icon)**
1. Click **Stop and close** in the app's small window.
2. Press **Windows key + R**, type `%LOCALAPPDATA%\SMChowkingTeamDesk`, and press Enter.
3. Rename the existing `schedule.db` to `schedule-old.db`.
4. Copy `demo/schedule.db` from this repo into that folder.
5. Open the app and sign in as `admin` / `admin123`.

**Running from the code (`python app.py`, e.g. on a Mac)**
1. Stop the app.
2. In the project folder, rename your `schedule.db` to `schedule-old.db`.
3. Copy `demo/schedule.db` into the project folder (next to `app.py`).
4. Start the app again with `python app.py`.

**To go back to your own data:** close the app, delete `schedule.db`, and rename `schedule-old.db` back to `schedule.db`.

The demo file lives in this `demo` folder on purpose. A `schedule.db` next to `app.py` is each person's own data and should not be committed.
