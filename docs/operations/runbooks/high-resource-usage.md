# High Resource Usage Runbook

## Severity
P2 - High

## Symptoms
- CPU usage > 90% for extended periods
- Memory usage > 90%
- Disk space > 90%
- Application performance degradation
- Container restarts due to OOM

## Possible Causes
1. High request load
2. Memory leaks
3. Inefficient queries
4. Large result sets
5. Background task issues
6. Insufficient resources allocated

## Troubleshooting Steps

### 1. Check System Resources
```bash
# Check container resource usage
docker stats trading-fastapi --no-stream

# Check detailed metrics
curl http://localhost:8000/system/health | jq '.checks.system'

# Check host system resources
top
htop
df -h
```

### 2. Identify Resource-Intensive Processes
```bash
# Check processes inside container
docker exec trading-fastapi top

# Check Python memory usage
docker exec trading-fastapi python -c "
import psutil
import json
process = psutil.Process()
print(json.dumps({
    'memory_percent': process.memory_percent(),
    'cpu_percent': process.cpu_percent(),
    'num_threads': process.num_threads(),
    'open_files': len(process.open_files())
}, indent=2))
"
```

### 3. Review Application Metrics
```bash
# Check request rate and latency
curl http://localhost:8000/metrics | grep http_request_duration

# Check connection pool
curl http://localhost:8000/system/metrics | jq '.connection_pool'

# Check audit queue
curl http://localhost:8000/system/health | jq '.checks.audit_service'
```

### 4. Check Database Load
```bash
# Check PostgreSQL resource usage
docker stats trading-postgres --no-stream

# Check active connections
docker exec trading-postgres psql -U traderadmin -d tradingdb -c "SELECT count(*) FROM pg_stat_activity WHERE state = 'active';"

# Check long-running queries
docker exec trading-postgres psql -U traderadmin -d tradingdb -c "
SELECT pid, now() - pg_stat_activity.query_start AS duration, query 
FROM pg_stat_activity 
WHERE (now() - pg_stat_activity.query_start) > interval '5 minutes';
"
```

## Resolution Steps

### High CPU Usage

#### 1. Identify CPU-Intensive Endpoints
```bash
# Check which endpoints have highest latency
curl http://localhost:8000/metrics | grep http_request_duration_seconds_bucket
```

#### 2. Optimize Slow Queries
Follow the [Slow Query Performance](./slow-query-performance.md) runbook.

#### 3. Scale Horizontally
```bash
# Increase number of workers in docker-compose.yml
# Or deploy additional instances behind load balancer
```

#### 4. Implement Caching
- Add Redis for frequently accessed data
- Cache portfolio summaries
- Cache compliance reports

### High Memory Usage

#### 1. Check for Memory Leaks
```bash
# Monitor memory over time
watch -n 10 'docker stats trading-fastapi --no-stream'

# Check Python object counts
docker exec trading-fastapi python -c "
import gc
import sys
gc.collect()
print(f'Objects: {len(gc.get_objects())}')
print(f'Referrers: {sys.getrefcount(gc.get_objects())}')
"
```

#### 2. Reduce Connection Pool Size
```bash
# Edit .env file
DB_POOL_SIZE=10  # Reduce from 20
DB_MAX_OVERFLOW=15  # Reduce from 30

# Restart application
docker-compose restart fastapi
```

#### 3. Optimize Memory Usage
- Reduce batch sizes
- Implement pagination
- Use generators instead of lists
- Clear large objects after use

#### 4. Increase Container Memory Limits
```bash
# Edit docker-compose.yml
services:
  fastapi:
    deploy:
      resources:
        limits:
          memory: 2G
        reservations:
          memory: 1G
```

### High Disk Usage

#### 1. Check Disk Space
```bash
# Check disk usage
df -h

# Check PostgreSQL data directory size
docker exec trading-postgres du -sh /var/lib/postgresql/data

# Check table sizes
docker exec trading-postgres psql -U traderadmin -d tradingdb -c "
SELECT schemaname, tablename, 
  pg_size_pretty(pg_total_relation_size(schemaname||'.'||tablename)) AS size 
FROM pg_tables 
WHERE schemaname = 'public' 
ORDER BY pg_total_relation_size(schemaname||'.'||tablename) DESC;
"
```

#### 2. Archive Old Data
```bash
# Archive old audit logs
docker exec trading-postgres psql -U traderadmin -d tradingdb -c "
DELETE FROM audit_logs WHERE log_timestamp < NOW() - INTERVAL '7 years';
"

# Archive old market data
docker exec trading-postgres psql -U traderadmin -d tradingdb -c "
DELETE FROM market_data WHERE trade_time < NOW() - INTERVAL '2 years';
"
```

#### 3. Implement Partition Pruning
```bash
# Drop old partitions
docker exec trading-postgres psql -U traderadmin -d tradingdb -c "
DROP TABLE IF EXISTS audit_logs_2023_01;
DROP TABLE IF EXISTS audit_logs_2023_02;
-- Continue for other old partitions
"
```

#### 4. Expand Disk Space
```bash
# Add additional disk space to host
# Or mount additional volume for PostgreSQL data
```

## Prevention

1. **Resource monitoring** - Set up alerts for CPU > 80%, memory > 80%, disk > 85%
2. **Load testing** - Regular load testing to identify resource limits
3. **Capacity planning** - Plan for growth and scale accordingly
4. **Regular cleanup** - Implement automated data archival
5. **Performance profiling** - Regular profiling to identify bottlenecks

## Monitoring

Set up Prometheus alerts for:
- CPU > 80% for 10 minutes
- Memory > 80% for 10 minutes
- Disk > 85% for immediate alert
- Container OOM kills
- High request latency

## Maintenance

### Regular Tasks

**Weekly:**
- Review resource usage trends
- Check disk space
- Review memory growth patterns

**Monthly:**
- Archive old data
- Review and optimize queries
- Update resource limits if needed

### Performance Tuning

**Database:**
- Regular VACUUM and ANALYZE
- Update statistics
- Reindex if needed

**Application:**
- Profile memory usage
- Optimize hot paths
- Review connection pool settings

## Escalation

If resource usage cannot be reduced:
1. Escalate to infrastructure team
2. Consider emergency scaling
3. Implement emergency data archival
4. Notify stakeholders of performance issues

## Related Runbooks
- [Slow Query Performance](./slow-query-performance.md)
- [Audit Queue Backlog](./audit-queue-backlog.md)
- [Database Connection Failures](./database-connection-failures.md)
