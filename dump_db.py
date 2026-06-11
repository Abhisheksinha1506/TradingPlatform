import asyncio
import json
import csv
import os
from sqlalchemy.future import select
from app.database import AsyncSessionLocal, engine
from app.models.models import Portfolio, Trade, MarketData, AuditLog

# Ensure output directory exists relative to the script
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DUMP_DIR = os.path.join(SCRIPT_DIR, "db_dumps")
os.makedirs(DUMP_DIR, exist_ok=True)

async def dump_table(session, model, filename_prefix):
    print(f"Dumping {model.__name__}...")
    res = await session.execute(select(model))
    rows = res.scalars().all()
    
    # Get all column names
    columns = [c.name for c in model.__table__.columns]
    
    # Convert rows to dicts
    data_list = []
    for r in rows:
        row_dict = {}
        for col in columns:
            val = getattr(r, col)
            # Serialize datetime or json types
            if hasattr(val, "isoformat"):
                val = val.isoformat()
            row_dict[col] = val
        data_list.append(row_dict)
        
    # Write JSON
    json_path = os.path.join(DUMP_DIR, f"{filename_prefix}.json")
    with open(json_path, "w") as f:
        json.dump(data_list, f, indent=2)
        
    # Write CSV
    csv_path = os.path.join(DUMP_DIR, f"{filename_prefix}.csv")
    with open(csv_path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=columns)
        writer.writeheader()
        writer.writerows(data_list)
        
    print(f"Dumped {len(data_list)} rows to {json_path} and {csv_path}")

async def main():
    async with AsyncSessionLocal() as session:
        await dump_table(session, Portfolio, "portfolios")
        await dump_table(session, Trade, "trades")
        await dump_table(session, MarketData, "market_data")
        await dump_table(session, AuditLog, "audit_logs")
    await engine.dispose()

if __name__ == "__main__":
    asyncio.run(main())
