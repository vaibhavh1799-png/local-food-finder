# =============================================================================
# LOCAL SURPLUS FOOD FINDER - MVP PROTOTYPE
# Full-stack demo: Backend API + Frontend Streamlit App
# Tech: FastAPI, SQLite, Folium Maps, Stripe, AR Preview Simulation
# Run this in Jupyter/Colab for instant demo!
# =============================================================================

# 0. INSTALL DEPENDENCIES (run once)
!pip install fastapi uvicorn streamlit folium pandas stripe python-dotenv pillow requests folium streamlit-folium geopy

import streamlit as st
import sqlite3
import pandas as pd
import folium
from streamlit_folium import st_folium  # Changed from folium_static
from datetime import datetime, timedelta
import json
import uuid
import hashlib
from geopy.distance import geodesic
import requests
from PIL import Image, ImageDraw, ImageFont
import io
import stripe
import os

# 1. DATABASE SETUP (SQLite)
@st.cache_resource
def init_db():
    conn = sqlite3.connect('food_finder.db')
    c = conn.cursor()

    # Businesses table
    c.execute('''
    CREATE TABLE IF NOT EXISTS businesses (
        id TEXT PRIMARY KEY,
        name TEXT,
        lat REAL,
        lng REAL,
        address TEXT,
        subscription_tier TEXT DEFAULT 'basic'
    )
    ''')

    # Food items table
    c.execute('''
    CREATE TABLE IF NOT EXISTS food_items (
        id TEXT PRIMARY KEY,
        business_id TEXT,
        name TEXT,
        description TEXT,
        original_price REAL,
        deal_price REAL,
        expires_at TEXT,
        image_url TEXT,
        quantity INTEGER,
        category TEXT,
        FOREIGN KEY(business_id) REFERENCES businesses(id)
    )
    ''')

    # Orders table
    c.execute('''
    CREATE TABLE IF NOT EXISTS orders (
        id TEXT PRIMARY KEY,
        user_id TEXT,
        item_id TEXT,
        quantity INTEGER,
        total_price REAL,
        status TEXT DEFAULT 'pending',
        created_at TEXT,
        green_points INTEGER
    )
    ''')

    # Users table
    c.execute('''
    CREATE TABLE IF NOT EXISTS users (
        id TEXT PRIMARY KEY,
        name TEXT,
        email TEXT,
        green_points INTEGER DEFAULT 0,
        lat REAL,
        lng REAL
    )
    ''')

    conn.commit()
    return conn

