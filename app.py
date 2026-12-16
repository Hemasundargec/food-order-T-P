import math
import os
import re
import secrets
import sqlite3
from collections import defaultdict
from functools import wraps

from flask import (
    Flask,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from flask_wtf.csrf import CSRFError, CSRFProtect
from werkzeug.security import check_password_hash, generate_password_hash

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DATABASE = os.path.join(BASE_DIR, "users.db")
SECRET_KEY_FILE = os.path.join(BASE_DIR, ".secret_key")

ALLOWED_ORDER_STATUSES = (
    "Pending",
    "Confirmed",
    "Preparing",
    "Out for Delivery",
    "Delivered",
    "Cancelled",
)

EMAIL_REGEX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
PHONE_REGEX = re.compile(r"^[0-9+\-\s()]{7,20}$")


def get_or_create_secret_key():
    """Return SECRET_KEY from environment or persist a secure random key locally."""
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key

    try:
        if os.path.exists(SECRET_KEY_FILE):
            with open(SECRET_KEY_FILE, "r", encoding="utf-8") as fh:
                stored = fh.read().strip()
                if stored:
                    return stored
        new_key = secrets.token_hex(32)
        with open(SECRET_KEY_FILE, "w", encoding="utf-8") as fh:
            fh.write(new_key)
        return new_key
    except OSError:
        return secrets.token_hex(32)


app = Flask(__name__)
app.config["SECRET_KEY"] = get_or_create_secret_key()
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

csrf = CSRFProtect(app)


# ---------------------------------------------------------------------------
# Database Helpers
# ---------------------------------------------------------------------------

def get_db():
    """Get a per-request SQLite connection with Row factory and foreign keys."""
    if "db" not in g:
        conn = sqlite3.connect(DATABASE)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        g.db = conn
    return g.db


@app.teardown_appcontext
def close_db(exception=None):
    """Close the SQLite connection at the end of each request."""
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    """Create all required tables automatically and seed starter data if empty."""
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    cursor = conn.cursor()

    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL,
            email TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'customer' CHECK(role IN ('customer', 'admin')),
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """
    )

    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS restaurants (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            cuisine TEXT NOT NULL DEFAULT 'Multi-Cuisine',
            description TEXT NOT NULL DEFAULT '',
            address TEXT NOT NULL DEFAULT '',
            image_url TEXT NOT NULL DEFAULT '/static/images/restaurant-1.svg',
            is_active INTEGER NOT NULL DEFAULT 1,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """
    )

    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS food_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            restaurant_id INTEGER NOT NULL,
            name TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            price REAL NOT NULL CHECK(price >= 0),
            image_url TEXT NOT NULL DEFAULT '/static/images/default-food.svg',
            is_available INTEGER NOT NULL DEFAULT 1,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (restaurant_id) REFERENCES restaurants(id) ON DELETE CASCADE
        )
        """
    )

    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS cart (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            food_item_id INTEGER NOT NULL,
            quantity INTEGER NOT NULL CHECK(quantity > 0),
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(user_id, food_item_id),
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
            FOREIGN KEY (food_item_id) REFERENCES food_items(id) ON DELETE CASCADE
        )
        """
    )

    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            restaurant_id INTEGER,
            restaurant_name TEXT NOT NULL,
            total_amount REAL NOT NULL CHECK(total_amount >= 0),
            delivery_address TEXT NOT NULL,
            phone_number TEXT NOT NULL,
            payment_method TEXT NOT NULL DEFAULT 'Cash on Delivery',
            status TEXT NOT NULL DEFAULT 'Pending' CHECK(
                status IN ('Pending', 'Confirmed', 'Preparing', 'Out for Delivery', 'Delivered', 'Cancelled')
            ),
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
            FOREIGN KEY (restaurant_id) REFERENCES restaurants(id) ON DELETE SET NULL
        )
        """
    )

    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS order_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_id INTEGER NOT NULL,
            food_item_id INTEGER,
            item_name TEXT NOT NULL,
            quantity INTEGER NOT NULL CHECK(quantity > 0),
            unit_price REAL NOT NULL CHECK(unit_price >= 0),
            subtotal REAL NOT NULL CHECK(subtotal >= 0),
            FOREIGN KEY (order_id) REFERENCES orders(id) ON DELETE CASCADE,
            FOREIGN KEY (food_item_id) REFERENCES food_items(id) ON DELETE SET NULL
        )
        """
    )

    # Ensure a default admin account exists for first-time setup
    admin_exists = cursor.execute(
        "SELECT id FROM users WHERE role = 'admin' LIMIT 1"
    ).fetchone()
    if not admin_exists:
        cursor.execute(
            """
            INSERT INTO users (username, email, password_hash, role)
            VALUES (?, ?, ?, ?)
            """,
            (
                "Admin",
                "admin@foodexpress.com",
                generate_password_hash("Admin@123"),
                "admin",
            ),
        )

    # Seed sample restaurants and menu items when the database is brand new
    restaurant_count = cursor.execute(
        "SELECT COUNT(*) AS cnt FROM restaurants"
    ).fetchone()["cnt"]
    if restaurant_count == 0:
        sample_restaurants = [
            (
                "Spice Garden Bistro",
                "Indian & Fusion",
                "Aromatic biryanis, slow-cooked curries, and sizzling street-style starters.",
                "42 Market Street, Downtown",
                "/static/images/restaurant-1.svg",
                1,
            ),
            (
                "Napoli Pizza House",
                "Italian",
                "Wood-fired artisan pizzas, creamy pastas, and fresh basil sauces.",
                "18 Oak Avenue, Midtown",
                "/static/images/restaurant-2.svg",
                1,
            ),
            (
                "Urban Grill & Bowls",
                "American & Healthy",
                "Juicy smashed burgers, crispy tacos, and vibrant protein bowls.",
                "95 Riverfront Blvd, West End",
                "/static/images/restaurant-3.svg",
                1,
            ),
        ]
        cursor.executemany(
            """
            INSERT INTO restaurants (name, cuisine, description, address, image_url, is_active)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            sample_restaurants,
        )

        rows = cursor.execute("SELECT id, name FROM restaurants").fetchall()
        rest_ids = {row["name"]: row["id"] for row in rows}

        sample_foods = [
            (
                rest_ids["Spice Garden Bistro"],
                "Hyderabadi Chicken Biryani",
                "Fragrant basmati rice layered with spiced chicken, saffron, and caramelized onions.",
                14.99,
                "/static/images/biryani.svg",
                1,
            ),
            (
                rest_ids["Spice Garden Bistro"],
                "Paneer Tikka Bowl",
                "Char-grilled cottage cheese cubes served over herb rice with mint chutney.",
                12.50,
                "/static/images/salad.svg",
                1,
            ),
            (
                rest_ids["Spice Garden Bistro"],
                "Crispy Masala Tacos",
                "Two toasted tacos stuffed with spiced veggies, slaw, and tangy yogurt sauce.",
                9.99,
                "/static/images/tacos.svg",
                1,
            ),
            (
                rest_ids["Napoli Pizza House"],
                "Classic Pepperoni Pizza",
                "12-inch stone-baked crust topped with mozzarella, marinara, and crispy pepperoni.",
                15.99,
                "/static/images/pizza.svg",
                1,
            ),
            (
                rest_ids["Napoli Pizza House"],
                "Creamy Tomato Basil Pasta",
                "Al dente penne tossed in velvety roasted tomato sauce and fresh parmesan.",
                13.49,
                "/static/images/pasta.svg",
                1,
            ),
            (
                rest_ids["Napoli Pizza House"],
                "Margherita Pizza",
                "Fresh mozzarella, San Marzano tomato sauce, and sweet garden basil.",
                12.99,
                "/static/images/pizza.svg",
                1,
            ),
            (
                rest_ids["Urban Grill & Bowls"],
                "Double Smash Cheeseburger",
                "Two seared patties with cheddar, crisp lettuce, pickles, and house burger sauce.",
                11.99,
                "/static/images/burger.svg",
                1,
            ),
            (
                rest_ids["Urban Grill & Bowls"],
                "Avocado Quinoa Power Bowl",
                "Roasted sweet potatoes, avocado, chickpeas, greens, and lemon tahini dressing.",
                11.49,
                "/static/images/salad.svg",
                1,
            ),
            (
                rest_ids["Urban Grill & Bowls"],
                "Chipotle Chicken Tacos",
                "Grilled chipotle chicken with charred corn salsa and lime crema.",
                10.49,
                "/static/images/tacos.svg",
                1,
            ),
        ]
        cursor.executemany(
            """
            INSERT INTO food_items (restaurant_id, name, description, price, image_url, is_available)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            sample_foods,
        )

    conn.commit()
    conn.close()


