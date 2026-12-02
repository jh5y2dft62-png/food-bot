import asyncio
import json
import os
from aiohttp import web
from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage

from data import FOODS, DISHES, MEAL_LABELS, DAYS, dish_macros

BOT_TOKEN = os.getenv("BOT_TOKEN", "ВСТАВЬ_СВОЙ_ТОКЕН")
STORAGE_FILE = "users.json"

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher(storage=MemoryStorage())

# ---------- Хранилище пользователей ----------
def load_users():
    if os.path.exists(STORAGE_FILE):
        with open(STORAGE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}

def save_users(users):
    with open(STORAGE_FILE, "w", encoding="utf-8") as f:
        json.dump(users, f, ensure_ascii=False, indent=2)

users = load_users()

def get_user(uid: int):
    uid = str(uid)
    if uid not in users:
        users[uid] = {
            "sex": None, "age": None, "weight": None, "height": None,
            "activity": 1.375, "goal": "maintain",
            "norm": {"kcal": 0, "p": 0, "f": 0, "c": 0},
            "menu": [{"breakfast": None, "lunch": None, "snack": None, "dinner": None} for _ in range(7)],
            "diary": []
        }
        save_users(users)
    return users[uid]

# ---------- Состояния ----------
class Profile(StatesGroup):
    sex = State()
    age = State()
    weight = State()
    height = State()
    activity = State()
    goal = State()

class DiaryState(StatesGroup):
    waiting_grams = State()

# ---------- Расчёт нормы ----------
def calc_norm(u):
    if not (u["weight"] and u["height"] and u["age"]):
        return
    sex, age, w, h = u["sex"], u["age"], u["weight"], u["height"]
    act, goal = u["activity"], u["goal"]

    bmr = (10*w + 6.25*h - 5*age + 5) if sex == "m" else (10*w + 6.25*h - 5*age - 161)
    tdee = bmr * act
    target = tdee
    if goal == "cut": target = tdee * 0.80
    if goal == "bulk": target = tdee * 1.15

    u["norm"] = {
        "kcal": round(target),
        "p": round(target * 0.30 / 4),
        "f": round(target * 0.25 / 9),
        "c": round(target * 0.45 / 4),
    }
    save_users(users)

# ---------- Клавиатуры ----------
def main_menu():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="👤 Мои данные", callback_data="profile")],
        [InlineKeyboardButton(text="📊 Моя норма", callback_data="norm")],
        [InlineKeyboardButton(text="🍽 Меню на неделю", callback_data="week")],
        [InlineKeyboardButton(text="📝 Дневник питания", callback_data="diary")],
    ])

def back_menu():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⬅️ В меню", callback_data="main")]
    ])

def sex_kb():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="Мужской", callback_data="sex_m")],
        [InlineKeyboardButton(text="Женский", callback_data="sex_f")],
    ])

def activity_kb():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="Сидячий", callback_data="act_1.2")],
        [InlineKeyboardButton(text="Лёгкая (1-3 дня)", callback_data="act_1.375")],
        [InlineKeyboardButton(text="Средняя (3-5 дней)", callback_data="act_1.55")],
        [InlineKeyboardButton(text="Высокая (6-7 дней)", callback_data="act_1.725")],
        [InlineKeyboardButton(text="Очень высокая", callback_data="act_1.9")],
    ])

def goal_kb():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="Похудеть (−20%)", callback_data="goal_cut")],
        [InlineKeyboardButton(text="Поддерживать", callback_data="goal_maintain")],
        [InlineKeyboardButton(text="Набрать массу (+15%)", callback_data="goal_bulk")],
    ])

def days_kb():
    rows = []
    row = []
    for i, d in enumerate(DAYS):
        row.append(InlineKeyboardButton(text=d, callback_data=f"day_{i}"))
        if len(row) == 4:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append([InlineKeyboardButton(text="🤖 Автоподбор недели", callback_data="auto_week")])
    rows.append([InlineKeyboardButton(text="⬅️ В меню", callback_data="main")])
    return InlineKeyboardMarkup(inline_keyboard=rows)

