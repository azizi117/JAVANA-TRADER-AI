import { z } from "zod";

export interface Candle {
  time: number;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
}

const contractSchema = z.object({
  symbol: z.string(),
  status: z.string().optional(),
  contractType: z.string().optional(),
  baseAsset: z.string().optional(),
  quoteAsset: z.string().optional(),
  marginAsset: z.string().optional()
});
const exchangeInfoSchema = z.object({ symbols: z.array(z.unknown()).optional() });

export class BinanceMarketDataError extends Error {
  constructor(message: string, public code: string) { super(message); }
}

const intervals: Record<string, string> = {
  "1min": "1m", "5min": "5m", "15min": "15m", "30min": "30m",
  "1h": "1h", "4h": "4h", "1day": "1d"
};

export class BinanceFuturesClient {
  constructor(private base = process.env.BINANCE_API_BASE_URL ?? "https://fapi.binance.com") {}

  private async get(path: string, params: Record<string, string> = {}): Promise<unknown> {
    const url = new URL(path, this.base);
    url.search = new URLSearchParams(params).toString();
    let response: Response;
    try {
      response = await fetch(url, { signal: AbortSignal.timeout(15000) });
    } catch {
      throw new BinanceMarketDataError("Unable to reach Binance market-data API", "BINANCE_NETWORK_ERROR");
    }
    if (!response.ok) throw new BinanceMarketDataError("Binance HTTP " + response.status, "BINANCE_UPSTREAM_HTTP");
    try { return await response.json(); }
    catch { throw new BinanceMarketDataError("Invalid JSON from Binance", "BINANCE_INVALID_RESPONSE"); }
  }

  async markets(query = "") {
    const raw = exchangeInfoSchema.safeParse(await this.get("/fapi/v1/exchangeInfo"));
    if (!raw.success) throw new BinanceMarketDataError("Binance exchange information is malformed", "BINANCE_INVALID_EXCHANGE_INFO");
    const q = query.trim().toUpperCase();
    return (raw.data.symbols ?? []).flatMap(item => {
      const parsed = contractSchema.safeParse(item);
      if (!parsed.success) return [];
      const c = parsed.data;
      if (c.status !== "TRADING" || c.contractType !== "PERPETUAL" || c.quoteAsset !== "USDT" ||
          (c.marginAsset && c.marginAsset !== "USDT") || !c.symbol.endsWith("USDT")) return [];
      if (q && !c.symbol.toUpperCase().includes(q) && !(c.baseAsset ?? "").toUpperCase().includes(q)) return [];
      return [{ symbol: c.symbol, underlying: c.baseAsset ?? c.symbol.slice(0, -4), quoteAsset: "USDT", status: c.status }];
    });
  }

  async candles(symbol: string, timeframe = "5min", limit = 300): Promise<Candle[]> {
    if (!/^[A-Z0-9]{2,30}USDT$/i.test(symbol)) {
      throw new BinanceMarketDataError("Use a Binance USDⓈ-M perpetual symbol such as BTCUSDT", "INVALID_BINANCE_SYMBOL");
    }
    const interval = intervals[timeframe];
    if (!interval) throw new BinanceMarketDataError("Unsupported Binance timeframe", "INVALID_TIMEFRAME");
    const raw = await this.get("/fapi/v1/klines", {
      symbol: symbol.toUpperCase(), interval, limit: String(Math.min(Math.max(limit, 50), 1000))
    });
    if (!Array.isArray(raw)) throw new BinanceMarketDataError("Binance returned an invalid candle payload", "BINANCE_INVALID_CANDLES");
    const parsed: Candle[] = raw.flatMap((row): Candle[] => {
      if (!Array.isArray(row) || row.length < 6) return [];
      const [time, open, high, low, close, volume] = row;
      const candle = {
        time: Math.floor(Number(time) / 1000),
        open: Number(open), high: Number(high), low: Number(low),
        close: Number(close), volume: Number(volume)
      };
      if (![candle.time, candle.open, candle.high, candle.low, candle.close, candle.volume].every(Number.isFinite) ||
          candle.time <= 0 || candle.open <= 0 || candle.close <= 0 || candle.low <= 0 || candle.volume < 0 ||
          candle.high < Math.max(candle.open, candle.close) || candle.low > Math.min(candle.open, candle.close) ||
          candle.high < candle.low) return [];
      return [candle];
    });
    const unique = new Map<number, Candle>();
    for (const candle of parsed) unique.set(candle.time, candle);
    const candles = [...unique.values()].sort((a, b) => a.time - b.time);
    if (candles.length < 210) {
      throw new BinanceMarketDataError("Binance returned fewer than 210 valid unique candles", "BINANCE_INSUFFICIENT_DATA");
    }
    return candles;
  }
}
