# Audit Queue Backlog Runbook

## Severity
P3 - Medium

## Symptoms
- Audit queue size increasing (> 80% capacity)
- Audit flush errors increasing
- Delayed audit log persistence
- Health check shows audit service as degraded

## Possible Causes
1. Database performance issues
2. Network latency to database
3. Database connection pool exhausted
4. Large batch size causing slow flushes
5. Insufficient flush frequency
6. Database lock contention

## Troubleshooting Steps

### 1. Check Audit Queue Status
```bash
# Check audit service metrics
curl http://localhost:8000/system/health | jq '.checks.audit_service'

# Check detailed metrics
curl http://localhost:8000/system/metrics | jq '.'
```

### 2. Review Database Performance
```bash
# Check database health
curl http://localhost:8000/system/health | jq '.checks.database'

# Check for slow queries
docker exec trading-postgres psql -U traderadmin -d tradingdb -c "
SELECT query, mean_exec_time, calls 
FROM pg_stat_statements 
ORDER BY mean_exec_time DESC 
LIMIT 10;
"
```

### 3. Check Connection Pool
```bash
# Check connection pool status
curl http://localhost:8000/system/metrics | jq '.connection_pool'
```

### 4. Review Application Logs
```bash
# Check for flush errors
docker logs trading-fastapi --tail 200 | grep -i "audit\|flush"

# Check for database errors during flush
docker logs trading-fastapi --tail 200 | grep -i "database\|timeout"
```

## Resolution Steps

### Immediate Actions

#### 1. Increase Flush Frequency
```bash
# Edit .env file to reduce flush interval
AUDIT_FLUSH_INTERVAL=2  # Reduce from 5 to 2 seconds

# Restart application
docker-compose restart fastapi
```

#### 2. Reduce Batch Size
```bash
# Edit .env file to reduce batch size
AUDIT_BATCH_SIZE=25  # Reduce from 50 to 25

# Restart application
docker-compose restart fastapi
```

#### 3. Increase Queue Capacity
```bash
# Edit .env file to increase max queue size
AUDIT_MAX_QUEUE=20000  # Increase from 10000 to 20000

# Restart application
docker-compose restart fastapi
```

### Database Performance Issues

#### Optimize Audit Log Inserts
```bash
# Check index usage on audit_logs table
docker exec trading-postgres psql -U traderadmin -d tradingdb -c "
SELECT schemaname, tablename, indexname, idx_scan 
FROM pg_stat_user_indexes 
WHERE tablename = 'audit_logs';
"

# Consider adding or adjusting indexes if needed
```

#### Check Partition Pruning
```bash
# Verify partitions are being used correctly
docker exec trading-postgres psql -U traderadmin -d tradingdb -c "
EXPLAIN ANALYZE SELECT * FROM audit_logs WHERE log_timestamp >= NOW() - INTERVAL '1 day';
"
```

### Connection Pool Issues

If connection pool is exhausted:
1. Increase pool size:
```bash
DB_POOL_SIZE=30
DB_MAX_OVERFLOW=50
```

2. Restart application

## Prevention

1. **Monitor queue size** - Set up alerts for queue > 70% capacity
2. **Regular database maintenance** - Vacuum and analyze audit_logs table
3. **Partition management** - Ensure partitions are created for future dates
4. **Performance monitoring** - Monitor flush duration and success rate
5. **Capacity planning** - Size queue and batch parameters for peak load

## Monitoring

Set up Prometheus alerts for:
- Audit queue size > 70%
- Audit flush error rate > 1%
- Flush duration > 5 seconds
- Queue growth rate > 100 events/minute

## Maintenance

### Regular Tasks

**Weekly:**
- Review audit queue metrics
- Check partition status
- Review flush performance

**Monthly:**
- Archive old audit logs
- Reindex if needed
- Review and tune batch/flush parameters

### Data Archival

For large audit log volumes, implement archival:
```bash
# Archive logs older than retention period
DELETE FROM audit_logs WHERE log_timestamp < NOW() - INTERVAL '7 years';
```

## Escalation

If queue continues to grow despite interventions:
1. Escalate to database administrator
2. Consider temporary increase in batch size
3. Notify stakeholders of potential audit delays

## Related Runbooks
- [Database Connection Failures](./database-connection-failures.md)
- [Slow Query Performance](./slow-query-performance.md)
