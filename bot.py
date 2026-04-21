import requests
from telegram import Update
from telegram.ext import ApplicationBuilder, CommandHandler, ContextTypes

TOKEN = "8619222181:AAHXzGYneQfa3mX2Gj1jkBp7n3wb8p9VBvg"

async def lag(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if len(context.args) == 0:
        await update.message.reply_text("Nhập tc. Ví dụ: /lag 1234567")
        return

    tc = context.args[0]

    url = f"https://ob53-apis.onrender.com/lagsquad?tc={tc}"

    try:
        res = requests.get(url)
        data = res.json()

        if data.get("status") == "success":
            msg = f"🗿 Ok rồi bro 😎 | TC: {tc} | Kết quả: thành công"
        else:
            msg = f"🗿 Lỗi rồi bro 😢 | TC: {tc} | Kết quả: thất bại"

        await update.message.reply_text(msg)

    except:
        await update.message.reply_text("❌ API lỗi")

print("Bot đang chạy...")

app = ApplicationBuilder().token(TOKEN).build()
app.add_handler(CommandHandler("lag", lag))

app.run_polling()