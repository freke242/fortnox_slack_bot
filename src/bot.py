"""
Fortnox Slack Bot
A Slack bot that integrates with Fortnox API to provide inventory information
"""
import os
import sys
import logging
import requests
import base64
import threading
import time
from datetime import datetime
from dotenv import load_dotenv

# Load environment variables FIRST (before importing our modules)
load_dotenv()

from slack_bolt import App
from slack_bolt.adapter.socket_mode import SocketModeHandler
from src.fortnox_client import FortnoxClient, FortnoxRateLimitError
from src.token_manager import TokenManager
from src.socket_watchdog import run_watchdog
from src.reconnect_backoff import ReconnectBackoff
from src.startup_refresh import attempt_startup_refresh
from src.health import HealthState, start_health_server
from src.token_reload import ReadOnlyTokenReloader
from src.status_report import format_status
from src import __version__

# Configure logging with split streams for Railway
# INFO/DEBUG → stdout (blue), ERROR/WARNING/CRITICAL → stderr (red)

class StdoutFilter(logging.Filter):
    """Only allow INFO and DEBUG to stdout"""
    def filter(self, record):
        return record.levelno < logging.WARNING

class StderrFilter(logging.Filter):
    """Only allow WARNING, ERROR, and CRITICAL to stderr"""
    def filter(self, record):
        return record.levelno >= logging.WARNING

# Create handlers
stdout_handler = logging.StreamHandler(sys.stdout)
stdout_handler.setLevel(logging.DEBUG)
stdout_handler.addFilter(StdoutFilter())

stderr_handler = logging.StreamHandler(sys.stderr)
stderr_handler.setLevel(logging.WARNING)
stderr_handler.addFilter(StderrFilter())

# Configure root logger
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[stdout_handler, stderr_handler]
)
logger = logging.getLogger(__name__)

# Initialize Slack app
app = App(
    token=os.environ.get("SLACK_BOT_TOKEN"),
    signing_secret=os.environ.get("SLACK_SIGNING_SECRET")
)

# Global variable for Fortnox client (will be initialized after token refresh)
fortnox_client = None
current_access_token = None
token_manager = TokenManager()  # Manages persistent token storage
_refresh_lock = threading.Lock()  # Prevents concurrent token refresh attempts

# Health endpoint state + read-only token reloader (staging), wired at startup.
health_state = HealthState(version=__version__)
token_reloader = None
_current_handler = None


# Sentinel value to distinguish a dead/invalid token from a transient network error
_TOKEN_DEAD = object()


def refresh_fortnox_token():
    """
    Refresh the Fortnox access token using the refresh token.
    Updates the global fortnox_client with the new token.
    Also saves the new refresh token if Fortnox issues one (token rotation).
    
    Fallback behavior: If token from file is expired, tries environment variables.
    
    Returns:
        True if successful
        False if a transient/network error occurred (safe to retry)
        _TOKEN_DEAD sentinel if Fortnox returned 4xx (do NOT retry - token is burned)
    """
    if not _refresh_lock.acquire(blocking=False):
        logger.warning("⚠️  Token refresh already in progress, skipping duplicate attempt")
        return False
    try:
        return _do_refresh_fortnox_token()
    finally:
        _refresh_lock.release()


