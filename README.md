# GoAlong 2.0 - Same way, together

Python/FastAPI commute-sharing MVP for office carpools and railway/metro station trips. Includes Accessible Rides, GPS & navigation, accounts, recurring rides, group chat, fare splitting, safety tools and an admin dashboard. GoAlong matches passengers; it does not dispatch vehicles or collect fares.

## 1. Run locally on Windows

Install Python 3.12 and Git on your personal computer. Extract the ZIP and open the `goalong-v2` folder in VS Code (File > Open Folder). Open Terminal > New Terminal and run:

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn app:app --host 127.0.0.1 --port 8000
```

Open http://localhost:8000. Keep the terminal running. Stop with Ctrl+C. You can also double-click `start_windows.bat`. On macOS/Linux use `python3 -m venv .venv`, `.venv/bin/python -m pip install -r requirements.txt`, and `.venv/bin/python -m uvicorn app:app --port 8000`.

Local demo mode automatically creates a real SQLite file `goalong.db`, with sample Mumbai rides. Register a new account or click Try demo (`demo@goalong.example`, `Demo1234!`). Demo admin: `admin@goalong.example`, same password. These demo accounts are NOT created on Render. Do not deploy a demo database. For a local non-demo database set `$env:GOALONG_DEMO='0'` and `$env:GOALONG_DB='goalong-local-real.db'` before starting; use a fresh database. Do not delete a database you want to retain.

## 2. Publish your code to GitHub

1. Sign in to https://github.com using a personal account. Click + > New repository.
2. Name it `goalong`, choose Private initially, and do not initialize it with a README, .gitignore or license. Click Create repository.
3. In VS Code open the extracted project folder, then Terminal > New Terminal. Replace YOUR-USERNAME below with your GitHub username:

```powershell
git init
git add .
git commit -m "Initial GoAlong v2 project"
git branch -M main
git remote add origin https://github.com/YOUR-USERNAME/goalong.git
git push -u origin main
```

If Git asks for your identity, set `git config --global user.name "Your Name"` and `git config --global user.email "your-email@example.com"`, then repeat the commit. Use the browser sign-in prompt or Git Credential Manager; do not use your GitHub password as a Git token. Refresh your repository page to see the files. Open Actions to check the automated SQLite and PostgreSQL tests. The included `.gitignore` excludes local databases, environment files and caches. Never upload passwords or database URLs. For future changes use `git add .`, `git commit -m "Describe change"`, `git push`.

## 3. Deploy the Python website and PostgreSQL database on Render

GitHub stores code; GitHub Pages cannot run this Python backend. The included `render.yaml` is a Blueprint for a Python web service and managed PostgreSQL database. The configured Starter web service and Basic database are paid plans; review current pricing and approve only if acceptable. A hosted public URL is not created by this ZIP.

1. Sign in to https://dashboard.render.com with GitHub. Connect your GitHub account and grant access to your personal `goalong` repository.
2. Choose New > Blueprint (the menu may be named New + > Blueprint). Select the `goalong` repository and main branch. Render reads `render.yaml`.
3. Enter `GOALONG_ADMIN_EMAIL` (your own email) and `GOALONG_ADMIN_PASSWORD` (unique password of at least 12 characters) when prompted. These are server secrets. Do not add them to GitHub.
4. Review the services, plans and estimated costs. Create/apply the Blueprint only after reviewing the charges. Wait for both services to become available and for the web deployment to finish.
5. Open the web service, check Logs and Health, and open its assigned `https://...onrender.com` URL. The health endpoint is `/api/health`. Register a fresh account. The deployed database starts empty; create ride listings from registered accounts.

The Blueprint supplies `DATABASE_URL` from the PostgreSQL service, sets `GOALONG_DEMO=0` and `GOALONG_HTTPS=1`, and runs Uvicorn on Render's port. No manual SQL is needed. The app creates its schema automatically. In Render, web service > Environment shows environment variable names; the database service > Connect/Info shows connection details. Keep them private. For a local PostgreSQL test, set `DATABASE_URL` to your own PostgreSQL connection string, use a new database, and set `GOALONG_DEMO=0`. For local HTTP set `GOALONG_HTTPS=0`.

