import asyncio
import unittest

from services.governed_orchestrator import (
    Scope, Evidence,
    Recommendation, Decision, review_recommendation,
)


class OrchestratorTests(unittest.TestCase):
    def test_teacher_review_enforced(self):
        async def scenario():
            saved = []
            events = []
            async def auth(scope, task): return scope.campus_id == "campus-a"
            async def audit(scope, task, event): events.append(event)
            async def persist(scope, proposal, decision): saved.append(decision)
            rec = Recommendation("Practice reading", (Evidence("source-1", "Observation"),))
            await review_recommendation(Scope("campus-a", "learner", "teacher"), rec,
                                        Decision.EDIT, authorize=auth, persist=persist, audit=audit)
            self.assertEqual(saved, [Decision.EDIT])
            with self.assertRaises(PermissionError):
                await review_recommendation(Scope("campus-b", "learner", "teacher"), rec,
                                            Decision.APPROVE, authorize=auth, persist=persist, audit=audit)
            self.assertEqual(saved, [Decision.EDIT])
        asyncio.run(scenario())

    def test_malformed_teacher_decision_never_persists(self):
        async def scenario():
            writes = []
            audits = []
            async def auth(scope, action):
                return True
            async def persist(*args):
                writes.append(args)
            async def audit(scope, subject, event):
                audits.append(event)
            scope = Scope("campus-a", "learner-a", "teacher-a")
            proposal = Recommendation("Review reading", (Evidence("e1", "Observation"),))
            for invalid in ("approve", None, "unknown"):
                with self.assertRaises(ValueError):
                    await review_recommendation(
                        scope, proposal, invalid, authorize=auth,
                        persist=persist, audit=audit,
                    )
            self.assertEqual(writes, [])
            self.assertEqual(audits, [])
        asyncio.run(scenario())

    def test_missing_evidence_is_refused(self):
        async def scenario():
            async def auth(s, t): return True
            async def audit(s, t, e): pass
            async def persist(*args): raise AssertionError("should not persist")
            with self.assertRaises(ValueError):
                await review_recommendation(Scope("c", "l", "t"), Recommendation("x", ()),
                                            Decision.APPROVE, authorize=auth, persist=persist, audit=audit)
        asyncio.run(scenario())


if __name__ == "__main__":
    unittest.main()
