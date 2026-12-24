"""Build constants shared by the installed service and the setup wizard.

Only the isolated staging build pins the public SPKI in its build context.
There is no runtime environment switch or second signature verifier.
"""
STAGING_SPKI = ""
STAGING_ORIGIN = "https://bede-license-server-staging.agnusdei.workers.dev"
