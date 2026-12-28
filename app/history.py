"""What was dubbed. Clearing the list on the page only hides entries: they stay in
this log, and the video files are never touched."""
from __future__ import annotations

import json
import time
from pathlib import Path

_MAX_ENTRIES = 5000


class History:
    def __init__(self, file: Path):
        self.file = file

    def load(self) -> list:
        try:
            data = json.loads(self.file.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except Exception:  # noqa: BLE001
            return []

    def _save(self, entries: list) -> None:
        tmp = self.file.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(entries, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.file)

    def record(self, job_id: str, title: str, source: str, out_path: Path, mode: str = "dub") -> None:
        entries = [e for e in self.load() if e.get("job_id") != job_id]
        entries.insert(0, {
            "job_id": job_id,
            "title": title or f"dubbed-{job_id}",
            "source": source,
            "output": str(out_path),
            "mode": mode,
            "size": out_path.stat().st_size if out_path.exists() else 0,
            "created_at": time.time(),
        })
        self._save(entries[:_MAX_ENTRIES])

    def clear(self) -> None:
        self._save([{**e, "cleared": True} for e in self.load()])

    def rows(self) -> list:
        """Every dub for the page, newest first. ``available`` is False when the file is gone."""
        rows = []
        for entry in self.load():
            out = Path(entry.get("output") or "")
            available = out.is_file()
            rows.append({
                "job_id": entry.get("job_id"),
                "title": entry.get("title") or "Dubbed video",
                "mode": entry.get("mode") or "dub",
                "source": entry.get("source", ""),
                "size": out.stat().st_size if available else entry.get("size"),
                "created_at": entry.get("created_at"),
                "available": available,
                "cleared": bool(entry.get("cleared")),
            })
        return rows
