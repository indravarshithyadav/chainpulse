from decimal import Decimal
import html
import logging
import time

import requests

from src.config import WalletConfig

logger = logging.getLogger(__name__)


def _short_addr(address: str) -> str:
    if len(address) <= 12:
        return address
    return f"{address[:6]}...{address[-4:]}"


def _format_amount(amount: Decimal) -> str:
    places = 6 if amount >= 1 else 8
    formatted = f"{amount:,.{places}f}".rstrip("0").rstrip(".")
    return formatted if formatted else "0"


def _format_usd(usd_value: Decimal | None) -> str:
    if usd_value is None:
        return "USD unavailable"
    return f"~${usd_value:,.2f}"


class TelegramNotifier:
    def __init__(self, bot_token: str, chat_id: str, explorer_base_url: str) -> None:
        self._endpoint = f"https://api.telegram.org/bot{bot_token}/sendMessage"
        self._chat_id = chat_id
        self._explorer_base_url = explorer_base_url
        self._last_sent_at = 0.0

    def _throttle(self) -> None:
        elapsed = time.monotonic() - self._last_sent_at
        if elapsed < 1.1:
            time.sleep(1.1 - elapsed)

    def send_message(self, text: str, max_retries: int = 3) -> bool:
        payload = {
            "chat_id": self._chat_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
        for attempt in range(1, max_retries + 1):
            self._throttle()
            try:
                response = requests.post(self._endpoint, json=payload, timeout=10)
                self._last_sent_at = time.monotonic()
                if response.ok:
                    logger.info("Telegram message delivered.")
                    return True

                if response.status_code == 429 and attempt < max_retries:
                    try:
                        retry_after = float(
                            response.json()
                            .get("parameters", {})
                            .get("retry_after", 2)
                        )
                    except (ValueError, TypeError):
                        retry_after = 2.0
                    logger.warning(
                        "Telegram rate limit (429). Waiting %.1fs before retry %d/%d.",
                        retry_after,
                        attempt,
                        max_retries,
                    )
                    time.sleep(retry_after + 0.2)
                    continue

                logger.error(
                    "Telegram API returned %s: %s",
                    response.status_code,
                    response.text,
                )
                return False
            except (requests.RequestException, ValueError) as exc:
                logger.error("Failed to send Telegram alert: %s", exc)
                return False
        return False

    def send_startup_message(
        self,
        wallets: tuple[WalletConfig, ...],
        erc20_symbols: list[str],
        log_batch_blocks: int,
    ) -> bool:
        lines = [
            "<b>ChainPulse v2 is online</b>",
            "",
            f"<b>Watching {len(wallets)} wallet(s):</b>",
        ]
        for w in wallets[:10]:
            lines.append(
                f"• <b>{html.escape(w.label)}</b> "
                f"(<code>{html.escape(_short_addr(w.address))}</code>) "
                f"— min ${_format_amount(w.min_usd)}"
            )
        if len(wallets) > 10:
            lines.append(f"• ...and {len(wallets) - 10} more")

        if erc20_symbols:
            lines.append(
                f"\n<b>Assets:</b> ETH, {html.escape(', '.join(erc20_symbols))} "
                f"(log batch: {log_batch_blocks} blocks)"
            )
        else:
            lines.append("\n<b>Assets:</b> Native ETH only")

        return self.send_message("\n".join(lines))

    def send_transfer_alert(
        self,
        wallet_label: str,
        direction: str,
        asset_symbol: str,
        amount: Decimal,
        usd_value: Decimal | None,
        from_address: str,
        to_address: str,
        tx_hash: str,
        block_number: int,
        from_label: str | None = None,
        to_label: str | None = None,
        price_source: str | None = None,
    ) -> bool:
        tx_url = f"{self._explorer_base_url}/tx/{tx_hash}"
        badge = {
            "INCOMING": "INCOMING",
            "OUTGOING": "OUTGOING",
            "SELF": "SELF-TRANSFER",
        }.get(direction, direction)

        from_display = (
            f"{html.escape(from_label)} (<code>{html.escape(_short_addr(from_address))}</code>)"
            if from_label
            else f"<code>{html.escape(_short_addr(from_address))}</code>"
        )
        to_display = (
            f"{html.escape(to_label)} (<code>{html.escape(_short_addr(to_address))}</code>)"
            if to_label
            else f"<code>{html.escape(_short_addr(to_address))}</code>"
        )

        amount_line = (
            f"{_format_amount(amount)} {html.escape(asset_symbol)} "
            f"({_format_usd(usd_value)})"
        )
        source_line = f"\n<b>Price Source:</b> {html.escape(price_source)}" if price_source else ""

        message = (
            f"<b>ChainPulse Alert | {html.escape(badge)}</b>\n\n"
            f"<b>Wallet:</b> {html.escape(wallet_label)}\n"
            f"<b>Amount:</b> {amount_line}{source_line}\n"
            f"<b>From:</b> {from_display}\n"
            f"<b>To:</b> {to_display}\n"
            f"<b>Block:</b> {block_number}\n"
            f"<b>Tx Hash:</b> <code>{html.escape(tx_hash)}</code>\n\n"
            f'<a href="{html.escape(tx_url)}">Open transaction on explorer</a>'
        )
        return self.send_message(message)