def meals_kb(day_idx):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=f"Завтрак: {_dish_name(day_idx,'breakfast')}", callback_data=f"pick_{day_idx}_breakfast")],
        [InlineKeyboardButton(text=f"Обед: {_dish_name(day_idx,'lunch')}", callback_data=f"pick_{day_idx}_lunch")],
        [InlineKeyboardButton(text=f"Перекус: {_dish_name(day_idx,'snack')}", callback_data=f"pick_{day_idx}_snack")],
        [InlineKeyboardButton(text=f"Ужин: {_dish_name(day_idx,'dinner')}", callback_data=f"pick_{day_idx}_dinner")],
        [InlineKeyboardButton(text="🤖 Автоподбор дня", callback_data=f"auto_day_{day_idx}")],
        [InlineKeyboardButton(text="⬅️ К дням", callback_data="week")],
    ])

def dishes_kb(day_idx, meal_key):
    rows = [[InlineKeyboardButton(text="— не выбрано —", callback_data=f"set_{day_idx}_{meal_key}_0")]]
    for i, d in enumerate(DISHES[meal_key]):
        rows.append([InlineKeyboardButton(text=d["name"], callback_data=f"set_{day_idx}_{meal_key}_{i}")])
    rows.append([InlineKeyboardButton(text="⬅️ Назад", callback_data=f"day_{day_idx}")])
    return InlineKeyboardMarkup(inline_keyboard=rows)

def diary_kb():
    rows = []
    for i, (name, _) in enumerate(FOODS.items()):
        rows.append([InlineKeyboardButton(text=name, callback_data=f"food_{i}")])
    rows.append([InlineKeyboardButton(text="🧹 Сбросить день", callback_data="diary_reset")])
    rows.append([InlineKeyboardButton(text="⬅️ В меню", callback_data="main")])
    return InlineKeyboardMarkup(inline_keyboard=rows)

_user_for_kb = None
def _dish_name(day_idx, meal_key):
    if _user_for_kb is None:
        return "—"
    d = _user_for_kb["menu"][day_idx][meal_key]
    return d["name"][:20] if d else "—"

# ---------- Хендлеры ----------
@dp.message(CommandStart())
async def start(msg: Message):
    get_user(msg.from_user.id)
    await msg.answer(
        "Привет! Я помогу рассчитать норму калорий, собрать меню на неделю и вести дневник питания.\n\n"
        "Начни с «Мои данные».",
        reply_markup=main_menu()
    )

@dp.callback_query(F.data == "main")
async def cb_main(call: CallbackQuery):
    await call.message.edit_text("Главное меню:", reply_markup=main_menu())
    await call.answer()

@dp.callback_query(F.data == "profile")
async def cb_profile(call: CallbackQuery, state: FSMContext):
    await state.set_state(Profile.sex)
    await call.message.edit_text("Укажи свой пол:", reply_markup=sex_kb())
    await call.answer()

@dp.callback_query(Profile.sex, F.data.startswith("sex_"))
async def set_sex(call: CallbackQuery, state: FSMContext):
    u = get_user(call.from_user.id)
    u["sex"] = call.data.split("_")[1]
    save_users(users)
    await state.set_state(Profile.age)
    await call.message.edit_text("Возраст (лет):")
    await call.answer()

@dp.message(Profile.age)
async def set_age(msg: Message, state: FSMContext):
    try:
        age = int(msg.text)
        if not (14 <= age <= 90): raise ValueError
    except:
        await msg.answer("Введи число от 14 до 90.")
        return
    u = get_user(msg.from_user.id)
    u["age"] = age
    save_users(users)
    await state.set_state(Profile.weight)
    await msg.answer("Вес (кг):")

@dp.message(Profile.weight)
async def set_weight(msg: Message, state: FSMContext):
    try:
        w = float(msg.text.replace(",", "."))
        if not (30 <= w <= 250): raise ValueError
    except:
        await msg.answer("Введи вес от 30 до 250 кг.")
        return
    u = get_user(msg.from_user.id)
    u["weight"] = w
    save_users(users)
    await state.set_state(Profile.height)
    await msg.answer("Рост (см):")

@dp.message(Profile.height)
async def set_height(msg: Message, state: FSMContext):
    try:
        h = float(msg.text.replace(",", "."))
        if not (120 <= h <= 230): raise ValueError
    except:
        await msg.answer("Введи рост от 120 до 230 см.")
        return
    u = get_user(msg.from_user.id)
    u["height"] = h
    save_users(users)
    await state.set_state(Profile.activity)
    await msg.answer("Уровень активности:", reply_markup=activity_kb())

