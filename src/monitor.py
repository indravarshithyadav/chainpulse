from collections import deque
from decimal import Decimal
import logging
import time
from typing import Any

from web3 import Web3

from src.config import Settings, WalletConfig
from src.decoder import decode_erc20_transfer, pad_address_topic
from src.notifier import TelegramNotifier
from src.pricing import PriceOracle
from src.tokens import MAINNET_TOKENS, TRANSFER_TOPIC

logger = logging.getLogger(__name__)

WEI_PER_ETH = Decimal(10**18)
MAX_BLOCKS_PER_POLL = 10
MAX_LOG_RANGE = 10
MAX_LOG_BACKLOG = 50


class WalletMonitor:
    def __init__(self, settings: Settings, notifier: TelegramNotifier) -> None:
        self.settings = settings
        self.notifier = notifier
        self.w3 = Web3(Web3.HTTPProvider(settings.rpc_url, request_kwargs={"timeout": 20}))
        if not self.w3.is_connected():
            raise ConnectionError("Could not connect to RPC_URL. Check Alchemy endpoint.")

        self.chain_id = int(self.w3.eth.chain_id)
        self.watch_map: dict[str, WalletConfig] = {
            w.address.lower(): w for w in settings.wallets
        }
        self._padded_wallets = [pad_address_topic(addr) for addr in self.watch_map]

        self.erc20_enabled = settings.enable_erc20_tracking and self.chain_id == 1
        if settings.enable_erc20_tracking and self.chain_id != 1:
            logger.warning(
                "ERC-20 token registry & Chainlink ETH/USD feed are configured for "
                "Mainnet (chain ID 1). Running native ETH only on chain ID %d.",
                self.chain_id,
            )

        self.tokens = MAINNET_TOKENS if self.erc20_enabled else {}
        self.token_addresses = [t.address for t in self.tokens.values()]

        self.oracle = PriceOracle(
            w3=self.w3,
            chain_id=self.chain_id,
            tracked_token_addresses=self.token_addresses,
            cache_ttl_seconds=settings.price_cache_ttl_seconds,
        )

        self._seen_keys: deque[tuple[Any, ...]] = deque(maxlen=1500)
        self._seen_set: set[tuple[Any, ...]] = set()
        self.last_block: int | None = None
        self.last_log_block: int | None = None

    def _remember(self, key: tuple[Any, ...]) -> bool:
        if key in self._seen_set:
            return False
        if len(self._seen_keys) == self._seen_keys.maxlen:
            oldest = self._seen_keys.popleft()
            self._seen_set.discard(oldest)
        self._seen_keys.append(key)
        self._seen_set.add(key)
        return True

    def _wallet_targets(self, from_addr: str, to_addr: str) -> list[tuple[WalletConfig, str]]:
        f_low = from_addr.lower()
        t_low = to_addr.lower()
        targets: list[tuple[WalletConfig, str]] = []
        if f_low == t_low and f_low in self.watch_map:
            targets.append((self.watch_map[f_low], "SELF"))
            return targets
        if f_low in self.watch_map:
            targets.append((self.watch_map[f_low], "OUTGOING"))
        if t_low in self.watch_map:
            targets.append((self.watch_map[t_low], "INCOMING"))
        return targets

    def _process_eth_block(self, block_number: int) -> None:
        block = self.w3.eth.get_block(block_number, full_transactions=True)
        txs = block.get("transactions", [])
        logger.info("Scanned block %d (%d txs)", block_number, len(txs))

        for tx in txs:
            value_wei = int(tx.get("value", 0))
            if value_wei <= 0:
                continue

            to_raw = tx.get("to")
            if not to_raw:
                continue  # Contract creation

            from_addr = Web3.to_checksum_address(tx["from"])
            to_addr = Web3.to_checksum_address(to_raw)
            targets = self._wallet_targets(from_addr, to_addr)
            if not targets:
                continue

            amount_eth = Decimal(value_wei) / WEI_PER_ETH
            eth_price = self.oracle.get_eth_price_usd()
            usd_value = (amount_eth * eth_price) if eth_price is not None else None
            tx_hash = tx["hash"].to_0x_hex()
            from_wallet = self.watch_map.get(from_addr.lower())
            to_wallet = self.watch_map.get(to_addr.lower())

            for wallet, direction in targets:
                if usd_value is None:
                    if wallet.min_usd > 0:
                        logger.warning(
                            "Skipping ETH alert for %s (%s): USD price unavailable.",
                            wallet.label,
                            tx_hash,
                        )
                        continue
                elif usd_value < wallet.min_usd:
                    continue

                dedupe_key = ("eth", tx_hash, wallet.address.lower())
                if not self._remember(dedupe_key):
                    continue

                logger.info(
                    "ETH match | %s | %s | %.6f ETH (~$%s) | block %d | %s",
                    wallet.label,
                    direction,
                    amount_eth,
                    f"{usd_value:,.2f}" if usd_value is not None else "N/A",
                    block_number,
                    tx_hash,
                )
                self.notifier.send_transfer_alert(
                    wallet_label=wallet.label,
                    direction=direction,
                    asset_symbol="ETH",
                    amount=amount_eth,
                    usd_value=usd_value,
                    from_address=from_addr,
                    to_address=to_addr,
                    tx_hash=tx_hash,
                    block_number=block_number,
                    from_label=from_wallet.label if from_wallet else None,
                    to_label=to_wallet.label if to_wallet else None,
                    price_source="Chainlink ETH/USD" if eth_price is not None else None,
                )

    def _process_erc20_range(self, from_block: int, to_block: int) -> None:
        outgoing_logs = self.w3.eth.get_logs(
            {
                "fromBlock": from_block,
                "toBlock": to_block,
                "address": self.token_addresses,
                "topics": [TRANSFER_TOPIC, self._padded_wallets],
            }
        )
        incoming_logs = self.w3.eth.get_logs(
            {
                "fromBlock": from_block,
                "toBlock": to_block,
                "address": self.token_addresses,
                "topics": [TRANSFER_TOPIC, None, self._padded_wallets],
            }
        )

        all_logs = list(outgoing_logs) + list(incoming_logs)
        logger.info(
            "Scanned ERC-20 logs %d–%d (%d raw matches)",
            from_block,
            to_block,
            len(all_logs),
        )

        for raw_log in all_logs:
            decoded = decode_erc20_transfer(raw_log, self.tokens)
            if decoded is None or decoded.amount <= 0:
                continue

            targets = self._wallet_targets(decoded.from_address, decoded.to_address)
            if not targets:
                continue

            token_price = self.oracle.get_token_price_usd(decoded.token.address)
            usd_value = (decoded.amount * token_price) if token_price is not None else None
            from_wallet = self.watch_map.get(decoded.from_address.lower())
            to_wallet = self.watch_map.get(decoded.to_address.lower())

            for wallet, direction in targets:
                if usd_value is None:
                    if wallet.min_usd > 0:
                        logger.warning(
                            "Skipping %s alert for %s (%s): USD price unavailable.",
                            decoded.token.symbol,
                            wallet.label,
                            decoded.tx_hash,
                        )
                        continue
                elif usd_value < wallet.min_usd:
                    continue

                dedupe_key = (
                    "erc20",
                    decoded.tx_hash,
                    decoded.log_index,
                    wallet.address.lower(),
                )
                if not self._remember(dedupe_key):
                    continue

                logger.info(
                    "ERC-20 match | %s | %s | %s %s (~$%s) | block %d | %s",
                    wallet.label,
                    direction,
                    decoded.amount,
                    decoded.token.symbol,
                    f"{usd_value:,.2f}" if usd_value is not None else "N/A",
                    decoded.block_number,
                    decoded.tx_hash,
                )
                self.notifier.send_transfer_alert(
                    wallet_label=wallet.label,
                    direction=direction,
                    asset_symbol=decoded.token.symbol,
                    amount=decoded.amount,
                    usd_value=usd_value,
                    from_address=decoded.from_address,
                    to_address=decoded.to_address,
                    tx_hash=decoded.tx_hash,
                    block_number=decoded.block_number,
                    from_label=from_wallet.label if from_wallet else None,
                    to_label=to_wallet.label if to_wallet else None,
                    price_source="DefiLlama" if token_price is not None else None,
                )

    def start(self) -> None:
        latest = int(self.w3.eth.block_number)
        self.last_block = latest
        self.last_log_block = latest

        erc20_symbols = [t.symbol for t in self.tokens.values()]
        logger.info("Connected to chain ID %d | Latest block: %d", self.chain_id, latest)
        self.notifier.send_startup_message(
            wallets=self.settings.wallets,
            erc20_symbols=erc20_symbols,
            log_batch_blocks=self.settings.log_batch_blocks,
        )
        logger.info(
            "Watching %d wallet(s) | poll every %ds | ERC-20 batch: %d block(s)",
            len(self.watch_map),
            self.settings.poll_interval_seconds,
            self.settings.log_batch_blocks if self.erc20_enabled else 0,
        )

        while True:
            try:
                latest = int(self.w3.eth.block_number)

                if self.last_block is not None and latest > self.last_block:
                    start_block = max(self.last_block + 1, latest - MAX_BLOCKS_PER_POLL + 1)
                    for block_num in range(start_block, latest + 1):
                        self._process_eth_block(block_num)
                        self.last_block = block_num

                if (
                    self.erc20_enabled
                    and self.last_log_block is not None
                    and (latest - self.last_log_block) >= self.settings.log_batch_blocks
                ):
                    if (latest - self.last_log_block) > MAX_LOG_BACKLOG:
                        logger.warning(
                            "ERC-20 log scanner fell behind by %d blocks; skipping ahead.",
                            latest - self.last_log_block,
                        )
                        self.last_log_block = latest - MAX_LOG_RANGE

                    from_block = self.last_log_block + 1
                    to_block = min(latest, from_block + MAX_LOG_RANGE - 1)
                    self._process_erc20_range(from_block, to_block)
                    self.last_log_block = to_block

            except KeyboardInterrupt:
                raise
            except Exception as exc:
                logger.error("Polling error: %s", exc)

            time.sleep(self.settings.poll_interval_seconds)
