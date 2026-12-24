"""Job tracking with thread-safe event emission for SSE streaming."""
from __future__ import annotations

import asyncio
import uuid


class Job:
    def __init__(self, job_id: str):
        self.id = job_id
        self.status = "queued"
        self.events: list = []
        self.listeners: list = []
        self.result = None
        self.error = None
        self.title = None
        self._loop = asyncio.get_running_loop()

    def emit(self, type_: str, **data) -> None:
        # Thread-safe: always deliver on the event loop.
        self._loop.call_soon_threadsafe(self._emit, type_, data)

    def _emit(self, type_: str, data: dict) -> None:
        event = {"type": type_, **data}
        self.events.append(event)
        if type_ in ("done", "error"):
            self.status = type_
        for queue in list(self.listeners):
            queue.put_nowait(event)

    def subscribe(self) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue()
        self.listeners.append(queue)
        return queue

    def unsubscribe(self, queue) -> None:
        try:
            self.listeners.remove(queue)
        except ValueError:
            pass


class JobManager:
    def __init__(self):
        self.jobs: dict[str, Job] = {}

    def create(self) -> Job:
        job = Job(uuid.uuid4().hex[:12])
        self.jobs[job.id] = job
        return job

    def get(self, job_id: str) -> Job | None:
        return self.jobs.get(job_id)
