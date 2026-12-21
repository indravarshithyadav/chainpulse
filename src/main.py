import logging
import sys

from src.config import load_settings
from src.monitor import WalletMonitor
from src.notifier import TelegramNotifier


def configure_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(message)s",
        datefmt="%H:%M:%S",
    )


def main() -> None:
    configure_logging()
    logger = logging.getLogger(__name__)

    try:
        settings = load_settings()
    except ValueError as exc:
        logger.error("Configuration error: %s", exc)
        sys.exit(1)

    notifier = TelegramNotifier(
        bot_token=settings.telegram_bot_token,
        chat_id=settings.telegram_chat_id,
        explorer_base_url=settings.explorer_base_url,
    )
    monitor = WalletMonitor(settings=settings, notifier=notifier)

    try:
        monitor.run()
    except KeyboardInterrupt:
        logger.info("ChainPulse stopped by user.")
    except Exception as exc:
        logger.error("Fatal error: %s", exc)
        sys.exit(1)


if __name__ == "__main__":
    main()
