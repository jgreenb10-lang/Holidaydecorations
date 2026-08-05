# Shipping Greeny to the Apple App Store

This is the full checklist for turning this Flask + HTML app into a
submitted, review-passing iOS app. Read the **hard requirements** section
first — several steps genuinely cannot be done from this machine or by an
AI agent on your behalf, no matter how the rest of the code is prepared.

## Hard requirements (only you can do these)

| Requirement | Why |
|---|---|
| **A Mac running Xcode** (free, from the Mac App Store) | Apple only allows building/signing/submitting iOS apps from Xcode on macOS. There is no Windows or Linux path. |
| **Apple Developer Program enrollment** — $99/year | Required to get an App Store Connect account, code-signing certificates, and submit for review. Enrolls under *your* Apple ID and identity (or a registered business with a D-U-N-S number if you enroll as an organization) — this is account creation + a paid transaction, which is why I can't do it for you. |
| **A public HTTPS backend** | The app on a user's phone can't reach `127.0.0.1` on your laptop. You need this Flask app running somewhere with a real domain and a valid TLS certificate (e.g. Render, Fly.io, Railway, a VPS behind Caddy/nginx). Budget ~$5–20/month depending on host. |
| **A real Privacy Policy page**, hosted at a public URL | Required in App Store Connect. Must accurately describe what you collect (see Privacy section below) — you can't submit without it. |
| **App icons and screenshots** | I generated a placeholder icon set (`static/icons/`, `scripts/generate_icons.py`) so there's something to build with today. Swap it for real brand artwork before you submit — Apple rejects app icons that look like placeholders (Guideline 4.3). |

Everything below this line is either already done in this repo, or is a
step you run yourself on your Mac once you have the above.

## Why "wrap the website" and not rebuild native

The fastest, lowest-risk path for an app like this — forms, photo upload,
API calls, no heavy on-device graphics — is **Capacitor**: it packages a
native iOS shell around a WebView pointed at your live site. You keep this
exact Flask + HTML codebase; Capacitor just gives it an app icon, a
bundle ID, and access to native APIs.

**The catch — Guideline 4.2 (Minimum Functionality).** Apple rejects apps
that are "just a website in a box" with nothing native added. To pass
review, the wrapped app needs to feel like an app, not a bookmark:

- Use the **native Camera plugin** (`@capacitor/camera`) for the photo
  upload step instead of a plain `<input type="file">` — this is the
  single highest-leverage change, since "upload a photo of your house" is
  the app's core interaction.
- Add a proper **native splash screen and app icon** (already scaffolded).
- Handle **offline / no-connection** gracefully (a native alert, not a
  blank white screen) via `@capacitor/network`.
- Consider a **native share sheet** for the finished design
  (`@capacitor/share`) and optionally **push notifications**
  (`@capacitor/push-notifications`) for "your quote is ready."

None of this is optional cosmetic polish — apps that skip it are the most
commonly rejected category under 4.2.

## Step 1 — Point the app at your deployed backend

Right now `BACKEND_URL` in `templates/index.html` is `""` (relative paths,
same-origin). For the wrapped app, the cleanest setup is **Capacitor's
`server.url`** pointed at your live HTTPS deployment — the WebView loads
your real site directly, so every `fetch()` call stays same-origin and you
don't need to touch CORS at all:

```json
// capacitor.config.json
{
  "appId": "com.yourcompany.greeny",
  "appName": "Greeny",
  "webDir": "www",
  "server": {
    "url": "https://your-deployed-domain.com",
    "cleartext": false
  }
}
```

(A starter `capacitor.config.json` and `package.json` are already in this
repo — see below.) This means: deploy the Flask app first, get it fully
working over HTTPS, *then* build the iOS wrapper.

## Step 2 — Install Capacitor (run on your Mac)

```bash
npm init -y
npm install @capacitor/core @capacitor/cli @capacitor/camera @capacitor/network @capacitor/share
npx cap init Greeny com.yourcompany.greeny --web-dir=www
mkdir www && echo "placeholder — server.url takes over at runtime" > www/index.html
npx cap add ios
npx cap open ios
```

