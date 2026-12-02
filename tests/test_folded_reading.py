import tempfile
import unittest
from pathlib import Path

from folioimpose.imposition import Stock
from folioimpose.job import Job
from folioimpose.output import manifest, preflight
from folioimpose.proofs import Approval, fingerprint
from folioimpose.reading import BLANK, ReadingRecord, ReadingSession, folded_leaves, verify_reading

from test_press_workflow import SAMPLES, expected_reading, page_material, read_folded


class FoldedReading(unittest.TestCase):
    def setUp(self):
        self.job = Job.read(SAMPLES / "field-notes.json")
        self.first = self.job.layout[0]
        self.tail = self.job.layout[1]

    def start(self, signature=None, reader="Ivo Proof"):
        return ReadingSession(signature or self.first, reader)

    def test_folded_leaves_resolve_actual_sheet_side_and_panel(self):
        leaves = folded_leaves(self.first)
        self.assertEqual([leaf.leaf for leaf in leaves], list(range(1, 9)))
        self.assertEqual([leaf.binding for leaf in leaves], list(range(1, 9)))
        by_binding = {leaf.binding: leaf for leaf in leaves}
        # Outer sheet long-turn: front (8, 1), back (2, 7); inner: front (6, 3), back (4, 5)
        self.assertEqual((by_binding[1].sheet, by_binding[1].side, by_binding[1].panel), (1, "front", "right"))
        self.assertEqual((by_binding[2].sheet, by_binding[2].side, by_binding[2].panel), (1, "back", "left"))
        self.assertEqual((by_binding[7].sheet, by_binding[7].side, by_binding[7].panel), (1, "back", "right"))
        self.assertEqual((by_binding[3].sheet, by_binding[3].side, by_binding[3].panel), (2, "front", "right"))
        # Tail signature: padding slots are explicitly blank leaves, not missing leaves
        tail_leaves = folded_leaves(self.tail)
        self.assertEqual([leaf.page for leaf in tail_leaves], [9, 10, 11, None, None, None, None, None])
        self.assertTrue(all(leaf.page is None and leaf.panel for leaf in tail_leaves[3:]))

    def test_complete_reading_records_every_leaf_including_tail_blanks(self):
        session = self.start(self.tail)
        for value in (9, 10, 11):
            self.assertIsNone(session.record_observation(value))
        self.assertFalse(session.complete)
        failure = session.record_observation(12)  # printed page where the tail blank sits
        self.assertEqual((failure.leaf, failure.reason), (4, "misread"))
        session.resume()
        for _ in range(5):
            self.assertIsNone(session.record_observation(BLANK))
        self.assertTrue(session.complete)
        record = self.job.commit_reading(session)
        self.assertEqual(record.expected, (9, 10, 11, 0, 0, 0, 0, 0))
        self.assertEqual(record.observations, (9, 10, 11, 0, 0, 0, 0, 0))

    def test_signing_requires_a_complete_reading_of_the_current_proof(self):
        with self.assertRaisesRegex(ValueError, "leaf by leaf"):
            self.job.sign(1, "Ivo Proof")
        session = self.start()
        session.record_observation(1)
        self.job.commit_reading(session)
        with self.assertRaisesRegex(ValueError, "not complete"):
            self.job.sign(1, "Ivo Proof")
        for value in expected_reading(self.first)[1:]:
            session.record_observation(value)
        self.job.commit_reading(session)
        approval = self.job.sign(1, "Ivo Proof")
        self.assertTrue(approval.reading.complete)
        self.assertEqual(approval.reading.digest, approval.digest)

    def test_skip_duplicate_and_blank_breaks_name_the_first_break_only(self):
        session = self.start()
        session.record_observation(1)
        skip = session.record_observation(3)  # leaf 2 expects page 2
        self.assertEqual((skip.leaf, skip.reason), (2, "skip"))
        with self.assertRaisesRegex(ValueError, "Resume the re-check"):
            session.record_observation(4)
        session.resume()
        self.assertEqual(session.observations, [1])  # accepted evidence before the break is kept
        self.assertEqual(session.record_observation(2), None)
        duplicate = session.record_observation(2)  # leaf 3 expects page 3
        self.assertEqual((duplicate.leaf, duplicate.reason), (3, "duplicate"))
        session.resume()
        blank = session.record_observation(BLANK)  # leaf 3 carries printed page 3
        self.assertEqual((blank.leaf, blank.reason), (3, "blank"))
        session.resume()
        for value in expected_reading(self.first)[2:]:
            self.assertIsNone(session.record_observation(value))
        self.assertTrue(session.complete)

    def test_filling_the_page_count_is_not_evidence_when_order_is_wrong(self):
        swapped = [1, 2, 4, 3, 5, 6, 7, 8]  # adjacent leaves 3 and 4 exchanged
        failure = verify_reading(self.first, swapped)
        self.assertEqual((failure.leaf, failure.reason, failure.observed, failure.expected), (3, "skip", 4, 3))
        session = self.start()
        session.record_observation(1)
        session.record_observation(2)
        session.record_observation(4)  # same first break, recorded against the live proof
        self.job.commit_reading(session)
        with self.assertRaisesRegex(ValueError, "stops at leaf 3"):
            self.job.sign(1, "Ivo Proof")

    def test_adjacent_swap_requires_recheck_from_first_misread_leaf(self):
        session = self.start()
        session.record_observation(1)
        session.record_observation(2)
        failure = session.record_observation(4)  # pages 3 and 4 are swapped on the folded proof
        self.assertEqual(failure.leaf, 3)
        session.resume()
        # Re-check starts at the first misread leaf; both swapped pages get read again there
        for value in (3, 4, 5, 6, 7, 8):
            self.assertIsNone(session.record_observation(value))
        self.assertTrue(session.complete)
        self.job.commit_reading(session)
        approval = self.job.sign(1, "Ivo Proof")
        self.assertEqual(approval.reading.observations, tuple(range(1, 9)))

    def test_repeated_wrong_read_keeps_breaking_at_the_same_leaf(self):
        session = self.start()
        first = session.record_observation(2)  # leaf 1 expects page 1: skips leaf 1
        self.assertEqual((first.leaf, first.reason), (1, "skip"))
        session.resume()
        again = session.record_observation(3)
        self.assertEqual((again.leaf, again.reason), (1, "skip"))
        session.resume()
        self.assertIsNone(session.record_observation(1))

    def test_begin_reading_replays_kept_evidence_and_its_break(self):
        session = self.start()
        session.record_observation(1)
        session.record_observation(3)  # break at leaf 2
        self.job.commit_reading(session)
        resumed = self.job.begin_reading(1, "Ivo Proof")
        self.assertEqual(resumed.observations, [1])
        self.assertEqual((resumed.break_.leaf, resumed.break_.reason), (2, "skip"))
        resumed.resume()
        for value in expected_reading(self.first)[1:]:
            self.assertIsNone(resumed.record_observation(value))
        record = self.job.commit_reading(resumed)
        self.assertTrue(record.complete)
        # A complete reading is not replayed: a new proof attempt starts empty
        fresh = self.job.begin_reading(1, "Ivo Proof")
        self.assertEqual(fresh.observations, [])
        self.assertIsNone(fresh.break_)

    def test_paper_or_fold_change_invalidates_reading_but_keeps_the_old_evidence(self):
        read_folded(self.job, 1)
        self.assertTrue(self.job.latest_reading(self.first).complete)
        self.job.configure(Stock("Mill B", 425, 301, 12, "long"), 8)
        changed = self.job.layout[0]
        self.assertIsNone(self.job.latest_reading(changed))
        with self.assertRaisesRegex(ValueError, "leaf by leaf"):
            self.job.sign(1, "Ivo Proof")
        old = [item for item in self.job.readings if item.signature_number == 1][0]
        self.assertTrue(old.complete)  # the old reading still opens with its original evidence
        self.assertNotEqual(old.digest, fingerprint(changed))

    def test_broken_reading_survives_replan_and_round_trip(self):
        session = self.start()
        session.record_observation(1)
        session.record_observation(3)  # break at leaf 2
        broken = self.job.commit_reading(session)
        self.job.replace_page("p03", page_material("tide-window-r2.json"))
        self.assertIsNone(self.job.latest_reading(self.job.layout[0]))
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "project.json"
            self.job.save(target)
            reloaded = Job.read(target)
        kept = [item for item in reloaded.readings if item.signature_number == 1][0]
        self.assertEqual(kept.break_.leaf, broken.break_.leaf)
        self.assertEqual(kept.break_.reason, "skip")
        self.assertEqual(kept.observations, (1,))
        self.assertFalse(kept.complete)

    def test_approval_round_trip_carries_reading_and_rejects_mismatched_evidence(self):
        read_folded(self.job, 1)
        approval = self.job.sign(1, "Ivo Proof")
        record = approval.record()
        self.assertEqual(Approval.read(record).reading, approval.reading)
        record["reading"]["digest"] = "a" * 64
        with self.assertRaisesRegex(ValueError, "does not match"):
            Approval.read(record)

    def test_reading_records_reject_tampered_evidence(self):
        good = read_folded(self.job, 1)
        payload = good.record()
        payload["complete"] = False
        with self.assertRaisesRegex(ValueError, "completion does not match"):
            ReadingRecord.read(payload)
        payload = good.record()
        payload["break"] = {"leaf": 4, "observed": 1, "expected": 1, "reason": "skip", "detail": "x"}
        with self.assertRaisesRegex(ValueError, "first unread leaf"):
            ReadingRecord.read(payload)

    def test_legacy_v1_approval_without_reading_is_flagged_by_preflight(self):
        job = Job.read(SAMPLES / "field-notes-v1-proof-history.json")
        messages = {finding.signature: finding.message for finding in preflight(job)}
        self.assertIn("folded", messages[1])  # unsigned current layout needs reading + signing
        self.assertIn("predates folded-sheet readings", messages[2])

    def test_press_manifest_embeds_the_folded_reading(self):
        read_folded(self.job, 1)
        read_folded(self.job, 2)
        self.job.sign(1, "Ivo Proof")
        self.job.sign(2, "Ivo Proof")
        rows = manifest(self.job)["signatures"]
        reading = rows[0]["folded_reading"]
        self.assertTrue(reading["complete"])
        self.assertEqual(reading["observations"], list(range(1, 9)))
        self.assertEqual(rows[1]["folded_reading"]["expected"], [9, 10, 11, 0, 0, 0, 0, 0])


if __name__ == "__main__":
    unittest.main()
