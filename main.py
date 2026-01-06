import logging
import os
import json
import random
import asyncio
import sys
from telegram import Update, ReplyKeyboardMarkup, InlineKeyboardMarkup, InlineKeyboardButton, ReplyKeyboardRemove
from telegram.ext import (
    Application,
    ContextTypes,
    CommandHandler,
    MessageHandler,
    ConversationHandler,
    CallbackQueryHandler,
    filters,
)

# === НАСТРОЙКИ ===
logging.basicConfig(format="%(asctime)s - %(name)s - %(levelname)s - %(message)s", level=logging.INFO)

ADMIN_USER_ID = 6846296506  # ← Убедись, что это твой ID

# Состояния
(NAME, AGE, GENDER, SEEKING_GENDER, DESCRIPTION, SEEKING, DISTRICT, PHOTO, EDIT_FIELD, EDIT_WAIT_VALUE) = range(10)

GENDERS = ["Мужской", "Женский"]
BASE_SEEKING_OPTIONS = ["Общение", "Отношения"]  # "Пошлость" убрана
DISTRICTS = [
    "КПД", "Восточный район", "Мыс", "Лесобаза", "Центр",
    "Южный микрорайон", "Заречный", "Другой"
]

DATA_FILE = "profiles.json"
PHOTO_DIR = "profiles"

profiles = {}
likes = {}
mutual = set()

# === ВСПОМОГАТЕЛЬНЫЕ ФУНКЦИИ ===
def get_main_menu_keyboard(user_id=None):
    base_buttons = [["🔍 Смотреть анкеты", "👤 Мой профиль", "✏️ Редактировать профиль"]]
    if user_id == ADMIN_USER_ID:
        base_buttons[0].append("🔄 Перезапустить бота")
    return ReplyKeyboardMarkup(base_buttons, resize_keyboard=True)

def get_edit_fields_keyboard():
    return ReplyKeyboardMarkup([
        ["Имя", "Возраст", "Пол"],
        ["Кого ищу", "Цель", "Район"],
        ["Описание", "Фото"],
        ["❌ Отмена"]
    ], resize_keyboard=True)

def get_seeking_options(user_gender, seeking_gender):
    if user_gender == seeking_gender:
        return ["Общение"]
    else:
        return BASE_SEEKING_OPTIONS

def save_data():
    serializable = {}
    for uid, data in profiles.items():
        serializable[str(uid)] = {k: v for k, v in data.items()}
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(serializable, f, ensure_ascii=False, indent=2)

def load_data():
    global profiles, likes
    if not os.path.exists(DATA_FILE):
        return
    try:
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            raw = json.load(f)
        profiles = {}
        likes = {}
        for uid_str, data in raw.items():
            uid = int(uid_str)
            profiles[uid] = data
            likes[uid] = set()
    except Exception as e:
        logging.error(f"Ошибка загрузки данных: {e}")

