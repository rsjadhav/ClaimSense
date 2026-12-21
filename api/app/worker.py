from __future__ import annotations

import os

from arq.connections import RedisSettings


async def triage_job(ctx: dict, claim_id: str) -> dict:
    return {"status":"completed","claim_id":claim_id}


class WorkerSettings:
    functions = [triage_job]
    redis_settings = RedisSettings(host=os.getenv("REDIS_HOST", "redis"), port=int(os.getenv("REDIS_PORT", "6379")), database=0)
    max_jobs = int(os.getenv("WORKER_MAX_JOBS", "10"))
