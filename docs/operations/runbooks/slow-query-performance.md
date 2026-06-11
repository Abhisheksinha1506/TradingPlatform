# Slow Query Performance Runbook

## Severity
P3 - Medium

## Symptoms
- API endpoints responding slowly
- High database CPU usage
- Long-running queries in logs
- Timeouts on specific endpoints
- Database connection pool exhaustion

## Possible Causes
1. Missing or inefficient indexes
2. Large result sets
3. Complex joins without optimization
4. Outdated statistics
5. Table bloat
6. Lock contention
7. Partition pruning issues

## Troubleshooting Steps

### 1. Identify Slow Queries
```bash
# Enable pg_stat_statements if not already enabled
docker exec trading-postgres psql -U traderadmin -d tradingdb -c "
CREATE EXTENSION IF NOT EXISTS pg_stat_statements;
"

# Check slow queries
docker exec trading-postgres psql -U traderadmin -d tradingdb -c "
SELECT query, calls, total_exec_time, mean_exec_time, max_exec_time 
FROM pg_stat_statements 
ORDER BY mean_exec_time DESC 
LIMIT 20;
"
```

### 2. Check Index Usage
```bash
# Check index usage statistics
docker exec trading-postgres psql -U traderadmin -d tradingdb -c "
SELECT schemaname, tablename, indexname, idx_scan, idx_tup_read, idx_tup_fetch 
FROM pg_stat_user_indexes 
ORDER BY idx_scan ASC;
"

# Check for unused indexes
docker exec trading-postgres psql -U traderadmin -d tradingdb -c "
SELECT schemaname, tablename, indexname 
FROM pg_stat_user_indexes 
WHERE idx_scan = 0 
AND indexname NOT LIKE '%_pkey';
"
```

### 3. Check Table Sizes
```bash
# Check table and index sizes
docker exec trading-postgres psql -U traderadmin -d tradingdb -c "
SELECT 
  schemaname,
  tablename,
  pg_size_pretty(pg_total_relation_size(schemaname||'.'||tablename)) AS total_size,
  pg_size_pretty(pg_relation_size(schemaname||'.'||tablename)) AS table_size,
  pg_size_pretty(pg_indexes_size(schemaname||'.'||tablename)) AS indexes_size
FROM pg_tables 
WHERE schemaname = 'public' 
ORDER BY pg_total_relation_size(schemaname||'.'||tablename) DESC;
"
```

### 4. Check for Table Bloat
```bash
# Check for table bloat
docker exec trading-postgres psql -U traderadmin -d tradingdb -c "
SELECT 
  schemaname,
  tablename,
  pg_size_pretty(pg_total_relation_size(schemaname||'.'||tablename)) AS total_size,
  n_live_tup,
  n_dead_tup,
  round(n_dead_tup * 100.0 / NULLIF(n_live_tup + n_dead_tup, 0), 2) AS dead_tup_pct
FROM pg_stat_user_tables 
ORDER BY n_dead_tup DESC;
"
```

### 5. Check Lock Contention
```bash
# Check for blocked queries
docker exec trading-postgres psql -U traderadmin -d tradingdb -c "
SELECT 
  pid,
  now() - pg_stat_activity.query_start AS duration,
  query,
  state 
FROM pg_stat_activity 
WHERE (now() - pg_stat_activity.query_start) > interval '1 minute'
AND state != 'idle';
"
```

## Resolution Steps

### Missing Indexes

#### 1. Analyze Query Plans
```bash
# Get query execution plan
docker exec trading-postgres psql -U traderadmin -d tradingdb -c "
EXPLAIN ANALYZE 
SELECT * FROM trades 
WHERE trade_time BETWEEN '2025-01-01' AND '2025-01-31' 
AND side = 'buy';
"
```

#### 2. Add Missing Indexes
```bash
# Example: Add composite index for common query pattern
docker exec trading-postgres psql -U traderadmin -d tradingdb -c "
CREATE INDEX CONCURRENTLY idx_trades_time_side_optimized 
ON trades(trade_time, side) 
INCLUDE (amount, price);
"
```

### Large Result Sets

#### 1. Implement Pagination
```bash
# Ensure queries use LIMIT and OFFSET or keyset pagination
# Check API endpoints are using pagination parameters
```

#### 2. Add Column-Specific Selects
```bash
# Avoid SELECT *, select only needed columns
# Example in application code:
# Instead of: SELECT * FROM trades
# Use: SELECT id, ticker, side, amount, price FROM trades
```

### Outdated Statistics

#### 1. Update Statistics
```bash
# Update table statistics
docker exec trading-postgres psql -U traderadmin -d tradingdb -c "ANALYZE trades;"
docker exec trading-postgres psql -U traderadmin -d tradingdb -c "ANALYZE audit_logs;"
docker exec trading-postgres psql -U traderadmin -d tradingdb -c "ANALYZE market_data;"
docker exec trading-postgres psql -U traderadmin -d tradingdb -c "ANALYZE portfolios;"

# Or update all statistics
docker exec trading-postgres psql -U traderadmin -d tradingdb -c "ANALYZE;"
```

### Table Bloat

