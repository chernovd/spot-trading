import asyncio
import datetime
import logging

from . import config
from .exchange_client import ExchangeClient
from .bot import SpotTradingBot


async def main():
    level = getattr(logging, config.LOG_LEVEL.upper(), logging.INFO)
    logging.basicConfig(level=level, format='%(asctime)s - %(levelname)s - %(message)s')
    logging.info("Starting spot trading backtest...")

    client = ExchangeClient('binance', config.BINANCE_API_KEY, config.BINANCE_API_SECRET)
    bot = SpotTradingBot(client, config.TRADING_PAIRS)

    start_date = datetime.datetime.fromisoformat(config.BACKTEST_START)
    end_date = datetime.datetime.fromisoformat(config.BACKTEST_END)

    try:
        await bot.run_backtest(start_date, end_date)
    finally:
        await client.close()
        logging.info("Spot trading backtest finished.")


if __name__ == "__main__":
    asyncio.run(main())