@dp.callback_query(Profile.activity, F.data.startswith("act_"))
async def set_activity(call: CallbackQuery, state: FSMContext):
    u = get_user(call.from_user.id)
    u["activity"] = float(call.data.split("_")[1])
    save_users(users)
    await state.set_state(Profile.goal)
    await call.message.edit_text("Цель:", reply_markup=goal_kb())
    await call.answer()

@dp.callback_query(Profile.goal, F.data.startswith("goal_"))
async def set_goal(call: CallbackQuery, state: FSMContext):
    u = get_user(call.from_user.id)
    u["goal"] = call.data.split("_")[1]
    save_users(users)
    calc_norm(u)
    await state.clear()
    await call.message.edit_text(
        f"Готово! Твоя норма:\n"
        f"🔥 {u['norm']['kcal']} ккал\n"
        f"🥩 Б {u['norm']['p']} · 🧈 Ж {u['norm']['f']} · 🍞 У {u['norm']['c']}",
        reply_markup=back_menu()
    )
    await call.answer()

@dp.callback_query(F.data == "norm")
async def cb_norm(call: CallbackQuery):
    u = get_user(call.from_user.id)
    if u["norm"]["kcal"] == 0:
        await call.message.edit_text("Сначала заполни «Мои данные».", reply_markup=back_menu())
    else:
        await call.message.edit_text(
            f"Твоя норма на день:\n"
            f"🔥 {u['norm']['kcal']} ккал\n"
            f"🥩 Белки: {u['norm']['p']} г\n"
            f"🧈 Жиры: {u['norm']['f']} г\n"
            f"🍞 Углеводы: {u['norm']['c']} г",
            reply_markup=back_menu()
        )
    await call.answer()

@dp.callback_query(F.data == "week")
async def cb_week(call: CallbackQuery):
    await call.message.edit_text("Выбери день:", reply_markup=days_kb())
    await call.answer()

@dp.callback_query(F.data.startswith("day_"))
async def cb_day(call: CallbackQuery):
    global _user_for_kb
    day_idx = int(call.data.split("_")[1])
    u = get_user(call.from_user.id)
    _user_for_kb = u
    text = f"📅 {DAYS[day_idx]}\n\n"
    total = {"kcal":0,"p":0,"f":0,"c":0}
    for meal_key, label in MEAL_LABELS.items():
        d = u["menu"][day_idx][meal_key]
        if d:
            m = dish_macros(d)
            total["kcal"] += m["kcal"]; total["p"] += m["p"]; total["f"] += m["f"]; total["c"] += m["c"]
            text += f"{label}: {d['name']} — {round(m['kcal'])} ккал\n"
        else:
            text += f"{label}: —\n"
    text += f"\nИтого: {round(total['kcal'])} ккал (норма {u['norm']['kcal']})\n"
    text += f"Б {round(total['p'])} · Ж {round(total['f'])} · У {round(total['c'])}"
    await call.message.edit_text(text, reply_markup=meals_kb(day_idx))
    await call.answer()

@dp.callback_query(F.data.startswith("pick_"))
async def cb_pick(call: CallbackQuery):
    _, day_idx, meal_key = call.data.split("_")
    day_idx = int(day_idx)
    await call.message.edit_text(
        f"Выбери блюдо на {MEAL_LABELS[meal_key].lower()}:",
        reply_markup=dishes_kb(day_idx, meal_key)
    )
    await call.answer()

@dp.callback_query(F.data.startswith("set_"))
async def cb_set(call: CallbackQuery):
    global _user_for_kb
    _, day_idx, meal_key, idx = call.data.split("_")
    day_idx = int(day_idx); idx = int(idx)
    u = get_user(call.from_user.id)
    if idx == 0:
        u["menu"][day_idx][meal_key] = None
    else:
        d = DISHES[meal_key][idx-1]
        u["menu"][day_idx][meal_key] = {"name": d["name"], "items": [list(x) for x in d["items"]]}
    save_users(users)
    _user_for_kb = u
    await cb_day(call)

