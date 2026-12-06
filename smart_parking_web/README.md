# Smart Parking Management System

A Class 12 CBSE Computer Science project using Python Flask, MySQL, HTML, CSS and JavaScript.

## Features
- Customer registration (Bike/Car)
- 20 parking slots and booking
- Automatic time-based parking charges
- Parking receipt
- Weekly/monthly memberships and renewal
- Payment records
- Admin login, booking search and daily revenue report

## Important: GitHub Pages cannot run Python or connect to MySQL
Push this repository to GitHub, then deploy the Flask application on a Python web host (for example, Render) and connect it to a hosted MySQL database. GitHub stores your source code; the Python host runs it.

## Run locally
1. Install Python 3.10+ and MySQL Server.
2. Create a MySQL database named `parkingdb`.
3. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```
4. Set environment variables (or edit the local defaults in `app.py`):
   - `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`
   - `SECRET_KEY`, `ADMIN_USERNAME`, `ADMIN_PASSWORD`
5. Run:
   ```bash
   python app.py
   ```
6. Open http://127.0.0.1:5000

## Deploy
- Push this folder to a GitHub repository.
- Create a Python Web Service on your hosting provider and connect the repository.
- Build command: `pip install -r requirements.txt`
- Start command: `gunicorn app:app`
- Add all variables from `.env.example` in the host's Environment settings.
- Create a MySQL database with your database provider and enter its connection details as environment variables.
- Make sure the database accepts connections from your web host. Do not expose database credentials in GitHub.

## Demo admin credentials
Set `ADMIN_USERNAME` and `ADMIN_PASSWORD` as environment variables. The fallback local defaults are `admin` / `change-me-now`; change them before deployment.

## Notes
- Payments are recorded as simulated Cash/UPI/Card selections. This project does not process real payments.
- The demo admin login uses environment-configured credentials. For a real service, use hashed passwords and stronger authentication.
- The database tables are created automatically on the first request. The MySQL database itself must already exist.
- Membership is linked to the customer's registered vehicle, and active membership makes hourly parking charges zero.
