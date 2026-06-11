# Circuit Breaker Open Runbook

## Severity
P2 - High

## Symptoms
- Application returns 503 Service Unavailable with "circuit breaker is open"
- Health check shows circuit breaker as degraded
- Database requests failing consistently
- Circuit breaker state shows "OPEN"

## Possible Causes
1. Database connectivity issues
2. Database performance degradation
3. Database overload
4. Network issues between app and database
5. Long-running queries blocking connections
6. Database maintenance or restart

## Troubleshooting Steps

### 1. Check Circuit Breaker Status
```bash
# Check circuit breaker state via health endpoint
curl http://localhost:8000/system/health | jq '.checks.circuit_breaker'

# Check metrics endpoint
curl http://localhost:8000/system/metrics | jq '.circuit_breaker'
```

### 2. Review Database Health
```bash
# Check database connectivity
docker exec trading-postgres pg_isready

# Check database metrics
curl http://localhost:8000/system/health | jq '.checks.database'

# Check PostgreSQL logs
docker logs trading-postgres --tail 100
```

### 3. Identify Root Cause
```bash
# Check for long-running queries
docker exec trading-postgres psql -U traderadmin -d tradingdb -c "
SELECT pid, now() - pg_stat_activity.query_start AS duration, query 
FROM pg_stat_activity 
WHERE (now() - pg_stat_activity.query_start) > interval '5 minutes';
"

# Check for locks
docker exec trading-postgres psql -U traderadmin -d tradingdb -c "
SELECT pid, relation::regclass, mode, granted 
FROM pg_locks 
WHERE NOT granted;
"

# Check database load
docker exec trading-postgres psql -U traderadmin -d tradingdb -c "
SELECT count(*), state 
FROM pg_stat_activity 
GROUP BY state;
"
```

### 4. Review Application Logs
```bash
# Check for database errors
docker logs trading-fastapi --tail 200 | grep -i "database\|circuit\|timeout"

# Check for specific error patterns
docker logs trading-fastapi --tail 200 | grep -E "OperationalError|IntegrityError"
```

## Resolution Steps

### Database Connectivity Issues
Follow the [Database Connection Failures](./database-connection-failures.md) runbook.

### Long-Running Queries
1. Identify and kill long-running queries:
```bash
docker exec trading-postgres psql -U traderadmin -d tradingdb -c "
SELECT pg_terminate_backend(pid) 
FROM pg_stat_activity 
WHERE (now() - pg_stat_activity.query_start) > interval '10 minutes'
AND pid <> pg_backend_pid();
"
```

2. Optimize slow queries (see [Slow Query Performance](./slow-query-performance.md))

### Database Overload
1. Check connection count:
```bash
docker exec trading-postgres psql -U traderadmin -d tradingdb -c "SELECT count(*) FROM pg_stat_activity;"
```

2. If near max connections, increase limit or reduce pool size

### Manual Circuit Breaker Reset
**Warning:** Only reset after fixing the root cause

1. Restart the application:
```bash
docker-compose restart fastapi
```

2. Monitor health checks:
```bash
watch -n 5 'curl -s http://localhost:8000/system/health | jq .'
```

### Adjust Circuit Breaker Settings
If failures are transient, consider adjusting thresholds:

```bash
# Edit .env file
CB_FAILURE_THRESHOLD=10  # Increase threshold
CB_RECOVERY_TIMEOUT=120  # Increase recovery time
```

Restart application after changes.

## Prevention

1. **Database monitoring** - Set up alerts for slow queries and connection issues
2. **Query optimization** - Regularly review and optimize slow queries
3. **Connection pool tuning** - Ensure pool sizes are appropriate
4. **Circuit breaker tuning** - Adjust thresholds based on normal failure patterns
5. **Database maintenance** - Regular vacuum and analyze operations

## Monitoring

Set up alerts for:
- Circuit breaker state changes
- Database error rate increase
- Long-running queries
- Connection pool exhaustion

## Escalation

If circuit breaker remains open after root cause resolution:
1. Escalate to database administrator
2. Consider database failover if available
3. Notify stakeholders of service degradation

## Related Runbooks
- [Database Connection Failures](./database-connection-failures.md)
- [Slow Query Performance](./slow-query-performance.md)
- [High Resource Usage](./high-resource-usage.md)
