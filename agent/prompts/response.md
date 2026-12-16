# DART Test Plan: SE-12 - User Login with OTP

## Overview
- **Ticket ID:** SE-12
- **Title:** User Login with OTP
- **Summary:** Validates authentication for users signing in using a registered email address and a 6-digit one-time password (OTP). Covers end-to-end authentication, input boundary handling, replay prevention, and rate-limiting safeguards.

## Test Cases
| ID | Type | Scenario | Why Required | Expected Result |
| --- | --- | --- | --- | --- |
| TC-01 | Happy Path | Successfully request and submit a valid 6-digit OTP for a registered email. | Confirms core functional business flow allows legitimate users access to their accounts. | OTP is delivered, entry validates successfully, session token/cookie is issued, and user is redirected to the dashboard. |
| TC-02 | Negative | Attempt login with an unregistered or non-existent email address. | Prevents unauthorized access and validates that non-users cannot trigger valid auth sessions. | System rejects request with an appropriate error (e.g., "Account not found" or generic message depending on enumeration policy); no OTP is generated. |
| TC-03 | Boundary | Submit OTP with fewer than 6 digits (5 digits) and more than 6 digits (7 digits). | Enforces strict payload format validation to prevent malformed queries reaching the auth backend. | Input is rejected at the client/API layer with a validation error indicating a 6-digit numeric requirement. |
| TC-04 | Negative | Enter non-numeric characters (letters, symbols, whitespace) into the OTP field. | Prevents data type mismatch errors, SQL/NoSQL injection vectors, and invalid auth states. | System rejects non-numeric input immediately; field prevents entry or API returns HTTP 400 Bad Request. |
| TC-05 | Negative | Submit an incorrect 6-digit OTP for a valid registered email. | Verifies that incorrect credentials fail authentication and do not grant unauthorized access. | Authentication fails with an "Invalid OTP" error message; session is not created. |
| TC-06 | Security | Submit a valid OTP after its expiration window has lapsed (TTL expiration). | Protects against credential reuse from intercepted or delayed communications. | System rejects the OTP with an "OTP expired" message; login is denied. |
| TC-07 | Security | Submit a valid OTP that has already been successfully consumed once. | Prevents replay attacks where an eavesdropper captures and reuses a valid OTP. | System rejects the consumed OTP with an "Invalid or expired OTP" message; duplicate session is denied. |
| TC-08 | Security | Exceed maximum allowed incorrect OTP attempts (e.g., 5 consecutive failed entries). | Mitigates brute-force attacks against the 6-digit numeric search space (1,000,000 combinations). | Account/session is temporarily locked or OTP is invalidated, requiring a fresh OTP request; rate-limit error (e.g., HTTP 429) is displayed. |
| TC-09 | Edge Case | Test email casing variance (e.g., `User.Name@Example.COM` vs `user.name@example.com`). | Ensures email normalization prevents duplicate accounts or failed lookups due to case sensitivity. | Email is normalized to lowercase; OTP is issued and validates without failure. |
| TC-10 | Edge Case | Submit email and OTP with leading or trailing whitespace. | Prevents login failures caused by copy-paste artifacts from email clients. | Leading and trailing whitespace is automatically trimmed; authentication completes successfully. |
| TC-11 | Security | Rapidly trigger OTP generation requests repeatedly (spamming "Resend OTP"). | Protects notification infrastructure (SMS/Email provider costs) and prevents spamming/denial of service. | Cooldown timer (e.g., 60 seconds) is enforced; subsequent requests before cooldown expiry are throttled (HTTP 429). |
| TC-12 | Security | Inspect network responses during OTP generation and validation. | Ensures the plain-text OTP is never leaked to the client within the API response body or headers. | API response contains only delivery status (e.g., `{"status": "sent"}`); the actual OTP value is strictly absent. |

## Review Notes & Coverage Gaps
- **OTP Expiration Window (TTL):** The ticket does not specify the OTP lifespan (industry standard is typically 3 to 10 minutes). Engineering must confirm the exact expiration threshold.
- **Account Enumeration Defense:** The description does not clarify whether an explicit error ("Email not registered") or a generic message ("If this email is registered, an OTP has been sent") should be shown. A generic message is recommended for user privacy and security.
- **Max Retry Limits:** The ticket lacks specifications for failed attempt thresholds (e.g., lock after 3 or 5 invalid attempts) and lockout duration.
- **Resend Throttle Policy:** Specific cooldown duration for the "Resend OTP" functionality needs product definition (e.g., 30s or 60s cooldown, max 3 requests per hour).
- **Session Handling:** The ticket does not define session persistence requirements (e.g., "Remember me" option, JWT expiry, or persistent cookie behavior).

Process finished with exit code 0