# === ПРОФИЛЬ ===
async def show_own_profile(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if user_id not in profiles:
        await update.message.reply_text("Сначала зарегистрируйся через /start")
        return
    await _send_profile(update, context, user_id, reply_markup=get_main_menu_keyboard(user_id))

async def _send_profile(update: Update, context: ContextTypes.DEFAULT_TYPE, user_id: int, reply_markup=None):
    p = profiles[user_id]
    gender_emoji = "👨" if p["gender"] == "Мужской" else "👩"
    seeking_gender_display = "Мужчин" if p["seeking_gender"] == "Мужской" else "Женщин"
    caption = (
        f"👤 {p['name']}, {p['age']} лет\n"
        f"{gender_emoji} Пол: {p['gender']}\n"
        f"📍 Район: {p['district']}\n"
        f"🎯 Ищу: {seeking_gender_display} ({p['seeking']})\n"
        f"💬 О себе:\n{p['description']}"
    )
    photo_path = p.get("photo_path")
    if photo_path and os.path.exists(photo_path):
        with open(photo_path, "rb") as photo:
            if update.message:
                await update.message.reply_photo(photo=photo, caption=caption, reply_markup=reply_markup)
            else:
                await update.callback_query.message.reply_photo(photo=photo, caption=caption, reply_markup=reply_markup)
    else:
        msg_target = update.message or update.callback_query.message
        await msg_target.reply_text(caption, reply_markup=reply_markup)

# === ПЕРЕЗАПУСК БОТА ===
async def handle_restart_button(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_USER_ID:
        return

    user_ids = []
    if os.path.exists(DATA_FILE):
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            try:
                raw = json.load(f)
                user_ids = [int(uid) for uid in raw.keys()]
            except:
                pass

    notify_msg = "🔄 Бот скоро перезапустится. Все данные сохранены!\nПосле перезапуска просто нажми /start."

    success = 0
    for uid in user_ids:
        try:
            await context.bot.send_message(chat_id=uid, text=notify_msg)
            success += 1
        except Exception as e:
            logging.warning(f"Не удалось уведомить {uid}: {e}")

    await update.message.reply_text(f"✅ Уведомление отправлено {success} пользователям. Перезапуск через 3 секунды...")
    await asyncio.sleep(3)
    await context.application.shutdown()
    sys.exit(0)

# === РЕДАКТИРОВАНИЕ ПРОФИЛЯ ===
async def edit_profile_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if user_id not in profiles:
        await update.message.reply_text("Сначала зарегистрируйся!")
        return ConversationHandler.END

    await update.message.reply_text(
        "Выбери, что хочешь изменить:",
        reply_markup=get_edit_fields_keyboard()
    )
    return EDIT_FIELD

async def edit_field_selected(update: Update, context: ContextTypes.DEFAULT_TYPE):
    choice = update.message.text
    if choice == "❌ Отмена":
        await update.message.reply_text("Редактирование отменено.", reply_markup=get_main_menu_keyboard(update.effective_user.id))
        return ConversationHandler.END

    field_map = {
        "Имя": "name",
        "Возраст": "age",
        "Пол": "gender",
        "Кого ищу": "seeking_gender",
        "Цель": "seeking",
        "Район": "district",
        "Описание": "description",
        "Фото": "photo"
    }

    if choice not in field_map:
        await update.message.reply_text("Выбери поле из списка.")
        return EDIT_FIELD

    context.user_data["edit_field"] = field_map[choice]
    field_names = {
        "name": "имя",
        "age": "возраст",
        "gender": "пол",
        "seeking_gender": "кого ищешь",
        "seeking": "цель знакомства",
        "district": "район",
        "description": "описание",
        "photo": "фотографию"
    }

    if choice == "Пол":
        keyboard = [[g] for g in GENDERS]
        await update.message.reply_text("Выбери новый пол:", reply_markup=ReplyKeyboardMarkup(keyboard, one_time_keyboard=True))
    elif choice == "Кого ищу":
        keyboard = [["Мужчин", "Женщин"]]
        await update.message.reply_text("Кого теперь ищешь?", reply_markup=ReplyKeyboardMarkup(keyboard, one_time_keyboard=True))
    elif choice == "Цель":
        user_id = update.effective_user.id
        p = profiles[user_id]
        opts = get_seeking_options(p["gender"], p["seeking_gender"])
        keyboard = [[opt] for opt in opts]
        await update.message.reply_text("Выбери новую цель:", reply_markup=ReplyKeyboardMarkup(keyboard, one_time_keyboard=True))
    elif choice == "Район":
        keyboard = [[d] for d in DISTRICTS]
        await update.message.reply_text("Выбери новый район:", reply_markup=ReplyKeyboardMarkup(keyboard, one_time_keyboard=True))
    elif choice == "Фото":
        await update.message.reply_text("Отправь новую фотографию:", reply_markup=ReplyKeyboardRemove())
    else:
        await update.message.reply_text(f"Введи новое {field_names[field_map[choice]]}:", reply_markup=ReplyKeyboardRemove())

    return EDIT_WAIT_VALUE

async def edit_value_received(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    field = context.user_data["edit_field"]
    p = profiles[user_id]

    if field == "photo":
        if not update.message.photo:
            await update.message.reply_text("Пожалуйста, отправь фото.")
            return EDIT_WAIT_VALUE
        photo_file = await update.message.photo[-1].get_file()
        photo_path = f"{PHOTO_DIR}/{user_id}.jpg"
        await photo_file.download_to_drive(photo_path)
        p["photo_path"] = photo_path
    elif field == "age":
        if not update.message.text.isdigit():
            await update.message.reply_text("Возраст должен быть числом.")
            return EDIT_WAIT_VALUE
        age = int(update.message.text)
        if age < 14:
            await update.message.reply_text("Минимальный возраст — 14 лет.")
            return EDIT_WAIT_VALUE
        p["age"] = age
    elif field == "gender":
        if update.message.text not in GENDERS:
            await update.message.reply_text("Выбери пол из списка.")
            return EDIT_WAIT_VALUE
        p["gender"] = update.message.text
        opts = get_seeking_options(p["gender"], p["seeking_gender"])
        if p["seeking"] not in opts:
            p["seeking"] = opts[0]
    elif field == "seeking_gender":
        text = update.message.text
        if text not in ["Мужчин", "Женщин"]:
            await update.message.reply_text("Выбери из вариантов.")
            return EDIT_WAIT_VALUE
        p["seeking_gender"] = "Мужской" if text == "Мужчин" else "Женский"
        opts = get_seeking_options(p["gender"], p["seeking_gender"])
        if p["seeking"] not in opts:
            p["seeking"] = opts[0]
    elif field == "seeking":
        opts = get_seeking_options(p["gender"], p["seeking_gender"])
        if update.message.text not in opts:
            keyboard = [[opt] for opt in opts]
            await update.message.reply_text("Выбери допустимую цель:", reply_markup=ReplyKeyboardMarkup(keyboard, one_time_keyboard=True))
            return EDIT_WAIT_VALUE
        p["seeking"] = update.message.text
    elif field == "district":
        if update.message.text not in DISTRICTS:
            await update.message.reply_text("Выбери район из списка.")
            return EDIT_WAIT_VALUE
        p["district"] = update.message.text
    else:
        p[field] = update.message.text.strip()

    profiles[user_id] = p
    save_data()
    await update.message.reply_text("✅ Изменения сохранены!", reply_markup=get_main_menu_keyboard(user_id))
    await _send_profile(update, context, user_id)
    return ConversationHandler.END

# === РЕГИСТРАЦИЯ ===
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if user_id in profiles:
        await update.message.reply_text("Ты уже зарегистрирован!", reply_markup=get_main_menu_keyboard(user_id))
        return ConversationHandler.END

    await update.message.reply_text("Укажи своё имя:", reply_markup=ReplyKeyboardRemove())
    return NAME

async def name(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["name"] = update.message.text.strip()
    await update.message.reply_text("Сколько тебе лет?")
    return AGE

async def age(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text
    if not text.isdigit():
        await update.message.reply_text("Пожалуйста, введи возраст цифрами.")
        return AGE
    age_num = int(text)
    if age_num < 14:
        await update.message.reply_text("Ботом могут пользоваться только с 14 лет.")
        return AGE
    context.user_data["age"] = age_num
    keyboard = [[g] for g in GENDERS]
    await update.message.reply_text("Твой пол:", reply_markup=ReplyKeyboardMarkup(keyboard, one_time_keyboard=True))
    return GENDER

async def gender(update: Update, context: ContextTypes.DEFAULT_TYPE):
    g = update.message.text
    if g not in GENDERS:
        await update.message.reply_text("Выбери пол из списка.")
        return GENDER
    context.user_data["gender"] = g
    keyboard = [["Мужчин", "Женщин"]]
    await update.message.reply_text("Кого ты ищешь?", reply_markup=ReplyKeyboardMarkup(keyboard, one_time_keyboard=True))
    return SEEKING_GENDER

async def seeking_gender(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text
    if text not in ["Мужчин", "Женщин"]:
        await update.message.reply_text("Пожалуйста, выбери: Мужчин или Женщин.")
        return SEEKING_GENDER
    seeking_gender_val = "Мужской" if text == "Мужчин" else "Женский"
    context.user_data["seeking_gender"] = seeking_gender_val

    opts = get_seeking_options(context.user_data["gender"], seeking_gender_val)
    keyboard = [[opt] for opt in opts]
    await update.message.reply_text("Что ты ищешь?", reply_markup=ReplyKeyboardMarkup(keyboard, one_time_keyboard=True))
    return SEEKING

async def seeking(update: Update, context: ContextTypes.DEFAULT_TYPE):
    opts = get_seeking_options(context.user_data["gender"], context.user_data["seeking_gender"])
    if update.message.text not in opts:
        keyboard = [[opt] for opt in opts]
        await update.message.reply_text("Выбери допустимый вариант.", reply_markup=ReplyKeyboardMarkup(keyboard, one_time_keyboard=True))
        return SEEKING
    context.user_data["seeking"] = update.message.text
    keyboard = [[d] for d in DISTRICTS]
    await update.message.reply_text("Из какого ты района Тюмени?", reply_markup=ReplyKeyboardMarkup(keyboard, one_time_keyboard=True))
    return DISTRICT

async def district(update: Update, context: ContextTypes.DEFAULT_TYPE):
    choice = update.message.text
    if choice not in DISTRICTS:
        await update.message.reply_text("Выбери район из списка.")
        return DISTRICT
    context.user_data["district"] = choice
    await update.message.reply_text("Отправь свою фотографию:")
    return PHOTO

async def photo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    photo_file = await update.message.photo[-1].get_file()
    photo_path = f"{PHOTO_DIR}/{user_id}.jpg"
    await photo_file.download_to_drive(photo_path)

    profiles[user_id] = {
        "name": context.user_data["name"],
        "age": context.user_data["age"],
        "gender": context.user_data["gender"],
        "seeking_gender": context.user_data["seeking_gender"],
        "description": context.user_data.get("description", "Не указано"),
        "seeking": context.user_data["seeking"],
        "district": context.user_data["district"],
        "photo_path": photo_path,
        "username": update.effective_user.username,
    }
    likes[user_id] = set()
    save_data()

    await update.message.reply_text("✅ Профиль создан!", reply_markup=get_main_menu_keyboard(user_id))
    await _send_profile(update, context, user_id)
    return ConversationHandler.END

# === ПРОСМОТР АНКЕТ ===
async def browse_profiles(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if user_id not in profiles:
        await update.message.reply_text("Сначала зарегистрируйся через /start")
        return

    my_profile = profiles[user_id]
    my_age = my_profile["age"]
    desired_gender = my_profile["seeking_gender"]

    if my_age == 14:
        allowed_ages = {14, 15, 16}
    else:
        allowed_ages = {my_age - 1, my_age, my_age + 1}

    all_possible = [
        uid for uid, prof in profiles.items()
        if uid != user_id
        and prof["gender"] == desired_gender
        and prof["age"] in allowed_ages
    ]

    not_viewed = [uid for uid in all_possible if uid not in likes[user_id]]

    if not all_possible:
        await update.message.reply_text(
            "В Тюмени пока нет анкет по твоим предпочтениям 😢\n"
            "Пригласи друзей — пусть регистрируются!\n\n"
            "🔗 https://t.me/amcharik_bot"
        )
        return

    if not not_viewed:
        await update.message.reply_text(
            "Ты просмотрел все доступные анкеты! 🎉\n"
            "Пригласи друзей — пусть регистрируются, а они приведут своих друзей!\n\n"
            "🔗 https://t.me/amcharik_bot"
        )
        return

    target_id = random.choice(not_viewed)
    context.user_data["viewing"] = target_id

    p = profiles[target_id]
    gender_emoji = "👨" if p["gender"] == "Мужской" else "👩"
    caption = (
        f"{gender_emoji} {p['name']}, {p['age']} лет\n"
        f"📍 {p['district']}\n"
        f"🎯 {p['seeking']}\n"
        f"💬 {p['description']}"
    )

    # ✅ УБРАНА КНОПКА "Главная"
    keyboard = [
        [
            InlineKeyboardButton("❤️ Лайк", callback_data=f"like_{target_id}"),
            InlineKeyboardButton("👎 Дизлайк", callback_data=f"dislike_{target_id}")
        ]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)

    photo_path = p.get("photo_path")
    if photo_path and os.path.exists(photo_path):
        with open(photo_path, "rb") as photo:
            await update.message.reply_photo(photo=photo, caption=caption, reply_markup=reply_markup)
    else:
        await update.message.reply_text(caption, reply_markup=reply_markup)

# === ОБРАБОТКА НАЖАТИЙ ===
async def handle_reaction_and_back(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    user_id = update.effective_user.id
    data = query.data

    # === ОТВЕТ НА ЛАЙК ===
    if data.startswith("reply_like_"):
        liker_id = int(data.split("_")[2])
        likes[user_id].add(liker_id)

        try:
            p = profiles[user_id]
            gender_emoji = "👨" if p["gender"] == "Мужской" else "👩"
            msg = f"💌 {gender_emoji} {p['name']} ответил(а) лайком на твой лайк!"
            await context.bot.send_message(chat_id=liker_id, text=msg)
        except Exception as e:
            logging.warning(f"Не удалось уведомить {liker_id}: {e}")

        if user_id in likes.get(liker_id, set()):
            pair = frozenset({user_id, liker_id})
            if pair not in mutual:
                mutual.add(pair)
                u1 = await context.bot.get_chat(user_id)
                u2 = await context.bot.get_chat(liker_id)
                us1 = f"@{u1.username}" if u1.username else "нет @username"
                us2 = f"@{u2.username}" if u2.username else "нет @username"
                try:
                    await context.bot.send_message(user_id, f"🔥 Взаимный лайк! Пиши: {us2}")
                    await context.bot.send_message(liker_id, f"🔥 Взаимный лайк! Пиши: {us1}")
                except Exception as e:
                    logging.error(f"Ошибка mutual: {e}")

        await query.message.reply_text("✅ Ты ответил(а) лайком!")
        context.user_data.clear()
        await browse_profiles(update, context)
        return

    if data.startswith("reply_dislike_"):
        liker_id = int(data.split("_")[2])
        # ❌ НЕ добавляем в likes — анкета может появиться снова
        try:
            liker_name = profiles.get(liker_id, {}).get("name", "Аноним")
            await context.bot.send_message(
                chat_id=liker_id,
                text=f"😔 {liker_name}, твой лайк не получил взаимности."
            )
        except Exception as e:
            logging.warning(f"Не удалось уведомить {liker_id}: {e}")

        await query.message.reply_text("Анкета проигнорирована.")
        context.user_data.clear()
        await browse_profiles(update, context)
        return

    # === ОБЫЧНЫЕ ДЕЙСТВИЯ ===
    if data.startswith("dislike_"):
        target_id = int(data.split("_")[1])
        # ❌ НЕ добавляем в likes — анкета может появиться снова
        await query.message.reply_text("Анкета пропущена.")
        context.user_data.clear()
        await browse_profiles(update, context)
        return

    if data.startswith("like_"):
        target_id = int(data.split("_")[1])
        # ✅ Лайк — запоминаем, чтобы не спамить
        likes[user_id].add(target_id)

        try:
            p = profiles[user_id]
            gender_emoji = "👨" if p["gender"] == "Мужской" else "👩"
            msg = (
                f"❤️ Тебе поставили лайк!\n"
                f"{gender_emoji} {p['name']}, {p['age']} лет, {p['district']}\n"
                f"🎯 {p['seeking']}\n"
                f"💬 {p['description']}"
            )
            reply_markup = InlineKeyboardMarkup([
                [
                    InlineKeyboardButton("❤️ Ответить лайком", callback_data=f"reply_like_{user_id}"),
                    InlineKeyboardButton("👎 Игнорировать", callback_data=f"reply_dislike_{user_id}")
                ]
            ])
            photo_path = p.get("photo_path")
            if photo_path and os.path.exists(photo_path):
                with open(photo_path, "rb") as photo:
                    await context.bot.send_photo(
                        chat_id=target_id,
                        photo=photo,
                        caption=msg,
                        reply_markup=reply_markup
                    )
            else:
                await context.bot.send_message(
                    chat_id=target_id,
                    text=msg,
                    reply_markup=reply_markup
                )
        except Exception as e:
            logging.warning(f"Не удалось отправить лайк {target_id}: {e}")

        if user_id in likes.get(target_id, set()):
            pair = frozenset({user_id, target_id})
            if pair not in mutual:
                mutual.add(pair)
                u1 = await context.bot.get_chat(user_id)
                u2 = await context.bot.get_chat(target_id)
                us1 = f"@{u1.username}" if u1.username else "нет @username"
                us2 = f"@{u2.username}" if u2.username else "нет @username"
                try:
                    await context.bot.send_message(user_id, f"🔥 Взаимный лайк! Пиши: {us2}")
                    await context.bot.send_message(target_id, f"🔥 Взаимный лайк! Пиши: {us1}")
                except Exception as e:
                    logging.error(f"Ошибка mutual: {e}")

        await query.message.reply_text("✅ Лайк отправлен!")
        context.user_data.clear()
        await browse_profiles(update, context)
        return

# === ОТМЕНА ===
async def cancel_edit(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    await update.message.reply_text("Редактирование отменено.", reply_markup=get_main_menu_keyboard(user_id))
    return ConversationHandler.END

# === ЗАПУСК ===
def main():
    TOKEN = "7754479830:AAGW2yUIooWg6giAQlcgo2wvYb3-G-Wkuhk"
    application = Application.builder().token(TOKEN).build()

    load_data()
    os.makedirs(PHOTO_DIR, exist_ok=True)

    reg_handler = ConversationHandler(
        entry_points=[CommandHandler("start", start)],
        states={
            NAME: [MessageHandler(filters.TEXT & ~filters.COMMAND, name)],
            AGE: [MessageHandler(filters.TEXT & ~filters.COMMAND, age)],
            GENDER: [MessageHandler(filters.TEXT & ~filters.COMMAND, gender)],
            SEEKING_GENDER: [MessageHandler(filters.TEXT & ~filters.COMMAND, seeking_gender)],
            SEEKING: [MessageHandler(filters.TEXT & ~filters.COMMAND, seeking)],
            DISTRICT: [MessageHandler(filters.TEXT & ~filters.COMMAND, district)],
            PHOTO: [MessageHandler(filters.PHOTO, photo)],
        },
        fallbacks=[CommandHandler("cancel", cancel_edit)],
    )

    edit_handler = ConversationHandler(
        entry_points=[
            CommandHandler("edit", edit_profile_start),
            MessageHandler(filters.Regex("^✏️ Редактировать профиль$"), edit_profile_start),
        ],
        states={
            EDIT_FIELD: [MessageHandler(filters.TEXT & ~filters.COMMAND, edit_field_selected)],
            EDIT_WAIT_VALUE: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, edit_value_received),
                MessageHandler(filters.PHOTO, edit_value_received),
            ],
        },
        fallbacks=[MessageHandler(filters.Regex("^❌ Отмена$"), cancel_edit)],
    )

    application.add_handler(reg_handler)
    application.add_handler(edit_handler)
    application.add_handler(MessageHandler(filters.Regex("^🔍 Смотреть анкеты$"), browse_profiles))
    application.add_handler(MessageHandler(filters.Regex("^👤 Мой профиль$"), show_own_profile))
    application.add_handler(MessageHandler(filters.Regex("^🔄 Перезапустить бота$"), handle_restart_button))
    application.add_handler(CommandHandler("profile", show_own_profile))
    application.add_handler(CallbackQueryHandler(handle_reaction_and_back))

    application.run_polling()

if __name__ == "__main__":
    main()