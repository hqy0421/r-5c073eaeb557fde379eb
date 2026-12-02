"""Hand-folded proof reading: leaf-by-leaf verification evidence.

A folded signature is read in the order its physical leaves are turned after
hand folding. Every binding slot is one leaf, including unused tail slots,
which must be reported explicitly as tail blanks rather than skipped.

A reading session stops at the first defect (a skipped page, a repeated page,
a front/back position misread or a misplaced blank). The observations accepted
before the break are kept, the offending observation is rejected, and the
reader must resume from the break leaf. Only a session whose observations cover
every leaf in the expected folded order counts as complete evidence for
signing.
"""

from dataclasses import dataclass
import string

from .manuscript import identifier

BLANK = 0
REASONS = ("duplicate", "skip", "misread", "blank")


@dataclass(frozen=True)
class Leaf:
    """One physical leaf in hand-folded reading order."""

    leaf: int
    binding: int
    page: int | None
    sheet: int
    side: str
    panel: str


def folded_leaves(signature):
    """Return the signature leaves in hand-folded turning order.

    Binding slot order is the folded reading order; each slot is resolved to
    the actual sheet, side and panel it occupies on the laid-flat proof so the
    reader can check the real position in the folded view.
    """
    sources = {
        placement.slot.binding: (sheet.number, side, placement.panel)
        for sheet in signature.sheets
        for side in ("front", "back")
        for placement in getattr(sheet, side)
    }
    leaves = []
    for slot in signature.slots:
        sheet, side, panel = sources[slot.binding]
        leaves.append(
            Leaf(
                len(leaves) + 1,
                slot.binding,
                slot.number if slot.page is not None else None,
                sheet,
                side,
                panel,
            )
        )
    return tuple(leaves)


@dataclass(frozen=True)
class Break:
    """The first position where a reading departs from the folded proof."""

    leaf: int
    observed: int
    expected: int
    reason: str
    detail: str

    def record(self):
        return {
            "leaf": self.leaf, "observed": self.observed, "expected": self.expected,
            "reason": self.reason, "detail": self.detail,
        }

    @classmethod
    def read(cls, data):
        if not isinstance(data, dict):
            raise ValueError("Reading break must be an object")
        leaf = data.get("leaf")
        observed, expected = data.get("observed"), data.get("expected")
        reason, detail = data.get("reason"), data.get("detail")
        if type(leaf) is not int or leaf < 1:
            raise ValueError("Break leaf must be a positive integer")
        if type(observed) is not int or observed < 0:
            raise ValueError("Break observation must be 0 or a logical page number")
        if type(expected) is not int or expected < 0:
            raise ValueError("Break expectation must be 0 or a logical page number")
        if reason not in REASONS:
            raise ValueError("Unknown reading break reason")
        if not isinstance(detail, str) or not detail.strip():
            raise ValueError("Break detail is required")
        return cls(leaf, observed, expected, reason, detail.strip())


def _classify(leaf, observed, expected, observations):
    if observed == BLANK:
        return Break(
            leaf, observed, expected, "blank",
            f"Leaf {leaf} carries printed page {expected}; a tail blank was reported instead",
        )
    if expected == BLANK:
        return Break(
            leaf, observed, expected, "misread",
            f"Leaf {leaf} is a tail blank; printed page {observed} was read there",
        )
    if observed in observations:
        first = observations.index(observed) + 1
        return Break(
            leaf, observed, expected, "duplicate",
            f"Page {observed} was already read at leaf {first}",
        )
    if observed > expected:
        return Break(
            leaf, observed, expected, "skip",
            f"Leaf {leaf} expects page {expected}; page {observed} skips that position",
        )
    return Break(
        leaf, observed, expected, "misread",
        f"Leaf {leaf} expects page {expected}; page {observed} is on the wrong front/back position",
    )


