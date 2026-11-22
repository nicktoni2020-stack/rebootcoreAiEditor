"""rebootcore server MVP. Poll-based worker; no direct Premiere modification."""
import asyncio
import logging
import os
import secrets
from contextlib import asynccontextmanager, suppress
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4
from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import DateTime, ForeignKey, Integer, JSON, String, create_engine, select, update, func
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker
from .job_inputs import NewJob
from .resources import cpu_counters, filesystem_usage, memory_usage

TOKEN = os.environ["API_TOKEN"]
if len(TOKEN) < 24 or TOKEN.startswith("REPLACE_"):
    raise RuntimeError("Configure a strong API_TOKEN")
engine = create_engine(os.environ["DATABASE_URL"], pool_pre_ping=True)
Session = sessionmaker(engine)
LEASE = int(os.getenv("LEASE_SECONDS", "300"))
MAX_ATTEMPTS = 3
QUEUE_CHECK_SECONDS = 5
DASHBOARD_DIR = Path(__file__).resolve().parent
logger = logging.getLogger(__name__)

class Base(DeclarativeBase): pass
class Worker(Base):
    __tablename__ = "workers"
    id: Mapped[str] = mapped_column(String(100), primary_key=True)
    last_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    capabilities: Mapped[list] = mapped_column(JSON, default=list)
class Job(Base):
    __tablename__ = "jobs"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    kind: Mapped[str] = mapped_column(String(60))
    payload: Mapped[dict] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(30), default="queued")
    worker_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    attempt: Mapped[int] = mapped_column(Integer, default=0)
    result: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))

def now(): return datetime.now(timezone.utc)


def fail_expired_jobs():
    with Session.begin() as s:
        s.execute(
            update(Job)
            .where(Job.status == "running", Job.attempt >= MAX_ATTEMPTS, Job.lease_until <= now())
            .values(
                status="failed",
                lease_until=None,
                result={
                    "error": "Worker lease expired after the final attempt",
                    "code": "lease_expired",
                    "max_attempts": MAX_ATTEMPTS,
                },
            )
        )


async def watch_queue():
    while True:
        try:
            await asyncio.to_thread(fail_expired_jobs)
        except SQLAlchemyError:
            logger.exception("Could not check for expired jobs")
        await asyncio.sleep(QUEUE_CHECK_SECONDS)


@asynccontextmanager
async def lifespan(app: FastAPI):
    await asyncio.to_thread(Base.metadata.create_all, engine)
    watcher = asyncio.create_task(watch_queue())
    try:
        yield
    finally:
        watcher.cancel()
        with suppress(asyncio.CancelledError):
            await watcher


app = FastAPI(title="rebootcore AI Server", version="1.0.0-mvp", lifespan=lifespan)

def auth(authorization: str | None = Header(default=None)):
    if not authorization or not authorization.startswith("Bearer ") or not secrets.compare_digest(authorization[7:], TOKEN):
        raise HTTPException(401, "Invalid bearer token")

class Register(BaseModel):
    worker_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    capabilities: list[str] = Field(default_factory=lambda: ["ping"], max_length=20)
class Completion(BaseModel):
    worker_id: str
    attempt: int | None = Field(default=None, ge=1)
    status: str = Field(pattern=r"^(completed|failed)$")
    result: dict[str, Any] = Field(default_factory=dict)

@app.get("/health")
def health(): return {"ok": True, "service": "rebootcore-ai-server"}

@app.get("/dashboard", include_in_schema=False)
def dashboard():
    return FileResponse(DASHBOARD_DIR / "dashboard.html", media_type="text/html")

@app.get("/dashboard.js", include_in_schema=False)
def dashboard_script():
    return FileResponse(DASHBOARD_DIR / "dashboard.js", media_type="text/javascript")

@app.get("/dashboard/resources", dependencies=[Depends(auth)])
def dashboard_resources():
    return JSONResponse(
        {"cpu": cpu_counters(), "memory": memory_usage(), "filesystem": filesystem_usage()},
        headers={"Cache-Control": "no-store"},
    )