def _do_refresh_fortnox_token():
    """Inner refresh logic, called only when lock is held."""
    global fortnox_client, current_access_token

    logger.info("Refreshing Fortnox access token...")
    
    # Get refresh token from token manager (persistent storage)
    refresh_token = token_manager.get_refresh_token()
    token_source = "file"
    
    # Get credentials from environment
    client_id = os.environ.get("FORTNOX_CLIENT_ID")
    client_secret = os.environ.get("FORTNOX_CLIENT_SECRET")
    env_refresh_token = os.environ.get("FORTNOX_REFRESH_TOKEN")
    
    # Validate we have at least one refresh token source
    if not refresh_token and not env_refresh_token:
        logger.error("Missing required credentials for token refresh")
        logger.error("  - No FORTNOX_REFRESH_TOKEN in file or environment variables")
        logger.error("    Run: ./venv/bin/python get_fortnox_token.py")
        return False
    
    if not client_id or not client_secret:
        logger.error("Missing required credentials for token refresh")
        if not client_id:
            logger.error("  - FORTNOX_CLIENT_ID not set")
        if not client_secret:
            logger.error("  - FORTNOX_CLIENT_SECRET not set")
        return False
    
    # Use file token if available, otherwise fall back to env
    if not refresh_token:
        logger.warning("⚠️  No token in file, using environment variable")
        refresh_token = env_refresh_token
        token_source = "environment"
    
    # Create Basic Auth credentials
    credentials = f"{client_id}:{client_secret}"
    encoded_credentials = base64.b64encode(credentials.encode()).decode()
    
    try:
        # Make token refresh request
        response = requests.post(
            "https://apps.fortnox.se/oauth-v1/token",
            data={
                "grant_type": "refresh_token",
                "refresh_token": refresh_token
            },
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "Authorization": f"Basic {encoded_credentials}"
            },
            timeout=45
        )
        
        # Check response
        if response.status_code == 200:
            data = response.json()
            new_access_token = data.get("access_token")
            new_refresh_token = data.get("refresh_token")  # May be rotated by Fortnox
            
            if not new_access_token:
                logger.error("No access token in response")
                return False
            
            # CRITICAL: Save the new refresh token if Fortnox issued one
            # This is the fix for the "invalid_grant" error - tokens must be persisted
            if new_refresh_token:
                if new_refresh_token != refresh_token:
                    logger.info("🔄 Fortnox issued a new refresh token (rotation)")
                token_manager.save_tokens(new_access_token, new_refresh_token)
            else:
                # No new refresh token, just update access token
                token_manager.save_tokens(new_access_token, refresh_token)
            
            # Update in-memory access token
            current_access_token = new_access_token
            
            # Reinitialize Fortnox client with new token
            fortnox_client = FortnoxClient(
                access_token=current_access_token,
                client_secret=client_secret
            )
            
            # Initialize price lists (find HoReCa and load cache)
            try:
                fortnox_client.initialize_price_lists()
            except Exception as e:
                logger.warning(f"⚠️  Could not initialize price lists: {e}")
                logger.warning("Bot will use SalesPrice as fallback for kegs")
                # Don't fail startup - we can still function without price list
            
            logger.info("✅ Access token refreshed successfully")
            logger.info(f"   Token tail: ...{new_access_token[-4:]}")
            logger.info(f"   Expires in: {data.get('expires_in', 3600)} seconds")
            health_state.mark_token_refresh()
            
            return True
        else:
            # Check if this is an expired token error and we have a fallback
            if response.status_code == 400 and env_refresh_token and token_source == "file":
                response_data = response.json() if response.text else {}
                if response_data.get("error") == "invalid_grant":
                    logger.warning("⚠️  Token from file is expired, trying environment variable fallback...")
                    # Retry with environment variable token
                    try:
                        fallback_response = requests.post(
                            "https://apps.fortnox.se/oauth-v1/token",
                            data={
                                "grant_type": "refresh_token",
                                "refresh_token": env_refresh_token
                            },
                            headers={
                                "Content-Type": "application/x-www-form-urlencoded",
                                "Authorization": f"Basic {encoded_credentials}"
                            },
                            timeout=45
                        )
                        
                        if fallback_response.status_code == 200:
                            logger.info("✅ Successfully refreshed using environment variable fallback")
                            data = fallback_response.json()
                            new_access_token = data.get("access_token")
                            new_refresh_token = data.get("refresh_token")
                            
                            if not new_access_token:
                                logger.error("No access token in fallback response")
                                return False
                            
                            # Save tokens to storage for future use
                            if new_refresh_token:
                                token_manager.save_tokens(new_access_token, new_refresh_token)
                                logger.info("💾 Saved refreshed tokens to storage")
                            else:
                                token_manager.save_tokens(new_access_token, env_refresh_token)
                            
                            # Update in-memory token
                            current_access_token = new_access_token
                            
                            # Reinitialize Fortnox client
                            fortnox_client = FortnoxClient(
                                access_token=current_access_token,
                                client_secret=client_secret
                            )
                            
                            # Initialize price lists
                            try:
                                fortnox_client.initialize_price_lists()
                            except Exception as e:
                                logger.warning(f"⚠️  Could not initialize price lists: {e}")
                                logger.warning("Bot will use SalesPrice as fallback for kegs")
                            
                            logger.info("✅ Access token refreshed successfully (via fallback)")
                            logger.info(f"   Token tail: ...{new_access_token[-4:]}")
                            logger.info(f"   Expires in: {data.get('expires_in', 3600)} seconds")
                            health_state.mark_token_refresh()
                            
                            return True
                        else:
                            logger.error(f"❌ Fallback also failed: HTTP {fallback_response.status_code}")
                            logger.error(f"   Response: {fallback_response.text}")
                    except Exception as fallback_error:
                        logger.error(f"❌ Fallback attempt failed: {fallback_error}")
            
            logger.error(f"❌ Failed to refresh token: HTTP {response.status_code}")
            logger.error(f"   Response: {response.text}")
            if response.status_code < 500:
                return _TOKEN_DEAD  # 4xx = token is burned, do not retry
            return False  # 5xx = server error, safe to retry
            
    except requests.exceptions.Timeout as e:
        logger.critical(
            "🔴 CRITICAL: Timeout while refreshing Fortnox token (%s). "
            "A token rotation desync may have occurred: Fortnox may have "
            "invalidated the old refresh token and issued a new one that "
            "we never received. Automatic retries may fail with "
            "invalid_grant and lock us out.", e
        )
        try:
            admin_channel = os.environ.get("SLACK_ADMIN_CHANNEL_ID")
            if admin_channel:
                app.client.chat_postMessage(
                    channel=admin_channel,
                    text=(
                        "⚠️ :warning: *Fortnox token refresh timed out.* "
                        "A token rotation desync may have occurred — Fortnox "
                        "may have rotated the refresh token without us "
                        "receiving the new one. If automatic retries fail "
                        "with `invalid_grant`, manual re-authorization is "
                        "required: run `get_fortnox_token.py` and restart "
                        "the bot."
                    )
                )
            else:
                logger.warning(
                    "⚠️  SLACK_ADMIN_CHANNEL_ID not set - cannot send "
                    "admin alert about possible token rotation desync"
                )
        except Exception as slack_error:
            logger.error(f"❌ Failed to send admin alert to Slack: {slack_error}")
        return False  # Timeout, safe to retry (but desync is possible)
    except requests.exceptions.RequestException as e:
        logger.error(f"❌ Network error while refreshing token: {e}")
        return False  # Network error, safe to retry
    except Exception as e:
        logger.error(f"❌ Unexpected error during token refresh: {e}", exc_info=True)
        return False


