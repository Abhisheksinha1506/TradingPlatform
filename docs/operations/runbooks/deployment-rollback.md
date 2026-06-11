# Deployment Rollback Runbook

## Severity
P1 - Critical (if deployment causes production outage)

## Symptoms
- Deployment causes errors or failures
- Health checks failing after deployment
- Error rates increased
- Performance degradation
- Data inconsistencies

## Possible Causes
1. Database migration failure
2. Configuration errors
3. Code bugs introduced
4. Dependency issues
5. Insufficient resources
6. Network issues during deployment

## Troubleshooting Steps

### 1. Check Deployment Status
```bash
# Check current deployment version
docker ps | grep trading-fastapi

# Check application logs
docker logs trading-fastapi --tail 100

# Check health status
curl http://localhost:8000/system/health
```

### 2. Review Deployment Logs
```bash
# Check CI/CD deployment logs
# Review GitHub Actions or deployment pipeline logs

# Check for deployment errors
docker logs trading-fastapi --tail 200 | grep -i "error\|exception\|failed"
```

### 3. Verify Database Migrations
```bash
# Check migration status
alembic current

# Check if migrations were applied
docker exec trading-postgres psql -U traderadmin -d tradingdb -c "
SELECT * FROM alembic_version ORDER BY version_num DESC LIMIT 5;
"
```

### 4. Check Configuration
```bash
# Verify environment variables
docker exec trading-fastapi env | grep -E "DATABASE_URL|API_KEY|METRICS_ENABLED"

# Check configuration files
docker exec trading-fastapi cat /app/.env
```

### 5. Monitor Metrics
```bash
# Check error rates
curl http://localhost:8000/metrics | grep http_requests_total

# Check system health
curl http://localhost:8000/system/health
```

## Resolution Steps

### Immediate Rollback

#### 1. Stop Current Deployment
```bash
# Stop the current containers
docker-compose stop fastapi

# Or scale down to zero if using orchestration
kubectl scale deployment trading-platform --replicas=0
```

#### 2. Restore Previous Version
```bash
# Option A: Restore from Docker image tag
docker pull trading-platform:previous-stable
docker-compose up -d --force-recreate

# Option B: Restore from Git
git checkout previous-stable-commit
docker-compose up -d --build

# Option C: Restore from backup
# If using orchestration with rollback capability
kubectl rollout undo deployment/trading-platform
```

#### 3. Verify Rollback
```bash
# Check health status
curl http://localhost:8000/system/health

# Check logs
docker logs trading-fastapi --tail 50

# Run smoke tests
python test_api.py
```

### Database Migration Rollback

#### 1. Identify Failed Migration
```bash
# Check current migration version
alembic current

# List migrations
alembic history
```

#### 2. Rollback Migration
```bash
# Rollback to previous version
alembic downgrade -1

# Or rollback to specific version
alembic downgrade <previous_version>
```

#### 3. Verify Database State
```bash
# Check data integrity
docker exec trading-postgres psql -U traderadmin -d tradingdb -c "
SELECT COUNT(*) FROM trades;
SELECT COUNT(*) FROM audit_logs;
SELECT COUNT(*) FROM portfolios;
"

# Run data validation queries
```

### Configuration Rollback

#### 1. Restore Previous Configuration
```bash
# Restore from backup
cp .env.backup .env

# Or restore from version control
git checkout HEAD~1 .env
```

#### 2. Restart Application
```bash
docker-compose restart fastapi
```

### Partial Rollback

If only specific components are affected:

#### 1. Rollback Specific Service
```bash
# If using microservices, rollback only affected service
docker-compose restart <affected_service>
```

#### 2. Feature Flags
```bash
# If using feature flags, disable problematic features
# Update environment variables
FEATURE_NEW_FUNCTIONALITY=false
docker-compose restart fastapi
```

## Post-Rollback Actions

### 1. Verify System Health
```bash
# Comprehensive health check
curl http://localhost:8000/system/health

# Check all endpoints
python test_api.py

# Monitor metrics for 15 minutes
watch -n 5 'curl -s http://localhost:8000/system/health | jq .'
```

### 2. Monitor Error Rates
```bash
# Check error rates
curl http://localhost:8000/metrics | grep http_requests_total

# Monitor logs for errors
docker logs trading-fastapi -f | grep -i "error\|exception"
```

### 3. Document Incident
```bash
# Create incident report with:
# - Deployment timestamp
# - Symptoms observed
# - Root cause analysis
# - Actions taken
# - Timeline of events
# - Prevention measures
```

### 4. Notify Stakeholders
```bash
# Notify team members
# Notify affected users if necessary
# Update status page if applicable
```

## Prevention

1. **Pre-deployment testing** - Comprehensive testing in staging
2. **Blue-green deployment** - Deploy to new environment before switching traffic
3. **Canary releases** - Gradual rollout to subset of users
4. **Database migration testing** - Test migrations on staging database
5. **Rollback automation** - Automated rollback procedures
6. **Feature flags** - Ability to disable features without rollback

## Deployment Best Practices

### Pre-deployment Checklist
- [ ] All tests passing
- [ ] Code review approved
- [ ] Database migrations tested
- [ ] Configuration reviewed
- [ ] Rollback plan documented
- [ ] Stakeholders notified
- [ ] Maintenance window scheduled if needed

### Deployment Process
1. Deploy to staging environment
2. Run comprehensive tests
3. Monitor for 15 minutes
4. Deploy to production (blue-green)
5. Run smoke tests
6. Monitor for 30 minutes
7. Gradual traffic increase (if using canary)
8. Full cutover

### Post-deployment
1. Verify health checks
2. Monitor error rates
3. Check performance metrics
4. Review logs for issues
5. Document deployment

## Monitoring During Deployment

Set up monitoring for:
- Error rate increase
- Latency increase
- Health check failures
- Database connection issues
- Resource usage spikes

## Escalation

If rollback fails:
1. Escalate to engineering lead
2. Consider emergency procedures
3. Notify stakeholders of extended outage
4. Engage database administrator if needed
5. Consider emergency maintenance mode

## Related Runbooks
- [Database Connection Failures](./database-connection-failures.md)
- [High Resource Usage](./high-resource-usage.md)
- [Circuit Breaker Open](./circuit-breaker-open.md)