@app.get("/dashboard/status", dependencies=[Depends(auth)])
def dashboard_status():
    snapshot = {
        "version": app.version,
        "observed_at": now().isoformat(),
        "database_ok": False,
    }
    try:
        with Session() as s:
            counts = dict(s.execute(select(Job.status, func.count()).group_by(Job.status)).all())
            worker_rows = s.scalars(select(Worker).order_by(Worker.last_seen.desc())).all()
            job_rows = s.scalars(select(Job).order_by(Job.created_at.desc()).limit(20)).all()
            snapshot.update(
                database_ok=True,
                counts=counts,
                workers=[{"id": w.id, "last_seen": w.last_seen.isoformat()} for w in worker_rows],
                jobs=[
                    {"id": j.id, "kind": j.kind, "status": j.status, "worker_id": j.worker_id, "attempt": j.attempt}
                    for j in job_rows
                ],
            )
    except SQLAlchemyError:
        pass
    return JSONResponse(snapshot, headers={"Cache-Control": "no-store"})

@app.post("/workers/register", dependencies=[Depends(auth)])
def register(body: Register):
    with Session.begin() as s:
        w = s.get(Worker, body.worker_id)
        if w is None: s.add(Worker(id=body.worker_id, last_seen=now(), capabilities=body.capabilities))
        else: w.last_seen, w.capabilities = now(), body.capabilities
    return {"ok": True, "worker_id": body.worker_id}
@app.post("/workers/{worker_id}/heartbeat", dependencies=[Depends(auth)])
def heartbeat(worker_id: str):
    with Session.begin() as s:
        w = s.get(Worker, worker_id)
        if w is None: raise HTTPException(404, "Worker not registered")
        w.last_seen = now()
    return {"ok": True}
@app.get("/workers", dependencies=[Depends(auth)])
def workers():
    with Session() as s:
        return [{"id": w.id, "last_seen": w.last_seen.isoformat(), "capabilities": w.capabilities} for w in s.scalars(select(Worker)).all()]
@app.post("/jobs", dependencies=[Depends(auth)])
def create_job(body: NewJob):
    job_id = str(uuid4())
    payload = body.model_dump(mode="json")["payload"]
    with Session.begin() as s: s.add(Job(id=job_id, kind=body.kind, payload=payload, status="queued"))
    return {"id": job_id, "status": "queued"}
@app.get("/jobs", dependencies=[Depends(auth)])
def jobs():
    with Session() as s:
        return [{"id": j.id, "kind": j.kind, "status": j.status, "worker_id": j.worker_id, "attempt": j.attempt, "result": j.result} for j in s.scalars(select(Job).order_by(Job.created_at.desc()).limit(100)).all()]

@app.get("/jobs/{job_id}", dependencies=[Depends(auth)])
def job_detail(job_id: str):
    with Session() as s:
        job = s.get(Job, job_id)
        if job is None:
            raise HTTPException(404, "Job not found")
        return JSONResponse(
            {
                "id": job.id, "kind": job.kind, "status": job.status,
                "worker_id": job.worker_id, "attempt": job.attempt,
                "created_at": job.created_at.isoformat(), "result": job.result,
            },
            headers={"Cache-Control": "no-store"},
        )

@app.post("/workers/{worker_id}/claim", dependencies=[Depends(auth)])
def claim(worker_id: str):
    with Session.begin() as s:
        w = s.get(Worker, worker_id)
        if w is None: raise HTTPException(404, "Worker not registered")
        w.last_seen = now()
        # PostgreSQL row lock avoids double-claim across multiple workers.
        stmt = (select(Job).where(Job.kind.in_(w.capabilities)).where(
            (Job.status == "queued") |
            ((Job.status == "running") & (Job.lease_until <= now()) & (Job.attempt < MAX_ATTEMPTS))
        ).order_by(Job.created_at).with_for_update(skip_locked=True).limit(1))
        j = s.scalars(stmt).first()
        if j is None: return {"job": None}
        j.status, j.worker_id, j.lease_until, j.attempt = "running", worker_id, now() + timedelta(seconds=LEASE), j.attempt + 1
        return {"job": {"id": j.id, "kind": j.kind, "payload": j.payload, "attempt": j.attempt}}
@app.post("/jobs/{job_id}/complete", dependencies=[Depends(auth)])
def complete(job_id: str, body: Completion):
    with Session.begin() as s:
        j = s.get(Job, job_id, with_for_update=True)
        if j is None: raise HTTPException(404, "Job not found")
        if j.status != "running" or j.worker_id != body.worker_id:
            raise HTTPException(409, "Job not owned by this worker")
        if j.lease_until is None or j.lease_until <= now():
            raise HTTPException(409, "Worker lease expired")
        if (body.attempt if body.attempt is not None else 1) != j.attempt:
            raise HTTPException(409, "Job attempt does not match")
        j.status, j.result, j.lease_until = body.status, body.result, None
    return {"ok": True}
