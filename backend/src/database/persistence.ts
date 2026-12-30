import{pool}from"./pool.js";import type{AnalysisResult,Candle}from"../../../engine/types.js";
export async function persistAnalysis(result:AnalysisResult,candles:Candle[]):Promise<void>{
if(!pool)return;
const client=await pool.connect();const runId=crypto.randomUUID();
try{await client.query("BEGIN");
const asset=result.symbol.includes("/")?(result.symbol.endsWith("USD")?"forex":"crypto"):result.symbol.includes("XAU")?"commodity":"other";
const m=await client.query("INSERT INTO markets(symbol,asset_class,provider) VALUES($1,$2,'twelve_data') ON CONFLICT(symbol) DO UPDATE SET enabled=true RETURNING id",[result.symbol,asset]);
const marketId=m.rows[0].id;
for(const c of candles)await client.query("INSERT INTO candles(market_id,timeframe,opened_at,open,high,low,close,volume) VALUES($1,$2,to_timestamp($3),$4,$5,$6,$7,$8) ON CONFLICT(market_id,timeframe,opened_at) DO UPDATE SET open=EXCLUDED.open,high=EXCLUDED.high,low=EXCLUDED.low,close=EXCLUDED.close,volume=EXCLUDED.volume",[marketId,result.timeframe,c.time,c.open,c.high,c.low,c.close,c.volume]);
for(const s of result.strategies){
await client.query("INSERT INTO strategies(id,name,group_name,correlation_cluster) VALUES($1,$2,$3,$4) ON CONFLICT(id) DO UPDATE SET name=EXCLUDED.name,group_name=EXCLUDED.group_name,correlation_cluster=EXCLUDED.correlation_cluster",[s.id,s.name,s.group,s.cluster]);
await client.query("INSERT INTO strategy_results(market_id,strategy_id,side,available,reason,run_id) VALUES($1,$2,$3,$4,$5,$6)",[marketId,s.id,s.side,s.available,s.reason,runId]);
}
await client.query("INSERT INTO system_logs(level,event,details) VALUES($1,$2,$3)",["info","market_analysis_persisted",{symbol:result.symbol,status:result.status,runId,candles:candles.length}]);
await client.query("COMMIT");
}catch(e){await client.query("ROLLBACK");throw e}finally{client.release()}
}