# ---------------------------------------------------------------------------
# Auth & Utility Helpers
# ---------------------------------------------------------------------------

def sanitize_image_url(url, fallback):
    """Allow only safe local static paths or http(s) URLs."""
    cleaned = (url or "").strip()
    if not cleaned:
        return fallback
    if cleaned.startswith("/static/") or cleaned.startswith("http://") or cleaned.startswith("https://"):
        return cleaned
    return fallback


def is_safe_next_url(target):
    """Allow relative redirects only to prevent open-redirect vulnerabilities."""
    return bool(target and target.startswith("/") and not target.startswith("//"))


def wants_json():
    """Return True when the client expects a JSON response (AJAX fetch)."""
    return (
        request.headers.get("X-Requested-With") == "XMLHttpRequest"
        or request.accept_mimetypes.best == "application/json"
    )


def get_cart_summary(db, user_id):
    """Return cart line items, total item count, and backend-calculated grand total."""
    rows = db.execute(
        """
        SELECT
            c.id AS cart_id,
            c.quantity,
            f.id AS food_item_id,
            f.name AS food_name,
            f.description AS food_description,
            f.price,
            f.image_url,
            f.is_available,
            r.id AS restaurant_id,
            r.name AS restaurant_name,
            r.is_active AS restaurant_active
        FROM cart c
        JOIN food_items f ON c.food_item_id = f.id
        JOIN restaurants r ON f.restaurant_id = r.id
        WHERE c.user_id = ?
        ORDER BY r.name ASC, f.name ASC
        """,
        (user_id,),
    ).fetchall()

    items = []
    total_amount = 0.0
    total_count = 0
    for row in rows:
        item_dict = dict(row)
        unit_price = round(float(row["price"]), 2)
        subtotal = round(unit_price * row["quantity"], 2)
        item_dict["unit_price"] = unit_price
        item_dict["subtotal"] = subtotal
        items.append(item_dict)
        total_amount = round(total_amount + subtotal, 2)
        total_count += row["quantity"]

    return items, total_count, total_amount