def token_refresh_scheduler():
    """
    Background thread that refreshes the token every 50 minutes.
    Also refreshes the HoReCa price list cache to get latest prices.
    Retries up to 3 times (2 min apart) on transient/network errors only.
    Does NOT retry on 4xx errors (token is burned - retrying makes it worse).

    Fortnox token lifetimes (official):
      - Access token:  1 hour
      - Refresh token: 45 days (reset on each use via rotation)
    Even if the access token lapses, the refresh token remains valid for 45 days.
    """
    while True:
        time.sleep(50 * 60)  # Sleep for 50 minutes
        logger.info("⏰ Scheduled token refresh triggered (includes price cache refresh)")
        result = refresh_fortnox_token()
        if result is _TOKEN_DEAD:
            logger.error("🔴 Token is invalid/expired (4xx) - not retrying, requires re-authorization")
        elif not result:
            for attempt in range(1, 4):
                logger.warning(f"⚠️  Transient error, retrying in 2 min (attempt {attempt}/3)...")
                time.sleep(2 * 60)
                retry_result = refresh_fortnox_token()
                if retry_result is _TOKEN_DEAD:
                    logger.error("🔴 Token is dead after retry - requires re-authorization")
                    break
                if retry_result:
                    break
            else:
                logger.error("🔴 Token refresh failed after 3 retries - bot may stop working until next scheduled refresh")

