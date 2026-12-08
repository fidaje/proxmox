import logging
import os
import asyncio
import proxmox

from telegram import BotCommand, InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardMarkup, Update
from telegram.error import BadRequest
from telegram.ext import Application, CallbackQueryHandler, CommandHandler, ContextTypes, MessageHandler, filters
from dotenv import load_dotenv

load_dotenv()

logging.basicConfig(format='%(asctime)s - %(name)s - %(levelname)s - %(message)s', level=logging.INFO)
logger = logging.getLogger(__name__)

TELEGRAM_TOKEN = os.getenv('TELEGRAM_TOKEN')
try:
    AUTHORIZED_USER_IDs = [int(os.getenv(key)) for key in os.environ if key.startswith('AUTHORIZED_USER_ID')]
except ValueError:
    logger.error("One or more AUTHORIZED_USER_ID values in the .env file are not valid.")
    AUTHORIZED_USER_IDs = []
TELEGRAM_CT = os.getenv('TELEGRAM_CT')

# Labels of the persistent keyboard shown under the message box.
BTN_LIST = "📋 List"
BTN_CONTAINERS = "📦 Containers"
BTN_VMS = "🖥️ VMs"
BTN_INFO = "ℹ️ Info"
BTN_CHANGE = "🔄 Change"
BTN_HELP = "❓ Help"

MAIN_MENU = ReplyKeyboardMarkup(
    [
        [BTN_LIST, BTN_CONTAINERS, BTN_VMS],
        [BTN_INFO, BTN_CHANGE, BTN_HELP],
    ],
    resize_keyboard=True,
    is_persistent=True,
    input_field_placeholder="Choose an option",
)

# Commands listed in the bot's "Menu" button next to the message box.
BOT_COMMANDS = [
    BotCommand("list", "Status of all containers and VMs"),
    BotCommand("containers", "Status of containers"),
    BotCommand("vms", "Status of virtual machines"),
    BotCommand("info", "System information"),
    BotCommand("change", "Start or stop a VM/container"),
    BotCommand("shutdown", "Shut down the Proxmox host"),
    BotCommand("help", "Show the help message"),
]


def authorized_user(func):
    async def wrapper(update: Update, context) -> None:
        # effective_chat works for both text messages and inline button taps (callback queries).
        if update.effective_chat and update.effective_chat.id in AUTHORIZED_USER_IDs:
            return await func(update, context)
        if update.callback_query:
            await update.callback_query.answer("You are not authorized to use this bot.", show_alert=True)
        elif update.effective_message:
            await update.effective_message.reply_text("You are not authorized to use this bot.")
    return wrapper


@authorized_user
async def status_all(update: Update, context) -> None:
    try:
        res = await asyncio.to_thread(proxmox.list_all)
        await update.message.reply_text(res)
    except Exception as e:
        logger.error(f"Error occurred while fetching all status: {e}")
        await update.message.reply_text("⚠️ An error occurred while fetching status.\nServer may be offline or there might be an issue with the Proxmox API.")

@authorized_user
async def status_containers(update: Update, context) -> None:
    try:
        res = await asyncio.to_thread(proxmox.list_containers)
        await update.message.reply_text(res)
    except Exception as e:
        logger.error(f"Error occurred while fetching container status: {e}")
        await update.message.reply_text("⚠️ An error occurred while fetching container status.")

@authorized_user
async def status_vms(update: Update, context) -> None:
    try:
        res = await asyncio.to_thread(proxmox.list_vms)
        await update.message.reply_text(res)
    except Exception as e:
        logger.error(f"Error occurred while fetching VM status: {e}")
        await update.message.reply_text("⚠️ An error occurred while fetching VM status.")


@authorized_user
async def summary(update: Update, context) -> None:
    try:
        res = await asyncio.to_thread(proxmox.summary)
        await update.message.reply_text(res)
    except Exception as e:
        logger.error(f"Error occurred while fetching system information: {e}")
        await update.message.reply_text("⚠️ An error occurred while fetching system information.")

async def apply_change(update: Update, vmid: str) -> None:
    if not vmid.isdigit():
        await update.message.reply_text("VMID must be a number")
        return

    if vmid == TELEGRAM_CT:
        await update.message.reply_text("You cannot change the status of this container.")
        return

    try:
        res = await asyncio.to_thread(proxmox.stop_or_start, int(vmid))
        await update.message.reply_text(f"Changing status of VMID: {vmid}\n{res}")
    except Exception as e:
        logger.error(f"Error occurred while changing status of VMID {vmid}: {e}")
        await update.message.reply_text("⚠️ An error occurred while changing the status.")


CHANGE_MENU_TEXT = "Tap a container or VM to start or stop it.\n🟢 running · 🛑 stopped"


async def build_change_menu() -> InlineKeyboardMarkup:
    """One button per container/VM (except the bot's own container), plus a refresh button."""
    guests = await asyncio.to_thread(proxmox.list_guests)
    rows = []
    for g in guests:
        if str(g['vmid']) == TELEGRAM_CT:
            continue
        icon = "📦" if g['type'] == 'lxc' else "🖥️"
        state = "🟢" if g['status'] == 'running' else "🛑"
        rows.append([InlineKeyboardButton(f"{icon} {g['vmid']}: {g['name']} {state}", callback_data=f"toggle:{g['vmid']}")])
    rows.append([InlineKeyboardButton("🔄 Refresh", callback_data="toggle:refresh")])
    return InlineKeyboardMarkup(rows)