If you prefer manual setup, create a PostgreSQL database and a Python Web Service from the repo, set Build Command `pip install -r requirements.txt`, Start Command `uvicorn app:app --host 0.0.0.0 --port $PORT`, and set `DATABASE_URL` to the internal database URL, plus the environment variables above. Render UI labels may vary. The Blueprint has not been provisioned in a live account. PostgreSQL integration tests are included in GitHub Actions but have not been executed in the build environment.

## 4. Website navigation

- Home: choose Office commute, Station commute, Accessible rides or GPS & navigation.
- Register: click New here? Create account, enter name/email/password, and register. Sign out from Profile and sign in again to confirm persistence. Passwords are salted PBKDF2 hashes, not plain text. Email ownership is not checked for ordinary accounts; corporate email verification requires SMTP configuration.
- Accessible rides: filter by wheelchair storage, ramp/lift, step-free pickup, boarding assistance or companion seat. Open a group to see its host-declared features and notes. To create a listing, click Create a ride and select the accessibility features you can actually arrange. Do not enter diagnoses or medical records. Confirm actual vehicle, wheelchair dimensions, securement, pickup and assistance with the provider. No accessibility certification or vehicle dispatch is included.
- GPS & navigation: click Use my current location and Allow when the browser prompts. The browser returns device-derived coordinates and estimated accuracy. View on Google Maps or find rides near the closest listed Mumbai pickup within 3 km. Type a destination and choose Navigate with Google Maps. Directions open externally; coordinates are not sent to Google until you open a map/directions link.
- My commutes > select a joined ride > Live location > Start sharing: allow location access. The app sends recent coordinates to the server at most every 10 seconds when the browser reports changes. Only members of that ride can see them; the panel refreshes every 8 seconds. Click Stop sharing to delete the shared location. Sharing works within two hours of departure; keep the page open. Stale locations disappear from display after 10 minutes and are removed on subsequent location reads/writes. Sign out, leaving/cancelling/completing the ride also removes shared location. There is no background tracking when the browser is closed. Test on a real phone using HTTPS; localhost also works on the same device.
- Create a ride: enter pickup, destination, future departure in India time, vehicle, capacity, fare and recurrence. Add women-only/corporate filters if applicable. Recurrence creates occurrences for the next 28 days.
- Find a ride: search by pickup, destination and time; open a listing and Join group. Fare is an estimate, divided among current/expected participants. No money is collected.
- Profile: edit account details, corporate verification, emergency contact and sign out.
- My savings: completed ride estimates and calculator. Messages: group chat. Safety centre: emergency phone links and issue reporting. Admin dashboard: available only to administrator accounts.

## 5. Database and tests

`database.py` selects PostgreSQL if `DATABASE_URL` is present, otherwise SQLite. `app.py` initializes tables for users, sessions, rides, members, messages, notifications, verification codes, reports, ratings, favorites and locations. Existing SQLite schemas are upgraded with new columns, but local SQLite data is not automatically copied to PostgreSQL. For a public deployment, use a new database and real registrations.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -q
```

Four SQLite integration tests cover registration, login, password hashing, accessibility, matching, membership, GPS data access/update/deletion, verification, recurring rides, chat, reports and savings. The browser UI was smoke-tested with a local API test bridge and simulated GPS coordinates because direct browser navigation was blocked in the build environment. Actual phone GPS, Google Maps directions, PostgreSQL and Render deployment require live testing. GitHub Actions is configured to test both databases.

## 6. Before a real public launch

This is a functional MVP, not a production-ready transport service. No real drivers, vehicle accessibility certification, background GPS, payment processing, email delivery, public hosting or traffic-aware matching are included. Location precision depends on device/browser; route matching is based on listed Mumbai points and approximate distances, not live traffic. No automatic emergency dispatch. Corporate verification checks mailbox access, not employment or identity. Configure `GOALONG_CORPORATE_DOMAINS`, `SMTP_HOST`, `SMTP_PORT`, `SMTP_FROM`, `SMTP_USER`, `SMTP_PASSWORD` for corporate verification. Add general email verification, password reset, rate limits, identity/vehicle verification, accessibility checks, abuse prevention, scheduled data deletion, privacy notices, backups, monitoring, security and load tests, and applicable transport/insurance compliance before onboarding the public. Use only test data in the initial pilot. Review hosting costs and avoid committing credentials. Use a personal account and device, not your employer's infrastructure without authorization.
