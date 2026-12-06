# Android V2: development and release QA

The current native build is a **demo-only debug APK**. Native authentication, provider data and push
notifications are disabled. The browser app is the supported route for configured real accounts.

## Build locally

Requirements: Node 24, pnpm 11.25.0, JDK 21, Android SDK / Android Studio.
From the repository root:

```sh
pnpm install --frozen-lockfile
node scripts/android-prepare.mjs
cd apps/mobile/android
./gradlew assembleDebug
```

Output: apps/mobile/android/app/build/outputs/apk/debug/app-debug.apk.
Install on a test phone with Android Studio or adb install. If an older APK with another
signing key is installed, Android may reject the install; do not uninstall a user's app without
explaining the local data loss. Debug APKs are not intended for public distribution.

## Automated QA

The V2 Android demo and emulator QA workflow builds the APK, uploads it and verifies launch,
demo onboarding, stats navigation and offline reopening on a Pixel 6 / API 35 emulator.
Screenshots, accessibility XML and logcat are uploaded separately. Workflow status and artifact
availability must be checked for the exact commit; a build alone is not device verification.

## Physical device release checklist

- Fresh install, startup, back navigation, rotation and process death.
- Small screens, gesture navigation, three-button navigation, display cutouts and Android system bars.
- Offline start/reopen, airplane mode, reconnection, background/resume.
- Theme change, keyboard and input focus, text scaling, TalkBack and touch target size.
- Review Android App Links, credential handoff, secure storage and session revocation before live native sign-in.
- Configure push only after device registration, delivery and revocation tests.
- Release signing, AAB, store privacy disclosures and device compatibility QA.
