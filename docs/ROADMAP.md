# V2 development roadmap

Development proceeds through independently reviewed, testable slices. The old main remains the fallback.
The draft rewrite PR is not a public release.

| Phase | Deliverable | Gate |
| --- | --- | --- |
| 1 Foundation | Same-origin API, modular backend, separated demo/live state | Typecheck, lint, unit, browser, migration and Compose checks |
| 2 Design | Shared tokens, responsive navigation, analytics cards, catalog filters, accessible loading/error | Browser tests, screenshots, human design review |
| 3 Account and reliability | Export, confirmed account deletion, cancellation-compatible client, security regressions | API tests, browser tests, privacy review |
| 4 Native demo | Android debug build, emulator startup/navigation/offline reopen | Actual emulator run, APK artifact and device evidence |
| 5 Live integration | Verified Steam login and FACEIT data, provider error behavior, webhook delivery | Configured end-to-end testing against approved provider accounts |
| 6 Production security and operations | HTTPS ingress, real-IP rate limits, backup/restore, dependency and secret review, monitoring | Security review and production smoke tests |
| 7 Native live | Secure browser handoff, App Links, credential storage, push and device registration | Signed physical-device tests, token revocation and delivery tests |
| 8 Release | Final privacy/terms, Android signing, distribution and iOS feasibility | Release checklist, operator approval and green CI |

Do not treat a coded feature as verified until the exact commit and test run are recorded.
Provider credentials must be stored outside Git; no fabricated live statistics or unsupported
remote match acceptance. The curated catalog uses original CS2 skin renders, not personal inventory. Asset provenance and public redistribution review are documented in SKIN_ASSETS.md.
