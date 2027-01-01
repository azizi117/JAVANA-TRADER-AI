import "dotenv/config";
import { timingSafeEqual } from "node:crypto";
import express from "express";
import cors from "cors";
import helmet from "helmet";
import { z } from "zod";
import { BinanceFuturesClient, BinanceMarketDataError } from "./market-data/binanceFutures.js";
import { analyzeMarket } from "../../engine/confirmation/engine.js";
import { persistAnalysis } from "./database/persistence.js";
import { pool } from "./database/pool.js";

const app = express();
const market = new BinanceFuturesClient();
const port = Number(process.env.PORT ?? 10000);
const timeframes = ["1min", "5min", "15min", "30min", "1h", "4h", "1day"] as const;

app.use(helmet());
app.use(cors({ origin: (process.env.CORS_ORIGIN ?? "http://localhost:5173").split(",") }));
app.use(express.json({ limit: "32kb" }));

const accessAttempts = new Map<string, { count: number; resetAt: number }>();
app.post("/api/access/login", (q, r) => {
  const ip = q.ip || q.socket.remoteAddress || "unknown";
  const now = Date.now();
  const current = accessAttempts.get(ip);
  if (current && current.resetAt > now && current.count >= 10) {
    return r.status(429).json({ error: "تعداد تلاش زیاد است؛ چند دقیقه دیگر امتحان کنید." });
  }
  const next = current && current.resetAt > now
    ? { count: current.count + 1, resetAt: current.resetAt }
    : { count: 1, resetAt: now + 10 * 60 * 1000 };
  accessAttempts.set(ip, next);
  const submitted = typeof q.body?.code === "string" ? q.body.code : "";
  const expected = process.env.JAVANA_ACCESS_CODE ?? "";
  if (!expected || submitted.length !== expected.length) return r.status(401).json({ error: "کد ورود اشتباه است." });
  if (!timingSafeEqual(Buffer.from(submitted), Buffer.from(expected))) return r.status(401).json({ error: "کد ورود اشتباه است." });
  accessAttempts.delete(ip);
  return r.json({ ok: true });
});

app.get("/api/health", async (_q, r) => {
  let database: "connected" | "not_configured" | "unavailable" = "not_configured";
  if (pool) {
    try { await pool.query("SELECT 1"); database = "connected"; }
    catch { database = "unavailable"; }
  }
  const healthy = database === "connected";
  r.status(healthy ? 200 : 503).json({
    ok: healthy,
    service: "JAVANA TRADING INTELLIGENT",
    mode: "PAPER_ONLY",
    marketDataProvider: "BINANCE_USDT_M_FUTURES",
    marketDataPublicApi: true,
    database,
    time: new Date().toISOString()
  });
});

app.get("/api/markets", async (_q, r, n) => {
  try { r.json({ source: "Binance USDⓈ-M Futures", markets: await market.markets() }); }
  catch (e) { n(e); }
});

app.get("/api/markets/search", async (q, r, n) => {
  try {
    const query = z.string().max(30).default("").parse(q.query.q);
    r.json({ source: "Binance USDⓈ-M Futures", markets: await market.markets(query) });
  } catch (e) { n(e); }
});

app.get("/api/markets/:symbol/candles", async (q, r, n) => {
  try {
    const symbol = z.string().min(5).max(40).parse(q.params.symbol);
    const tf = z.enum(timeframes).default("5min").parse(q.query.interval);
    const candles = await market.candles(symbol, tf);
    r.json({ symbol, timeframe: tf, source: "Binance USDⓈ-M Futures", candles });
  } catch (e) { n(e); }
});

app.get("/api/analysis/:symbol", async (q, r, n) => {
  try {
    const symbol = z.string().min(5).max(40).parse(q.params.symbol);
    const tf = z.enum(timeframes).default("5min").parse(q.query.timeframe);
    const candles = await market.candles(symbol, tf);
    // Keep approval blocked until a real, validated economic-news provider is connected.
    const analysis = analyzeMarket(symbol, tf, candles, {
      newsClear: false,
      ...(process.env.MARKET_MAX_AGE_SECONDS ? { maxAgeSeconds: Number(process.env.MARKET_MAX_AGE_SECONDS) } : {})
    });
    await persistAnalysis(analysis, candles);
    r.json({ ...analysis, marketDataSource: "Binance USDⓈ-M Futures", executionMode: "PAPER_ONLY" });
  } catch (e) { n(e); }
});

app.use((e: unknown, _q: express.Request, r: express.Response, _n: express.NextFunction) =>
  r.status(e instanceof z.ZodError ? 400 : e instanceof BinanceMarketDataError ? 502 : 500).json({
    error: e instanceof Error ? e.message : "Unexpected server error",
    code: e instanceof BinanceMarketDataError ? e.code : "REQUEST_FAILED"
  })
);

app.listen(port, "0.0.0.0", () => console.log("JAVANA API listening on " + port + " — Binance USDⓈ-M Futures / PAPER_ONLY"));
