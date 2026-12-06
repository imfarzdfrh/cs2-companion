# Mobile motion system

Native-feeling motion without new runtime dependencies. Shared duration/easing tokens live in
packages/ui/tokens.css; app-specific interactions live in apps/mobile/app/assets/motion.css.

- 140 ms feedback for touch and controls, 240 ms route/selection changes, 420 ms chart/artwork emphasis.
- Persistent bottom navigation indicator slides between tabs. Desktop retains its sidebar.
- Enter-only route animation avoids blocking navigation behind an exit sequence.
- Short stagger for at most five initial items; filters remove stale targets immediately and animate new items.
- ELO line animates on data/range changes; actual numbers stay accurate throughout.
- Favorite heart responds only after the save succeeds. No synthetic vibration or unsupported haptic promises.
- System prefers-reduced-motion disables animations and transitions while preserving state and focus.
- Native shell suppresses viewport overscroll; ordinary browser behavior is retained.
- No scroll hijacking, global gesture listeners, animation library or perpetual decorative loops.

Playwright tests cover navigation, chart, favorite, filter, back navigation and reduced motion.
Video recordings are included in the CI test artifact. Physical phone performance and iOS Safari
remain separate QA gates; no frame-rate guarantee is made from emulator/browser tests.
