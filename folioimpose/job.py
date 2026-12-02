"""Project state, current proofs and V1 workbench persistence."""

from dataclasses import asdict
import json
import os
from pathlib import Path
import tempfile

from .imposition import Stock, plan, trim_fits
from .manuscript import identifier, read_pages, substitute
from .proofs import Approval, current_approval, fingerprint
from .reading import ReadingRecord, ReadingSession


def atomic_write(path, payload):
    path = Path(path)
    pending = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            pending = Path(stream.name)
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        pending.replace(path)
    finally:
        if pending is not None:
            pending.unlink(missing_ok=True)


class Job:
    def __init__(self, name, pages, stock, capacity, history=(), active=(), readings=()):
        self.name = identifier(name, "job name")
        self.pages, self.stock, self.capacity = pages, stock, capacity
        self.layout = plan(pages, stock, capacity)
        self.history = tuple(history)
        self.active = frozenset(active)
        self.readings = tuple(readings)
        evidence = {approval.digest for approval in self.history}
        available = {fingerprint(signature) for signature in self.layout}
        if not self.active <= evidence & available:
            raise ValueError("Active approvals must match the current layout and its history")
        for item in self.readings:
            if item.signature_number > len(self.layout):
                raise ValueError("Reading record refers to an unknown signature")

    @classmethod
    def read(cls, path):
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
        if type(data["format"]) is not int or data["format"] != 1:
            raise ValueError("Unsupported FolioImpose project format")
        readings = tuple(ReadingRecord.read(item) for item in data.get("readings", ()))
        return cls(
            data["name"], read_pages(data["pages"]), Stock.read(data["stock"]),
            data["capacity"], (Approval.read(item) for item in data["history"]),
            data["active"], readings,
        )

    def record(self):
        return {
            "format": 1, "name": self.name, "pages": [page.record() for page in self.pages],
            "stock": asdict(self.stock), "capacity": self.capacity,
            "history": [approval.record() for approval in self.history], "active": sorted(self.active),
            "readings": [item.record() for item in self.readings],
        }

    def save(self, path):
        atomic_write(path, (json.dumps(self.record(), ensure_ascii=False, indent=2) + "\n").encode("utf-8"))

    def replan(self, pages, stock, capacity):
        layout = plan(pages, stock, capacity)
        active = self.active & {fingerprint(signature) for signature in layout}
        self.pages, self.stock, self.capacity, self.layout, self.active = pages, stock, capacity, layout, active

    def replace_page(self, target, replacement):
        self.replan(substitute(self.pages, target, replacement), self.stock, self.capacity)

    def configure(self, stock, capacity):
        self.replan(self.pages, stock, capacity)

    def begin_reading(self, number, reader):
        """Open a folded-sheet reading, replaying any kept evidence for this proof."""
        if not 1 <= number <= len(self.layout):
            raise ValueError("Unknown signature number")
        signature = self.layout[number - 1]
        session = ReadingSession(signature, reader)
        previous = self.latest_reading(signature)
        if previous is not None and not previous.complete:
            session.seed(previous)
        return session

    def commit_reading(self, session):
        record = ReadingRecord.from_session(session)
        self.readings += (record,)
        return record

    def latest_reading(self, signature):
        digest = fingerprint(signature)
        return next(
            (item for item in reversed(self.readings)
             if item.signature_number == signature.number and item.digest == digest),
            None,
        )

    def sign(self, number, signer):
        if not 1 <= number <= len(self.layout):
            raise ValueError("Unknown signature number")
        signature = self.layout[number - 1]
        if any(not trim_fits(p, signature.stock) for sheet in signature.sheets for p in (*sheet.front, *sheet.back)):
            raise ValueError("Resolve trim violations before signing")
        reading = self.latest_reading(signature)
        if reading is None:
            raise ValueError("Read the hand-folded proof leaf by leaf before signing")
        if not reading.complete:
            break_ = reading.break_
            if break_ is not None:
                raise ValueError(
                    f"Folded reading stops at leaf {break_.leaf}: {break_.detail}. "
                    "Re-check from that leaf before signing"
                )
            raise ValueError("The folded-sheet reading is not complete")
        approval = Approval.sign(signature, signer, reading)
        self.history += (approval,)
        self.active |= {approval.digest}
        return approval

    def approval_for(self, signature):
        if fingerprint(signature) in self.active:
            return current_approval(signature, self.history)
        return None
