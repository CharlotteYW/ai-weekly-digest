"""Persistent state, stored as JSON files in state/ and committed to the repo."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path


@dataclass
class State:
    stories: dict[str, dict] = field(default_factory=dict)
    sent: dict[str, dict] = field(default_factory=dict)
    seen_urls: dict[str, list[str]] = field(default_factory=dict)

    FILES = {"stories": "stories.json", "sent": "sent.json", "seen_urls": "seen_urls.json"}

    @classmethod
    def load(cls, state_dir: str | Path) -> "State":
        d = Path(state_dir)
        data = {}
        for attr, name in cls.FILES.items():
            path = d / name
            data[attr] = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        return cls(**data)

    def save(self, state_dir: str | Path) -> None:
        d = Path(state_dir)
        d.mkdir(parents=True, exist_ok=True)
        for attr, name in self.FILES.items():
            (d / name).write_text(
                json.dumps(getattr(self, attr), ensure_ascii=False, indent=1, sort_keys=True) + "\n",
                encoding="utf-8",
            )

    def sent_keys(self) -> set[str]:
        return {k for entry in self.sent.values() for k in entry.get("keys", [])}

    def is_sent(self, story: dict) -> bool:
        return story["id"] in self.sent or bool(set(story.get("keys", [])) & self.sent_keys())

    def mark_sent(self, story: dict, url: str, on: date) -> None:
        self.sent[story["id"]] = {
            "date": on.isoformat(),
            "name": story["name"],
            "url": url,
            "keys": sorted(set(story.get("keys", [])) | {f"url:{url}"}),
        }

    def prune(self, today: date, history_weeks: int) -> int:
        cutoff = (today - timedelta(weeks=history_weeks)).isoformat()
        old = [sid for sid, s in self.stories.items() if (s.get("last_seen") or "") < cutoff]
        for sid in old:
            del self.stories[sid]
        return len(old)
