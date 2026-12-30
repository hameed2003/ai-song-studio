import unittest

from merge_discovery_history import merge_ledgers, merge_record, parse_time


class DiscoveryHistoryMergeTests(unittest.TestCase):
    def record(self, status, version=1, seen="2026-12-29T10:00:00+00:00", **extra):
        value = {
            "source": "ccmixter",
            "source_id": "123",
            "status": status,
            "policy_version": version,
            "first_seen_at": "2026-12-29T09:00:00+00:00",
            "last_seen_at": seen,
            "queries": ["singer"],
        }
        value.update(extra)
        return value

    def test_newer_policy_retryable_state_beats_old_rejection(self):
        old = self.record("rejected", version=1, reason="old policy")
        new = self.record(
            "retryable", version=2, seen="2026-12-29T11:00:00+00:00",
            reason="temporary network failure", queries=["folk"],
        )
        merged = merge_record(old, new)
        self.assertEqual(merged["status"], "retryable")
        self.assertEqual(merged["reason"], "temporary network failure")
        self.assertEqual(merged["policy_version"], 2)
        self.assertEqual(merged["queries"], ["singer", "folk"])

    def test_candidate_is_not_downgraded_by_older_or_newer_rejection(self):
        candidate = self.record(
            "candidate", version=2, reason="downloaded for human review"
        )
        rejected = self.record(
            "rejected", version=3, seen="2026-12-29T12:00:00+00:00",
            reason="metadata changed",
        )
        merged = merge_record(candidate, rejected)
        self.assertEqual(merged["status"], "candidate")
        self.assertEqual(merged["reason"], "downloaded for human review")

    def test_approved_outweighs_candidate_and_duplicate(self):
        approved = self.record("approved", reason="owner approved")
        for status in ("candidate", "duplicate", "rejected", "seen"):
            with self.subTest(status=status):
                merged = merge_record(approved, self.record(status, version=99))
                self.assertEqual(merged["status"], "approved")

    def test_explicit_a_cappella_rejection_overrides_an_unreviewed_candidate(self):
        candidate = self.record("candidate", reason="Downloaded and quarantined")
        rejected = self.record(
            "rejected", version=2,
            seen="2026-12-30T08:00:00+00:00",
            reason="Rejected from quarantine because ccMixter source metadata explicitly identifies a cappella/isolated-stem content: acappella",
        )
        merged = merge_record(candidate, rejected)
        self.assertEqual(merged["status"], "rejected")
        self.assertIn("a cappella", merged["reason"])

    def test_owner_approval_is_never_overridden_by_explicit_rejection(self):
        approved = self.record("approved", reason="Owner confirmed full song")
        rejected = self.record(
            "rejected", version=99,
            seen="2026-12-30T12:00:00+00:00",
            reason="Rejected from quarantine because ccMixter source metadata explicitly identifies a cappella/isolated-stem content: acappella",
        )
        merged = merge_record(approved, rejected)
        self.assertEqual(merged["status"], "approved")
        self.assertEqual(merged["reason"], "Owner confirmed full song")

    def test_candidate_outweighs_duplicate(self):
        merged = merge_record(
            self.record("candidate", reason="candidate"),
            self.record("duplicate", version=9, reason="hash match"),
        )
        self.assertEqual(merged["status"], "candidate")
        self.assertEqual(merged["reason"], "candidate")

    def test_parse_time_normalizes_naive_and_aware_values(self):
        naive = parse_time("2026-12-29T10:00:00")
        aware = parse_time("2026-12-29T10:00:00+00:00")
        self.assertEqual(naive, aware)

    def test_first_and_last_seen_and_unique_queries_are_merged(self):
        left = self.record(
            "seen", version=1, seen="2026-12-29T10:00:00+00:00",
            first_seen_at="2026-12-29T09:00:00+00:00",
            queries=["singer", "folk"],
        )
        right = self.record(
            "retryable", version=2, seen="2026-12-29T12:00:00+00:00",
            first_seen_at="2026-12-28T09:00:00+00:00",
            queries=["folk", "rock"],
        )
        merged = merge_record(left, right)
        self.assertEqual(merged["first_seen_at"], "2026-12-28T09:00:00+00:00")
        self.assertEqual(merged["last_seen_at"], "2026-12-29T12:00:00+00:00")
        self.assertEqual(merged["queries"], ["singer", "folk", "rock"])

    def test_disabled_source_candidates_are_rejected_but_approvals_are_preserved(self):
        base = {
            "schema_version": 1,
            "records": {
                "internet_archive:old-candidate": {
                    "source": "internet_archive",
                    "status": "candidate",
                    "reason": "Downloaded and quarantined",
                },
                "internet_archive:approved": {
                    "source": "internet_archive",
                    "status": "approved",
                    "reason": "Owner approved",
                },
                "ccmixter:candidate": {
                    "source": "ccmixter",
                    "status": "candidate",
                },
            },
        }
        merged = merge_ledgers(base, {"schema_version": 1, "records": {}},
                               disabled_sources={"internet_archive"})
        self.assertEqual(merged["records"]["internet_archive:old-candidate"]["status"], "rejected")
        self.assertIn("Source disabled", merged["records"]["internet_archive:old-candidate"]["reason"])
        self.assertEqual(merged["records"]["internet_archive:approved"]["status"], "approved")
        self.assertEqual(merged["records"]["ccmixter:candidate"]["status"], "candidate")

    def test_ledger_union_recalculates_record_count_and_keeps_both_sources(self):
        base = {
            "schema_version": 1,
            "record_count": 1,
            "records": {"ccmixter:1": self.record("candidate")},
        }
        incoming = {
            "schema_version": 2,
            "record_count": 2,
            "records": {
                "ccmixter:1": self.record("rejected", version=4),
                "wikimedia:2": {"source": "wikimedia", "status": "seen"},
            },
        }
        merged = merge_ledgers(base, incoming)
        self.assertEqual(merged["schema_version"], 2)
        self.assertEqual(merged["record_count"], 2)
        self.assertEqual(set(merged["records"]), {"ccmixter:1", "wikimedia:2"})
        self.assertEqual(merged["records"]["ccmixter:1"]["status"], "candidate")

    def test_legacy_explicit_source_rejection_reasons_override_unreviewed_candidates(self):
        reasons = (
            "Explicit source metadata identifies a cappella/isolated-stem content: acappella",
            "Title, API tags or filename explicitly identifies a stem, a cappella or non-song file",
            "Title/category indicates speech, a cappella or isolated voice",
        )
        candidate = self.record("candidate", reason="Downloaded and quarantined")
        for reason in reasons:
            with self.subTest(reason=reason):
                rejected = self.record("rejected", version=1, reason=reason)
                merged = merge_record(candidate, rejected)
                self.assertEqual(merged["status"], "rejected")
                self.assertEqual(merged["reason"], reason)

    def test_structured_policy_rejection_overrides_candidate_but_not_approval(self):
        candidate = self.record("candidate")
        rejected = self.record(
            "rejected",
            reason="legacy reason",
            policy_decision="explicit_source_rejection",
        )
        self.assertEqual(merge_record(candidate, rejected)["status"], "rejected")
        approved = self.record("approved", reason="owner approval")
        self.assertEqual(merge_record(approved, rejected)["status"], "approved")


if __name__ == "__main__":
    unittest.main()