def format_kegs_message(kegs: list, show_all: bool = False) -> str:
    """
    Format beer kegs list into a readable Slack message
    
    Args:
        kegs: List of keg dictionaries with name, abv, volume, quantity, reserved, and available
        show_all: If True, show 4 columns. If False, show 2 columns (default, mobile-friendly)
        
    Returns:
        Formatted message string
    """
    if not kegs:
        return "❌ No beer kegs found in stock."
    
    # Sort alphabetically by name
    sorted_kegs = sorted(kegs, key=lambda k: k['name'])
    
    total_kegs = len(sorted_kegs)
    total_quantity = sum(keg['quantity'] for keg in sorted_kegs)
    total_reserved = sum(keg['reserved'] for keg in sorted_kegs)
    
    # Get current timestamp
    current_time = datetime.now().strftime("%Y-%m-%d %H:%M")
    
    # Common header for both layouts
    message_lines = [
        f"🍺 *Antal fat i lager* ({total_kegs} sorter, {total_quantity} fat totalt, {total_reserved} reserverade)",
        f"_{current_time}_\n",
        "```"
    ]
    
    if show_all:
        # 5-column layout: Finns, Namn, ABV, Pris, Reserv., Totalt
        message_lines.extend([
            f"{'Namn':<20} {'ABV':>5} {'Pris':<7} {'Totalt':<6} {'Reserv.':<7} {'Tillg.':<6}",
            "-" * 56
        ])
        
        for keg in sorted_kegs:
            
            name = f"{keg['name']}"[:20]
            abv = f"{keg['abv']}"[:5]
            price = f"{int(keg['price'])} kr"[:7]
            total = f"{keg['quantity']}x{keg['volume']}"[:6]
            reserved = f"{keg['reserved']}x{keg['volume']}"[:7]
            available = f"{keg['available']}x{keg['volume']}"[:6]
            
            message_lines.append(
                f"{name:<20} {abv:>5} {price:>7} {total:>6} {reserved:>7} {available:>6}"
            )
    else:
        # 3-column layout: Finns, Namn, Pris (mobile-friendly, max 27 chars)
        message_lines.extend([
            f"{'Namn':<10} {'ABV':>5} {'Pris':>4} {'Tillg':>5} ",
            "-" * 27
        ])
        
        for keg in sorted_kegs:
            name = f"{keg['name']}"[:10]
            abv = f"{keg['abv']}"[:5]
            price = f"{int(keg['price'])}"[:4]
            available = f"{keg['available']}x{keg['volume']}"[:5]
            
            message_lines.append(
                f"{name:<10} {abv:>5} {price:>4} {available:>5}"
            )
    
    message_lines.append("```")
    
    return "\n".join(message_lines)


def format_cans_message(cans: list, show_all: bool = False) -> str:
    """
    Format beer cans list into a readable Slack message
    
    Args:
        cans: List of can dictionaries with name, abv, volume, boxes, and quantity
        show_all: If True, show 4 columns. If False, show 2 columns (default, mobile-friendly)
        
    Returns:
        Formatted message string
    """
    if not cans:
        return "❌ No beer cans found in stock."
    
    # Sort alphabetically by name
    sorted_cans = sorted(cans, key=lambda c: c['name'])
    
    total_cans = len(sorted_cans)
    total_boxes = sum(can['boxes'] for can in sorted_cans)
    total_reserved_boxes = sum(can['reserved_boxes'] for can in sorted_cans)
    
    # Get current timestamp
    current_time = datetime.now().strftime("%Y-%m-%d %H:%M")
    
    # Split cans based on label presence
    labeled_cans = []
    unlabeled_cans = []
    for can in sorted_cans:
        name_value = can.get('name', '')
        if name_value and 'utan etikett' in name_value.lower():
            unlabeled_cans.append(can)
        else:
            labeled_cans.append(can)

    def render_table(table_cans: list) -> list[str]:
        if not table_cans:
            return []

        lines = ["```"]
        if show_all:
            lines.extend([
                f"{'Namn':<20} {'ABV':>5} {'Pris':<6} {'Totalt':<6} {'Reserv.':<7} {'Tillg.':<6}",
                "-" * 55
            ])
            for can in table_cans:
                name = f"{can['name']}"[:20]
                abv = f"{can['abv']}"[:5]
                price = f"{int(can['price'])} kr"[:6]
                total = f"{can['boxes']}"[:6]
                reserved = f"{can['reserved_boxes']}"[:7]
                available = f"{can['available_boxes']}"[:6]
                lines.append(f"{name:<20} {abv:>5} {price:>6} {total:>6} {reserved:>7} {available:>6}")
        else:
            lines.extend([
                f"{'Namn':<10} {'ABV':>5} {'Pris':>4} {'Tillg':>5} ",
                "-" * 27
            ])
            for can in table_cans:
                name = f"{can['name']}"[:10]
                abv = f"{can['abv']}"[:5]
                price = f"{int(can['price'])}"[:4]
                available = f"{can['available_boxes']}"[:5]
                lines.append(f"{name:<10} {abv:>5} {price:>4} {available:>5}")
        lines.append("```")
        return lines

    # Common header for both layouts
    message_lines = [
        f"🥫 *Antal lock i lager* ({total_cans} sorter, {total_boxes} lock totalt varav {total_reserved_boxes} reserverade)",
        f"_{current_time}_\n"
    ]

    if labeled_cans:
        message_lines.extend(render_table(labeled_cans))

    if unlabeled_cans:
        message_lines.append("")
        message_lines.append("⚠️ *Burkar utan etikett*")
        message_lines.extend(render_table(unlabeled_cans))

    return "\n".join(message_lines)


