import asyncio
import json
import logging
import os
from datetime import datetime, timedelta
from pathlib import Path

import aiosqlite
from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.filters import CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
    TelegramObject,
)
from aiogram.dispatcher.middlewares.base import BaseMiddleware
from typing import Any, Callable, Awaitable

# ─────────────────────────── SOZLAMALAR ───────────────────────────

BOT_TOKEN = os.environ.get("BOT_TOKEN", "8642476255:AAHBltslWdjCzlo__LX-zMJdgaBWwkjgX_4")
ADMIN_ID = 8415817722
ADMIN_BALANCE = 7_000_000_000

COIN_PACKAGES = [(500, 10000), (1000, 20000), (2000, 30000), (5000, 50000)]
AD_ORDER_COST = 150
AD_ORDER_TARGET_SUBS = 50
AD_ORDER_REWARD_PER_SUB = 10
CONTEST_REFERRAL_REWARD = 10

DB_PATH = Path(__file__).parent / "space_coin.db"

logs_dir = Path(__file__).parent / "logs"
logs_dir.mkdir(exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    handlers=[
        logging.FileHandler(logs_dir / "bot.log", encoding="utf-8"),
        logging.StreamHandler(),
    ],
)
logger = logging.getLogger(__name__)

# ─────────────────────────── FSM HOLATLARI ───────────────────────────

class UserStates(StatesGroup):
    buy_coins_screenshot = State()
    send_coins_user = State()
    send_coins_amount = State()
    enter_bonus_code = State()
    ad_channel_input = State()


class AdminStates(StatesGroup):
    send_coins_user = State()
    send_coins_amount = State()
    edit_card_number = State()
    edit_card_holder = State()
    edit_payment_instructions = State()
    set_payment_channel = State()
    broadcast_text = State()
    broadcast_channels = State()
    create_bonus_code = State()
    create_bonus_code_reward = State()
    create_bonus_code_expiry = State()
    create_contest_text = State()
    create_contest_image = State()
    create_contest_channels = State()
    add_task_channel = State()
    add_task_reward = State()
    add_task_max_users = State()
    edit_referral_post = State()
    edit_referral_post_image = State()
    edit_payment_channel_btn = State()
    edit_contest_post = State()
    ban_user = State()
    unban_user = State()

# ─────────────────────────── MA'LUMOTLAR BAZASI ───────────────────────────

