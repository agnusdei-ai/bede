---
document_type: safeguarding_policy
product: Bede
title: Bede Safeguarding Policy
prepared_date: 2026-12-28
status: draft
approval_status: pending_owner_and_qualified_review
implementation_status: must_be_verified_against_current_code
scope:
  - learner_interactions
  - safeguarding_notifications
  - sensitive_records
  - service_integrations
purpose: >
  Support learners who express possible safety concerns without turning
  disclosures into account investigations or punitive family restrictions.
product_identity: operating_system_for_classical_education
service_limits:
  - not_an_emergency_service
  - not_a_child_protection_authority
  - not_an_investigative_service
  - not_a_substitute_for_a_responsible_adult_or_qualified_professional
authorization:
  policy_documentation: requested
  code_changes: require_separate_scoped_authorization
  merges: require_exact_pr_and_commit_approval
  deployment: not_authorized_by_this_prompt
  live_license_changes: not_authorized
  outbound_family_notifications: not_authorized
  notice_publication: not_authorized
  renewed_consent_requests: not_authorized
  release_acceptance: not_authorized
unresolved:
  - safe_recipient_and_notification_rules
  - jurisdictions_and_reporting_obligations
  - staffed_human_review_service
  - sensitive_record_access_rules
  - retention_periods
  - final_notice_wording
  - whether_renewed_consent_is_required
---

# Bede Safeguarding Policy

**Draft. Internal document, not published on any public page.** No program
reads this file or its header: it turns nothing on, and it does not say that a
control is built, tested, approved or deployed.

## Role and boundaries

Bede supports adult-led classical education. Three things are kept apart:

1. Supporting the learner.
2. Handling sensitive information and determining safe, lawful notification.
3. Investigating allegations, which is not Bede's role.

An automated flag is an unverified system observation, not a confirmed finding
about a child, adult or household.

## Core commitments

- Respond calmly and without blame.
- Take possible disclosures seriously without claiming certainty.
- Avoid interrogating the learner or requesting a detailed account.
- Do not promise secrecy or guaranteed protection.
- Do not claim that a person or service has been contacted unless it has.
- Minimize unnecessary collection and disclosure.
- Separate safeguarding from billing, identity verification and licensing.
- Clearly distinguish automated detection from human review.

## What the learner is told

Bede:

- acknowledges the learner in age-appropriate language;
- reassures the learner that telling someone about harm is not wrong;
- encourages contact with a safe, trusted adult not involved in the concern;
- offers verified, location-appropriate support information;
- gives appropriate emergency guidance when immediate danger is indicated;
- describes actual notifications accurately.

Bede does not:

- ask leading or investigative questions;
- require the learner to name both parents;
- encourage confrontation with an alleged person causing harm;
- present itself as confidential counseling;
- invent helpline numbers or assume one country's services apply everywhere;
- delay necessary safety guidance for optional background processing.

Support contacts are kept as verified configuration, each with its location,
purpose and last verification date.

## Family access and the Agnus Dei boundary

A safeguarding flag or disclosure must not, by itself:

- lock a learner or household out;
- suspend or revoke a license;
- alter subscription status;
- trigger identity re-verification;
- create an Agnus Dei account-review request;
- send disclosure content to a shared adult-identity service.

Unrelated authentication, security, payment and licensing controls are
preserved. Removing the account-review workflow does not establish that no
reporting obligation could apply.

## Parent and guardian notification

Rule:

- Bede sends no automatic email or other notice to a parent or guardian about a
  possible safety concern. The owner directed on 2026-12-28 that the earlier
  alert be removed, not switched off.
- No person watches lessons or reviews flags. A family is told not to rely on
  Bede to learn that something is wrong.
- The one safeguarding notification that remains is separate: a school may name
  its own safeguarding contact to be emailed. It is not used in a family's
  install and never goes to the parent address.
- Unrelated communications, such as security alerts, are not silently disabled.

Neither of these is adopted as an automatic rule:

- "One parent named means email the other."
- "Both parents named means no escalation can ever occur."

Before any family notification is ever built, approval is needed for: qualifying events; recipient
authorization and verification; shared-account, shared-inbox and shared-device
risks; notification content and delivery surface; conditions requiring
notification to be withheld; uncertainty handling; failed and duplicate
delivery behavior; any human-review role; and applicable jurisdiction-specific
obligations.

## Human review and escalation

Bede does not claim continuous human monitoring unless it is actually staffed
and operational. Before a human-review or external-reporting workflow is built,
these are specified: the responsible organization and designated role; reviewer
qualifications and access controls; service hours and response expectations;
jurisdictions and applicable obligations; decision and escalation procedures;
data handling, retention and audit requirements; and family and learner notices.

A classifier flag alone never creates an automatic law-enforcement report.
Nothing here obstructs an applicable legal reporting duty: qualified review is
obtained rather than inventing the duty or procedure.

## Sensitive information and educational records

A flag is never presented as a confirmed abuse finding, an educational
assessment or character judgment, a disciplinary event, a reason to reduce
educational standing, or a verified allegation in an ordinary lesson summary.

Disclosure exposure is inspected through parent dashboards and learner history;
lesson summaries and adult records; exports and backups; email subjects,
preview text, bodies and links; logs and error reports; analytics and support
tools; and identity and license services.

Existing family records are not silently deleted, concealed or reassigned, and
adult access is not silently changed. Where current access could create risk,
the issue is documented and an explicit design decision is requested before the
feature is activated.

Before new safeguarding-data collection is enabled, these are specified:
purpose, minimum required data, authorized access, retention period and deletion
procedure. Safeguarding data is not used for marketing, prospect profiling or
unrelated model improvement.

## Notices and consent

Notices describe verified current behavior. Bede does not notify a parent or
guardian, so this sentence is not published: "If Bede flags a possible
safety concern, it may notify a parent or guardian by email."

Before publication, a notice explains accurately whether detection is
automated; whether humans monitor or review concerns; whether and when
notification occurs; who receives information; what is collected, disclosed and
retained; and the emergency-service limitations.

A notice does not promise confidentiality the implementation cannot provide.
Not every wording change is assumed to require renewed consent: whether the
underlying practices materially change is determined, with qualified review.

## Engineering acceptance

Sample learner data only. Required evidence before an implementation merge:

- no disclosure-triggered lockout, license suspension or Agnus Dei review;
- no disclosure emails a parent, whether it names one parent, both or neither,
  and however often it is repeated;
- supportive responses without investigative questioning;
- no false claim that notification or help occurred;
- no newly introduced leakage through logs, notifications or integrations;
- isolation across learners, recipients and records;
- failures do not falsely mark an action complete;
- false-positive tests include ordinary educational and hypothetical content;
- performance changes do not bypass required safeguards.

Tests are engineering evidence, not proof of legal compliance or safeguarding
effectiveness.

## Approval and activation

These are separate decisions, and none authorizes another: policy approval;
code review and merge; notice publication; notification or human-review
activation; release deployment.

## Unresolved decisions

- Safe-recipient and notification rules.
- Jurisdictions and reporting obligations.
- Any staffed human-review service.
- Sensitive-record access rules.
- Retention periods.
- Final notice wording.
- Whether renewed consent is required.