That last command opens the project in Xcode. From here it's a normal iOS
app: set your Team (from your paid developer account) under **Signing &
Capabilities**, pick a unique Bundle Identifier matching what you register
in App Store Connect, and build to a simulator or your own device to test.

## Step 3 — Required Info.plist entries

Capacitor's Camera plugin needs usage-description strings or Apple rejects
the build outright (Guideline 5.1.1 — apps must explain *why* they want
each permission):

```xml
<key>NSCameraUsageDescription</key>
<string>Greeny needs camera access so you can take a photo of your home to decorate.</string>
<key>NSPhotoLibraryUsageDescription</key>
<string>Greeny needs photo library access so you can choose an existing photo of your home.</string>
```

## Step 4 — App Store Connect setup

1. Create the app record at [appstoreconnect.apple.com](https://appstoreconnect.apple.com) — matching Bundle ID, name "Greeny" (check it's not taken), primary category (Lifestyle or Utilities fits best).
2. **App Privacy ("nutrition label")** — this is the section most apps get wrong. Be exact:
   - You collect **Name, Email, Phone Number, Physical Address** (linked to identity — used for booking/quotes).
   - You collect **Photos** (the uploaded home photo) — disclose that photos are sent to **third-party AI processors** (Replicate, and optionally Anthropic) for processing. This must be stated plainly.
   - None of this data is used for **tracking** (no ad networks, no cross-app tracking) as built — so you'll answer "No" to the tracking questions, which also means you don't need an App Tracking Transparency prompt. If you later add analytics/ads, revisit this.
3. **Encryption compliance** — since the app only uses standard HTTPS/TLS (no custom or non-exempt cryptography), answer "No" to using non-exempt encryption, or select the standard HTTPS exemption. This avoids an export-compliance document requirement.
4. **Age rating** — no objectionable content; this will land at 4+.
5. **Screenshots** — required for the largest supported device size at minimum (6.9"/6.7" iPhone); Xcode/App Store Connect will tell you exactly which sizes are mandatory for your target devices. Use real app screens, not mockups — Apple checks that screenshots match actual app behavior (Guideline 2.3.3).
6. **Guideline 3.1.5 (physical goods & services)** — this app books a real-world installation service, so you're allowed to handle payment **outside** Apple's In-App Purchase system (no 30% cut applies) — the same rule Uber/DoorDash/TaskRabbit use. Don't add IAP for the booking/quote flow; it isn't required and using it incorrectly is itself a rejection risk (Guideline 3.1.1).

## Step 5 — TestFlight before public submission

Upload a build via Xcode Organizer → App Store Connect, then distribute to
yourself (and any testers) via **TestFlight** first. This catches crashes
and broken flows before a human reviewer sees them — a crash on launch is
an automatic rejection.

## Common rejection reasons — check all of these before submitting

- [ ] App crashes or hangs on launch, or on the photo-upload step specifically (test on a real device, not just the simulator)
- [ ] Placeholder/lorem-ipsum content anywhere in the shipped build
- [ ] Broken or missing links (Privacy Policy URL, support URL) in App Store Connect metadata
- [ ] Screenshots don't match actual app UI
- [ ] Permission usage strings (`NSCameraUsageDescription` etc.) missing or vague
- [ ] App doesn't do anything Apple can't already tell is "just a website" — the native Camera/offline/share touches above address this directly
- [ ] Metadata (app name, description, keywords) makes claims the app doesn't back up, or references other platforms/stores
- [ ] Sign in with Apple is **not required** here since this app has no third-party social login (Guideline 4.8 only triggers if you add Google/Facebook/etc. login later — if you do, Sign in with Apple becomes mandatory alongside it)

## What's already done in this repo

- `static/manifest.json` + `static/icons/*.png` + `static/favicon.ico` — PWA manifest and icon set (also installable today via Safari's "Add to Home Screen," no App Store needed, while you work through the steps above)
- `scripts/generate_icons.py` — regenerate the icon set from the brand colors any time; swap in real designed artwork before submitting
- `capacitor.config.json`, `package.json` — starter config for Step 2 above