@app.command("/fat")
def handle_fat_command(ack, command, respond):
    """
    Handle the /fat slash command
    Lists all beer kegs in stock from Fortnox (2 columns, mobile-friendly)
    
    Usage:
        /fat - Show beer kegs (Finns, Beskrivning)
    """
    # Acknowledge the command request
    ack()
    
    try:
        logger.info(f"Fat command received from user {command['user_name']}")
        
        # Fetch kegs from Fortnox
        respond("🔄 Fetching beer kegs from Fortnox...")
        kegs = _call_fortnox("get_beer_kegs_in_stock")
        
        # Format and send response (2 columns)
        message = format_kegs_message(kegs, show_all=False)
        respond(message)
        
    except FortnoxRateLimitError as e:
        logger.warning(f"Rate limit hit on fat command: {e}")
        respond("⚠️ **Fortnox API rate limit exceeded**\n\nWe've hit the maximum number of API requests. Please wait a few minutes and try again.")
    except Exception as e:
        logger.error(f"Error handling fat command: {e}", exc_info=True)
        respond(f"❌ Error fetching beer kegs: {str(e)}\nPlease check your Fortnox API credentials.")


@app.command("/fat-detaljerat")
def handle_fat_detaljerat_command(ack, command, respond):
    """
    Handle the /fat-detaljerat slash command
    Lists all beer kegs in stock from Fortnox with full details (4 columns)
    
    Usage:
        /fat-detaljerat - Show beer kegs with all columns
    """
    # Acknowledge the command request
    ack()
    
    try:
        logger.info(f"Fat-detaljerat command received from user {command['user_name']}")
        
        # Fetch kegs from Fortnox
        respond("🔄 Fetching beer kegs from Fortnox...")
        kegs = _call_fortnox("get_beer_kegs_in_stock")
        
        # Format and send response (4 columns)
        message = format_kegs_message(kegs, show_all=True)
        respond(message)
        
    except FortnoxRateLimitError as e:
        logger.warning(f"Rate limit hit on fat-detaljerat command: {e}")
        respond("⚠️ **Fortnox API rate limit exceeded**\n\nWe've hit the maximum number of API requests. Please wait a few minutes and try again.")
    except Exception as e:
        logger.error(f"Error handling fat-detaljerat command: {e}", exc_info=True)
        respond(f"❌ Error fetching beer kegs: {str(e)}\nPlease check your Fortnox API credentials.")


@app.command("/burk")
def handle_burk_command(ack, command, respond):
    """
    Handle the /burk slash command
    Lists all beer cans in stock from Fortnox (2 columns, mobile-friendly)
    
    Usage:
        /burk - Show beer cans (Finns, Beskrivning)
    """
    # Acknowledge the command request
    ack()
    
    try:
        logger.info(f"Burk command received from user {command['user_name']}")
        
        # Fetch cans from Fortnox
        respond("🔄 Fetching beer cans from Fortnox...")
        cans = _call_fortnox("get_beer_cans_in_stock")
        
        # Format and send response (2 columns)
        message = format_cans_message(cans, show_all=False)
        respond(message)
        
    except FortnoxRateLimitError as e:
        logger.warning(f"Rate limit hit on burk command: {e}")
        respond("⚠️ **Fortnox API rate limit exceeded**\n\nWe've hit the maximum number of API requests. Please wait a few minutes and try again.")
    except Exception as e:
        logger.error(f"Error handling burk command: {e}", exc_info=True)
        respond(f"❌ Error fetching beer cans: {str(e)}\nPlease check your Fortnox API credentials.")


@app.command("/burk-detaljerat")
def handle_burk_detaljerat_command(ack, command, respond):
    """
    Handle the /burk-detaljerat slash command
    Lists all beer cans in stock from Fortnox with full details (4 columns)
    
    Usage:
        /burk-detaljerat - Show beer cans with all columns
    """
    # Acknowledge the command request
    ack()
    
    try:
        logger.info(f"Burk-detaljerat command received from user {command['user_name']}")
        
        # Fetch cans from Fortnox
        respond("🔄 Fetching beer cans from Fortnox...")
        cans = _call_fortnox("get_beer_cans_in_stock")
        
        # Format and send response (4 columns)
        message = format_cans_message(cans, show_all=True)
        respond(message)
        
    except FortnoxRateLimitError as e:
        logger.warning(f"Rate limit hit on burk-detaljerat command: {e}")
        respond("⚠️ **Fortnox API rate limit exceeded**\n\nWe've hit the maximum number of API requests. Please wait a few minutes and try again.")
    except Exception as e:
        logger.error(f"Error handling burk-detaljerat command: {e}", exc_info=True)
        respond(f"❌ Error fetching beer cans: {str(e)}\nPlease check your Fortnox API credentials.")


