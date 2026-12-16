# FoodExpress — Flask Authentication & Food Delivery Web Application

A beginner-friendly full-stack web application built with **Flask**, **Python**, **SQLite (`sqlite3`)**, **HTML**, **CSS**, and **JavaScript**.

## Project Structure

```text
food_delivery_app/
├── app.py                              # Flask backend, auth, customer & admin routes, SQLite logic
├── requirements.txt                    # Python dependencies
├── README.md                           # Setup and usage instructions
├── users.db                            # Auto-created SQLite database on first run
├── static/
│   ├── style.css                       # Responsive styles
│   ├── script.js                       # Live search, AJAX cart updates, form validation
│   └── images/                         # Built-in SVG restaurant & food images
└── templates/
    ├── base.html                       # Shared layout, navbar, flash messages
    ├── register.html                   # Customer registration page
    ├── login.html                      # Customer & admin login page
    ├── dashboard.html                  # Authenticated user welcome dashboard
    ├── restaurants.html                # Restaurant listing & global search
    ├── menu.html                       # Restaurant menu & add-to-cart
    ├── cart.html                       # Cart management & Cash on Delivery checkout
    ├── orders.html                     # Customer order history & status tracking
    ├── admin_dashboard.html            # Admin panel (orders, restaurants, food items)
    ├── admin_restaurant_form.html      # Add / edit restaurant form
    └── admin_food_form.html            # Add / edit food item form
```

## Installation & Running

1. **Create and activate a virtual environment** (recommended):
   - Windows (PowerShell):
     ```powershell
     python -m venv venv
     .\venv\Scripts\Activate.ps1
     ```
   - macOS / Linux:
     ```bash
     python3 -m venv venv
     source venv/bin/activate
     ```

2. **Install dependencies**:
   ```bash
   pip install -r requirements.txt
   ```

3. **Run the application**:
   ```bash
   python app.py
   ```

4. **Open in your browser**:
   Visit `http://127.0.0.1:5000`

## Default Accounts & Seed Data

- On first startup, `app.py` automatically creates `users.db` and all tables (`users`, `restaurants`, `food_items`, `cart`, `orders`, `order_items`).
- A default admin account is created if none exists:
  - **Email**: `admin@foodexpress.com`
  - **Password**: `Admin@123`
- Three sample restaurants with menu items are automatically seeded when the `restaurants` table is empty.
- Customers can register new accounts at `/register`.
# food-order-T-P
