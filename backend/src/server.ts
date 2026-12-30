import "dotenv/config";
import express from "express";
import cors from "cors";
import helmet from "helmet";
import { z } from "zod";
import { TwelveDataClient, MarketDataError } from "./market-data/twelveData.js";
import { analyzeMarket } from "../../engine/confirmation/engine.js";
import { persistAnalysis } from "./database/persistence.js";
import { pool } from "./database/pool.js";

const app = express();
const market = new TwelveDataClient();
const port = Number(process.env.PORT ?? 10000);
const timeframes = ["1min", "5min", "15min", "30min", "1h", "4h", "1day"] as const;

app.use(helmet());
app.use(cors({ origin: (process.env.CORS_ORIGIN ?? "http://localhost:5173").split(",") }));
app.use(express.json({ limit: "32kb" }));

// This endpoint verifies an actual database round-trip, not merely the presence of DATABASE_URL.
app.get("/api/health", async (_q, r) => {
  let database: "connected" | "not_configured" | "unavailable" = "not_configured";
  if (pool) {
    try {
      await pool.query("SELECT 1");
      database = "connected";
    } catch {
      database = "unavailable";
    }
  }
  const healthy = database === "connected";
  r.status(healthy ? 200 : 503).json({
    ok: healthy,
    service: "JAVANA TRADING INTELLIGENT",
    mode: "PAPER_ONLY",
    database,
    marketDataConfigured: Boolean(process.env.TWELVE_DATA_API_KEY),
    time: new Date().toISOString()
  });
});

app.get("/api/markets/search", async (q, r, n) => {
  try {
    const query = z.string().min(1).max(30).parse(q.query.q);
    r.json(await market.search(query));
  } catch (e) { n(e); }
});

app.get("/api/markets/:symbol/candles", async (q, r, n) => {
  try {
    const symbol = z.string().min(2).max(30).parse(q.params.symbol);
    const tf = z.enum(timeframes).default("5min").parse(q.query.interval);
    const candles = await market.candles(symbol, tf);
    r.json({ symbol, timeframe: tf, source: "Twelve Data", candles });
  } catch (e) { n(e); }
});

app.get("/api/analysis/:symbol", async (q, r, n) => {
  try {
    const symbol = z.string().min(2).max(30).parse(q.params.symbol);
    const tf = z.enum(timeframes).default("5min").parse(q.query.timeframe);
    const candles = await market.candles(symbol, tf);
    // News is deliberately fail-closed until a real, validated news provider is integrated.
    const analysis = analyzeMarket(symbol, tf, candles, {
      newsClear: false,
      ...(process.env.MARKET_MAX_AGE_SECONDS ? { maxAgeSeconds: Number(process.env.MARKET_MAX_AGE_SECONDS) } : {})
    });
    await persistAnalysis(analysis, candles);
    r.json(analysis);
  } catch (e) { n(e); }
});

app.use((e: unknown, _q: express.Request, r: express.Response, _n: express.NextFunction) =>
  r.status(e instanceof z.ZodError ? 400 : e instanceof MarketDataError ? 502 : 500).json({
    error: e instanceof Error ? e.message : "Unexpected server error",
    code: e instanceof MarketDataError ? e.code : "REQUEST_FAILED"
  })
);

app.listen(port, "0.0.0.0", () => console.log("JAVANA API listening on " + port));
