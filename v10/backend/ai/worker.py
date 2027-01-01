"""Pekerja AI Antrean Non-Blocking (CCTV Satpam v10).
Menjalankan analisis DeepSeek di background agar deteksi YOLO & notifikasi tidak pernah melambat
atau berhenti meskipun API AI sedang lambat, limit, atau internet putus."""
from __future__ import annotations

import pathlib
import threading
import time
from .. import db
from . import deepseek_pool


class AIWorker:
    def __init__(self, db_path: pathlib.Path | None = None):
        self.db_path = db_path
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def process_one(self, http_post_fn=None) -> bool:
        job = db.pop_ai_job(self.db_path)
        if not job:
            return False
        try:
            res = deepseek_pool.summarize_event(job["payload"], http_post_fn=http_post_fn)
            db.update_event_ai(
                job["event_uid"],
                summary=res["summary"],
                risk=res["risk_level"],
                provider=res["provider"],
                status="fallback" if res.get("fallback") else "done",
                person_profile=res.get("person_profile") or None,
                threat_score=res.get("threat_score"),
                db_path=self.db_path,
            )
            db.finish_ai_job(job["id"], ok=True, db_path=self.db_path)
            return True
        except Exception as e:
            db.finish_ai_job(job["id"], ok=False, error=str(e), db_path=self.db_path)
            return True

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="v10-ai-worker")
        self._thread.start()

    def stop(self):
        self._stop.set()

    def _loop(self):
        try:
            db.requeue_stuck_ai_jobs(db_path=self.db_path)
        except Exception:
            pass
        while not self._stop.is_set():
            try:
                if not self.process_one():
                    self._stop.wait(1.5)
            except Exception:
                self._stop.wait(3.0)


ai_worker = AIWorker()