def _status_text() -> str:
    """Build the `/bot status` reply from the live health snapshot."""
    storage_backend = None
    try:
        info = token_manager.get_storage_info()
        storage_backend = (
            "Postgres" if info.get("storage_type") == "database" else "fil"
        )
    except Exception as e:  # never let a status reply fail
        logger.warning(f"Could not read storage info for /bot status: {e}")

    return format_status(
        health_state.snapshot(),
        version=__version__,
        environment=os.environ.get("RAILWAY_SERVICE_NAME")
        or os.environ.get("ENVIRONMENT"),
        branch=os.environ.get("RAILWAY_GIT_BRANCH"),
        commit=os.environ.get("RAILWAY_GIT_COMMIT_SHA"),
        storage_mode="read-only" if token_manager.readonly else "read/write",
        storage_backend=storage_backend,
        admin_target=os.environ.get("SLACK_ADMIN_CHANNEL_ID"),
        refresh_interval_minutes=None if token_manager.readonly else 50,
    )


@app.command("/bot")
def handle_bot_command(ack, command, respond):
    """
    Handle the /bot slash command
    Display help information with available commands
    """
    # Acknowledge the command request
    ack()

    text = (command.get("text") or "").strip().lower()

    if text in ("status", "hälsa", "halsa", "health"):
        logger.info(
            f"Bot status command received from user {command['user_name']}"
        )
        respond(_status_text())
        return

    logger.info(f"Bot help command received from user {command['user_name']}")
    
    help_message = """
🤖 *Fortnox Lagersystem - Tillgängliga Kommandon*

*Ölfat:*
• `/fat` - Lista fat i lager (enkel vy)
• `/fat-detaljerat` - Lista fat med fullständig information (tillgängligt, reserverat, totalt)

*Ölburkar:*
• `/burk` - Lista burkar i lager (enkel vy)
• `/burk-detaljerat` - Lista burkar med fullständig information (tillgängligt, reserverat, totalt)

*Hjälp:*
• `/bot` - Visa detta hjälpmeddelande
• `/bot status` - Visa botens hälsostatus (socket, token, uptime)
"""
    
    respond(help_message)


@app.event("app_mention")
def handle_app_mention(event, say):
    """
    Handle when the bot is mentioned in a channel
    """
    user = event['user']
    text = event.get('text', '')
    
    logger.info(f"Bot mentioned by user {user}: {text}")
    
    help_message = f"""
👋 Hej <@{user}>! Jag är Fortnox Lagersystemet.

*Tillgängliga Kommandon:*

*Ölfat:*
• `/fat` - Lista fat i lager (enkel vy)
• `/fat-detaljerat` - Lista fat med fullständig information

*Ölburkar:*
• `/burk` - Lista burkar i lager (enkel vy)
• `/burk-detaljerat` - Lista burkar med fullständig information

*Hjälp:*
• `/bot` - Visa detta hjälpmeddelande
"""
    
    say(help_message)


@app.event("message")
def handle_message_events(body, logger):
    """
    Handle generic message events (logged but not responded to)
    """
    logger.debug(f"Message event received: {body}")


def _post_admin_alert(text: str) -> None:
    """Send an admin alert. Never raises and never blocks for long."""
    admin_channel = os.environ.get("SLACK_ADMIN_CHANNEL_ID")
    if not admin_channel:
        logger.warning("⚠️  SLACK_ADMIN_CHANNEL_ID not set - cannot send admin alert")
        return
    try:
        original_timeout = app.client.timeout
        app.client.timeout = 5
        try:
            app.client.chat_postMessage(channel=admin_channel, text=text)
        finally:
            app.client.timeout = original_timeout
        logger.info("📨 Admin alert sent")
    except Exception as e:
        logger.error(f"❌ Failed to send admin alert: {e}")
        if "channel_not_found" in str(e):
            logger.error(
                "   SLACK_ADMIN_CHANNEL_ID=%s is not reachable by this app. "
                "Use your member ID (U..., the DM is created automatically) or "
                "a channel ID (C.../G...) the bot is a member of. A D... id "
                "only works for the DM between this app and that user - the "
                "D... shown when you click your own avatar is your self-DM "
                "and never works.",
                admin_channel,
            )


def _fortnox_client_ready():
    """Return the Fortnox client, refreshing the read-only token if due."""
    if fortnox_client is None:
        raise RuntimeError("Fortnox client is not initialized yet")
    if token_reloader is not None:
        token_reloader.ensure_fresh()
    return fortnox_client


