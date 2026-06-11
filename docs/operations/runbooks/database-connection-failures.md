# Database Connection Failures Runbook

## Severity
P2 - High

## Symptoms
- Application returns 503 Service Unavailable
- Health check shows database as unhealthy
- Circuit breaker in OPEN state
- Logs show connection timeout errors

## Possible Causes
1. PostgreSQL service down
2. Network connectivity issues
3. Connection pool exhausted
4. Database credentials incorrect
5. PostgreSQL max connections reached
6. Firewall blocking connections

## Troubleshooting Steps

### 1. Check PostgreSQL Service Status
```bash
# Check if PostgreSQL container is running
docker ps | grep postgres

# Check PostgreSQL logs
docker logs trading-postgres --tail 100

# Check PostgreSQL service status inside container
docker exec trading-postgres pg_isready
```

### 2. Verify Database Connectivity
```bash
# Test connection from application container
docker exec trading-fastapi python -c "
import asyncpg
import asyncio
async def test():
    conn = await asyncpg.connect('postgresql://traderadmin:tradepass2024@postgres:5432/tradingdb')
    await conn.close()
    print('Connection successful')
asyncio.run(test())
"
```

### 3. Check Connection Pool Metrics
```bash
# Check connection pool status
curl http://localhost:8000/system/metrics | jq '.connection_pool'
```

### 4. Verify PostgreSQL Connection Limits
```bash
# Check max connections setting
docker exec trading-postgres psql -U traderadmin -d tradingdb -c "SHOW max_connections"

# Check current connections
docker exec trading-postgres psql -U traderadmin -d tradingdb -c "SELECT count(*) FROM pg_stat_activity;"
```

### 5. Review Application Logs
```bash
# Check application logs for connection errors
docker logs trading-fastapi --tail 100 | grep -i "connection\|database\|timeout"
```

## Resolution Steps

### PostgreSQL Service Down
```bash
# Restart PostgreSQL container
docker restart trading-postgres

# Wait for service to be healthy
docker exec trading-postgres pg_isready
```

### Connection Pool Exhausted
1. Increase pool size in environment variables:
```bash
# Edit .env file
DB_POOL_SIZE=30
DB_MAX_OVERFLOW=50
```

2. Restart application:
```bash
docker-compose restart fastapi
```

### Max Connections Reached
1. Increase PostgreSQL max connections:
```bash
docker exec trading-postgres psql -U traderadmin -d tradingdb -c "ALTER SYSTEM SET max_connections = 200"
docker restart trading-postgres
```

2. Or reduce application pool size to prevent exhaustion

### Network Issues
1. Check network connectivity:
```bash
docker exec trading-fastapi ping postgres
```

2. Verify Docker network:
```bash
docker network inspect trading-net
```

3. Restart network if needed:
```bash
docker-compose down
docker-compose up -d
```

### Credential Issues
1. Verify credentials in environment variables
2. Update if incorrect:
```bash
# Update .env file
DATABASE_URL=postgresql+asyncpg://traderadmin:correctpassword@postgres:5432/tradingdb
```

3. Restart application

## Prevention

1. **Monitor connection pool metrics** - Set up alerts for pool exhaustion
2. **Regular health checks** - Ensure health checks include database connectivity
3. **Connection pool sizing** - Size pools appropriately for expected load
4. **PostgreSQL tuning** - Configure max_connections based on available resources
5. **Network monitoring** - Monitor network latency and packet loss

## Escalation

If issue persists after 30 minutes:
1. Escalate to database administrator
2. Consider database failover if available
3. Notify stakeholders of potential data access issues

## Related Runbooks
- [Circuit Breaker Open](./circuit-breaker-open.md)
- [High Resource Usage](./high-resource-usage.md)