def login_required(view):
    """Restrict access to authenticated users."""
    @wraps(view)
    def wrapped(*args, **kwargs):
        if "user_id" not in session:
            flash("Please log in to access this page.", "error")
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapped


def customer_required(view):
    """Restrict access to authenticated customer accounts."""
    @wraps(view)
    def wrapped(*args, **kwargs):
        if "user_id" not in session:
            flash("Please log in to access this page.", "error")
            return redirect(url_for("login"))
        if session.get("role") != "customer":
            flash("Customer access only. Redirected to the Admin Panel.", "error")
            return redirect(url_for("admin_dashboard"))
        return view(*args, **kwargs)
    return wrapped


def admin_required(view):
    """Restrict access to authenticated admin accounts."""
    @wraps(view)
    def wrapped(*args, **kwargs):
        if "user_id" not in session:
            flash("Please log in as an admin to continue.", "error")
            return redirect(url_for("login"))
        if session.get("role") != "admin":
            flash("Access denied. Admin privileges are required.", "error")
            return redirect(url_for("dashboard"))
        return view(*args, **kwargs)
    return wrapped


@app.context_processor
def inject_globals():
    """Provide current user info, cart badge count, and order statuses to templates."""
    cart_count = 0
    if session.get("user_id") and session.get("role") == "customer":
        db = get_db()
        row = db.execute(
            "SELECT COALESCE(SUM(quantity), 0) AS total FROM cart WHERE user_id = ?",
            (session["user_id"],),
        ).fetchone()
        cart_count = row["total"] if row else 0

    return {
        "current_user": {
            "id": session.get("user_id"),
            "username": session.get("username"),
            "email": session.get("email"),
            "role": session.get("role"),
        },
        "cart_count": cart_count,
        "allowed_statuses": ALLOWED_ORDER_STATUSES,
    }


@app.errorhandler(CSRFError)
def handle_csrf_error(error):
    """Handle invalid or missing CSRF tokens gracefully."""
    if wants_json():
        return jsonify({"success": False, "message": "Session expired or invalid CSRF token."}), 400
    flash("Security token expired or invalid. Please try submitting the form again.", "error")
    return redirect(request.referrer or url_for("login"))


# ---------------------------------------------------------------------------
# Authentication Routes
# ---------------------------------------------------------------------------

@app.route("/")
def index():
    """Route visitors to their dashboard or the login page."""
    if "user_id" in session:
        if session.get("role") == "admin":
            return redirect(url_for("admin_dashboard"))
        return redirect(url_for("dashboard"))
    return redirect(url_for("login"))