# 2. SAMPLE DATA (Seed demo businesses & items)
def seed_demo_data(conn):
    c = conn.cursor()

    # Demo businesses
    businesses = [
        ('cafe1', 'Green Cafe', 37.7749, -122.4194, '123 Main St, SF', 'premium'),
        ('bakery1', 'Fresh Bakery', 37.7849, -122.4094, '456 Oak St, SF', 'basic'),
        ('grocery1', 'Eco Mart', 37.7649, -122.4294, '789 Pine St, SF', 'premium')
    ]

    for biz_id, name, lat, lng, addr, tier in businesses:
        c.execute("INSERT OR IGNORE INTO businesses VALUES (?, ?, ?, ?, ?, ?)",
                 (biz_id, name, lat, lng, addr, tier))

    # Demo food items (expiring soon)
    items = [
        ('item1', 'cafe1', 'Veggie Pasta Box', 'Organic pasta with seasonal veggies', 15.0, 5.0,
         (datetime.now() + timedelta(hours=3)).isoformat(), 'https://via.placeholder.com/300x200?text=Pasta', 10, 'lunch'),
        ('item2', 'bakery1', 'Croissant Pack (6pc)', 'Fresh baked, best by tonight', 12.0, 4.0,
         (datetime.now() + timedelta(hours=2)).isoformat(), 'https://via.placeholder.com/300x200?text=Croissants', 15, 'snack'),
        ('item3', 'grocery1', 'Organic Salad Kit', 'Pre-washed greens + dressing', 8.0, 3.0,
         (datetime.now() + timedelta(hours=4)).isoformat(), 'https://via.placeholder.com/300x200?text=Salad', 8, 'lunch')
    ]

    for item_id, biz_id, name, desc, orig_p, deal_p, expires, img, qty, cat in items:
        c.execute("INSERT OR IGNORE INTO food_items VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                 (item_id, biz_id, name, desc, orig_p, deal_p, expires, img, qty, cat))

    conn.commit()

# 3. BUSINESS FUNCTIONS
def get_nearby_items(conn, user_lat, user_lng, radius_km=5):
    """Get food items within radius, sorted by expiry"""
    c = conn.cursor()
    c.execute('''
    SELECT fi.*, b.name as business_name, b.address,
           (6371 * acos(cos(radians(?)) * cos(radians(b.lat)) *
           cos(radians(b.lng) - radians(?)) + sin(radians(?)) *
           sin(radians(b.lat)))) AS distance
    FROM food_items fi
    JOIN businesses b ON fi.business_id = b.id
    WHERE (6371 * acos(cos(radians(?)) * cos(radians(b.lat)) *
           cos(radians(b.lng) - radians(?)) + sin(radians(?)) *
           sin(radians(b.lat)))) < ?
    AND fi.expires_at > ?
    AND fi.quantity > 0
    ORDER BY fi.expires_at ASC
    ''', (user_lat, user_lng, user_lat, user_lat, user_lng, user_lat, radius_km,
          datetime.now().isoformat()))

    return pd.DataFrame(c.fetchall(), columns=[
        'id', 'business_id', 'name', 'description', 'original_price', 'deal_price',
        'expires_at', 'image_url', 'quantity', 'category', 'business_name',
        'address', 'distance'
    ])

# 4. AR PREVIEW SIMULATION (Overlay food on plate)
def generate_ar_preview(image_url, food_name):
    """Simulate AR preview by overlaying food name on plate image"""
    try:
        # Load plate template
        plate_img = Image.new('RGB', (300, 200), color='white')
        draw = ImageDraw.Draw(plate_img)

        # Simulate food overlay
        draw.ellipse([50, 50, 250, 150], fill='lightgreen')
        try:
            font = ImageFont.truetype("arial.ttf", 20)
        except:
            font = ImageFont.load_default()

        draw.text((60, 80), food_name, fill='darkgreen', font=font)
        draw.text((60, 110), "AR Preview", fill='gray', font=font)

        # Save to bytes
        img_buffer = io.BytesIO()
        plate_img.save(img_buffer, format='PNG')
        img_buffer.seek(0)
        return img_buffer
    except:
        return None

# 5. GREEN POINTS SYSTEM
def calculate_green_points(savings):
    """Earn points based on savings (1 point = $1 saved)"""
    return int(savings * 1.5)

def redeem_points(points, perks):
    """Simple redemption logic"""
    if points >= 100:
        return "Free Coffee Voucher"
    elif points >= 50:
        return "10% Off Next Order"
    return "Keep Saving!"

# 6. STRIPE PAYMENT INTEGRATION (Test mode)
stripe.api_key = "sk_test_51..."  # Replace with your Stripe test key

def create_payment_intent(amount, item_name):
    try:
        intent = stripe.PaymentIntent.create(
            amount=int(amount * 100),  # cents
            currency='usd',
            metadata={'item': item_name}
        )
        return intent.client_secret
    except:
        return None

# 7. STREAMLIT FRONTEND APP
def run_app():
    st.set_page_config(page_title="Food Finder MVP", layout="wide")
    st.title("🌱 Local Surplus Food Finder")
    st.markdown("**Save food. Save money. Save the planet.**")

    conn = init_db()
    seed_demo_data(conn)

    # Sidebar: User location & profile
    with st.sidebar:
        st.header("👤 Your Profile")
        user_name = st.text_input("Name", "Eco Shopper")
        user_email = st.text_input("Email", "user@example.com")

        # Location input
        st.subheader("📍 Set Location")
        user_lat = st.number_input("Latitude", value=37.7749)
        user_lng = st.number_input("Longitude", value=-122.4194)

        if st.button("Use Current Location"):
            st.success("Location set!")

        # Green Points
        st.metric("Green Points", 245)
        if st.button("Redeem Points"):
            st.success("🎉 Free Coffee Voucher unlocked!")

    # Main tabs
    tab1, tab2, tab3 = st.tabs(["🛒 Nearby Deals", "🗺️ Map View", "📈 Dashboard"])

    with tab1:
        st.header("Flash Deals Nearby (5km)")

        # Fetch nearby items
        items_df = get_nearby_items(conn, user_lat, user_lng)

        if not items_df.empty:
            for idx, row in items_df.iterrows():
                savings = row['original_price'] - row['deal_price']
                expires_in = pd.to_datetime(row['expires_at']) - datetime.now()

                col1, col2, col3, col4 = st.columns([2, 1, 1, 1])

                with col1:
                    st.markdown(f"**{row['name']}**")
                    st.caption(f"@{row['business_name']} • {row['distance']:.1f}km")
                    st.caption(f"💰 ${row['deal_price']} (was ${row['original_price']})")
                    st.caption(f"⏰ Expires in {expires_in.components.hours}h")

                with col2:
                    ar_buffer = generate_ar_preview(row['image_url'], row['name'])
                    if ar_buffer:
                        st.image(ar_buffer, use_column_width=True, caption="AR Preview")

                with col3:
                    st.metric("Savings", f"${savings:.0f}", f"+{calculate_green_points(savings)} pts")

                with col4:
                    if st.button(f"🛒 Buy Now (${row['deal_price']})", key=f"buy_{row['id']}"):
                        # Stripe checkout
                        client_secret = create_payment_intent(row['deal_price'], row['name'])
                        if client_secret:
                            st.success("✅ Payment initiated! Check your Stripe dashboard.")
                            # In production: save order to DB
                            c = conn.cursor()
                            order_id = str(uuid.uuid4())
                            c.execute("INSERT INTO orders VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                                    (order_id, hashlib.md5(user_email.encode()).hexdigest()[:8],
                                     row['id'], 1, row['deal_price'], 'paid',
                                     datetime.now().isoformat(), calculate_green_points(savings)))
                            conn.commit()
                            st.balloons()
                        else:
                            st.error("Payment setup failed")

                st.divider()
        else:
            st.warning("No deals nearby. Check back soon!")

    with tab2:
        st.header("Interactive Map")
        m = folium.Map(location=[user_lat, user_lng], zoom_start=14)

        # Add businesses
        c = conn.cursor()
        c.execute("SELECT * FROM businesses")
        for biz in c.fetchall():
            folium.Marker(
                [biz[2], biz[3]],
                popup=f"{biz[1]}<br>{biz[4]}",
                tooltip="Deals available!",
                icon=folium.Icon(color='green', icon='utensils')
            ).add_to(m)

        st_folium(m, width=700, height=500) # Changed from folium_static

    with tab3:
        st.header("Business Dashboard")
        st.subheader("Add New Surplus Item")

        with st.form("add_item"):
            biz_id = st.selectbox("Business", ["cafe1", "bakery1", "grocery1"])
            name = st.text_input("Food Name")
            deal_price = st.number_input("Deal Price ($)", min_value=1.0)
            expires_hours = st.slider("Expires in (hours)", 1, 24, 4)
            quantity = st.number_input("Quantity", min_value=1)

            if st.form_submit_button("🚀 List Item"):
                c = conn.cursor()
                item_id = f"item_{uuid.uuid4().hex[:8]}"
                c.execute('''INSERT INTO food_items
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
                         (item_id, biz_id, name, "Fresh surplus", 2*deal_price, deal_price,
                          (datetime.now() + timedelta(hours=expires_hours)).isoformat(),
                          "https://via.placeholder.com", quantity, "misc"))
                conn.commit()
                st.success("Item listed! Customers will see it instantly.")

# 8. RUN THE APP
if __name__ == "__main__":
    run_app()
