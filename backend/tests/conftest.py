"""测试里不向同花顺拉板块短线日线和分钟线，也不在启动时预热全市场快照。"""

import app.market as market

market.PULSE_AUTO = False
market.MARKET_SNAP_AUTO = False
