from collections import deque
from decimal import Decimal
import logging
import time
from typing import Any

from web3 import Web3

from src.config import Settings
from src.notifier import TelegramNotifier

logger = logging.getLogger(__name__)

MAX_BLOCKS_PER_POLL = 10


def _normalize_hash(raw_hash: Any) -> str:
    if hasattr(raw_hash, "to_0x_hex"):
        return raw_hash.to_0x_hex()
    if isinstance(raw_hash, (bytes, bytearray)):
        tx_hash = raw_hash.hex()
    else:
        tx_hash = str(raw_hash)
    return tx_hash if tx_hash.startswith("0x") else f"0x{tx_hash}"


class WalletMonitor:
    def __init__(self, settings: Settings, notifier: TelegramNotifier) -> None:
        self.settings = settings
        self.notifier = notifier
        self.watch_address_lower = settings.watch_address.lower()
        self.w3 = Web3(
            Web3.HTTPProvider(settings.rpc_url, request_kwargs={"timeout": 15})
        )
        self._seen_txs: deque[str] = deque(maxlen=500)
        self._seen_tx_set: set[str] = set()

    def connect(self) -> int:
        if not self.w3.is_connected():
            raise ConnectionError(
                "Could not connect to RPC node. Verify RPC_URL in your .env file."
            )
        chain_id = self.w3.eth.chain_id
        latest_block = self.w3.eth.block_number
        logger.info(
            "Connected to chain ID %s | Latest block: %s", chain_id, latest_block
        )
        if self.watch_address_lower == "0x0000000000000000000000000000000000000000":
            logger.warning(
                "WATCH_ADDRESS is currently the zero address. "
                "Update it in .env with an active wallet before testing live alerts."
            )
        return latest_block

    def _mark_seen(self, tx_hash: str) -> None:
        if len(self._seen_txs) == self._seen_txs.maxlen:
            oldest = self._seen_txs.popleft()
            self._seen_tx_set.discard(oldest)
        self._seen_txs.append(tx_hash)
        self._seen_tx_set.add(tx_hash)

    def _process_transaction(self, tx: Any, block_number: int) -> None:
        from_addr = tx.get("from") or ""
        to_addr = tx.get("to") or ""

        is_sender = from_addr.lower() == self.watch_address_lower
        is_receiver = to_addr.lower() == self.watch_address_lower
        if not (is_sender or is_receiver):
            return

        value_wei = tx.get("value") or 0
        amount_eth = Decimal(self.w3.from_wei(value_wei, "ether"))
        if amount_eth < self.settings.alert_threshold_eth:
            return

        tx_hash = _normalize_hash(tx["hash"])
        if tx_hash in self._seen_tx_set:
            return

        if is_sender and is_receiver:
            direction = "SELF"
        elif is_receiver:
            direction = "INCOMING"
        else:
            direction = "OUTGOING"

        logger.info(
            "Match in block %s | %s | %s ETH | %s",
            block_number,
            direction,
            amount_eth,
            tx_hash,
        )
        sent = self.notifier.send_tx_alert(
            direction=direction,
            amount_eth=amount_eth,
            from_address=from_addr,
            to_address=to_addr,
            tx_hash=tx_hash,
            block_number=block_number,
        )
        if sent:
            self._mark_seen(tx_hash)

    def scan_block(self, block_number: int) -> None:
        block = self.w3.eth.get_block(block_number, full_transactions=True)
        transactions = block.get("transactions", [])
        logger.info("Scanned block %s (%d txs)", block_number, len(transactions))
        for tx in transactions:
            self._process_transaction(tx, block_number)

    def run(self) -> None:
        last_block = self.connect()
        self.notifier.send_startup_message(
            self.settings.watch_address,
            self.settings.alert_threshold_eth,
        )
        logger.info(
            "Watching %s for transfers >= %s ETH (poll every %ss)",
            self.settings.watch_address,
            self.settings.alert_threshold_eth,
            self.settings.poll_interval_seconds,
        )

        while True:
            try:
                latest_block = self.w3.eth.block_number
                if latest_block > last_block:
                    start_block = max(
                        last_block + 1, latest_block - MAX_BLOCKS_PER_POLL + 1
                    )
                    if start_block > last_block + 1:
                        logger.warning(
                            "Skipped %d older blocks to avoid RPC rate limits.",
                            start_block - (last_block + 1),
                        )
                    for block_num in range(start_block, latest_block + 1):
                        self.scan_block(block_num)
                        last_block = block_num
            except Exception as exc:
                logger.warning("Polling error (will retry): %s", exc)

            time.sleep(self.settings.poll_interval_seconds)