def _call_fortnox(method_name, *args, **kwargs):
    """
    Call a FortnoxClient method, reloading the token once on a 401.

    The reload path only exists in read-only mode (staging). Production keeps
    its scheduled refresh loop and never re-reads storage per request.
    """
    client = _fortnox_client_ready()
    try:
        return getattr(client, method_name)(*args, **kwargs)
    except requests.exceptions.HTTPError as e:
        status = getattr(getattr(e, "response", None), "status_code", None)
        if status != 401 or token_reloader is None or not token_reloader.enabled:
            raise
        logger.warning(
            "⚠️  Fortnox returned 401 - reloading access token from storage "
            "and retrying once"
        )
        if not token_reloader.force_reload():
            raise
        return getattr(client, method_name)(*args, **kwargs)


def _run_socket_watchdog(handler, stop_event):
    """
    Exit the process when the Socket Mode session stays down too long.

    The hard exit inside run_watchdog() is deliberate: the SDK reconnect loop
    never returns from handler.start(), and sys.exit() from this thread would
    not stop the process. A fresh container is the only known cure for the
    stale-socket state.
    """
    def get_connected():
        try:
            return handler.client.is_connected()
        except Exception as e:
            logger.debug(f"Watchdog: is_connected() failed: {e}")
            return False

    def on_stuck(down_for):
        _post_admin_alert(
            "⚠️ *Socket Mode is stuck.*\n"
            f"No healthy Slack session for {int(down_for)}s, so the bot "
            "is restarting itself. Slash commands should work again "
            "shortly. If this repeats, check the Railway logs."
        )

    run_watchdog(get_connected, on_stuck, stop_event)


def _socket_health_monitor():
    """Feed Socket Mode connectivity into the health endpoint."""
    while True:
        handler = _current_handler
        connected = False
        if handler is not None:
            try:
                connected = handler.client.is_connected()
            except Exception:
                connected = False
        health_state.set_socket_connected(connected)
        time.sleep(5)


def start_bot_with_reconnection():
    """
    Start the bot with automatic reconnection handling.

    Repeated short-lived sessions back off exponentially (5s → 60s, ±20%
    jitter); a session that stays up for at least 5 minutes resets the
    backoff. The watchdog still owns the terminal case: 180s without a
    healthy session exits the process for a clean container restart.
    """
    global _current_handler

    backoff = ReconnectBackoff()

    while True:
        start_time = time.time()

        try:
            # Create a new handler for each connection attempt
            handler = SocketModeHandler(
                app,
                os.environ.get("SLACK_APP_TOKEN"),
                trace_enabled=False
            )
            _current_handler = handler

            logger.info(
                f"🔌 Starting Socket Mode handler (attempt #{backoff.attempt + 1})..."
            )

            # Watchdog: handler.start() blocks forever while the SDK retries,
            # so nothing else can detect a wedged socket.
            watchdog_stop = threading.Event()
            watchdog = threading.Thread(
                target=_run_socket_watchdog,
                args=(handler, watchdog_stop),
                name="socket-mode-watchdog",
                daemon=True,
            )
            watchdog.start()

            try:
                # Start the handler - this blocks until connection drops
                handler.start()
            finally:
                watchdog_stop.set()
                health_state.set_socket_connected(False)

            # If we get here, connection was closed
            elapsed = time.time() - start_time

            if backoff.record_session(elapsed):
                logger.info(
                    f"✅ Connection ran for {int(elapsed)}s - backoff reset, "
                    "reconnecting immediately"
                )
                time.sleep(1)
            else:
                delay = backoff.next_delay()
                logger.warning(
                    f"⚠️  Connection closed after {int(elapsed)}s "
                    f"(retry {backoff.attempt}) - reconnecting in {delay:.1f}s"
                )
                time.sleep(delay)

        except KeyboardInterrupt:
            logger.info("🛑 Bot stopped by user")
            raise

        except Exception as e:
            elapsed = time.time() - start_time
            if backoff.record_session(elapsed):
                logger.info(
                    f"✅ Connection ran for {int(elapsed)}s before error - "
                    "reconnecting immediately"
                )
                time.sleep(1)
            else:
                delay = backoff.next_delay()
                logger.error(f"❌ Connection error after {int(elapsed)}s: {e}")
                logger.info(
                    f"⏳ Reconnecting in {delay:.1f}s (retry {backoff.attempt})..."
                )
                time.sleep(delay)


