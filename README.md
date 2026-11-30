# SM Chowking Butuan · Team Desk

A local, browser-based employee scheduling and attendance-support application for the SM Chowking Butuan branch. It uses Flask and a local SQLite database; the application is intended to run on a branch computer or trusted local network.

## Run locally

1. Install Python 3.9 or newer.
2. In this folder, create and activate a virtual environment: `python -m venv .venv` and `source .venv/bin/activate` (Windows: `.venv\\Scripts\\activate`).
3. Install dependencies with `pip install -r requirements.txt`.
4. Start the app using `python app.py` and open `http://127.0.0.1:5000`.

The local database, `schedule.db`, is created automatically in this folder.

## Windows desktop installer

The Windows build provides a Chowking-logo Start Menu and Desktop icon. Clicking it starts the local app, opens the browser, and shows a small control window with an **Open Team Desk** and **Stop and close** button. Python is bundled, so the Manager does not need to install Python or use a terminal. The same window starts the weekly backup schedule while the app is open.

To create the installer, use a Windows computer:

1. Copy the complete project folder to Windows.
2. Install Python 3.9 or newer and Inno Setup on that computer. Python is only needed on the computer that builds the installer; the build script downloads the required packaging tools.
3. Double-click `build_windows.bat`. When it finishes, open `installer.iss` in Inno Setup and choose **Compile**.
4. Give the Manager the generated `installer-output/SMChowkingTeamDesk-Setup.exe`. The Manager can run it and use the desktop icon.

The installed program keeps its database, secret key, and weekly backups in `%LOCALAPPDATA%\SMChowkingTeamDesk`, separate from the installed program files. Copy that folder to a secure external drive regularly. App upgrades should preserve that data folder.

To move an existing database to the Windows installation, close the app on both computers, then copy `schedule.db` into `%LOCALAPPDATA%\SMChowkingTeamDesk` on Windows before its first launch (or replace the newly created database after closing the app). Do not copy or replace a database while the app is running.

## Automatic weekly backups

When started with `python app.py`, the app checks for the current week's backup at startup and hourly while it is running. A consistent SQLite copy is saved in the local `backups` folder, named by ISO year and week. The app keeps the 12 most recent weekly copies. The computer must be on and the app running when the scheduled check occurs; a missed week is backed up on the next app startup. These copies are on the same computer, so periodically copy the `backups` folder to a separate secure drive for protection against computer failure.

## First access

The initial Branch Manager / Admin account is `admin` with password `admin123`. Replace this credential before using real employee data. Set a private `SECRET_KEY` environment variable before sharing access across a local network. The Admin creates each employee account and provides the employee's username and initial password directly.

## Included workflows

- Separate Branch Manager / Admin and Employee sign-ins.
- Admin-managed employee directory and account credentials.
- Internal/External employee classification. External roles include dining, cleaning, and service crew; Internal roles include kitchen, dishwasher, and cook.
- Weekly schedule board with configurable shift times, one shift per employee per day, planned weekly hour totals, and an auto-rotation that fills blank employee-days with one rest day per employee, cycles Morning/Afternoon/Closing assignments, and preserves manager-entered shifts.
- Employee access to their upcoming schedule and their own DTR entries and requests.
- Admin transcription of time-in/time-out values from the branch physical logbook, explicitly identified as manual records.
- DTR corrections and employee/date-range filtering, with elapsed-time totals that do not deduct breaks.
- Daily roster attendance capture with current-time IN/OUT buttons, one confirmation to save the scheduled team, and printable individual monthly DTR reports from the People directory.
- Employee leave and shift-change requests with Admin approval or decline decisions.
- Employees can withdraw their own pending requests; Admin decisions and notes appear in the employee's request history.

## Scope

DTR values are entered by an authorized Admin after reading the physical logbook. The application does not connect to a time clock or biometric device. Planned hours are for scheduling visibility and do not calculate salary or payroll. There is no payroll approval/payment, integration with an external HR/payroll service, public internet hosting, or separate native mobile app.

This starter does not yet include a password-change screen or comprehensive audit history; establish local operating procedures for account changes before using it as the branch's system of record.

## Contributors

- **KC-28** – System development and repository setup
- **Jhann Clevill O. Kuan (`jhannclevillkuan`)** – Project documentation and review support
