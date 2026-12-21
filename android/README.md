# Token Meter (Android)

Shows Muse weekly usage and additional tokens left, refreshed manually.
No widget, no background service, INTERNET permission only.

## Flow

1. **Server address** — enter your relay address (`meter.example.com`,
   or `https://host:port`). The app probes `GET /api/v1/info` and shows
   the server name and signup mode. Plain `http://` is accepted only
   when typed explicitly, with a warning, for trusted LAN testing.
2. **Pair or sign up** — enter the one-time phone pairing code from
   your Muse agent or the server operator. If the server allows
   signup (invite/open), you can create an account in the app; it shows
   the agent pairing code to give your Muse, then pairs the phone.
3. **Usage** — opening shows the last snapshot only. **Refresh** asks
   the relay for a fresh check; your Muse agent wakes, reads the
   meter, publishes the result, and the app updates (usually under a
   minute). 60-second cooldown between refreshes.

**Profiles**: add several server + Muse account combinations and
switch between them. Removing a profile revokes its token on the
server and forgets it on the phone. Recent servers are remembered.

Package `app.tokenmeter`, minSdk 26, targetSdk 34.
Framework-only Kotlin UI, no third-party dependencies.

## Build

Requires JDK 17 and the Android SDK (platform 34). With Gradle 8.7+:

```bash
gradle assembleDebug
```

APK: `app/build/outputs/apk/debug/app-debug.apk`.
