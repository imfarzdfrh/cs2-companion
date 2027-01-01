# Pull-to-refresh

Native-feeling pull-to-refresh for the mobile app (`apps/mobile`), replacing
the profile page's "Update from Steam" button and the inventory header's
refresh icon. Implementation branch of record: this change itself.

## Screen audit

| Screen | Route | Remote data | Pull-to-refresh |
| --- | --- | --- | --- |
| Home / Dashboard | `/` | `GET /v1/stats`, `GET /v1/matches?offset=0` | Yes — both sections in parallel |
| FACEIT statistics | `/stats` | `GET /v1/stats`, `GET /v1/snapshots?days=<period>` | Yes — selected period kept |
| Match history | `/matches` | `GET /v1/matches?offset=…` | Yes — first page swap; pagination resets, search/filter preserved |
| Match detail | `/matches/[id]` | `GET /v1/matches/:id` | Yes — same match revalidated |
| Inventory | `/inventory` | `GET/POST /v1/me/inventory[/refresh]` | Yes — store refresh, server cooldown respected |
| Skin catalog | `/inventory/catalog` | `GET /v1/catalog` | Yes — selection, tab, search and category preserved |
| Notifications | `/notifications` | `GET /v1/notifications` | Yes |
| Player profile | `/profile` | `POST /v1/me/profile/refresh` (existing Steam sync) | Yes — replaces the removed button |
| Welcome / Steam sign-in | `/welcome` | OAuth redirect | **Excluded** — authentication flow |
| Match companion capabilities | `/companion` | none (static capability list) | **Excluded** — nothing remote to refresh |
| Website (`apps/website`) | — | none (static/legal pages) | **Excluded** — not part of the mobile app |

Market prices have no screen yet: the catalog's price panel is an explicit
"no price source" state and inventory items only link out to Steam Market,
so there is no market data fetch to hook a pull into. When a market screen
lands it should wrap itself in the same component.

Error-state retry buttons (`AsyncState`, `ProfileRetry`, inventory
failure/caveat panels) are kept deliberately: they are recovery actions for
a failed load or a missing Steam persona name, reachable by keyboard, not
general-purpose refresh buttons.

## Architecture

- `app/utils/pull-to-refresh.ts` — pure gesture mathematics, unit-tested
  without a browser: threshold (84px), slop, direction lock (a
  mostly-horizontal start cancels the gesture for its whole lifetime, so
  carousels/chip rows are unaffected), scroll-top rule (pulling only
  engages while the scroller under the finger is at its top, which keeps
  nested scrollers and ordinary mid-page scrolling native), and a damped
  travel curve that saturates past the threshold.
- `app/components/PullToRefresh.vue` — the only place touch listeners live.
  Non-passive `touchmove`/`touchend` handlers engage only after the
  direction lock, then `preventDefault()` stops the browser's own
  overscroll while the finger owns the gesture. Form controls, native
  dialogs and modal backdrops are excluded targets. A phase guard
  (`idle → pulling → refreshing → success|failure → idle`) makes a second
  pull during an active refresh a no-op in the component itself; once that
  refresh has completed, a new explicit pull may supersede the brief
  success/failure settle so immediate follow-up feedback (for example the
  inventory cooldown toast) is never swallowed. Each screen's loader is
  additionally coalesced/version-guarded as before. A visually hidden
  "Refresh" button (`.ptr-accessible-refresh`) is part of the component:
  it stays out of the touch layout but is focusable, reveals on focus at a
  44px target, and runs the same guarded refresh for keyboard and
  assistive-technology users.
- `app/assets/pull-to-refresh.css` — the shared indicator, plus
  `overscroll-behavior-y: none` on `html`/`body` so Chrome's native
  pull-to-refresh does not fight the app gesture.

Each screen passes its real operation as the `refresh` prop and resolves
`false` (or rejects) to report failure; the component maps that to its
failure state, so a refused or stale refresh can never display as success:

- Profile: `useCompanion().syncProfile(true)` — the exact pre-existing
  Steam sync (CSRF via the session API client, epoch + SteamID fencing,
  coalesced task). Account switches and sign-outs mid-flight resolve
  `false` and cannot overwrite the new account.
- Inventory: `useInventory().refresh()` now resolves whether fresh data
  actually landed. It joins an in-flight request, refuses during the
  server cooldown (`refreshAvailableIn`/`retryAfter`), and generation
  fencing drops late answers after an account change. A cooldown refusal
  surfaces as the failure state plus a "Steam refresh available in …"
  toast.
- Home/Stats/Matches/Detail/Notifications/Catalog: their existing loaders
  gained a `background` mode that keeps the current data on screen while
  revalidating (no skeleton flash), restores nothing on failure (the old
  data simply stays), and reports the real outcome. Every one of these
  loaders now fences stale answers three ways before applying data: a
  monotonically increasing load version (incremented again on unmount),
  the SteamID captured when the load started, and — on match detail —
  the route param. Pagination rules (`MATCH_PAGE_SIZE`, offset cap,
  de-duplication), selected-period, filter and selection state are all
  preserved.

## Visual experience

A dark glass pill drops in under the sticky app header: an amber progress
ring fills with finger travel, the arrow flips when the threshold arms
("Release to refresh"), the ring spins as a segmented arc during the real
request ("Refreshing…"), then lands on a mint check ("Updated", or the
screen-specific success label such as "Steam profile updated") or a red
cross ("Couldn't refresh" / screen-specific failure label) before settling
away. The ring svg carries its own `.ptr-ring__svg` class, separate from
the Lucide `.ptr-icon` state glyph, so sizing/spin styles can never leak
from one onto the other. While refreshing the progress arc is deliberately
incomplete (72% on, 28% off): rotating a full uniform circle would be
motion nobody can see. Content follows the finger with damped compositor
transforms only — no layout space is reserved or removed, so nothing
jumps. Colours come from the existing `--gold`/`--surface`/`--text`
tokens (which already adapt to the light theme). Under
`prefers-reduced-motion` the content does not travel, the ring does not
spin, and transitions are disabled; the state text still updates for
assistive technology via a polite live region.

The pull gesture itself is touch (`touchstart/move/end`); desktop mouse
drags are unaffected. Keyboard and switch-control users get the hidden
"Refresh" button described above instead — without any visible button
returning to the mobile layouts.

## Tests

- `tests/pull-to-refresh.test.ts` — gesture mathematics (threshold,
  cancellation, scroll-top rule, damping) and source invariants (profile
  button gone, wrappers present/absent per screen).
- `tests/e2e/pull-to-refresh.spec.ts` — real CDP touch drags: profile sync
  exactly-once + duplicate suppression, failure honesty, below-threshold /
  horizontal / mid-page / mouse drags not triggering, sign-out fencing,
  reduced motion, the segmented refreshing arc, the keyboard refresh
  control, nested horizontal/vertical scrollers keeping their own
  gestures, and one refresh-correctness test per data screen.
- Updated `profile-name`, `inventory` and `companion` specs that previously
  clicked the removed buttons now pull instead.

## Known limitations

- Desktop pointer drags intentionally do nothing (desktop layouts and
  interactions are unchanged); keyboard/assistive-technology refresh goes
  through the focus-revealed "Refresh" button, and error-state retry
  buttons remain available.
- The inventory pull is subject to Steam's server-side refresh cooldown;
  inside the cooldown the pull reports "not updated" with the remaining
  wait instead of issuing a request.
- There is no live market-price screen to attach a pull to yet (see audit).
