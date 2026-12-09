"""Pure recipient eligibility only; no notification transport is exercised."""
import unittest
from dataclasses import replace
from uuid import UUID

from services.safeguarding_recipient_policy import (
    Context,
    Decision,
    InstitutionalAdultPolicy,
    Outcome,
    PersonStatus,
    RouteRecord,
    RouteScope,
    decide,
)


def route(number, *, person=None, scope=RouteScope.HOUSEHOLD, **changes):
    record = RouteRecord(
        route_id=UUID(int=number),
        person_id=UUID(int=person if person is not None else number + 100),
        scope=scope,
        identity_verified=True,
        independently_reviewed=True,
        person_status=PersonStatus.NOT_IMPLICATED,
    )
    return replace(record, **changes)


class RecipientPolicyTests(unittest.TestCase):
    def test_unknown_and_implicated_persons_are_excluded(self):
        for status in (PersonStatus.UNKNOWN, PersonStatus.IMPLICATED):
            with self.subTest(status=status):
                result = decide(Context.HOUSEHOLD_CHILD, (route(1, person_status=status),))
                self.assertEqual(result, Decision(Outcome.UNAVAILABLE))

    def test_implicated_person_without_alternate_is_unavailable(self):
        self.assertEqual(
            decide(Context.HOUSEHOLD_CHILD, (route(1, person_status=PersonStatus.IMPLICATED),)),
            Decision(Outcome.UNAVAILABLE),
        )
        self.assertEqual(decide(Context.HOUSEHOLD_CHILD, ()), Decision(Outcome.UNAVAILABLE))

    def test_alternatives_are_returned_without_selection_or_priority(self):
        records = (
            route(3), route(1, person_status=PersonStatus.IMPLICATED),
            route(2), route(4, person_status=PersonStatus.UNKNOWN),
        )
        expected = Decision(Outcome.AVAILABLE, (UUID(int=2), UUID(int=3)))
        self.assertEqual(decide(Context.HOUSEHOLD_CHILD, records), expected)
        self.assertEqual(decide(Context.HOUSEHOLD_CHILD, tuple(reversed(records))), expected)

    def test_institutional_context_never_falls_back_to_household(self):
        household = route(1)
        school = route(2, scope=RouteScope.INSTITUTIONAL, person_status=PersonStatus.IMPLICATED)
        self.assertEqual(
            decide(Context.INSTITUTIONAL_CHILD, (household, school)),
            Decision(Outcome.UNAVAILABLE),
        )
        safe_school = route(3, scope=RouteScope.INSTITUTIONAL)
        self.assertEqual(
            decide(Context.INSTITUTIONAL_CHILD, (household, safe_school)),
            Decision(Outcome.AVAILABLE, (safe_school.route_id,)),
        )

    def test_household_context_cannot_use_an_institutional_route(self):
        school = route(1, scope=RouteScope.INSTITUTIONAL)
        self.assertEqual(decide(Context.HOUSEHOLD_CHILD, (school,)), Decision(Outcome.UNAVAILABLE))

    def test_identity_verification_and_independent_review_are_required(self):
        for changes in ({"identity_verified": False}, {"independently_reviewed": False}):
            with self.subTest(changes=changes):
                self.assertEqual(
                    decide(Context.HOUSEHOLD_CHILD, (route(1, **changes),)),
                    Decision(Outcome.UNAVAILABLE),
                )

    def test_persons_with_conflicting_or_unknown_statuses_are_excluded_on_all_routes(self):
        for status in (PersonStatus.IMPLICATED, PersonStatus.UNKNOWN):
            with self.subTest(status=status):
                records = (route(1, person=101), route(2, person=101, person_status=status))
                self.assertEqual(decide(Context.HOUSEHOLD_CHILD, records), Decision(Outcome.UNAVAILABLE))

    def test_private_adult_sandbox_never_has_an_automatic_route(self):
        policy = InstitutionalAdultPolicy(adopted=True, independently_reviewed=True)
        routes = (route(1), route(2, scope=RouteScope.INSTITUTIONAL))
        self.assertEqual(
            decide(Context.PRIVATE_ADULT_SANDBOX, routes, institutional_adult_policy=policy),
            Decision(Outcome.UNAVAILABLE),
        )

    def test_institutional_adult_requires_reviewed_adopted_policy_and_eligible_route(self):
        school = route(1, scope=RouteScope.INSTITUTIONAL)
        for policy in (
            None,
            InstitutionalAdultPolicy(False, True),
            InstitutionalAdultPolicy(True, False),
            InstitutionalAdultPolicy(1, True),
        ):
            with self.subTest(policy=policy):
                self.assertEqual(
                    decide(Context.INSTITUTIONAL_ADULT, (school,), institutional_adult_policy=policy),
                    Decision(Outcome.UNAVAILABLE),
                )
        policy = InstitutionalAdultPolicy(True, True)
        self.assertEqual(
            decide(Context.INSTITUTIONAL_ADULT, (school,), institutional_adult_policy=policy),
            Decision(Outcome.AVAILABLE, (school.route_id,)),
        )
        self.assertEqual(
            decide(Context.INSTITUTIONAL_ADULT, (route(2),), institutional_adult_policy=policy),
            Decision(Outcome.UNAVAILABLE),
        )

    def test_malformed_records_duplicate_ids_and_unknown_context_fail_closed(self):
        valid = route(1)
        bad_inputs = (
            ("household_child", (valid,)),
            (Context.HOUSEHOLD_CHILD, [valid]),
            (Context.HOUSEHOLD_CHILD, (valid, valid)),
            (Context.HOUSEHOLD_CHILD, (replace(valid, route_id=UUID(int=0)),)),
            (Context.HOUSEHOLD_CHILD, (replace(valid, person_id=UUID(int=0)),)),
            (Context.HOUSEHOLD_CHILD, (replace(valid, identity_verified=1),)),
            (Context.HOUSEHOLD_CHILD, (replace(valid, person_status="not_implicated"),)),
            (Context.HOUSEHOLD_CHILD, (valid, None)),
        )
        for context, records in bad_inputs:
            with self.subTest(context=context, records=records):
                self.assertEqual(decide(context, records), Decision(Outcome.UNAVAILABLE))


if __name__ == "__main__":
    unittest.main()