class ReadingSession:
    """Interactive leaf-by-leaf reading of one hand-folded proof."""

    def __init__(self, signature, reader):
        from .proofs import fingerprint

        self.signature_number = signature.number
        self.stock = signature.stock.name
        self.reader = identifier(reader, "proofreader name")
        self.digest = fingerprint(signature)
        self.capacity = signature.capacity
        self.leaves = folded_leaves(signature)
        self.expected = tuple(leaf.page if leaf.page is not None else BLANK for leaf in self.leaves)
        self.observations = []
        self.break_ = None

    @property
    def next_leaf(self):
        return len(self.observations) + 1

    @property
    def complete(self):
        return self.break_ is None and len(self.observations) == self.capacity

    def record_observation(self, observed):
        """Record what is physically seen at the next leaf; return a Break or None."""
        if self.break_ is not None:
            raise ValueError(f"Resume the re-check from leaf {self.break_.leaf} before reading on")
        if len(self.observations) >= self.capacity:
            raise ValueError("Every folded leaf has already been recorded")
        if type(observed) is not int or observed < 0:
            raise ValueError("Observation must be a logical page number or 0 for a tail blank")
        leaf = self.next_leaf
        expected = self.expected[leaf - 1]
        if observed == expected:
            self.observations.append(observed)
            return None
        failure = _classify(leaf, observed, expected, tuple(self.observations))
        self.break_ = failure
        return failure

    def resume(self):
        """Clear the break so reading restarts at the first misread leaf."""
        if self.break_ is None:
            raise ValueError("There is no break to resume from")
        self.break_ = None

    def seed(self, record):
        """Replay evidence kept from an earlier interrupted attempt."""
        if record.digest != self.digest or record.signature_number != self.signature_number:
            raise ValueError("Saved reading belongs to a different proof")
        for value in record.observations:
            self.record_observation(value)
        if record.break_ is not None:
            self.break_ = record.break_


def verify_reading(signature, observations):
    """Validate a full observation sequence; return the first Break or None."""
    session = ReadingSession(signature, "verify")
    for value in observations:
        failure = session.record_observation(value)
        if failure is not None:
            return failure
    return None


@dataclass(frozen=True)
class ReadingRecord:
    """Durable reading evidence, including interrupted readings and their break."""

    signature_number: int
    digest: str
    reader: str
    stock: str
    capacity: int
    expected: tuple[int, ...]
    observations: tuple[int, ...]
    complete: bool
    break_: Break | None

    @classmethod
    def from_session(cls, session):
        return cls(
            session.signature_number, session.digest, session.reader, session.stock,
            session.capacity, session.expected, tuple(session.observations),
            session.complete, session.break_,
        )

    def record(self):
        return {
            "signature": self.signature_number,
            "digest": self.digest,
            "reader": self.reader,
            "stock": self.stock,
            "capacity": self.capacity,
            "expected": list(self.expected),
            "observations": list(self.observations),
            "complete": self.complete,
            "break": self.break_.record() if self.break_ is not None else None,
        }

    @classmethod
    def read(cls, data):
        if not isinstance(data, dict):
            raise ValueError("Reading record must be an object")
        number, digest = data.get("signature"), data.get("digest")
        if type(number) is not int or number < 1:
            raise ValueError("Reading record needs a signature number")
        if not isinstance(digest, str) or len(digest) != 64 or any(c not in string.hexdigits for c in digest):
            raise ValueError("Reading record needs the proof digest")
        reader = identifier(data.get("reader"), "proofreader name")
        stock = identifier(data.get("stock"), "stock name")
        capacity = data.get("capacity")
        if type(capacity) is not int or capacity not in (4, 8, 12, 16):
            raise ValueError("Reading record capacity must be 4, 8, 12 or 16")
        expected, observations = data.get("expected"), data.get("observations")
        if not isinstance(expected, list) or len(expected) != capacity:
            raise ValueError("Reading record must list every expected leaf")
        if not isinstance(observations, list) or not 0 <= len(observations) <= capacity:
            raise ValueError("Reading record observations are out of range")
        sequence = []
        for value in expected:
            if type(value) is not int or value < 0:
                raise ValueError("Expected leaves must be 0 or logical page numbers")
            sequence.append(value)
        seen = []
        for value in observations:
            if type(value) is not int or value < 0:
                raise ValueError("Observations must be 0 or logical page numbers")
            seen.append(value)
        complete = data.get("complete")
        if type(complete) is not bool:
            raise ValueError("Reading record completion flag must be a boolean")
        break_data = data.get("break")
        failure = Break.read(break_data) if break_data is not None else None
        if failure is not None and failure.leaf != len(seen) + 1:
            raise ValueError("Reading break must sit at the first unread leaf")
        if complete is not (failure is None and len(seen) == capacity):
            raise ValueError("Reading record completion does not match its evidence")
        return cls(number, digest, reader, stock, capacity, tuple(sequence),
                   tuple(seen), complete, failure)
