import test from "node:test";
import assert from "node:assert/strict";
import { BinanceFuturesClient } from "../backend/src/market-data/binanceFutures.js";

test("Binance adapter rejects non-Binance futures symbols", async () => {
  const client = new BinanceFuturesClient("https://unit.test");
  await assert.rejects(() => client.candles("BTC-SWAP-USDT"), /Binance USDⓈ-M perpetual symbol/);
});

test("Binance adapter maps timeframe and parses USD-M futures OHLCV rows", async () => {
  const rows = Array.from({ length: 220 }, (_, i) => [
    Date.UTC(2026, 0, 1, 0, i), "100", "102", "99", "101", "12"
  ]);
  const original = globalThis.fetch;
  let requested = "";
  globalThis.fetch = async (input) => {
    requested = String(input);
    return new Response(JSON.stringify(rows), { status: 200, headers: { "content-type": "application/json" } });
  };
  try {
    const client = new BinanceFuturesClient("https://unit.test");
    const candles = await client.candles("BTCUSDT", "5min");
    assert.equal(candles.length, 220);
    assert.equal(candles[0].time, Date.UTC(2026, 0, 1, 0, 0) / 1000);
    assert.match(requested, /symbol=BTCUSDT/);
    assert.match(requested, /interval=5m/);
    assert.match(requested, /limit=300/);
    assert.match(requested, /fapi\/v1\/klines/);
  } finally { globalThis.fetch = original; }
});

test("Binance adapter lists only trading USDT perpetual contracts", async () => {
  const original = globalThis.fetch;
  globalThis.fetch = async () => new Response(JSON.stringify({
    symbols: [
      { symbol: "BTCUSDT", status: "TRADING", contractType: "PERPETUAL", baseAsset: "BTC", quoteAsset: "USDT", marginAsset: "USDT" },
      { symbol: "ETHUSDT", status: "TRADING", contractType: "CURRENT_QUARTER", baseAsset: "ETH", quoteAsset: "USDT", marginAsset: "USDT" },
      { symbol: "BTCUSDC", status: "TRADING", contractType: "PERPETUAL", baseAsset: "BTC", quoteAsset: "USDC", marginAsset: "USDC" },
      { symbol: "XRPUSDT", status: "BREAK", contractType: "PERPETUAL", baseAsset: "XRP", quoteAsset: "USDT", marginAsset: "USDT" }
    ]
  }), { status: 200, headers: { "content-type": "application/json" } });
  try {
    const client = new BinanceFuturesClient("https://unit.test");
    assert.deepEqual(await client.markets(), [
      { symbol: "BTCUSDT", underlying: "BTC", quoteAsset: "USDT", status: "TRADING" }
    ]);
  } finally { globalThis.fetch = original; }
});

test("Binance adapter rejects fewer than 210 valid unique candles", async () => {
  const rows = Array.from({ length: 209 }, (_, i) => [
    Date.UTC(2026, 0, 1, 0, i), "100", "102", "99", "101", "12"
  ]);
  const original = globalThis.fetch;
  globalThis.fetch = async () => new Response(JSON.stringify(rows), { status: 200 });
  try {
    const client = new BinanceFuturesClient("https://unit.test");
    await assert.rejects(() => client.candles("BTCUSDT"), /fewer than 210/);
  } finally { globalThis.fetch = original; }
});