async def init_db():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY, username TEXT, balance INTEGER DEFAULT 0,
            referral_id INTEGER, referrals_count INTEGER DEFAULT 0,
            joined_at TEXT, banned INTEGER DEFAULT 0)""")
        await db.execute("""CREATE TABLE IF NOT EXISTS bonus_codes (
            code TEXT PRIMARY KEY, reward INTEGER, created_at TEXT,
            expires_at TEXT, used_users TEXT DEFAULT '[]')""")
        await db.execute("""CREATE TABLE IF NOT EXISTS tasks (
            task_id INTEGER PRIMARY KEY AUTOINCREMENT, channel TEXT, reward INTEGER,
            max_users INTEGER, completed_users TEXT DEFAULT '[]', active INTEGER DEFAULT 1)""")
        await db.execute("""CREATE TABLE IF NOT EXISTS orders (
            order_id INTEGER PRIMARY KEY AUTOINCREMENT, channel TEXT, user_id INTEGER,
            target_subs INTEGER, current_subs INTEGER DEFAULT 0, reward_per_sub INTEGER,
            status TEXT DEFAULT 'active', created_at TEXT, completed_users TEXT DEFAULT '[]')""")
        await db.execute("""CREATE TABLE IF NOT EXISTS payments (
            payment_id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, amount INTEGER,
            coins INTEGER, screenshot TEXT, status TEXT DEFAULT 'pending', created_at TEXT)""")
        await db.execute("""CREATE TABLE IF NOT EXISTS transactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, amount INTEGER,
            type TEXT, date TEXT)""")
        await db.execute("""CREATE TABLE IF NOT EXISTS contest (
            contest_id INTEGER PRIMARY KEY AUTOINCREMENT, post_text TEXT, post_image TEXT,
            channels TEXT DEFAULT '[]', participants TEXT DEFAULT '[]',
            participant_count INTEGER DEFAULT 0, active INTEGER DEFAULT 1)""")
        await db.execute("""CREATE TABLE IF NOT EXISTS contest_referrals (
            id INTEGER PRIMARY KEY AUTOINCREMENT, contest_id INTEGER, referrer_id INTEGER,
            referred_id INTEGER, points INTEGER DEFAULT 10, created_at TEXT,
            UNIQUE(contest_id, referred_id))""")
        await db.execute("""CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT)""")
        await db.execute("""CREATE TABLE IF NOT EXISTS referral_post (
            id INTEGER PRIMARY KEY DEFAULT 1, post_text TEXT, post_image TEXT)""")
        await db.execute("""CREATE TABLE IF NOT EXISTS daily_bonus (
            user_id INTEGER PRIMARY KEY, last_claim TEXT)""")
        await db.execute("""CREATE TABLE IF NOT EXISTS payment_history_channel (
            id INTEGER PRIMARY KEY DEFAULT 1, channel_id TEXT, channel_title TEXT)""")

        defaults = {
            "card_number": "0000 0000 0000 0000", "card_holder": "Admin",
            "payment_channel": "", "payment_instructions": "Kartaga pul o'tkazing va screenshot yuboring",
            "coin_price": "1000", "daily_bonus_amount": "10",
        }
        for key, value in defaults.items():
            await db.execute("INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)", (key, value))
        await db.execute("""INSERT OR IGNORE INTO referral_post (id, post_text, post_image)
            VALUES (1, 'Botimizga do''stlaringizni taklif qiling!\nHar bir referal uchun 50 Space Coin olasiz!', NULL)""")
        await db.commit()


async def get_user(user_id):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT * FROM users WHERE user_id=?", (user_id,)) as c:
            return await c.fetchone()

async def add_user(user_id, username, referral_id=None):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT OR IGNORE INTO users (user_id,username,balance,referral_id,referrals_count,joined_at,banned) VALUES(?,?,0,?,0,?,0)",
            (user_id, username, referral_id, datetime.now().isoformat()))
        await db.commit()

async def update_balance(user_id, amount, tx_type=None):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE users SET balance=balance+? WHERE user_id=?", (amount, user_id))
        if tx_type:
            await db.execute("INSERT INTO transactions(user_id,amount,type,date) VALUES(?,?,?,?)",
                (user_id, amount, tx_type, datetime.now().isoformat()))
        await db.commit()

async def get_setting(key):
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT value FROM settings WHERE key=?", (key,)) as c:
            row = await c.fetchone()
            return row[0] if row else None

async def set_setting(key, value):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)", (key, value))
        await db.commit()

async def get_active_contest():
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT * FROM contest WHERE active=1 ORDER BY contest_id DESC LIMIT 1") as c:
            return await c.fetchone()

async def create_contest(post_text, post_image, channels):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE contest SET active=0")
        await db.execute(
            "INSERT INTO contest(post_text,post_image,channels,participants,participant_count,active) VALUES(?,?,?,'[]',0,1)",
            (post_text, post_image, json.dumps(channels)))
        await db.commit()
        async with db.execute("SELECT last_insert_rowid()") as c:
            return (await c.fetchone())[0]

async def close_contest():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE contest SET active=0")
        await db.commit()

async def update_contest_post(contest_id, post_text):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE contest SET post_text=? WHERE contest_id=?", (post_text, contest_id))
        await db.commit()

async def join_contest(contest_id, user_id):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT participants FROM contest WHERE contest_id=?", (contest_id,)) as c:
            row = await c.fetchone()
            if not row: return False
            participants = json.loads(row["participants"])
            if user_id in participants: return False
            participants.append(user_id)
            await db.execute(
                "UPDATE contest SET participants=?,participant_count=participant_count+1 WHERE contest_id=?",
                (json.dumps(participants), contest_id))
            await db.commit()
            return True

async def is_contest_participant(contest_id, user_id):
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT participants FROM contest WHERE contest_id=?", (contest_id,)) as c:
            row = await c.fetchone()
            if not row: return False
            return user_id in json.loads(row[0])

async def add_contest_referral(contest_id, referrer_id, referred_id):
    async with aiosqlite.connect(DB_PATH) as db:
        try:
            await db.execute(
                "INSERT INTO contest_referrals(contest_id,referrer_id,referred_id,points,created_at) VALUES(?,?,?,10,?)",
                (contest_id, referrer_id, referred_id, datetime.now().isoformat()))
            await db.commit()
            return True
        except aiosqlite.IntegrityError:
            return False

async def get_contest_leaderboard(contest_id, limit=20):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("""
            SELECT cr.referrer_id, u.username, SUM(cr.points) as total_points
            FROM contest_referrals cr LEFT JOIN users u ON u.user_id=cr.referrer_id
            WHERE cr.contest_id=? GROUP BY cr.referrer_id ORDER BY total_points DESC LIMIT ?
        """, (contest_id, limit)) as c:
            return await c.fetchall()

async def get_contest_user_rank(contest_id, user_id):
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("""
            SELECT COUNT(*)+1 FROM (
                SELECT referrer_id, SUM(points) as tp FROM contest_referrals WHERE contest_id=? GROUP BY referrer_id
            ) WHERE tp > (SELECT COALESCE(SUM(points),0) FROM contest_referrals WHERE contest_id=? AND referrer_id=?)
        """, (contest_id, contest_id, user_id)) as c:
            rank = (await c.fetchone())[0]
        async with db.execute(
            "SELECT COALESCE(SUM(points),0) FROM contest_referrals WHERE contest_id=? AND referrer_id=?",
            (contest_id, user_id)) as c:
            points = (await c.fetchone())[0]
        return rank, points

async def get_contest_winner(contest_id):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("""
            SELECT cr.referrer_id, u.username, SUM(cr.points) as total_points
            FROM contest_referrals cr LEFT JOIN users u ON u.user_id=cr.referrer_id
            WHERE cr.contest_id=? GROUP BY cr.referrer_id ORDER BY total_points DESC LIMIT 1
        """, (contest_id,)) as c:
            return await c.fetchone()

async def get_all_users():
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT user_id FROM users WHERE banned=0") as c:
            return [r[0] for r in await c.fetchall()]

async def get_top_users(limit=10):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT user_id,username,balance FROM users ORDER BY balance DESC LIMIT ?", (limit,)) as c:
            return await c.fetchall()

async def get_stats():
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT COUNT(*) FROM users") as c: total = (await c.fetchone())[0]
        async with db.execute("SELECT COUNT(*) FROM users WHERE banned=0") as c: active = (await c.fetchone())[0]
        async with db.execute("SELECT COUNT(*) FROM payments WHERE status='pending'") as c: pending = (await c.fetchone())[0]
        async with db.execute("SELECT COALESCE(SUM(balance),0) FROM users") as c: total_coins = (await c.fetchone())[0]
        return total, active, pending, total_coins

async def get_bonus_code(code):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT * FROM bonus_codes WHERE code=?", (code,)) as c:
            return await c.fetchone()

async def use_bonus_code(code, user_id):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT used_users FROM bonus_codes WHERE code=?", (code,)) as c:
            row = await c.fetchone()
            if not row: return False
            used = json.loads(row["used_users"])
            if user_id in used: return False
            used.append(user_id)
            await db.execute("UPDATE bonus_codes SET used_users=? WHERE code=?", (json.dumps(used), code))
            await db.commit()
            return True

async def create_bonus_code(code, reward, expires_at=None):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO bonus_codes(code,reward,created_at,expires_at,used_users) VALUES(?,?,?,?,'[]')",
            (code, reward, datetime.now().isoformat(), expires_at))
        await db.commit()

async def get_active_tasks():
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT * FROM tasks WHERE active=1") as c:
            return await c.fetchall()

async def get_task(task_id):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT * FROM tasks WHERE task_id=?", (task_id,)) as c:
            return await c.fetchone()

async def complete_task(task_id, user_id):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT * FROM tasks WHERE task_id=?", (task_id,)) as c:
            task = await c.fetchone()
        if not task: return False
        completed = json.loads(task["completed_users"])
        if user_id in completed or len(completed) >= task["max_users"]: return False
        completed.append(user_id)
        await db.execute("UPDATE tasks SET completed_users=? WHERE task_id=?", (json.dumps(completed), task_id))
        await db.commit()
        return True

async def add_task(channel, reward, max_users):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO tasks(channel,reward,max_users,completed_users,active) VALUES(?,?,?,'[]',1)",
            (channel, reward, max_users))
        await db.commit()

async def get_active_orders():
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT * FROM orders WHERE status='active'") as c:
            return await c.fetchall()

async def get_order(order_id):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT * FROM orders WHERE order_id=?", (order_id,)) as c:
            return await c.fetchone()

async def complete_order_sub(order_id, user_id):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT * FROM orders WHERE order_id=?", (order_id,)) as c:
            order = await c.fetchone()
        if not order: return False, False
        completed = json.loads(order["completed_users"])
        if user_id in completed: return False, False
        completed.append(user_id)
        new_subs = order["current_subs"] + 1
        is_complete = new_subs >= order["target_subs"]
        await db.execute(
            "UPDATE orders SET completed_users=?,current_subs=?,status=? WHERE order_id=?",
            (json.dumps(completed), new_subs, "completed" if is_complete else "active", order_id))
        await db.commit()
        return True, is_complete

async def create_order(channel, user_id, target_subs, reward_per_sub):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO orders(channel,user_id,target_subs,current_subs,reward_per_sub,status,created_at,completed_users) VALUES(?,?,?,0,?,'active',?,'[]')",
            (channel, user_id, target_subs, reward_per_sub, datetime.now().isoformat()))
        await db.commit()

async def create_payment(user_id, amount, coins, screenshot):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO payments(user_id,amount,coins,screenshot,status,created_at) VALUES(?,?,?,?,'pending',?)",
            (user_id, amount, coins, screenshot, datetime.now().isoformat()))
        await db.commit()
        async with db.execute("SELECT last_insert_rowid()") as c:
            return (await c.fetchone())[0]

async def get_payment(payment_id):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT * FROM payments WHERE payment_id=?", (payment_id,)) as c:
            return await c.fetchone()

async def update_payment_status(payment_id, status):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE payments SET status=? WHERE payment_id=?", (status, payment_id))
        await db.commit()

async def get_referral_post():
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT * FROM referral_post WHERE id=1") as c:
            return await c.fetchone()

async def update_referral_post(post_text, post_image=None):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("INSERT OR REPLACE INTO referral_post(id,post_text,post_image) VALUES(1,?,?)", (post_text, post_image))
        await db.commit()

async def get_daily_bonus_time(user_id):
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT last_claim FROM daily_bonus WHERE user_id=?", (user_id,)) as c:
            row = await c.fetchone()
            return row[0] if row else None

async def set_daily_bonus_time(user_id):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("INSERT OR REPLACE INTO daily_bonus(user_id,last_claim) VALUES(?,?)",
            (user_id, datetime.now().isoformat()))
        await db.commit()

async def get_payment_history_channel():
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT * FROM payment_history_channel WHERE id=1") as c:
            return await c.fetchone()

async def set_payment_history_channel(channel_id, channel_title):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("INSERT OR REPLACE INTO payment_history_channel(id,channel_id,channel_title) VALUES(1,?,?)",
            (channel_id, channel_title))
        await db.commit()

async def ban_user(user_id):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE users SET banned=1 WHERE user_id=?", (user_id,))
        await db.commit()

async def unban_user(user_id):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE users SET banned=0 WHERE user_id=?", (user_id,))
        await db.commit()

async def is_banned(user_id):
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT banned FROM users WHERE user_id=?", (user_id,)) as c:
            row = await c.fetchone()
            return row and row[0] == 1

async def increment_referrals(referrer_id):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE users SET referrals_count=referrals_count+1 WHERE user_id=?", (referrer_id,))
        await db.commit()

async def get_all_orders():
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT * FROM orders") as c:
            return await c.fetchall()

async def get_user_by_username(username):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT * FROM users WHERE username=?", (username,)) as c:
            return await c.fetchone()

# ─────────────────────────── KLAVIATURALAR ───────────────────────────

def main_menu(is_admin=False):
    buttons = [
        [KeyboardButton(text="👤 Profil"), KeyboardButton(text="💰 Coin sotib olish")],
        [KeyboardButton(text="🎁 Bonus"), KeyboardButton(text="📅 Kunlik bonus")],
        [KeyboardButton(text="📋 Vazifalar"), KeyboardButton(text="📢 Kanal reklama")],
        [KeyboardButton(text="💸 Coin yuborish"), KeyboardButton(text="👥 Referral")],
        [KeyboardButton(text="🎉 Konkurs")],
        [KeyboardButton(text="💳 To'lov tarixi")],
    ]
    if is_admin:
        buttons.append([KeyboardButton(text="⚙ Admin Panel"), KeyboardButton(text="📝 Post yuborish")])
    return ReplyKeyboardMarkup(keyboard=buttons, resize_keyboard=True)

def admin_menu():
    return ReplyKeyboardMarkup(keyboard=[
        [KeyboardButton(text="👥 Foydalanuvchilar"), KeyboardButton(text="💰 Coin yuborish (Admin)")],
        [KeyboardButton(text="💳 Karta ma'lumotlari"), KeyboardButton(text="📢 To'lov kanali")],
        [KeyboardButton(text="🎯 Konkursni boshqarish"), KeyboardButton(text="📊 Statistika")],
        [KeyboardButton(text="🎁 Bonus kod yaratish"), KeyboardButton(text="📋 Vazifa qo'shish")],
        [KeyboardButton(text="✏️ Referral postini tahrirlash"), KeyboardButton(text="📢 Reklama kanali")],
        [KeyboardButton(text="💳 To'lov kanal tugmasi"), KeyboardButton(text="📝 Post yuborish (Admin)")],
        [KeyboardButton(text="🚫 Foydalanuvchini ban"), KeyboardButton(text="✅ Foydalanuvchini unban")],
        [KeyboardButton(text="🔙 Orqaga")],
    ], resize_keyboard=True)

def contest_admin_menu():
    return ReplyKeyboardMarkup(keyboard=[
        [KeyboardButton(text="➕ Konkurs yaratish"), KeyboardButton(text="📄 Konkursni ko'rish")],
        [KeyboardButton(text="📊 Ishtirokchilar ro'yxati"), KeyboardButton(text="❌ Konkursni yopish")],
        [KeyboardButton(text="✏️ Konkurs postini tahrirlash"), KeyboardButton(text="🏆 G'olibni e'lon qilish")],
        [KeyboardButton(text="🔙 Orqaga")],
    ], resize_keyboard=True)

def back_kb():
    return ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text="🔙 Orqaga")]], resize_keyboard=True)

def skip_back_kb():
    return ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text="⏭ O'tkazib yuborish"), KeyboardButton(text="🔙 Orqaga")]], resize_keyboard=True)

def coin_packages_kb():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="💰 500 Coin — 10,000 so'm", callback_data="buy_500_10000")],
        [InlineKeyboardButton(text="💰 1,000 Coin — 20,000 so'm", callback_data="buy_1000_20000")],
        [InlineKeyboardButton(text="💰 2,000 Coin — 30,000 so'm", callback_data="buy_2000_30000")],
        [InlineKeyboardButton(text="💰 5,000 Coin — 50,000 so'm", callback_data="buy_5000_50000")],
    ])

def payment_confirm_kb(payment_id):
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="✅ Tasdiqlash", callback_data=f"pay_confirm_{payment_id}"),
        InlineKeyboardButton(text="❌ Rad etish", callback_data=f"pay_reject_{payment_id}"),
    ]])

def task_kb(tasks):
    buttons = []
    for t in tasks:
        completed = json.loads(t["completed_users"]) if isinstance(t["completed_users"], str) else t["completed_users"]
        ch = t["channel"] if t["channel"].startswith("@") else f"@{t['channel']}"
        buttons.append([InlineKeyboardButton(text=f"📢 {ch} (+{t['reward']} coin) [{len(completed)}/{t['max_users']}]",
            url=f"https://t.me/{t['channel'].lstrip('@')}")])
        buttons.append([InlineKeyboardButton(text="✅ Tekshirish", callback_data=f"task_check_{t['task_id']}")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)

def orders_task_kb(orders):
    buttons = []
    for o in orders:
        ch = o["channel"] if o["channel"].startswith("@") else f"@{o['channel']}"
        buttons.append([InlineKeyboardButton(text=f"📣 {ch} (+{o['reward_per_sub']} coin) [{o['current_subs']}/{o['target_subs']}]",
            url=f"https://t.me/{o['channel'].lstrip('@')}")])
        buttons.append([InlineKeyboardButton(text="✅ Tekshirish", callback_data=f"order_check_{o['order_id']}")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)

def contest_join_kb(contest_id, channels):
    buttons = []
    for ch in channels:
        ch_clean = ch if ch.startswith("@") else f"@{ch}"
        buttons.append([InlineKeyboardButton(text=f"📢 {ch_clean}", url=f"https://t.me/{ch.lstrip('@')}")])
    buttons.append([InlineKeyboardButton(text="✅ Tekshirish", callback_data=f"contest_check_{contest_id}")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)

def contest_info_kb(contest_id):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔗 Referal havola", callback_data=f"contest_reflink_{contest_id}")],
        [InlineKeyboardButton(text="📊 Konkurs statistikasi", callback_data=f"contest_stats_{contest_id}")],
    ])

def referral_share_kb(ref_link, post_text):
    share_url = f"https://t.me/share/url?url={ref_link}&text={post_text}"
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🔗 Taklif qil", url=share_url)]])

def channel_link_kb(channel_id, channel_title):
    ch = channel_id if channel_id.startswith("@") else f"@{channel_id}"
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text=f"📢 {channel_title}", url=f"https://t.me/{channel_id.lstrip('@')}")
    ]])

# ─────────────────────────── BAN MIDDLEWARE ───────────────────────────

class BanMiddleware(BaseMiddleware):
    async def __call__(self, handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
                       event: TelegramObject, data: dict[str, Any]) -> Any:
        user = data.get("event_from_user")
        if user and user.id != ADMIN_ID:
            banned = await is_banned(user.id)
            if banned:
                if isinstance(event, Message):
                    await event.answer("🚫 Siz botdan bloklangansiz.")
                elif isinstance(event, CallbackQuery):
                    await event.answer("🚫 Siz botdan bloklangansiz.", show_alert=True)
                return
        return await handler(event, data)

# ─────────────────────────── ROUTER ───────────────────────────

router = Router()

# ═══════════════════════ /START ═══════════════════════

@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext):
    await state.clear()
    user_id = message.from_user.id
    username = message.from_user.username or message.from_user.first_name

    args = message.text.split()
    referral_id = None
    if len(args) > 1 and args[1].startswith("ref_"):
        try:
            ref_id = int(args[1][4:])
            if ref_id != user_id:
                referral_id = ref_id
        except ValueError:
            pass

    user = await get_user(user_id)
    is_new = user is None
    await add_user(user_id, username, referral_id)

    if is_new:
        if user_id == ADMIN_ID:
            await update_balance(user_id, ADMIN_BALANCE, "admin_send")
        if referral_id:
            referrer = await get_user(referral_id)
            if referrer:
                await update_balance(referral_id, 50, "referral")
                await increment_referrals(referral_id)
                active_contest = await get_active_contest()
                if active_contest:
                    added = await add_contest_referral(active_contest["contest_id"], referral_id, user_id)
                    if added:
                        await update_balance(referral_id, CONTEST_REFERRAL_REWARD, "referral")
                try:
                    await message.bot.send_message(referral_id, "🎉 Yangi referral! +50 Space Coin hisobingizga qo'shildi!")
                except Exception:
                    pass

    await message.answer(
        "👋 <b>Assalomu Alaykum!</b>\n\n"
        "👤 Bot kanal va guruhlarga faol obunachi yig'ib beradi.\n"
        "Kanalngizni <b>Kanal reklama</b> bo'limidan reklama qilishingiz mumkin",
        reply_markup=main_menu(user_id == ADMIN_ID))

# ═══════════════════════ PROFIL ═══════════════════════

@router.message(F.text == "👤 Profil")
async def profile(message: Message):
    user = await get_user(message.from_user.id)
    if not user:
        await message.answer("❌ Avval /start bosing.")
        return
    username = f"@{user['username']}" if user["username"] else "Noma'lum"
    joined = user["joined_at"][:10] if user["joined_at"] else "—"
    await message.answer(
        f"👤 <b>Profil</b>\n\n🆔 ID: <code>{user['user_id']}</code>\n"
        f"👤 Username: {username}\n💰 Balans: <b>{user['balance']:,}</b> Space Coin\n"
        f"👥 Referallar: <b>{user['referrals_count']}</b> ta\n📅 Ro'yxatdan o'tgan: {joined}")

# ═══════════════════════ KUNLIK BONUS ═══════════════════════

@router.message(F.text == "📅 Kunlik bonus")
async def daily_bonus(message: Message):
    user_id = message.from_user.id
    last_claim = await get_daily_bonus_time(user_id)
    now = datetime.now()
    if last_claim:
        last_dt = datetime.fromisoformat(last_claim)
        diff = now - last_dt
        if diff < timedelta(hours=24):
            remaining = timedelta(hours=24) - diff
            h = int(remaining.total_seconds() // 3600)
            m = int((remaining.total_seconds() % 3600) // 60)
            await message.answer(f"⏳ Kunlik bonusni olish uchun <b>{h} soat {m} daqiqa</b> kutishingiz kerak.")
            return
    bonus_amount = int(await get_setting("daily_bonus_amount") or "10")
    await update_balance(user_id, bonus_amount, "daily_bonus")
    await set_daily_bonus_time(user_id)
    await message.answer(f"🎁 <b>Kunlik bonus!</b>\n\n✅ +{bonus_amount} Space Coin hisobingizga qo'shildi!")

# ═══════════════════════ BONUS KOD ═══════════════════════

@router.message(F.text == "🎁 Bonus")
async def bonus_start(message: Message, state: FSMContext):
    await state.clear()
    await state.set_state(UserStates.enter_bonus_code)
    await message.answer("🎁 <b>Bonus kod</b>\n\nBonus kodingizni kiriting:", reply_markup=back_kb())

@router.message(UserStates.enter_bonus_code)
async def bonus_check(message: Message, state: FSMContext):
    if message.text == "🔙 Orqaga":
        await state.clear()
        await message.answer("Bosh menyu:", reply_markup=main_menu(message.from_user.id == ADMIN_ID))
        return
    code = message.text.strip().upper()
    bonus = await get_bonus_code(code)
    if not bonus:
        await message.answer("❌ Bunday bonus kod topilmadi.")
        return
    if bonus["expires_at"]:
        try:
            if datetime.now() > datetime.fromisoformat(bonus["expires_at"]):
                await message.answer("❌ Bu bonus kodning muddati tugagan.")
                return
        except Exception:
            pass
    if not await use_bonus_code(code, message.from_user.id):
        await message.answer("❌ Siz bu bonus kodni allaqachon ishlatgansiz.")
        return
    await update_balance(message.from_user.id, bonus["reward"], "bonus_code")
    await state.clear()
    await message.answer(f"✅ Bonus kod qabul qilindi!\n\n+{bonus['reward']} Space Coin hisobingizga qo'shildi! 🎉",
        reply_markup=main_menu(message.from_user.id == ADMIN_ID))

# ═══════════════════════ COIN SOTIB OLISH ═══════════════════════

@router.message(F.text == "💰 Coin sotib olish")
async def buy_coins_start(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("💰 <b>Coin sotib olish</b>\n\nPaket tanlang:", reply_markup=coin_packages_kb())

@router.callback_query(F.data.startswith("buy_"))
async def buy_package(callback: CallbackQuery, state: FSMContext):
    parts = callback.data.split("_")
    coins, price = int(parts[1]), int(parts[2])
    card_number = await get_setting("card_number")
    card_holder = await get_setting("card_holder")
    instructions = await get_setting("payment_instructions")
    await state.update_data(coins=coins, price=price)
    await state.set_state(UserStates.buy_coins_screenshot)
    await callback.message.answer(
        f"💳 <b>To'lov ma'lumotlari</b>\n\n💰 Paket: <b>{coins:,} Space Coin</b>\n"
        f"💵 Narx: <b>{price:,} so'm</b>\n\n🏦 Karta: <code>{card_number}</code>\n"
        f"👤 Egasi: <b>{card_holder}</b>\n\n📌 {instructions}\n\n✅ Screenshot yuboring:",
        reply_markup=back_kb())
    await callback.answer()

@router.message(UserStates.buy_coins_screenshot)
async def buy_screenshot(message: Message, state: FSMContext):
    if message.text == "🔙 Orqaga":
        await state.clear()
        await message.answer("Bosh menyu:", reply_markup=main_menu(message.from_user.id == ADMIN_ID))
        return
    if not message.photo:
        await message.answer("❌ Iltimos, screenshot (rasm) yuboring.")
        return
    data = await state.get_data()
    coins, price = data.get("coins"), data.get("price")
    user_id = message.from_user.id
    username = message.from_user.username or message.from_user.first_name
    file_id = message.photo[-1].file_id
    payment_id = await create_payment(user_id, price, coins, file_id)
    payment_channel = await get_setting("payment_channel")
    if not payment_channel:
        await message.answer("❌ To'lov kanali hali sozlanmagan. Admin bilan bog'laning.")
        return
    caption = (f"💳 <b>Yangi to'lov so'rovi</b>\n\n👤 @{username}\n🆔 ID: <code>{user_id}</code>\n"
               f"💵 Miqdor: {price:,} so'm\n💰 Coinlar: {coins:,} Space Coin\n🔢 To'lov ID: #{payment_id}")
    await message.bot.send_photo(chat_id=payment_channel, photo=file_id, caption=caption,
        reply_markup=payment_confirm_kb(payment_id))
    await state.clear()
    await message.answer(
        f"✅ To'lovingiz qabul qilindi!\n🔢 To'lov ID: <b>#{payment_id}</b>\nAdmin tasdiqlashi kutilmoqda.",
        reply_markup=main_menu(user_id == ADMIN_ID))

@router.callback_query(F.data.startswith("pay_confirm_"))
async def pay_confirm(callback: CallbackQuery):
    payment_id = int(callback.data.split("_")[-1])
    payment = await get_payment(payment_id)
    if not payment:
        await callback.answer("❌ To'lov topilmadi.", show_alert=True); return
    if payment["status"] != "pending":
        await callback.answer("⚠️ Bu to'lov allaqachon ko'rib chiqilgan.", show_alert=True); return
    await update_payment_status(payment_id, "approved")
    await update_balance(payment["user_id"], payment["coins"], "purchase")
    try:
        await callback.bot.send_message(payment["user_id"],
            f"✅ To'lovingiz tasdiqlandi!\n💰 +{payment['coins']:,} Space Coin hisobingizga qo'shildi! 🎉")
    except Exception:
        pass
    admin_name = callback.from_user.username or callback.from_user.first_name
    await callback.message.edit_caption(caption=callback.message.caption + f"\n\n✅ <b>Tasdiqlandi</b> (@{admin_name})")
    await callback.answer("✅ Tasdiqlandi!")

@router.callback_query(F.data.startswith("pay_reject_"))
async def pay_reject(callback: CallbackQuery):
    payment_id = int(callback.data.split("_")[-1])
    payment = await get_payment(payment_id)
    if not payment:
        await callback.answer("❌ To'lov topilmadi.", show_alert=True); return
    if payment["status"] != "pending":
        await callback.answer("⚠️ Bu to'lov allaqachon ko'rib chiqilgan.", show_alert=True); return
    await update_payment_status(payment_id, "rejected")
    try:
        await callback.bot.send_message(payment["user_id"], "❌ To'lovingiz rad etildi.")
    except Exception:
        pass
    admin_name = callback.from_user.username or callback.from_user.first_name
    await callback.message.edit_caption(caption=callback.message.caption + f"\n\n❌ <b>Rad etildi</b> (@{admin_name})")
    await callback.answer("❌ Rad etildi!")

# ═══════════════════════ VAZIFALAR ═══════════════════════

@router.message(F.text == "📋 Vazifalar")
async def show_tasks(message: Message):
    tasks = await get_active_tasks()
    orders = await get_active_orders()
    if not tasks and not orders:
        await message.answer("📋 Hozircha faol vazifalar yo'q."); return
    if tasks:
        await message.answer("📋 <b>Vazifalar</b>\n\nKanallarga obuna bo'ling va coin oling:",
            reply_markup=task_kb(tasks))
    if orders:
        await message.answer("📣 <b>Reklama buyurtmalari</b>\n\nKanallarga obuna bo'ling:",
            reply_markup=orders_task_kb(orders))

@router.callback_query(F.data.startswith("task_check_"))
async def task_check(callback: CallbackQuery):
    task_id = int(callback.data.split("_")[-1])
    task = await get_task(task_id)
    if not task or not task["active"]:
        await callback.answer("❌ Vazifa topilmadi.", show_alert=True); return
    try:
        member = await callback.bot.get_chat_member(task["channel"], callback.from_user.id)
        if member.status in ("left", "kicked", "banned"):
            await callback.answer("❌ Siz hali kanalga obuna bo'lmadingiz!", show_alert=True); return
    except Exception:
        await callback.answer("❌ Kanalni tekshirishda xatolik.", show_alert=True); return
    if not await complete_task(task_id, callback.from_user.id):
        await callback.answer("⚠️ Siz bu vazifani allaqachon bajargansiz.", show_alert=True); return
    await update_balance(callback.from_user.id, task["reward"], "task")
    await callback.answer(f"✅ Bajarildi! +{task['reward']} Space Coin!", show_alert=True)

@router.callback_query(F.data.startswith("order_check_"))
async def order_check(callback: CallbackQuery):
    order_id = int(callback.data.split("_")[-1])
    order = await get_order(order_id)
    if not order or order["status"] != "active":
        await callback.answer("❌ Buyurtma topilmadi.", show_alert=True); return
    try:
        member = await callback.bot.get_chat_member(order["channel"], callback.from_user.id)
        if member.status in ("left", "kicked", "banned"):
            await callback.answer("❌ Siz hali kanalga obuna bo'lmadingiz!", show_alert=True); return
    except Exception:
        await callback.answer("❌ Kanalni tekshirishda xatolik.", show_alert=True); return
    success, is_complete = await complete_order_sub(order_id, callback.from_user.id)
    if not success:
        await callback.answer("⚠️ Siz bu buyurtmani allaqachon bajargansiz.", show_alert=True); return
    await update_balance(callback.from_user.id, order["reward_per_sub"], "order_task")
    if is_complete:
        try:
            await callback.bot.send_message(order["user_id"],
                f"🎉 Reklama buyurtmangiz bajarildi!\n📣 Kanal: {order['channel']}\n✅ {order['target_subs']} obunachi!")
        except Exception:
            pass
    await callback.answer(f"✅ Bajarildi! +{order['reward_per_sub']} Space Coin!", show_alert=True)

# ═══════════════════════ KANAL REKLAMA ═══════════════════════

@router.message(F.text == "📢 Kanal reklama")
async def ad_order_start(message: Message, state: FSMContext):
    await state.clear()
    user = await get_user(message.from_user.id)
    if not user or user["balance"] < AD_ORDER_COST:
        await message.answer(
            f"❌ Reklama uchun kamida <b>{AD_ORDER_COST} Space Coin</b> kerak.\n"
            f"Balansingiz: <b>{user['balance'] if user else 0}</b> Space Coin."); return
    await state.set_state(UserStates.ad_channel_input)
    await message.answer(
        f"📢 <b>Kanal reklama</b>\n\n💰 Narx: <b>{AD_ORDER_COST} coin</b>\n"
        f"🎯 Maqsad: <b>{AD_ORDER_TARGET_SUBS} obunachi</b>\n"
        f"🏆 Har bir obunachi: <b>+{AD_ORDER_REWARD_PER_SUB} coin</b>\n\nKanal @username yoki ID kiriting:",
        reply_markup=back_kb())

@router.message(UserStates.ad_channel_input)
async def ad_channel_input(message: Message, state: FSMContext):
    if message.text == "🔙 Orqaga":
        await state.clear()
        await message.answer("Bosh menyu:", reply_markup=main_menu(message.from_user.id == ADMIN_ID)); return
    channel = message.text.strip()
    try:
        chat = await message.bot.get_chat(channel)
    except Exception:
        await message.answer("❌ Kanal topilmadi."); return
    try:
        bot_member = await message.bot.get_chat_member(channel, (await message.bot.get_me()).id)
        if bot_member.status not in ("administrator", "creator"):
            await message.answer("❌ Bot kanalda admin emas."); return
    except Exception:
        await message.answer("❌ Bot kanalda admin emas."); return
    ch_username = f"@{chat.username}" if chat.username else channel
    for o in await get_active_orders():
        if o["channel"] in (ch_username, channel):
            await message.answer("❌ Bu kanalga allaqachon faol buyurtma mavjud."); return
    for t in await get_active_tasks():
        if t["channel"] in (ch_username, channel):
            await message.answer("❌ Bu kanal vazifalar ro'yxatida."); return
    await update_balance(message.from_user.id, -AD_ORDER_COST, "ad_order")
    await create_order(ch_username, message.from_user.id, AD_ORDER_TARGET_SUBS, AD_ORDER_REWARD_PER_SUB)
    await state.clear()
    await message.answer(
        f"✅ <b>Reklama buyurtmasi qabul qilindi!</b>\n\n📣 Kanal: <b>{ch_username}</b>\n"
        f"🎯 Maqsad: <b>{AD_ORDER_TARGET_SUBS} obunachi</b>\n💰 Hisobingizdan -{AD_ORDER_COST} coin yechildi.",
        reply_markup=main_menu(message.from_user.id == ADMIN_ID))

# ═══════════════════════ COIN YUBORISH ═══════════════════════

@router.message(F.text == "💸 Coin yuborish")
async def send_coins_start(message: Message, state: FSMContext):
    await state.clear()
    await state.set_state(UserStates.send_coins_user)
    await message.answer("💸 <b>Coin yuborish</b>\n\n@username yoki ID kiriting:", reply_markup=back_kb())

@router.message(UserStates.send_coins_user)
async def send_coins_user(message: Message, state: FSMContext):
    if message.text == "🔙 Orqaga":
        await state.clear()
        await message.answer("Bosh menyu:", reply_markup=main_menu(message.from_user.id == ADMIN_ID)); return
    text = message.text.strip()
    target = None
    if text.startswith("@"):
        target = await get_user_by_username(text[1:])
    else:
        try:
            target = await get_user(int(text))
        except ValueError:
            pass
    if not target:
        await message.answer("❌ Foydalanuvchi topilmadi."); return
    if target["user_id"] == message.from_user.id:
        await message.answer("❌ O'zingizga coin yubora olmaysiz."); return
    await state.update_data(target_id=target["user_id"], target_username=target["username"])
    await state.set_state(UserStates.send_coins_amount)
    await message.answer(f"💸 Qancha coin yubormoqchisiz?\n👤 @{target['username'] or target['user_id']}", reply_markup=back_kb())

@router.message(UserStates.send_coins_amount)
async def send_coins_amount(message: Message, state: FSMContext):
    if message.text == "🔙 Orqaga":
        await state.clear()
        await message.answer("Bosh menyu:", reply_markup=main_menu(message.from_user.id == ADMIN_ID)); return
    try:
        amount = int(message.text.strip())
        if amount <= 0: raise ValueError
    except ValueError:
        await message.answer("❌ To'g'ri miqdor kiriting."); return
    sender = await get_user(message.from_user.id)
    if not sender or sender["balance"] < amount:
        await message.answer(f"❌ Balansingiz yetarli emas. Balans: {sender['balance'] if sender else 0} coin"); return
    data = await state.get_data()
    await update_balance(message.from_user.id, -amount, "send")
    await update_balance(data["target_id"], amount, "receive")
    try:
        await message.bot.send_message(data["target_id"],
            f"💸 Sizga <b>{amount:,} Space Coin</b> yuborildi!\n👤 Kimdan: @{message.from_user.username or message.from_user.first_name}")
    except Exception:
        pass
    await state.clear()
    await message.answer(
        f"✅ <b>{amount:,} Space Coin</b> yuborildi!\n👤 Kimga: @{data.get('target_username') or data['target_id']}",
        reply_markup=main_menu(message.from_user.id == ADMIN_ID))

# ═══════════════════════ REFERRAL ═══════════════════════

@router.message(F.text == "👥 Referral")
async def referral(message: Message):
    user_id = message.from_user.id
    bot_info = await message.bot.get_me()
    ref_link = f"https://t.me/{bot_info.username}?start=ref_{user_id}"
    ref_post = await get_referral_post()
    post_text = ref_post["post_text"] if ref_post else "Do'stlaringizni taklif qiling!"
    user = await get_user(user_id)
    text = (f"👥 <b>Referral tizimi</b>\n\n🔗 Sizning havolangiz:\n<code>{ref_link}</code>\n\n"
            f"👥 Jalb qilganlar: <b>{user['referrals_count'] if user else 0}</b> ta\n"
            f"🎁 Har bir referal: <b>+50 Space Coin</b>\n🏆 Konkurs uchun: <b>+10 ball</b>")
    post_image = ref_post["post_image"] if ref_post else None
    kb = referral_share_kb(ref_link, post_text)
    if post_image:
        await message.answer_photo(photo=post_image, caption=text, reply_markup=kb)
    else:
        await message.answer(text, reply_markup=kb)

# ═══════════════════════ KONKURS ═══════════════════════

@router.message(F.text == "🎉 Konkurs")
async def show_contest(message: Message, state: FSMContext):
    await state.clear()
    contest = await get_active_contest()
    if not contest:
        await message.answer("🎉 <b>Konkurs</b>\n\nHozirda faol konkurs mavjud emas."); return
    contest_id = contest["contest_id"]
    channels = json.loads(contest["channels"])
    user_id = message.from_user.id
    bot_info = await message.bot.get_me()
    ref_link = f"https://t.me/{bot_info.username}?start=ref_{user_id}"
    is_participant = await is_contest_participant(contest_id, user_id)
    text = contest["post_text"]
    post_image = contest["post_image"]

    if is_participant:
        rank, points = await get_contest_user_rank(contest_id, user_id)
        full_text = (f"✅ <b>Siz konkursda ishtirokchisiz!</b>\n\n"
                     f"📊 Sizning natijangiz:\n🏆 O'rin: <b>{rank}-o'rin</b>\n⭐ Ball: <b>{points} ball</b>\n\n"
                     f"Har bir referal uchun <b>10 ball</b> olasiz!\n"
                     f"Referal orqali yutish imkoniyatingizni oshiring 🚀")
        kb = contest_info_kb(contest_id)
        await message.answer(full_text, reply_markup=kb)
    else:
        join_text = (f"🎉 <b>Konkurs</b>\n\n{text}\n\n"
                     f"👇 Barcha homiy kanallarga obuna bo'lib, konkursda qatnashing:")
        kb = contest_join_kb(contest_id, channels)
        if post_image:
            await message.answer_photo(photo=post_image, caption=join_text, reply_markup=kb)
        else:
            await message.answer(join_text, reply_markup=kb)

@router.callback_query(F.data.startswith("contest_check_"))
async def contest_check(callback: CallbackQuery):
    contest_id = int(callback.data.split("_")[-1])
    user_id = callback.from_user.id
    contest = await get_active_contest()
    if not contest or contest["contest_id"] != contest_id:
        await callback.answer("❌ Konkurs topilmadi yoki yakunlangan.", show_alert=True); return
    channels = json.loads(contest["channels"])
    for channel in channels:
        try:
            member = await callback.bot.get_chat_member(channel, user_id)
            if member.status in ("left", "kicked", "banned"):
                ch = channel if channel.startswith("@") else f"@{channel}"
                await callback.answer(f"❌ Siz {ch} kanaliga obuna bo'lmadingiz!", show_alert=True); return
        except Exception:
            await callback.answer(f"❌ {channel} kanalni tekshirishda xatolik.", show_alert=True); return
    joined = await join_contest(contest_id, user_id)
    bot_info = await callback.bot.get_me()
    ref_link = f"https://t.me/{bot_info.username}?start=ref_{user_id}"
    if joined:
        await callback.answer("✅ Muvaffaqiyatli! Siz konkursda ishtirok etishingiz mumkin!", show_alert=True)
        rank, points = await get_contest_user_rank(contest_id, user_id)
        new_text = (f"✅ <b>Konkursga muvaffaqiyatli ro'yxatdan o'tdingiz!</b>\n\n"
                    f"📊 Sizning natijangiz:\n🏆 O'rin: <b>{rank}-o'rin</b>\n⭐ Ball: <b>{points} ball</b>\n\n"
                    f"Har bir referal uchun <b>10 ball</b> olasiz!\n"
                    f"Referal orqali yutish imkoniyatingizni oshiring 🚀")
        kb = contest_info_kb(contest_id)
        await callback.message.answer(new_text, reply_markup=kb)
    else:
        await callback.answer("⚠️ Siz allaqachon konkursda qatnashyapsiz!", show_alert=True)

@router.callback_query(F.data.startswith("contest_reflink_"))
async def contest_reflink(callback: CallbackQuery):
    contest_id = int(callback.data.split("_")[-1])
    user_id = callback.from_user.id
    bot_info = await callback.bot.get_me()
    ref_link = f"https://t.me/{bot_info.username}?start=ref_{user_id}"
    rank, points = await get_contest_user_rank(contest_id, user_id)
    share_url = f"https://t.me/share/url?url={ref_link}&text=Space Coin botiga qo'shiling!"
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📤 Ulashish (Share)", url=share_url)],
        [InlineKeyboardButton(text="🔙 Orqaga", callback_data=f"contest_back_{contest_id}")]
    ])
    await callback.message.answer(
        f"🔗 <b>Sizning referal havolangiz</b>\n\n<code>{ref_link}</code>\n\n"
        f"📊 Sizning natijangiz:\n🏆 O'rin: <b>{rank}-o'rin</b>\n⭐ Ball: <b>{points} ball</b>\n\n"
        f"Har bir referal uchun <b>10 ball</b> olasiz!", reply_markup=kb)
    await callback.answer()

@router.callback_query(F.data.startswith("contest_stats_"))
async def contest_stats(callback: CallbackQuery):
    contest_id = int(callback.data.split("_")[-1])
    user_id = callback.from_user.id
    leaders = await get_contest_leaderboard(contest_id, limit=20)
    rank, points = await get_contest_user_rank(contest_id, user_id)
    text = "📊 <b>Konkurs statistikasi — TOP 20</b>\n\n"
    medals = ["🥇", "🥈", "🥉"]
    if leaders:
        for i, l in enumerate(leaders, 1):
            medal = medals[i-1] if i <= 3 else f"{i}."
            username = f"@{l['username']}" if l["username"] else f"#{l['referrer_id']}"
            text += f"{medal} {username} — <b>{l['total_points']}</b> ball\n"
    else:
        text += "Hali hech kim ball to'plamagan.\n"
    text += f"\n━━━━━━━━━━━━━━━\n📍 <b>Sizning natijangiz:</b>\n🏆 O'rin: <b>{rank}-o'rin</b>\n⭐ Ball: <b>{points} ball</b>"
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🔙 Orqaga", callback_data=f"contest_back_{contest_id}")]])
    await callback.message.answer(text, reply_markup=kb)
    await callback.answer()

@router.callback_query(F.data.startswith("contest_back_"))
async def contest_back(callback: CallbackQuery):
    await callback.answer()
    try:
        await callback.message.delete()
    except Exception:
        pass

# ═══════════════════════ TO'LOV TARIXI ═══════════════════════

@router.message(F.text == "💳 To'lov tarixi")
async def payment_history(message: Message):
    ch = await get_payment_history_channel()
    if ch and ch["channel_id"]:
        await message.answer("💳 <b>To'lov tarixi</b>\n\nBarcha to'lovlaringizni shu kanalda kuzating:",
            reply_markup=channel_link_kb(ch["channel_id"], ch["channel_title"] or "To'lov tarixi"))
    else:
        await message.answer("💳 <b>To'lov tarixi</b>\n\n⚠️ To'lov tarixi kanali hali sozlanmagan.")

# ═══════════════════════ ADMIN PANEL ═══════════════════════

@router.message(F.text == "⚙ Admin Panel")
async def admin_panel(message: Message, state: FSMContext):
    if message.from_user.id != ADMIN_ID: return
    await state.clear()
    await message.answer("⚙ <b>Admin Panel</b>", reply_markup=admin_menu())

@router.message(F.text == "🔙 Orqaga")
async def back_to_main(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("Bosh menyu:", reply_markup=main_menu(message.from_user.id == ADMIN_ID))

@router.message(F.text == "👥 Foydalanuvchilar")
async def top_users(message: Message):
    if message.from_user.id != ADMIN_ID: return
    users = await get_top_users(10)
    text = "👥 <b>Top 10 foydalanuvchi</b>\n\n"
    for i, u in enumerate(users, 1):
        un = f"@{u['username']}" if u["username"] else f"#{u['user_id']}"
        text += f"{i}. {un} — <b>{u['balance']:,}</b> coin\n"
    await message.answer(text or "Foydalanuvchilar yo'q.")

@router.message(F.text == "💰 Coin yuborish (Admin)")
async def admin_send_start(message: Message, state: FSMContext):
    if message.from_user.id != ADMIN_ID: return
    await state.set_state(AdminStates.send_coins_user)
    await message.answer("💰 Foydalanuvchi ID kiriting:", reply_markup=back_kb())

@router.message(AdminStates.send_coins_user)
async def admin_send_user(message: Message, state: FSMContext):
    if message.text == "🔙 Orqaga":
        await state.clear(); await message.answer("Admin menyu:", reply_markup=admin_menu()); return
    try:
        uid = int(message.text.strip())
    except ValueError:
        await message.answer("❌ To'g'ri ID kiriting."); return
    user = await get_user(uid)
    if not user:
        await message.answer("❌ Foydalanuvchi topilmadi."); return
    await state.update_data(target_id=uid)
    await state.set_state(AdminStates.send_coins_amount)
    await message.answer(f"💰 Qancha coin yubormoqchisiz?\n👤 @{user['username'] or uid}")

@router.message(AdminStates.send_coins_amount)
async def admin_send_amount(message: Message, state: FSMContext):
    if message.text == "🔙 Orqaga":
        await state.clear(); await message.answer("Admin menyu:", reply_markup=admin_menu()); return
    try:
        amount = int(message.text.strip())
        if amount <= 0: raise ValueError
    except ValueError:
        await message.answer("❌ To'g'ri miqdor kiriting."); return
    data = await state.get_data()
    await update_balance(data["target_id"], amount, "admin_send")
    try:
        await message.bot.send_message(data["target_id"], f"🎁 Admindan <b>+{amount:,} Space Coin</b>! 🎉")
    except Exception:
        pass
    await state.clear()
    await message.answer(f"✅ {amount:,} coin yuborildi!", reply_markup=admin_menu())

@router.message(F.text == "💳 Karta ma'lumotlari")
async def edit_card_start(message: Message, state: FSMContext):
    if message.from_user.id != ADMIN_ID: return
    await state.set_state(AdminStates.edit_card_number)
    await message.answer("💳 Yangi karta raqamini kiriting:", reply_markup=back_kb())

@router.message(AdminStates.edit_card_number)
async def edit_card_number(message: Message, state: FSMContext):
    if message.text == "🔙 Orqaga":
        await state.clear(); await message.answer("Admin menyu:", reply_markup=admin_menu()); return
    await set_setting("card_number", message.text.strip())
    await state.set_state(AdminStates.edit_card_holder)
    await message.answer("👤 Karta egasini kiriting:")

@router.message(AdminStates.edit_card_holder)
async def edit_card_holder(message: Message, state: FSMContext):
    if message.text == "🔙 Orqaga":
        await state.clear(); await message.answer("Admin menyu:", reply_markup=admin_menu()); return
    await set_setting("card_holder", message.text.strip())
    await state.set_state(AdminStates.edit_payment_instructions)
    await message.answer("📌 To'lov ko'rsatmasini kiriting:")

@router.message(AdminStates.edit_payment_instructions)
async def edit_payment_instructions(message: Message, state: FSMContext):
    if message.text == "🔙 Orqaga":
        await state.clear(); await message.answer("Admin menyu:", reply_markup=admin_menu()); return
    await set_setting("payment_instructions", message.text.strip())
    await state.clear()
    await message.answer("✅ Karta ma'lumotlari yangilandi!", reply_markup=admin_menu())

@router.message(F.text == "📢 To'lov kanali")
async def set_payment_channel_start(message: Message, state: FSMContext):
    if message.from_user.id != ADMIN_ID: return
    await state.set_state(AdminStates.set_payment_channel)
    await message.answer("📢 To'lov kanali @username yoki ID kiriting:", reply_markup=back_kb())

@router.message(AdminStates.set_payment_channel)
async def set_payment_channel(message: Message, state: FSMContext):
    if message.text == "🔙 Orqaga":
        await state.clear(); await message.answer("Admin menyu:", reply_markup=admin_menu()); return
    await set_setting("payment_channel", message.text.strip())
    await state.clear()
    await message.answer("✅ To'lov kanali saqlandi!", reply_markup=admin_menu())

@router.message(F.text == "📊 Statistika")
async def show_stats(message: Message):
    if message.from_user.id != ADMIN_ID: return
    total, active, pending, total_coins = await get_stats()
    await message.answer(
        f"📊 <b>Statistika</b>\n\n👥 Jami: <b>{total}</b>\n✅ Faol: <b>{active}</b>\n"
        f"⏳ Kutilayotgan to'lovlar: <b>{pending}</b>\n💰 Jami coinlar: <b>{total_coins:,}</b>")

@router.message(F.text == "🎁 Bonus kod yaratish")
async def create_bonus_code_start(message: Message, state: FSMContext):
    if message.from_user.id != ADMIN_ID: return
    await state.set_state(AdminStates.create_bonus_code)
    await message.answer("🎁 Bonus kod kiriting (masalan: SPACE2025):", reply_markup=back_kb())

@router.message(AdminStates.create_bonus_code)
async def create_bc_input(message: Message, state: FSMContext):
    if message.text == "🔙 Orqaga":
        await state.clear(); await message.answer("Admin menyu:", reply_markup=admin_menu()); return
    await state.update_data(bonus_code=message.text.strip().upper())
    await state.set_state(AdminStates.create_bonus_code_reward)
    await message.answer("💰 Mukofot miqdorini kiriting (coin):")

@router.message(AdminStates.create_bonus_code_reward)
async def create_bc_reward(message: Message, state: FSMContext):
    if message.text == "🔙 Orqaga":
        await state.clear(); await message.answer("Admin menyu:", reply_markup=admin_menu()); return
    try:
        reward = int(message.text.strip())
    except ValueError:
        await message.answer("❌ To'g'ri miqdor kiriting."); return
    await state.update_data(bonus_reward=reward)
    await state.set_state(AdminStates.create_bonus_code_expiry)
    await message.answer("📅 Tugash sanasini kiriting (YYYY-MM-DD) yoki o'tkazib yuboring:", reply_markup=skip_back_kb())

@router.message(AdminStates.create_bonus_code_expiry)
async def create_bc_expiry(message: Message, state: FSMContext):
    if message.text == "🔙 Orqaga":
        await state.clear(); await message.answer("Admin menyu:", reply_markup=admin_menu()); return
    expires_at = None if message.text == "⏭ O'tkazib yuborish" else message.text.strip() + "T23:59:59"
    data = await state.get_data()
    await create_bonus_code(data["bonus_code"], data["bonus_reward"], expires_at)
    await state.clear()
    await message.answer(
        f"✅ Bonus kod yaratildi!\n🔑 Kod: <code>{data['bonus_code']}</code>\n💰 Mukofot: {data['bonus_reward']} coin",
        reply_markup=admin_menu())

@router.message(F.text == "📋 Vazifa qo'shish")
async def add_task_start(message: Message, state: FSMContext):
    if message.from_user.id != ADMIN_ID: return
    await state.set_state(AdminStates.add_task_channel)
    await message.answer("📋 Kanal @username kiriting:", reply_markup=back_kb())

@router.message(AdminStates.add_task_channel)
async def add_task_ch(message: Message, state: FSMContext):
    if message.text == "🔙 Orqaga":
        await state.clear(); await message.answer("Admin menyu:", reply_markup=admin_menu()); return
    await state.update_data(task_channel=message.text.strip())
    await state.set_state(AdminStates.add_task_reward)
    await message.answer("💰 Mukofot miqdorini kiriting (coin):")

@router.message(AdminStates.add_task_reward)
async def add_task_rw(message: Message, state: FSMContext):
    if message.text == "🔙 Orqaga":
        await state.clear(); await message.answer("Admin menyu:", reply_markup=admin_menu()); return
    try:
        reward = int(message.text.strip())
    except ValueError:
        await message.answer("❌ To'g'ri miqdor kiriting."); return
    await state.update_data(task_reward=reward)
    await state.set_state(AdminStates.add_task_max_users)
    await message.answer("👥 Maksimal foydalanuvchi sonini kiriting:")

@router.message(AdminStates.add_task_max_users)
async def add_task_max(message: Message, state: FSMContext):
    if message.text == "🔙 Orqaga":
        await state.clear(); await message.answer("Admin menyu:", reply_markup=admin_menu()); return
    try:
        max_users = int(message.text.strip())
    except ValueError:
        await message.answer("❌ To'g'ri son kiriting."); return
    data = await state.get_data()
    await add_task(data["task_channel"], data["task_reward"], max_users)
    await state.clear()
    await message.answer(
        f"✅ Vazifa qo'shildi!\n📢 Kanal: {data['task_channel']}\n💰 Mukofot: {data['task_reward']} coin\n👥 Max: {max_users}",
        reply_markup=admin_menu())

@router.message(F.text == "✏️ Referral postini tahrirlash")
async def edit_ref_start(message: Message, state: FSMContext):
    if message.from_user.id != ADMIN_ID: return
    await state.set_state(AdminStates.edit_referral_post)
    await message.answer("✏️ Yangi referral matnini kiriting:", reply_markup=back_kb())

@router.message(AdminStates.edit_referral_post)
async def edit_ref_text(message: Message, state: FSMContext):
    if message.text == "🔙 Orqaga":
        await state.clear(); await message.answer("Admin menyu:", reply_markup=admin_menu()); return
    await state.update_data(ref_text=message.text)
    await state.set_state(AdminStates.edit_referral_post_image)
    await message.answer("📸 Rasm yuboring yoki o'tkazib yuboring:", reply_markup=skip_back_kb())

@router.message(AdminStates.edit_referral_post_image)
async def edit_ref_image(message: Message, state: FSMContext):
    if message.text == "🔙 Orqaga":
        await state.clear(); await message.answer("Admin menyu:", reply_markup=admin_menu()); return
    data = await state.get_data()
    image = message.photo[-1].file_id if message.photo else None
    await update_referral_post(data["ref_text"], image)
    await state.clear()
    await message.answer("✅ Referral posti yangilandi!", reply_markup=admin_menu())

@router.message(F.text == "📢 Reklama kanali")
async def view_orders(message: Message):
    if message.from_user.id != ADMIN_ID: return
    orders = await get_all_orders()
    if not orders:
        await message.answer("📢 Hali reklama buyurtmalari yo'q."); return
    text = "📢 <b>Reklama buyurtmalari</b>\n\n"
    for o in orders:
        text += f"#{o['order_id']} | {o['channel']} | {o['current_subs']}/{o['target_subs']} | 👤 {o['user_id']} | {o['status']}\n"
    await message.answer(text)

@router.message(F.text == "💳 To'lov kanal tugmasi")
async def payment_ch_btn_start(message: Message, state: FSMContext):
    if message.from_user.id != ADMIN_ID: return
    await state.set_state(AdminStates.edit_payment_channel_btn)
    await message.answer("💳 To'lov tarixi kanali @username kiriting:", reply_markup=back_kb())

@router.message(AdminStates.edit_payment_channel_btn)
async def payment_ch_btn_save(message: Message, state: FSMContext):
    if message.text == "🔙 Orqaga":
        await state.clear(); await message.answer("Admin menyu:", reply_markup=admin_menu()); return
    channel = message.text.strip()
    try:
        chat = await message.bot.get_chat(channel)
        title = chat.title or channel
    except Exception:
        title = channel
    await set_payment_history_channel(channel, title)
    await state.clear()
    await message.answer(f"✅ To'lov tarixi kanali saqlandi: {title}", reply_markup=admin_menu())

# ═══════════════════════ KONKURS ADMIN ═══════════════════════

@router.message(F.text == "🎯 Konkursni boshqarish")
async def contest_admin(message: Message, state: FSMContext):
    if message.from_user.id != ADMIN_ID: return
    await state.clear()
    await message.answer("🎯 <b>Konkursni boshqarish</b>", reply_markup=contest_admin_menu())

@router.message(F.text == "➕ Konkurs yaratish")
async def create_contest_start(message: Message, state: FSMContext):
    if message.from_user.id != ADMIN_ID: return
    await state.set_state(AdminStates.create_contest_text)
    await message.answer("➕ Konkurs matnini kiriting:", reply_markup=back_kb())

@router.message(AdminStates.create_contest_text)
async def create_contest_text(message: Message, state: FSMContext):
    if message.text == "🔙 Orqaga":
        await state.clear(); await message.answer("Admin menyu:", reply_markup=contest_admin_menu()); return
    await state.update_data(contest_text=message.text)
    await state.set_state(AdminStates.create_contest_image)
    await message.answer("📸 Rasm yuboring (yoki o'tkazib yuboring):", reply_markup=skip_back_kb())

@router.message(AdminStates.create_contest_image)
async def create_contest_image(message: Message, state: FSMContext):
    if message.text == "🔙 Orqaga":
        await state.clear(); await message.answer("Admin menyu:", reply_markup=contest_admin_menu()); return
    if message.text == "⏭ O'tkazib yuborish":
        await state.update_data(contest_image=None)
    elif message.photo:
        await state.update_data(contest_image=message.photo[-1].file_id)
    else:
        await message.answer("❌ Rasm yuboring yoki o'tkazib yuboring."); return
    await state.set_state(AdminStates.create_contest_channels)
    await message.answer("📢 Homiy kanallarni kiriting (har biri yangi qatorda @username):", reply_markup=back_kb())

@router.message(AdminStates.create_contest_channels)
async def create_contest_channels(message: Message, state: FSMContext):
    if message.text == "🔙 Orqaga":
        await state.clear(); await message.answer("Admin menyu:", reply_markup=contest_admin_menu()); return
    channels = [ch.strip() if ch.strip().startswith("@") else f"@{ch.strip()}" for ch in message.text.split("\n") if ch.strip()]
    data = await state.get_data()
    contest_id = await create_contest(data["contest_text"], data.get("contest_image"), channels)
    await state.clear()
    await message.answer(
        f"✅ <b>Konkurs yaratildi!</b>\n\n🆔 ID: {contest_id}\n📢 Kanallar: {', '.join(channels)}",
        reply_markup=contest_admin_menu())

@router.message(F.text == "📄 Konkursni ko'rish")
async def view_contest(message: Message):
    if message.from_user.id != ADMIN_ID: return
    contest = await get_active_contest()
    if not contest:
        await message.answer("❌ Faol konkurs yo'q."); return
    channels = json.loads(contest["channels"])
    await message.answer(
        f"📄 <b>Faol konkurs</b>\n\n🆔 ID: {contest['contest_id']}\n📝 Matn: {contest['post_text'][:200]}\n"
        f"📢 Kanallar: {', '.join(channels)}\n👥 Ishtirokchilar: <b>{contest['participant_count']}</b> ta")

@router.message(F.text == "📊 Ishtirokchilar ro'yxati")
async def participants_list(message: Message):
    if message.from_user.id != ADMIN_ID: return
    contest = await get_active_contest()
    if not contest:
        await message.answer("❌ Faol konkurs yo'q."); return
    participants = json.loads(contest["participants"])
    if not participants:
        await message.answer("👥 Hali ishtirokchi yo'q."); return
    text = f"👥 <b>Ishtirokchilar ({len(participants)} ta)</b>\n\n"
    for i, uid in enumerate(participants[:50], 1):
        text += f"{i}. <code>{uid}</code>\n"
    if len(participants) > 50:
        text += f"\n...va yana {len(participants) - 50} ta"
    await message.answer(text)

@router.message(F.text == "❌ Konkursni yopish")
async def close_contest_cmd(message: Message):
    if message.from_user.id != ADMIN_ID: return
    await close_contest()
    await message.answer("✅ Barcha faol konkurslar yopildi.")

@router.message(F.text == "✏️ Konkurs postini tahrirlash")
async def edit_contest_start(message: Message, state: FSMContext):
    if message.from_user.id != ADMIN_ID: return
    contest = await get_active_contest()
    if not contest:
        await message.answer("❌ Faol konkurs yo'q."); return
    await state.update_data(edit_contest_id=contest["contest_id"])
    await state.set_state(AdminStates.edit_contest_post)
    await message.answer("✏️ Yangi konkurs matnini kiriting:", reply_markup=back_kb())

@router.message(AdminStates.edit_contest_post)
async def edit_contest_save(message: Message, state: FSMContext):
    if message.text == "🔙 Orqaga":
        await state.clear(); await message.answer("Admin menyu:", reply_markup=contest_admin_menu()); return
    data = await state.get_data()
    await update_contest_post(data.get("edit_contest_id"), message.text)
    await state.clear()
    await message.answer("✅ Konkurs posti yangilandi!", reply_markup=contest_admin_menu())

@router.message(F.text == "🏆 G'olibni e'lon qilish")
async def announce_winner(message: Message):
    if message.from_user.id != ADMIN_ID: return
    contest = await get_active_contest()
    if not contest:
        await message.answer("❌ Faol konkurs yo'q."); return
    winner = await get_contest_winner(contest["contest_id"])
    if not winner:
        await message.answer("❌ Hali hech kim ball to'plamagan."); return
    username = f"@{winner['username']}" if winner["username"] else f"#{winner['referrer_id']}"
    winner_text = (f"🏆 <b>Konkurs yakunlandi!</b>\n\n🎉 G'olib: <b>{username}</b>\n"
                   f"⭐ To'plagan balli: <b>{winner['total_points']}</b>\n\nTabriklaymiz! 🥳")
    all_users = await get_all_users()
    sent = failed = 0
    for uid in all_users:
        try:
            await message.bot.send_message(uid, winner_text)
            sent += 1
        except Exception:
            failed += 1
        await asyncio.sleep(0.05)
    await close_contest()
    await message.answer(f"✅ G'olib e'lon qilindi!\n📤 Yuborildi: {sent}\n❌ Xatolik: {failed}",
        reply_markup=contest_admin_menu())

# ═══════════════════════ BROADCAST ═══════════════════════

@router.message(F.text == "🚫 Foydalanuvchini ban")
async def ban_start(message: Message, state: FSMContext):
    if message.from_user.id != ADMIN_ID: return
    await state.set_state(AdminStates.ban_user)
    await message.answer("🚫 Ban qilmoqchi bo'lgan foydalanuvchi @username yoki ID kiriting:", reply_markup=back_kb())

@router.message(AdminStates.ban_user)
async def ban_user_handler(message: Message, state: FSMContext):
    if message.text == "🔙 Orqaga":
        await state.clear(); await message.answer("Admin menyu:", reply_markup=admin_menu()); return
    text = message.text.strip()
    target = None
    if text.startswith("@"):
        target = await get_user_by_username(text[1:])
    else:
        try:
            target = await get_user(int(text))
        except ValueError:
            pass
    if not target:
        await message.answer("❌ Foydalanuvchi topilmadi."); return
    if target["user_id"] == ADMIN_ID:
        await message.answer("❌ Adminni ban qilib bo'lmaydi."); return
    await ban_user(target["user_id"])
    try:
        await message.bot.send_message(target["user_id"], "🚫 Siz botdan bloklandingiz.")
    except Exception:
        pass
    await state.clear()
    username = f"@{target['username']}" if target["username"] else f"#{target['user_id']}"
    await message.answer(f"✅ {username} ban qilindi.", reply_markup=admin_menu())

@router.message(F.text == "✅ Foydalanuvchini unban")
async def unban_start(message: Message, state: FSMContext):
    if message.from_user.id != ADMIN_ID: return
    await state.set_state(AdminStates.unban_user)
    await message.answer("✅ Unban qilmoqchi bo'lgan foydalanuvchi @username yoki ID kiriting:", reply_markup=back_kb())

@router.message(AdminStates.unban_user)
async def unban_user_handler(message: Message, state: FSMContext):
    if message.text == "🔙 Orqaga":
        await state.clear(); await message.answer("Admin menyu:", reply_markup=admin_menu()); return
    text = message.text.strip()
    target = None
    if text.startswith("@"):
        target = await get_user_by_username(text[1:])
    else:
        try:
            target = await get_user(int(text))
        except ValueError:
            pass
    if not target:
        await message.answer("❌ Foydalanuvchi topilmadi."); return
    await unban_user(target["user_id"])
    try:
        await message.bot.send_message(target["user_id"], "✅ Siz botdan blokingiz olib tashlandi!")
    except Exception:
        pass
    await state.clear()
    username = f"@{target['username']}" if target["username"] else f"#{target['user_id']}"
    await message.answer(f"✅ {username} unban qilindi.", reply_markup=admin_menu())

@router.message(F.text.in_({"📝 Post yuborish", "📝 Post yuborish (Admin)"}))
async def broadcast_start(message: Message, state: FSMContext):
    if message.from_user.id != ADMIN_ID: return
    await state.set_state(AdminStates.broadcast_text)
    await message.answer("📝 <b>Post yuborish</b>\n\nHTML formatida matn kiriting:", reply_markup=back_kb())

@router.message(AdminStates.broadcast_text)
async def broadcast_text_input(message: Message, state: FSMContext):
    if message.text == "🔙 Orqaga":
        await state.clear(); await message.answer("Admin menyu:", reply_markup=admin_menu()); return
    await state.update_data(broadcast_text=message.text)
    await state.set_state(AdminStates.broadcast_channels)
    await message.answer("📤 Qayerga?\n• <code>all</code> — barcha foydalanuvchilarga\n• <code>@kanal</code> — kanalga",
        reply_markup=back_kb())

@router.message(AdminStates.broadcast_channels)
async def broadcast_send(message: Message, state: FSMContext):
    if message.text == "🔙 Orqaga":
        await state.clear(); await message.answer("Admin menyu:", reply_markup=admin_menu()); return
    data = await state.get_data()
    text = data.get("broadcast_text", "")
    target = message.text.strip()
    await state.clear()
    await message.answer("⏳ Yuborilmoqda...")
    sent = failed = 0
    if target.lower() == "all":
        for uid in await get_all_users():
            try:
                await message.bot.send_message(uid, text)
                sent += 1
            except Exception:
                failed += 1
            await asyncio.sleep(0.05)
    else:
        try:
            await message.bot.send_message(target, text)
            sent += 1
        except Exception:
            failed += 1
    await message.answer(f"✅ Yuborish yakunlandi!\n📤 Yuborildi: {sent}\n❌ Xatolik: {failed}", reply_markup=admin_menu())

# ─────────────────────────── ASOSIY FUNKSIYA ───────────────────────────

async def main():
    await init_db()
    logger.info("Database initialized")

    bot = Bot(token=BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = Dispatcher(storage=MemoryStorage())
    dp.message.middleware(BanMiddleware())
    dp.callback_query.middleware(BanMiddleware())
    dp.include_router(router)

    await bot.delete_webhook(drop_pending_updates=True)
    logger.info("Bot polling started")

    try:
        await dp.start_polling(bot)
    finally:
        await bot.session.close()
        logger.info("Bot stopped")


if __name__ == "__main__":
    asyncio.run(main())