@app.route("/register", methods=["GET", "POST"])
def register():
    """Register a new customer account with validation and password hashing."""
    if "user_id" in session:
        return redirect(url_for("dashboard"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        errors = []
        if len(username) < 2 or len(username) > 50:
            errors.append("Username must be between 2 and 50 characters.")
        if not EMAIL_REGEX.match(email):
            errors.append("Please enter a valid email address.")
        if len(password) < 6:
            errors.append("Password must be at least 6 characters long.")
        if password != confirm_password:
            errors.append("Password and Confirm Password do not match.")

        if errors:
            for err in errors:
                flash(err, "error")
            return render_template("register.html", username=username, email=email)

        db = get_db()
        existing_user = db.execute(
            "SELECT id FROM users WHERE LOWER(email) = ?",
            (email,),
        ).fetchone()
        if existing_user:
            flash("An account with that email already exists. Please log in.", "error")
            return render_template("register.html", username=username, email=email)

        password_hash = generate_password_hash(password)
        db.execute(
            """
            INSERT INTO users (username, email, password_hash, role)
            VALUES (?, ?, ?, 'customer')
            """,
            (username, email, password_hash),
        )
        db.commit()

        flash("Registration successful! You can now log in.", "success")
        return redirect(url_for("login"))

    return render_template("register.html", username="", email="")


@app.route("/login", methods=["GET", "POST"])
def login():
    """Authenticate an existing customer or admin using email and password."""
    if "user_id" in session:
        if session.get("role") == "admin":
            return redirect(url_for("admin_dashboard"))
        return redirect(url_for("dashboard"))

    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        if not email or not password:
            flash("Please enter both email and password.", "error")
            return render_template("login.html", email=email)

        db = get_db()
        user = db.execute(
            "SELECT id, username, email, password_hash, role FROM users WHERE LOWER(email) = ?",
            (email,),
        ).fetchone()

        if user is None or not check_password_hash(user["password_hash"], password):
            flash("Invalid email or password.", "error")
            return render_template("login.html", email=email)

        session.clear()
        session["user_id"] = user["id"]
        session["username"] = user["username"]
        session["email"] = user["email"]
        session["role"] = user["role"]

        flash(f"Welcome back, {user['username']}!", "success")
        if user["role"] == "admin":
            return redirect(url_for("admin_dashboard"))
        return redirect(url_for("dashboard"))

    return render_template("login.html", email="")


@app.route("/logout", methods=["GET", "POST"])
def logout():
    """Log out the current user and clear session data."""
    if "user_id" in session:
        session.clear()
        flash("You have been logged out successfully.", "success")
    return redirect(url_for("login"))


@app.route("/dashboard")
@login_required
def dashboard():
    """Display personalized dashboard for the logged-in user."""
    db = get_db()
    user_id = session["user_id"]
    role = session.get("role", "customer")

    if role == "admin":
        stats = {
            "restaurants": db.execute("SELECT COUNT(*) FROM restaurants").fetchone()[0],
            "food_items": db.execute("SELECT COUNT(*) FROM food_items").fetchone()[0],
            "orders": db.execute("SELECT COUNT(*) FROM orders").fetchone()[0],
            "pending_orders": db.execute(
                "SELECT COUNT(*) FROM orders WHERE status = 'Pending'"
            ).fetchone()[0],
        }
        return render_template("dashboard.html", stats=stats, recent_orders=[], restaurants=[])

    restaurants = db.execute(
        """
        SELECT r.*, COUNT(f.id) AS item_count
        FROM restaurants r
        LEFT JOIN food_items f ON r.id = f.restaurant_id AND f.is_available = 1
        WHERE r.is_active = 1
        GROUP BY r.id
        ORDER BY r.name ASC
        LIMIT 3
        """
    ).fetchall()

    recent_orders = db.execute(
        """
        SELECT id, restaurant_name, total_amount, status, created_at
        FROM orders
        WHERE user_id = ?
        ORDER BY created_at DESC, id DESC
        LIMIT 5
        """,
        (user_id,),
    ).fetchall()

    order_count = db.execute(
        "SELECT COUNT(*) FROM orders WHERE user_id = ?",
        (user_id,),
    ).fetchone()[0]
    restaurant_count = db.execute(
        "SELECT COUNT(*) FROM restaurants WHERE is_active = 1"
    ).fetchone()[0]

    stats = {
        "restaurants": restaurant_count,
        "orders": order_count,
    }
    return render_template(
        "dashboard.html",
        stats=stats,
        recent_orders=recent_orders,
        restaurants=restaurants,
    )


# ---------------------------------------------------------------------------
# Customer Food Delivery Routes
# ---------------------------------------------------------------------------

@app.route("/restaurants")
@login_required
def restaurants():
    """List active restaurants and search restaurants or food items."""
    query = request.args.get("q", "").strip()
    db = get_db()

    if query:
        like_term = f"%{query}%"
        restaurant_list = db.execute(
            """
            SELECT r.*, COUNT(f.id) AS item_count
            FROM restaurants r
            LEFT JOIN food_items f ON r.id = f.restaurant_id AND f.is_available = 1
            WHERE r.is_active = 1
              AND (r.name LIKE ? OR r.cuisine LIKE ? OR r.description LIKE ?)
            GROUP BY r.id
            ORDER BY r.name ASC
            """,
            (like_term, like_term, like_term),
        ).fetchall()

        matching_foods = db.execute(
            """
            SELECT f.*, r.name AS restaurant_name
            FROM food_items f
            JOIN restaurants r ON f.restaurant_id = r.id
            WHERE r.is_active = 1
              AND f.is_available = 1
              AND (f.name LIKE ? OR f.description LIKE ? OR r.name LIKE ?)
            ORDER BY f.name ASC
            """,
            (like_term, like_term, like_term),
        ).fetchall()
    else:
        restaurant_list = db.execute(
            """
            SELECT r.*, COUNT(f.id) AS item_count
            FROM restaurants r
            LEFT JOIN food_items f ON r.id = f.restaurant_id AND f.is_available = 1
            WHERE r.is_active = 1
            GROUP BY r.id
            ORDER BY r.name ASC
            """
        ).fetchall()
        matching_foods = []

    return render_template(
        "restaurants.html",
        restaurants=restaurant_list,
        matching_foods=matching_foods,
        search_query=query,
    )


@app.route("/restaurant/<int:restaurant_id>")
@login_required
def restaurant_menu(restaurant_id):
    """Display a restaurant's menu with optional item search."""
    db = get_db()
    restaurant = db.execute(
        "SELECT * FROM restaurants WHERE id = ? AND is_active = 1",
        (restaurant_id,),
    ).fetchone()
    if not restaurant:
        flash("Restaurant not found or currently unavailable.", "error")
        return redirect(url_for("restaurants"))

    query = request.args.get("q", "").strip()
    if query:
        like_term = f"%{query}%"
        food_items = db.execute(
            """
            SELECT * FROM food_items
            WHERE restaurant_id = ? AND (name LIKE ? OR description LIKE ?)
            ORDER BY is_available DESC, name ASC
            """,
            (restaurant_id, like_term, like_term),
        ).fetchall()
    else:
        food_items = db.execute(
            """
            SELECT * FROM food_items
            WHERE restaurant_id = ?
            ORDER BY is_available DESC, name ASC
            """,
            (restaurant_id,),
        ).fetchall()

    return render_template(
        "menu.html",
        restaurant=restaurant,
        food_items=food_items,
        search_query=query,
    )


@app.route("/cart/add", methods=["POST"])
@customer_required
def add_to_cart():
    """Add an available food item to the authenticated customer's cart."""
    food_item_id = request.form.get("food_item_id", type=int)
    quantity = request.form.get("quantity", default=1, type=int)
    next_url = request.form.get("next", "")

    if not food_item_id or not quantity or quantity < 1 or quantity > 50:
        msg = "Invalid item or quantity (choose between 1 and 50)."
        if wants_json():
            return jsonify({"success": False, "message": msg}), 400
        flash(msg, "error")
        return redirect(next_url if is_safe_next_url(next_url) else url_for("restaurants"))

    db = get_db()
    food = db.execute(
        """
        SELECT f.id, f.name, f.is_available, r.id AS restaurant_id, r.is_active
        FROM food_items f
        JOIN restaurants r ON f.restaurant_id = r.id
        WHERE f.id = ?
        """,
        (food_item_id,),
    ).fetchone()

    if not food or not food["is_available"] or not food["is_active"]:
        msg = "This food item is currently unavailable."
        if wants_json():
            return jsonify({"success": False, "message": msg}), 404
        flash(msg, "error")
        return redirect(next_url if is_safe_next_url(next_url) else url_for("restaurants"))

    user_id = session["user_id"]
    existing = db.execute(
        "SELECT id, quantity FROM cart WHERE user_id = ? AND food_item_id = ?",
        (user_id, food_item_id),
    ).fetchone()

    if existing:
        new_qty = min(existing["quantity"] + quantity, 50)
        db.execute(
            "UPDATE cart SET quantity = ? WHERE id = ?",
            (new_qty, existing["id"]),
        )
    else:
        db.execute(
            "INSERT INTO cart (user_id, food_item_id, quantity) VALUES (?, ?, ?)",
            (user_id, food_item_id, quantity),
        )
    db.commit()

    _, total_count, _ = get_cart_summary(db, user_id)
    msg = f"Added {food['name']} to your cart."
    if wants_json():
        return jsonify({"success": True, "message": msg, "cart_count": total_count})

    flash(msg, "success")
    return redirect(
        next_url
        if is_safe_next_url(next_url)
        else url_for("restaurant_menu", restaurant_id=food["restaurant_id"])
    )


@app.route("/cart")
@customer_required
def view_cart():
    """Display the customer's cart, calculated totals, and COD checkout form."""
    db = get_db()
    items, total_count, total_amount = get_cart_summary(db, session["user_id"])
    return render_template(
        "cart.html",
        cart_items=items,
        total_count=total_count,
        total_amount=total_amount,
    )


@app.route("/cart/update/<int:cart_id>", methods=["POST"])
@customer_required
def update_cart_item(cart_id):
    """Update quantity of a cart line item or remove it if quantity <= 0."""
    quantity = request.form.get("quantity", type=int)
    if quantity is None:
        if wants_json():
            return jsonify({"success": False, "message": "Quantity is required."}), 400
        flash("Please provide a valid quantity.", "error")
        return redirect(url_for("view_cart"))

    db = get_db()
    user_id = session["user_id"]
    cart_row = db.execute(
        "SELECT id FROM cart WHERE id = ? AND user_id = ?",
        (cart_id, user_id),
    ).fetchone()

    if not cart_row:
        if wants_json():
            return jsonify({"success": False, "message": "Cart item not found."}), 404
        flash("Cart item not found.", "error")
        return redirect(url_for("view_cart"))

    removed = False
    if quantity <= 0:
        db.execute("DELETE FROM cart WHERE id = ? AND user_id = ?", (cart_id, user_id))
        removed = True
        msg = "Item removed from cart."
    elif quantity > 50:
        if wants_json():
            return jsonify({"success": False, "message": "Maximum quantity per item is 50."}), 400
        flash("Maximum quantity per item is 50.", "error")
        return redirect(url_for("view_cart"))
    else:
        db.execute(
            "UPDATE cart SET quantity = ? WHERE id = ? AND user_id = ?",
            (quantity, cart_id, user_id),
        )
        msg = "Cart updated."

    db.commit()
    items, total_count, total_amount = get_cart_summary(db, user_id)
    item_subtotal = 0.0
    for item in items:
        if item["cart_id"] == cart_id:
            item_subtotal = item["subtotal"]
            break

    if wants_json():
        return jsonify(
            {
                "success": True,
                "message": msg,
                "removed": removed,
                "item_subtotal": item_subtotal,
                "total_count": total_count,
                "total_amount": total_amount,
            }
        )

    flash(msg, "success")
    return redirect(url_for("view_cart"))


@app.route("/cart/remove/<int:cart_id>", methods=["POST"])
@customer_required
def remove_cart_item(cart_id):
    """Remove an item from the customer's cart."""
    db = get_db()
    user_id = session["user_id"]
    deleted = db.execute(
        "DELETE FROM cart WHERE id = ? AND user_id = ?",
        (cart_id, user_id),
    )
    db.commit()

    if deleted.rowcount == 0:
        if wants_json():
            return jsonify({"success": False, "message": "Cart item not found."}), 404
        flash("Cart item not found.", "error")
        return redirect(url_for("view_cart"))

    _, total_count, total_amount = get_cart_summary(db, user_id)
    if wants_json():
        return jsonify(
            {
                "success": True,
                "message": "Item removed from cart.",
                "total_count": total_count,
                "total_amount": total_amount,
            }
        )

    flash("Item removed from your cart.", "success")
    return redirect(url_for("view_cart"))


@app.route("/checkout", methods=["POST"])
@customer_required
def checkout():
    """Validate delivery details, verify prices on backend, and place COD order(s)."""
    delivery_address = request.form.get("delivery_address", "").strip()
    phone_number = request.form.get("phone_number", "").strip()

    errors = []
    if len(delivery_address) < 5 or len(delivery_address) > 300:
        errors.append("Please enter a complete delivery address (at least 5 characters).")
    if not PHONE_REGEX.match(phone_number):
        errors.append("Please enter a valid phone number (7-20 digits/symbols).")

    db = get_db()
    user_id = session["user_id"]
    cart_items, _, _ = get_cart_summary(db, user_id)

    if not cart_items:
        flash("Your cart is empty. Add food items before placing an order.", "error")
        return redirect(url_for("restaurants"))

    if errors:
        for err in errors:
            flash(err, "error")
        return render_template(
            "cart.html",
            cart_items=cart_items,
            total_count=sum(i["quantity"] for i in cart_items),
            total_amount=round(sum(i["subtotal"] for i in cart_items), 2),
            delivery_address=delivery_address,
            phone_number=phone_number,
        )

    # Verify availability and group items by restaurant inside one transaction
    grouped_by_restaurant = defaultdict(list)
    for item in cart_items:
        if not item["is_available"] or not item["restaurant_active"]:
            flash(
                f"'{item['food_name']}' is no longer available. Please remove it from your cart.",
                "error",
            )
            return redirect(url_for("view_cart"))
        grouped_by_restaurant[item["restaurant_id"]].append(item)

    try:
        cursor = db.cursor()
        created_order_ids = []
        for restaurant_id, items in grouped_by_restaurant.items():
            restaurant_name = items[0]["restaurant_name"]
            # Re-calculate order total strictly on backend using current food_items prices
            order_total = 0.0
            verified_lines = []
            for item in items:
                fresh = cursor.execute(
                    "SELECT price, name, is_available FROM food_items WHERE id = ?",
                    (item["food_item_id"],),
                ).fetchone()
                if not fresh or not fresh["is_available"]:
                    raise ValueError(f"Item '{item['food_name']}' became unavailable.")
                unit_price = round(float(fresh["price"]), 2)
                qty = int(item["quantity"])
                subtotal = round(unit_price * qty, 2)
                order_total = round(order_total + subtotal, 2)
                verified_lines.append(
                    (item["food_item_id"], fresh["name"], qty, unit_price, subtotal)
                )

            cursor.execute(
                """
                INSERT INTO orders (
                    user_id, restaurant_id, restaurant_name, total_amount,
                    delivery_address, phone_number, payment_method, status
                )
                VALUES (?, ?, ?, ?, ?, ?, 'Cash on Delivery', 'Pending')
                """,
                (
                    user_id,
                    restaurant_id,
                    restaurant_name,
                    order_total,
                    delivery_address,
                    phone_number,
                ),
            )
            order_id = cursor.lastrowid
            created_order_ids.append(order_id)

            for food_id, item_name, qty, unit_price, subtotal in verified_lines:
                cursor.execute(
                    """
                    INSERT INTO order_items (
                        order_id, food_item_id, item_name, quantity, unit_price, subtotal
                    )
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (order_id, food_id, item_name, qty, unit_price, subtotal),
                )

        cursor.execute("DELETE FROM cart WHERE user_id = ?", (user_id,))
        db.commit()
    except (sqlite3.Error, ValueError) as exc:
        db.rollback()
        flash(f"Could not place order: {exc}", "error")
        return redirect(url_for("view_cart"))

    order_nums = ", ".join(f"#{oid}" for oid in created_order_ids)
    flash(f"Order {order_nums} placed successfully with Cash on Delivery!", "success")
    return redirect(url_for("customer_orders"))


@app.route("/orders")
@customer_required
def customer_orders():
    """Display the logged-in customer's order history and live statuses."""
    db = get_db()
    user_id = session["user_id"]
    orders_rows = db.execute(
        """
        SELECT * FROM orders
        WHERE user_id = ?
        ORDER BY created_at DESC, id DESC
        """,
        (user_id,),
    ).fetchall()

    orders_with_items = []
    for order in orders_rows:
        items = db.execute(
            "SELECT * FROM order_items WHERE order_id = ? ORDER BY id ASC",
            (order["id"],),
        ).fetchall()
        order_dict = dict(order)
        order_dict["items"] = items
        orders_with_items.append(order_dict)

    return render_template("orders.html", orders=orders_with_items)


# ---------------------------------------------------------------------------
# Admin Module Routes
# ---------------------------------------------------------------------------

@app.route("/admin")
@admin_required
def admin_dashboard():
    """Admin control panel for managing restaurants, food items, and orders."""
    db = get_db()
    restaurants_list = db.execute(
        """
        SELECT r.*, COUNT(f.id) AS food_count
        FROM restaurants r
        LEFT JOIN food_items f ON r.id = f.restaurant_id
        GROUP BY r.id
        ORDER BY r.created_at DESC, r.id DESC
        """
    ).fetchall()

    food_items_list = db.execute(
        """
        SELECT f.*, r.name AS restaurant_name
        FROM food_items f
        JOIN restaurants r ON f.restaurant_id = r.id
        ORDER BY r.name ASC, f.name ASC
        """
    ).fetchall()

    order_rows = db.execute(
        """
        SELECT o.*, u.username AS customer_name, u.email AS customer_email
        FROM orders o
        JOIN users u ON o.user_id = u.id
        ORDER BY o.created_at DESC, o.id DESC
        """
    ).fetchall()

    orders_list = []
    for order in order_rows:
        items = db.execute(
            "SELECT * FROM order_items WHERE order_id = ? ORDER BY id ASC",
            (order["id"],),
        ).fetchall()
        order_dict = dict(order)
        order_dict["items"] = items
        orders_list.append(order_dict)

    stats = {
        "restaurants": len(restaurants_list),
        "food_items": len(food_items_list),
        "orders": len(orders_list),
        "pending_orders": sum(1 for o in orders_list if o["status"] == "Pending"),
        "revenue": round(
            sum(o["total_amount"] for o in orders_list if o["status"] != "Cancelled"),
            2,
        ),
    }

    return render_template(
        "admin_dashboard.html",
        stats=stats,
        restaurants=restaurants_list,
        food_items=food_items_list,
        orders=orders_list,
    )


@app.route("/admin/restaurant/add", methods=["GET", "POST"])
@admin_required
def admin_add_restaurant():
    """Add a new restaurant."""
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        cuisine = request.form.get("cuisine", "").strip() or "Multi-Cuisine"
        description = request.form.get("description", "").strip()
        address = request.form.get("address", "").strip()
        image_url = sanitize_image_url(
            request.form.get("image_url", ""),
            "/static/images/restaurant-1.svg",
        )
        is_active = 1 if request.form.get("is_active") == "on" else 0

        if len(name) < 2 or len(address) < 3:
            flash("Restaurant name (min 2 chars) and address (min 3 chars) are required.", "error")
            return render_template(
                "admin_restaurant_form.html",
                mode="add",
                restaurant={
                    "name": name,
                    "cuisine": cuisine,
                    "description": description,
                    "address": address,
                    "image_url": image_url,
                    "is_active": is_active,
                },
            )

        db = get_db()
        db.execute(
            """
            INSERT INTO restaurants (name, cuisine, description, address, image_url, is_active)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (name, cuisine, description, address, image_url, is_active),
        )
        db.commit()
        flash(f"Restaurant '{name}' added successfully.", "success")
        return redirect(url_for("admin_dashboard"))

    return render_template(
        "admin_restaurant_form.html",
        mode="add",
        restaurant={
            "name": "",
            "cuisine": "",
            "description": "",
            "address": "",
            "image_url": "/static/images/restaurant-1.svg",
            "is_active": 1,
        },
    )


@app.route("/admin/restaurant/edit/<int:restaurant_id>", methods=["GET", "POST"])
@admin_required
def admin_edit_restaurant(restaurant_id):
    """Edit an existing restaurant."""
    db = get_db()
    restaurant = db.execute(
        "SELECT * FROM restaurants WHERE id = ?",
        (restaurant_id,),
    ).fetchone()
    if not restaurant:
        flash("Restaurant not found.", "error")
        return redirect(url_for("admin_dashboard"))

    if request.method == "POST":
        name = request.form.get("name", "").strip()
        cuisine = request.form.get("cuisine", "").strip() or "Multi-Cuisine"
        description = request.form.get("description", "").strip()
        address = request.form.get("address", "").strip()
        image_url = sanitize_image_url(
            request.form.get("image_url", ""),
            restaurant["image_url"],
        )
        is_active = 1 if request.form.get("is_active") == "on" else 0

        if len(name) < 2 or len(address) < 3:
            flash("Restaurant name (min 2 chars) and address (min 3 chars) are required.", "error")
            return render_template(
                "admin_restaurant_form.html",
                mode="edit",
                restaurant={
                    "id": restaurant_id,
                    "name": name,
                    "cuisine": cuisine,
                    "description": description,
                    "address": address,
                    "image_url": image_url,
                    "is_active": is_active,
                },
            )

        db.execute(
            """
            UPDATE restaurants
            SET name = ?, cuisine = ?, description = ?, address = ?, image_url = ?, is_active = ?
            WHERE id = ?
            """,
            (name, cuisine, description, address, image_url, is_active, restaurant_id),
        )
        db.commit()
        flash(f"Restaurant '{name}' updated successfully.", "success")
        return redirect(url_for("admin_dashboard"))

    return render_template(
        "admin_restaurant_form.html",
        mode="edit",
        restaurant=dict(restaurant),
    )


@app.route("/admin/restaurant/delete/<int:restaurant_id>", methods=["POST"])
@admin_required
def admin_delete_restaurant(restaurant_id):
    """Delete a restaurant and cascade-delete its menu items."""
    db = get_db()
    row = db.execute(
        "SELECT name FROM restaurants WHERE id = ?",
        (restaurant_id,),
    ).fetchone()
    if not row:
        flash("Restaurant not found.", "error")
        return redirect(url_for("admin_dashboard"))

    db.execute("DELETE FROM restaurants WHERE id = ?", (restaurant_id,))
    db.commit()
    flash(f"Restaurant '{row['name']}' deleted.", "success")
    return redirect(url_for("admin_dashboard"))


@app.route("/admin/food/add", methods=["GET", "POST"])
@admin_required
def admin_add_food():
    """Add a new food item to a restaurant menu."""
    db = get_db()
    restaurants_list = db.execute(
        "SELECT id, name FROM restaurants ORDER BY name ASC"
    ).fetchall()
    if not restaurants_list:
        flash("Please add at least one restaurant before adding food items.", "error")
        return redirect(url_for("admin_add_restaurant"))

    if request.method == "POST":
        restaurant_id = request.form.get("restaurant_id", type=int)
        name = request.form.get("name", "").strip()
        description = request.form.get("description", "").strip()
        price_raw = request.form.get("price", "").strip()
        image_url = sanitize_image_url(
            request.form.get("image_url", ""),
            "/static/images/default-food.svg",
        )
        is_available = 1 if request.form.get("is_available") == "on" else 0

        try:
            parsed_price = float(price_raw)
            price = round(parsed_price, 2) if math.isfinite(parsed_price) else -1
        except ValueError:
            price = -1

        rest_exists = db.execute(
            "SELECT id FROM restaurants WHERE id = ?",
            (restaurant_id,),
        ).fetchone()

        if not rest_exists or len(name) < 2 or price < 0:
            flash("Please select a valid restaurant, item name (min 2 chars), and non-negative price.", "error")
            return render_template(
                "admin_food_form.html",
                mode="add",
                restaurants=restaurants_list,
                food={
                    "restaurant_id": restaurant_id,
                    "name": name,
                    "description": description,
                    "price": price_raw,
                    "image_url": image_url,
                    "is_available": is_available,
                },
            )

        db.execute(
            """
            INSERT INTO food_items (restaurant_id, name, description, price, image_url, is_available)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (restaurant_id, name, description, price, image_url, is_available),
        )
        db.commit()
        flash(f"Food item '{name}' added successfully.", "success")
        return redirect(url_for("admin_dashboard"))

    return render_template(
        "admin_food_form.html",
        mode="add",
        restaurants=restaurants_list,
        food={
            "restaurant_id": restaurants_list[0]["id"],
            "name": "",
            "description": "",
            "price": "",
            "image_url": "/static/images/default-food.svg",
            "is_available": 1,
        },
    )


@app.route("/admin/food/edit/<int:food_id>", methods=["GET", "POST"])
@admin_required
def admin_edit_food(food_id):
    """Edit an existing food item's details, price, or availability."""
    db = get_db()
    food = db.execute("SELECT * FROM food_items WHERE id = ?", (food_id,)).fetchone()
    if not food:
        flash("Food item not found.", "error")
        return redirect(url_for("admin_dashboard"))

    restaurants_list = db.execute(
        "SELECT id, name FROM restaurants ORDER BY name ASC"
    ).fetchall()

    if request.method == "POST":
        restaurant_id = request.form.get("restaurant_id", type=int)
        name = request.form.get("name", "").strip()
        description = request.form.get("description", "").strip()
        price_raw = request.form.get("price", "").strip()
        image_url = sanitize_image_url(
            request.form.get("image_url", ""),
            food["image_url"],
        )
        is_available = 1 if request.form.get("is_available") == "on" else 0

        try:
            parsed_price = float(price_raw)
            price = round(parsed_price, 2) if math.isfinite(parsed_price) else -1
        except ValueError:
            price = -1

        rest_exists = db.execute(
            "SELECT id FROM restaurants WHERE id = ?",
            (restaurant_id,),
        ).fetchone()

        if not rest_exists or len(name) < 2 or price < 0:
            flash("Please provide a valid restaurant, name (min 2 chars), and non-negative price.", "error")
            return render_template(
                "admin_food_form.html",
                mode="edit",
                restaurants=restaurants_list,
                food={
                    "id": food_id,
                    "restaurant_id": restaurant_id,
                    "name": name,
                    "description": description,
                    "price": price_raw,
                    "image_url": image_url,
                    "is_available": is_available,
                },
            )

        db.execute(
            """
            UPDATE food_items
            SET restaurant_id = ?, name = ?, description = ?, price = ?, image_url = ?, is_available = ?
            WHERE id = ?
            """,
            (restaurant_id, name, description, price, image_url, is_available, food_id),
        )
        db.commit()
        flash(f"Food item '{name}' updated successfully.", "success")
        return redirect(url_for("admin_dashboard"))

    return render_template(
        "admin_food_form.html",
        mode="edit",
        restaurants=restaurants_list,
        food=dict(food),
    )


@app.route("/admin/food/toggle/<int:food_id>", methods=["POST"])
@admin_required
def admin_toggle_food(food_id):
    """Toggle a food item's availability on/off."""
    db = get_db()
    food = db.execute(
        "SELECT id, name, is_available FROM food_items WHERE id = ?",
        (food_id,),
    ).fetchone()
    if not food:
        flash("Food item not found.", "error")
        return redirect(url_for("admin_dashboard"))

    new_status = 0 if food["is_available"] else 1
    db.execute(
        "UPDATE food_items SET is_available = ? WHERE id = ?",
        (new_status, food_id),
    )
    db.commit()
    state_label = "Available" if new_status else "Unavailable"
    flash(f"'{food['name']}' marked as {state_label}.", "success")
    return redirect(url_for("admin_dashboard"))


@app.route("/admin/food/delete/<int:food_id>", methods=["POST"])
@admin_required
def admin_delete_food(food_id):
    """Delete a food item."""
    db = get_db()
    food = db.execute(
        "SELECT name FROM food_items WHERE id = ?",
        (food_id,),
    ).fetchone()
    if not food:
        flash("Food item not found.", "error")
        return redirect(url_for("admin_dashboard"))

    db.execute("DELETE FROM food_items WHERE id = ?", (food_id,))
    db.commit()
    flash(f"Food item '{food['name']}' deleted.", "success")
    return redirect(url_for("admin_dashboard"))


@app.route("/admin/order/status/<int:order_id>", methods=["POST"])
@admin_required
def admin_update_order_status(order_id):
    """Update the delivery status of a customer order."""
    new_status = request.form.get("status", "").strip()
    if new_status not in ALLOWED_ORDER_STATUSES:
        flash("Invalid order status selected.", "error")
        return redirect(url_for("admin_dashboard"))

    db = get_db()
    updated = db.execute(
        "UPDATE orders SET status = ? WHERE id = ?",
        (new_status, order_id),
    )
    db.commit()

    if updated.rowcount == 0:
        flash("Order not found.", "error")
    else:
        flash(f"Order #{order_id} status updated to '{new_status}'.", "success")
    return redirect(url_for("admin_dashboard"))


# Automatically ensure database and tables exist on import/startup
init_db()

if __name__ == "__main__":
    app.run(debug=True)