def pick_best_day(u, day_idx):
    if u["norm"]["kcal"] == 0:
        return False
    nk, np_, nf, nc = u["norm"]["kcal"], u["norm"]["p"], u["norm"]["f"], u["norm"]["c"]
    best, best_score = None, float("inf")
    for bf in DISHES["breakfast"]:
        for ln in DISHES["lunch"]:
            for sn in DISHES["snack"]:
                for dn in DISHES["dinner"]:
                    m = [dish_macros(x) for x in (bf, ln, sn, dn)]
                    k = sum(x["kcal"] for x in m)
                    p = sum(x["p"] for x in m)
                    f = sum(x["f"] for x in m)
                    c = sum(x["c"] for x in m)
                    score = (abs(k-nk)/nk*2 + abs(p-np_)/np_ + abs(f-nf)/nf + abs(c-nc)/nc)
                    if score < best_score:
                        best_score = score
                        best = (bf, ln, sn, dn, k)
    if best:
        for key, d in zip(["breakfast","lunch","snack","dinner"], best[:4]):
            u["menu"][day_idx][key] = {"name": d["name"], "items": [list(x) for x in d["items"]]}
        save_users(users)
        return True
    return False

@dp.callback_query(F.data.startswith("auto_day_"))
async def cb_auto_day(call: CallbackQuery):
    day_idx = int(call.data.split("_")[2])
    u = get_user(call.from_user.id)
    ok = pick_best_day(u, day_idx)
    if not ok:
        await call.answer("Сначала заполни норму.", show_alert=True)
        return
    await cb_day(call)

@dp.callback_query(F.data == "auto_week")
async def cb_auto_week(call: CallbackQuery):
    u = get_user(call.from_user.id)
    if u["norm"]["kcal"] == 0:
        await call.answer("Сначала заполни норму.", show_alert=True)
        return
    for i in range(7):
        pick_best_day(u, i)
    await call.message.edit_text("Готово! Меню на неделю подобрано. Выбери день:", reply_markup=days_kb())
    await call.answer()

@dp.callback_query(F.data == "diary")
async def cb_diary(call: CallbackQuery):
    u = get_user(call.from_user.id)
    total = {"kcal":0,"p":0,"f":0,"c":0}
    lines = []
    for e in u["diary"]:
        lines.append(f"{e['name']} — {e['grams']} г ({round(e['kcal'])} ккал)")
        for k in total: total[k] += e[k]
    text = "📝 Дневник за день:\n\n" + ("\n".join(lines) if lines else "Пока пусто.") + \
           f"\n\nИтого: {round(total['kcal'])} ккал\nБ {round(total['p'])} · Ж {round(total['f'])} · У {round(total['c'])}" + \
           f"\n\nНорма: {u['norm']['kcal']} ккал"
    await call.message.edit_text(text, reply_markup=diary_kb())
    await call.answer()

@dp.callback_query(F.data.startswith("food_"))
async def cb_food(call: CallbackQuery, state: FSMContext):
    idx = int(call.data.split("_")[1])
    name = list(FOODS.keys())[idx]
    await state.update_data(food_name=name)
    await state.set_state(DiaryState.waiting_grams)
    await call.message.edit_text(f"{name}: сколько грамм?")
    await call.answer()

@dp.message(DiaryState.waiting_grams)
async def add_food(msg: Message, state: FSMContext):
    try:
        grams = float(msg.text.replace(",", "."))
        if grams <= 0: raise ValueError
    except:
        await msg.answer("Введи число грамм.")
        return
    data = await state.get_data()
    name = data["food_name"]
    food = FOODS[name]
    k = grams / 100
    entry = {
        "name": name, "grams": grams,
        "kcal": food["kcal"]*k, "p": food["p"]*k, "f": food["f"]*k, "c": food["c"]*k
    }
    u = get_user(msg.from_user.id)
    u["diary"].append(entry)
    save_users(users)
    await state.clear()
    await msg.answer(f"Добавлено: {name} — {grams} г ({round(entry['kcal'])} ккал).", reply_markup=main_menu())

@dp.callback_query(F.data == "diary_reset")
async def cb_diary_reset(call: CallbackQuery):
    u = get_user(call.from_user.id)
    u["diary"] = []
    save_users(users)
    await call.answer("Дневник за день очищен.")
    await cb_diary(call)

# ==========================================
# НОВЫЙ БЛОК ДЛЯ RENDER (ВЕБ-СЕРВЕР И ЗАПУСК)
# ==========================================
async def handle(request):
    return web.Response(text="Bot is running!")

async def main():
    # Запускаем фоновый веб-сервер, чтобы Render видел открытый порт
    app = web.Application()
    app.router.add_get("/", handle)
    runner = web.AppRunner(app)
    await runner.setup()
    port = int(os.environ.get("PORT", 8080))
    site = web.TCPSite(runner, '0.0.0.0', port)
    await site.start()
    print(f"Web server started on port {port}")

    # Запускаем самого бота
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
