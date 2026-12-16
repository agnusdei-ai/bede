/**
 * The two customer-facing addresses every license email carries, in one
 * place: where a family downloads Bede, and who they write to for help.
 *
 * Both are the addresses the website already gives families (the release
 * page, live once 1.0 is published, and the family mailbox the inquiry page
 * routes to). `test/onboarding.test.ts` fails if either is emptied or pointed
 * at a test host, so a placeholder cannot reach a customer. Where a family
 * without a key starts is the website's request page, named by the installed
 * app's setup screen (scripts/setup_wizard/wizard.py's
 * CUSTOMER_ONBOARDING_URL).
 */

/** The page or file a family downloads the Bede installer from. */
export const DOWNLOAD_URL = "https://github.com/agnusdei-ai/bede/releases/latest";

/** The mailbox a family writes to when activation or setup does not work. */
export const SUPPORT_EMAIL = "bede@agnusdei.ai";