#### 1. Vacuum Tables
```bash
# Vacuum specific tables
docker exec trading-postgres psql -U traderadmin -d tradingdb -c "VACUUM ANALYZE trades;"
docker exec trading-postgres psql -U traderadmin -d tradingdb -c "VACUUM ANALYZE audit_logs;"

# Vacuum full (requires exclusive lock, use during maintenance)
docker exec trading-postgres psql -U traderadmin -d tradingdb -c "VACUUM FULL ANALYZE trades;"
```

#### 2. Reindex Tables
```bash
# Reindex specific tables
docker exec trading-postgres psql -U traderadmin -d tradingdb -c "REINDEX TABLE trades;"
docker exec trading-postgres psql -U traderadmin -d tradingdb -c "REINDEX TABLE audit_logs;"

# Reindex concurrently (less disruptive)
docker exec trading-postgres psql -U traderadmin -d tradingdb -c "REINDEX INDEX CONCURRENTLY idx_trades_time_side;"
```

### Partition Pruning Issues

#### 1. Verify Partition Setup
```bash
# Check partition configuration
docker exec trading-postgres psql -U traderadmin -d tradingdb -c "
SELECT 
  partitioned_schema,
  partitioned_table,
  partition_name 
FROM pg_partitioned_tables pt
JOIN pg_partitions p ON pt.partitioned_table = p.partitioned_table;
"
```

#### 2. Create Missing Partitions
```bash
# Create future partitions as needed
# See v2_schema_migration.sql for examples
```

### Lock Contention

#### 1. Identify Blocking Queries
```bash
# Find blocking queries
docker exec trading-postgres psql -U traderadmin -d tradingdb -c "
SELECT 
  blocked_locks.pid AS blocked_pid,
  blocked_activity.usename AS blocked_user,
  blocking_locks.pid AS blocking_pid,
  blocking_activity.usename AS blocking_user,
  blocked_activity.query AS blocked_statement,
  blocking_activity.query AS current_statement_in_blocking_process,
  blocked_activity.application_name AS blocked_application,
  blocking_activity.application_name AS blocking_application
FROM pg_catalog.pg_locks blocked_locks
JOIN pg_catalog.pg_stat_activity blocked_activity ON blocked_activity.pid = blocked_locks.pid
JOIN pg_catalog.pg_locks blocking_locks ON blocking_locks.locktype = blocked_locks.locktype
AND blocking_locks.DATABASE IS NOT DISTINCT FROM blocked_locks.DATABASE
AND blocking_locks.relation IS NOT DISTINCT FROM blocked_locks.relation
AND blocking_locks.page IS NOT DISTINCT FROM blocked_locks.page
AND blocking_locks.tuple IS NOT DISTINCT FROM blocked_locks.tuple
AND blocking_locks.virtualxid IS NOT DISTINCT FROM blocked_locks.virtualxid
AND blocking_locks.transactionid IS NOT DISTINCT FROM blocked_locks.transactionid
AND blocking_locks.classid IS NOT DISTINCT FROM blocked_locks.classid
AND blocking_locks.objid IS NOT DISTINCT FROM blocked_locks.objid
AND blocking_locks.objsubid IS NOT DISTINCT FROM blocked_locks.objsubid
JOIN pg_catalog.pg_stat_activity blocking_activity ON blocking_activity.pid = blocking_locks.pid
WHERE NOT blocked_locks.GRANTED;
"
```

#### 2. Terminate Long-Running Queries
```bash
# Terminate specific blocking query
docker exec trading-postgres psql -U traderadmin -d tradingdb -c "
SELECT pg_terminate_backend(<blocking_pid>);
"
```

## Prevention

1. **Regular monitoring** - Set up alerts for slow queries
2. **Index maintenance** - Regularly review and optimize indexes
3. **Statistics updates** - Schedule regular ANALYZE operations
4. **Query optimization** - Review slow queries regularly
5. **Capacity planning** - Plan for data growth and query patterns

## Monitoring

Set up Prometheus alerts for:
- Query duration > 5 seconds (P3)
- Query duration > 30 seconds (P2)
- Database CPU > 80%
- Lock wait time > 10 seconds

## Maintenance

### Regular Tasks

**Weekly:**
- Review pg_stat_statements for slow queries
- Check index usage
- Monitor table growth

**Monthly:**
- Update statistics (ANALYZE)
- Vacuum tables with high bloat
- Review and optimize indexes
- Check partition status

**Quarterly:**
- Full database vacuum (during maintenance window)
- Reindex if needed
- Review index strategy

### Performance Tuning

**Configuration:**
- Adjust work_mem for complex queries
- Tune maintenance_work_mem for vacuum operations
- Optimize effective_cache_size
- Adjust random_page_cost for SSD storage

## Escalation

If performance cannot be improved:
1. Escalate to database administrator
2. Consider query rewrite
3. Implement caching layer
4. Consider data archiving
5. Notify stakeholders of performance issues

## Related Runbooks
- [High Resource Usage](./high-resource-usage.md)
- [Database Connection Failures](./database-connection-failures.md)
- [Audit Queue Backlog](./audit-queue-backlog.md)
