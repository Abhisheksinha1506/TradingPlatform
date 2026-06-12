from fastapi import APIRouter, Request
from starlette.responses import JSONResponse
from app.database import get_db, engine, circuit_breaker
from sqlalchemy import text
import time
import psutil
import os

router = APIRouter()

@router.get("/health")
async def health_check(request: Request):
    """
    Enhanced health endpoint with detailed dependency status.
    Checks database, circuit breaker, audit service, and system resources.
    """
    health_status = {
        "status": "healthy",
        "timestamp": time.time(),
        "checks": {}
    }
    
    overall_healthy = True
    
    # Database health check
    try:
        async with engine.begin() as conn:
            await conn.execute(text("SELECT 1"))
        health_status["checks"]["database"] = {
            "status": "healthy",
            "message": "Database connection successful"
        }
    except Exception as exc:
        overall_healthy = False
        health_status["checks"]["database"] = {
            "status": "unhealthy",
            "message": str(exc)
        }
    
    # Circuit breaker status
    try:
        is_open = await circuit_breaker.is_open()
        health_status["checks"]["circuit_breaker"] = {
            "status": "healthy" if not is_open else "degraded",
            "state": circuit_breaker.state,
            "failure_count": circuit_breaker.failure_count
        }
        if is_open:
            overall_healthy = False
    except Exception as exc:
        overall_healthy = False
        health_status["checks"]["circuit_breaker"] = {
            "status": "unhealthy",
            "message": str(exc)
        }
    
    # Audit service health
    try:
        audit_service = request.app.state.audit_service
        metrics = audit_service.metrics
        health_status["checks"]["audit_service"] = {
            "status": "healthy",
            "queue_size": metrics["queue_size"],
            "total_enqueued": metrics["total_enqueued"],
            "total_flushed": metrics["total_flushed"],
            "flush_errors": metrics["total_flush_errors"]
        }
        if metrics["queue_size"] > 9000:  # Near capacity
            health_status["checks"]["audit_service"]["status"] = "degraded"
            overall_healthy = False
    except Exception as exc:
        overall_healthy = False
        health_status["checks"]["audit_service"] = {
            "status": "unhealthy",
            "message": str(exc)
        }
    
    # DLQ monitor health
    # The DLQ monitor is a background service that re-processes failed audit events
    # from the dead-letter queue. Health check includes metrics on entries processed,
    # reprocessing success/failure rates, and overall service status.
    try:
        dlq_monitor = request.app.state.dlq_monitor
        dlq_metrics = dlq_monitor.metrics
        health_status["checks"]["dlq_monitor"] = {
            "status": "healthy",
            "entries_processed": dlq_metrics["entries_processed"],
            "reprocess_success": dlq_metrics["reprocess_success"],
            "reprocess_failure": dlq_metrics["reprocess_failure"]
        }
    except Exception as exc:
        overall_healthy = False
        health_status["checks"]["dlq_monitor"] = {
            "status": "unhealthy",
            "message": str(exc)
        }
    
    # System resources
    try:
        cpu_percent = psutil.cpu_percent(interval=0.1)
        memory = psutil.virtual_memory()
        disk = psutil.disk_usage('/')
        
        health_status["checks"]["system"] = {
            "status": "healthy",
            "cpu_percent": cpu_percent,
            "memory_percent": memory.percent,
            "memory_available_gb": memory.available / (1024**3),
            "disk_percent": disk.percent,
            "disk_free_gb": disk.free / (1024**3)
        }
        
        if cpu_percent > 90 or memory.percent > 90 or disk.percent > 90:
            health_status["checks"]["system"]["status"] = "degraded"
            overall_healthy = False
    except Exception as exc:
        health_status["checks"]["system"] = {
            "status": "unknown",
            "message": str(exc)
        }
    
    # Connection pool status
    try:
        pool = engine.sync_engine.pool
        health_status["checks"]["connection_pool"] = {
            "status": "healthy",
            "size": pool.size(),
            "checkedout": pool.checkedout(),
            "overflow": pool.overflow()
        }
    except Exception as exc:
        overall_healthy = False
        health_status["checks"]["connection_pool"] = {
            "status": "unhealthy",
            "message": str(exc)
        }
    
    health_status["status"] = "healthy" if overall_healthy else "degraded"
    
    status_code = 200 if overall_healthy else 503
    return JSONResponse(status_code=status_code, content=health_status)

@router.get("/metrics")
async def metrics(request: Request):
    """
    Legacy metrics endpoint for backward compatibility.
    Prometheus metrics are now available at /metrics endpoint.
    This endpoint provides JSON-formatted metrics for debugging.
    """
    pool = engine.sync_engine.pool
    stats = {
        "connection_pool": {
            "size": pool.size(),
            "checkedout": pool.checkedout(),
            "overflow": pool.overflow(),
        },
        "circuit_breaker": {
            "state": circuit_breaker.state,
            "failure_count": circuit_breaker.failure_count,
        },
        "system": {
            "cpu_percent": psutil.cpu_percent(interval=0.1),
            "memory_percent": psutil.virtual_memory().percent,
        }
    }
    
    # Add DLQ monitor metrics if available
    # The DLQ monitor provides metrics on dead-letter queue processing:
    # - entries_processed: total DLQ entries examined
    # - reprocess_success: successfully re-processed entries
    # - reprocess_failure: entries that failed re-processing
    try:
        dlq_monitor = request.app.state.dlq_monitor
        stats["dlq_monitor"] = dlq_monitor.metrics
    except Exception:
        pass
    
    return stats
