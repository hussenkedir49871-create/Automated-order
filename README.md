# Automated Order Processing System

A simple Flask + SQLite web application for scheduled recurring orders.

## Demo admin login
- Email: `admin@aops.local`
- Password: `admin123`

The demo password is for classroom/local demonstration only. Change it before any real deployment.

## Run on Windows (VS Code / PowerShell)

1. Extract the ZIP file.
2. Open the extracted `automated_order_processing_system` folder in VS Code.
3. Open Terminal → New Terminal.
4. Create a virtual environment:

   ```powershell
   py -m venv venv
   ```

5. Activate it:

   ```powershell
   .\venv\Scripts\Activate.ps1
   ```

   If PowerShell blocks activation, run:
   ```powershell
   Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
   .\venv\Scripts\Activate.ps1
   ```

6. Install packages:

   ```powershell
   pip install -r requirements.txt
   ```

7. Start the system:

   ```powershell
   python app.py
   ```

8. Open this address in your browser: `http://127.0.0.1:5000`

## How the automation works

1. A customer registers and logs in.
2. The customer creates a recurring schedule (product, quantity, frequency, meal label and time).
3. The request first appears in the Admin dashboard as **Pending**.
4. Admin approves or rejects it. On approval, the initial order is processed and the schedule becomes active.
5. The background scheduler checks every 30 seconds and automatically creates later orders when their scheduled time arrives.
6. Daily schedules repeat each day, weekly schedules repeat on the selected weekday, and monthly schedules repeat on the selected day of the month.
7. Monthly schedules automatically renew until Admin pauses them.

**Important:** Keep the `python app.py` terminal running for automatic order creation. If the app is stopped, scheduled processing pauses; it resumes when the app starts again and checks overdue schedules.

## Notes
- Timezone: Africa/Addis_Ababa.
- Stock is checked before an order is confirmed. If stock is insufficient, the order is recorded as **Out of stock** and inventory is not reduced.
- Each meal can be set up as a separate schedule, e.g. Breakfast at 07:00, Lunch at 12:00, Dinner at 19:00.
- The database file `automated_orders.db` is created automatically on first run.