# Start the app
if __name__ == "__main__":
    try:
        logger.info("Starting Fortnox Slack Bot...")
        
        # Verify environment variables
        required_vars = [
            "SLACK_BOT_TOKEN",
            "SLACK_SIGNING_SECRET",
            "SLACK_APP_TOKEN",
            "FORTNOX_REFRESH_TOKEN",
            "FORTNOX_CLIENT_ID",
            "FORTNOX_CLIENT_SECRET"
        ]
        
        missing_vars = [var for var in required_vars if not os.environ.get(var)]
        
        if missing_vars:
            logger.error(f"Missing required environment variables: {', '.join(missing_vars)}")
            logger.error("Please check your .env file")
            exit(1)
        
        # Initialize token file from environment variables if it doesn't exist.
        # This is a seed for first run only: existing storage is never
        # overwritten (use scripts/bootstrap_tokens.py --replace to replace
        # dead tokens deliberately).
        logger.info("Checking token storage...")
        if not token_manager.initialize_from_env():
            logger.warning("⚠️  Could not initialize token file from environment")
            logger.warning("    Attempting to use existing token file...")
        
        # Skip token refresh and background scheduler in read-only mode
        if token_manager.readonly:
            logger.info("ℹ️  Running in READ-ONLY mode - skipping token refresh")
            logger.info("   Using tokens from storage as-is (production manages refresh)")
            # Just initialize the client with current tokens
            tokens = token_manager.load_tokens()
            if tokens:
                current_access_token = tokens['access_token']
                client_secret = os.environ.get("FORTNOX_CLIENT_SECRET")
                fortnox_client = FortnoxClient(current_access_token, client_secret)
                logger.info("✅ Fortnox client initialized with existing tokens")

                # Reload the access token from storage when it goes stale
                # (production rotates it; staging must never refresh or write).
                token_reloader = ReadOnlyTokenReloader(
                    token_manager,
                    fortnox_client.update_access_token,
                    current_token=current_access_token,
                )
                token_reloader.ensure_fresh(force=True)
                logger.info("♻️  Read-only token reload enabled (TTL 60s, one retry on 401)")
            else:
                logger.error("❌ No tokens found in storage and running in read-only mode")
                logger.error("   Production must initialize tokens first")
                exit(1)
        else:
            # Refresh Fortnox token at startup (production only)
            logger.info("Initializing Fortnox connection...")
            startup_refresh_ok = attempt_startup_refresh(
                refresh_fortnox_token,
                token_dead=_TOKEN_DEAD,
                alert=lambda: _post_admin_alert(
                    "⚠️ *Fortnox token refresh failed at startup.*\n"
                    "The bot is retrying with backoff. If all attempts fail "
                    "it will exit and Railway will restart the container. "
                    "If this repeats, the stored grant needs re-authorization "
                    "(see `docs/RAILWAY_DEPLOYMENT.md` -> Restoring tokens)."
                ),
                sleep=time.sleep,
                log=logger,
            )
            if not startup_refresh_ok:
                logger.error("=" * 70)
                logger.error("❌ CRITICAL: Failed to refresh Fortnox token at startup")
                logger.error("=" * 70)
                logger.error("This usually means:")
                logger.error("  1. FORTNOX_REFRESH_TOKEN is invalid or expired")
                logger.error("  2. Environment variables have quotes around them (remove quotes!)")
                logger.error("  3. Token was revoked in Fortnox Developer Portal")
                logger.error("")
                logger.error("To fix:")
                logger.error("  1. Run: ./venv/bin/python scripts/get_fortnox_token.py")
                logger.error("  2. Get fresh tokens")
                logger.error("  3. Update Railway environment variables (without quotes)")
                logger.error("  4. Run: python scripts/bootstrap_tokens.py --replace")
                logger.error("=" * 70)
                logger.error("Exiting so the platform can restart the container.")
                exit(1)
            
            # Start background token refresh scheduler (production only)
            logger.info("Starting token refresh scheduler (every 50 minutes)...")
            refresh_thread = threading.Thread(target=token_refresh_scheduler, daemon=True)
            refresh_thread.start()
        
        # Health endpoint + socket status monitor (second safety net behind
        # the in-process watchdog; Railway can probe /healthz).
        start_health_server(health_state)
        threading.Thread(
            target=_socket_health_monitor,
            name="socket-health-monitor",
            daemon=True,
        ).start()

        # Start the bot using Socket Mode with reconnection handling
        logger.info("✅ Fortnox Slack Bot is running!")
        start_bot_with_reconnection()
        
    except KeyboardInterrupt:
        logger.info("Bot stopped by user")
        exit(0)
    except Exception as e:
        logger.error(f"Failed to start bot: {e}", exc_info=True)
        exit(1)
