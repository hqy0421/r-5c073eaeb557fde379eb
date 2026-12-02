"""Canonical identities and durable evidence for signature approval."""

from dataclasses import dataclass
from hashlib import sha256
import json

from .imposition import Signature, Stock, impose_signature, validate_capacity
from .manuscript import identifier, read_pages
from .reading import ReadingRecord


def canonical(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def fingerprint(signature):
    return sha256(canonical(signature.snapshot())).hexdigest()


@dataclass(frozen=True)
class Approval:
    signature: Signature
    signer: str
    digest: str
    reading: ReadingRecord | None = None

    @classmethod
    def sign(cls, signature, signer, reading=None):
        approval = cls(signature, identifier(signer, "signer"), fingerprint(signature), reading)
        approval.require_reading_evidence()
        return approval

    def require_reading_evidence(self):
        if self.reading is None:
            raise ValueError("A signed proof needs a complete folded-sheet reading")
        if self.reading.digest != self.digest:
            raise ValueError("Reading evidence does not match the current proof")
        if not self.reading.complete:
            raise ValueError("The folded-sheet reading is not complete")

    @classmethod
    def read(cls, record):
        snapshot = record["snapshot"]
        pages = read_pages(snapshot["pages"])
        stock = Stock.read(snapshot["stock"])
        capacity = validate_capacity(snapshot["capacity"])
        number, first = snapshot["number"], snapshot["first"]
        if type(number) is not int or number < 1 or first != (number - 1) * capacity + 1:
            raise ValueError("Invalid approved signature position")
        if len(pages) > capacity:
            raise ValueError("Approved signature exceeds capacity")
        signature = impose_signature(number, first, pages, stock, capacity)
        reading_data = record.get("reading")
        reading = ReadingRecord.read(reading_data) if reading_data is not None else None
        approval = cls(signature, record["signer"], fingerprint(signature), reading)
        if canonical(signature.snapshot()) != canonical(snapshot) or approval.digest != record["digest"]:
            raise ValueError("Invalid approved layout or fingerprint")
        if reading is not None and reading.digest != approval.digest:
            raise ValueError("Approved reading does not match the approved proof")
        return approval

    def record(self):
        return {
            "signer": self.signer,
            "digest": self.digest,
            "reading": self.reading.record() if self.reading is not None else None,
            "snapshot": self.signature.snapshot(),
        }


def current_approval(signature, history):
    digest = fingerprint(signature)
    return next((approval for approval in reversed(history) if approval.digest == digest), None)