@authorized_user
async def change_status(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if context.args:
        await apply_change(update, ' '.join(context.args))
    else:
        await change_button(update, context)


@authorized_user
async def change_button(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        markup = await build_change_menu()
    except Exception as e:
        logger.error(f"Error occurred while fetching all status: {e}")
        await update.message.reply_text("⚠️ An error occurred while fetching status.")
        return
    await update.message.reply_text(CHANGE_MENU_TEXT, reply_markup=markup)


@authorized_user
async def change_toggle(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    target = query.data.split(":", 1)[1]
    header = ""

    if target != "refresh":
        if target == TELEGRAM_CT:
            await query.answer("You cannot change the status of this container.", show_alert=True)
            return
        try:
            res = await asyncio.to_thread(proxmox.stop_or_start, int(target))
            header = f"{res or f'VMID {target} not found.'}\n\n"
        except Exception as e:
            logger.error(f"Error occurred while changing status of VMID {target}: {e}")
            header = "⚠️ An error occurred while changing the status.\n\n"

    await query.answer()
    try:
        markup = await build_change_menu()
    except Exception as e:
        logger.error(f"Error occurred while fetching all status: {e}")
        await query.edit_message_text(f"{header}⚠️ An error occurred while fetching status.")
        return
    try:
        await query.edit_message_text(f"{header}{CHANGE_MENU_TEXT}", reply_markup=markup)
    except BadRequest as e:
        # Refresh with nothing changed: Telegram refuses an identical edit.
        if "not modified" not in str(e).lower():
            raise


@authorized_user
async def unknown_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("Use the menu below or /help.", reply_markup=MAIN_MENU)


SHUTDOWN_CONFIRM = InlineKeyboardMarkup([[
    InlineKeyboardButton("✅ Yes, shut down", callback_data="shutdown:yes"),
    InlineKeyboardButton("❌ Cancel", callback_data="shutdown:no"),
]])


@authorized_user
async def shutdown_system(update: Update, context: ContextTypes.DEFAULT_TYPE):
    # /shutdown only asks; the node is shut down from shutdown_confirm.
    await update.message.reply_text(
        "⚠️ Do you really want to shut down the Proxmox host?\n"
        "All VMs and containers, including this bot, will go offline.",
        reply_markup=SHUTDOWN_CONFIRM,
    )


@authorized_user
async def shutdown_confirm(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    if query.data != "shutdown:yes":
        await query.edit_message_text("Shutdown cancelled.")
        return

    # Remove the buttons first so a second tap cannot send the command twice.
    await query.edit_message_text("⏳ Shutting down…")
    try:
        res = await asyncio.to_thread(proxmox.shutdown_system)
        await query.edit_message_text(res)
    except Exception as e:
        logger.error(f"Error occurred while shutting down the system: {e}")
        await query.edit_message_text("⚠️ An error occurred while shutting down the system.")


@authorized_user
async def help(update: Update, context) -> None:
    help_text = (
        "Available commands:\n"
        "/list - Show the status of all containers and virtual machines\n"
        "/containers - Show the status of containers\n"
        "/vms - Show the status of virtual machines\n"
        "/info - Show system information\n"
        "/change - Pick a VM or container to start or stop (or /change <vmid>)\n"
        "/shutdown - Shut down the Proxmox host system\n"
        "/help - Show this help message \n"
        "\nYou can also use the buttons below."
    )
    await update.message.reply_text(help_text, reply_markup=MAIN_MENU)


async def post_init(application: Application) -> None:
    await application.bot.set_my_commands(BOT_COMMANDS)


def main() -> None:
    
    application = Application.builder().token(TELEGRAM_TOKEN).post_init(post_init).build()

    application.add_handler(CommandHandler("list", status_all))
    application.add_handler(CommandHandler("containers", status_containers))
    application.add_handler(CommandHandler("vms", status_vms))
    application.add_handler(CommandHandler("info", summary))
    application.add_handler(CommandHandler("change", change_status))
    application.add_handler(CommandHandler("shutdown", shutdown_system))
    application.add_handler(CommandHandler("help", help))
    application.add_handler(CommandHandler("start", help))

    # Persistent keyboard buttons
    application.add_handler(MessageHandler(filters.Text([BTN_LIST]), status_all))
    application.add_handler(MessageHandler(filters.Text([BTN_CONTAINERS]), status_containers))
    application.add_handler(MessageHandler(filters.Text([BTN_VMS]), status_vms))
    application.add_handler(MessageHandler(filters.Text([BTN_INFO]), summary))
    application.add_handler(MessageHandler(filters.Text([BTN_CHANGE]), change_button))
    application.add_handler(MessageHandler(filters.Text([BTN_HELP]), help))
    application.add_handler(CallbackQueryHandler(shutdown_confirm, pattern=r"^shutdown:(yes|no)$"))
    application.add_handler(CallbackQueryHandler(change_toggle, pattern=r"^toggle:(\d+|refresh)$"))
    # Any other plain text: show the menu again
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, unknown_text))

    # Without an explicit list Telegram reuses the bot's last saved one, which may be
    # message-only: then taps on inline buttons (callback queries) never reach the bot.
    application.run_polling(allowed_updates=Update.ALL_TYPES)



if __name__ == '__main__':
    main()
