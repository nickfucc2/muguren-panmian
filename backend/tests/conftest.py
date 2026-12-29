"""测试里不向同花顺拉板块短线日线和分钟线，也不在启动时预热全市场快照。"""

import os

import app.market as market
import app.plate_fund as plate_fund

market.PULSE_AUTO = False
market.MARKET_SNAP_AUTO = False
market.PLATE_FUND_AUTO = False
market.AUCTION_AUTO = False
plate_fund.PLATE_FUND_AUTO = False
os.environ["MUGUREN_PLATE_FUND"] = "0"
os.environ["MUGUREN_AUCTION"] = "0"
