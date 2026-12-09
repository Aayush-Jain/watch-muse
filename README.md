# WatchMuse — Turn an Old Apple Watch SE into a Personal AI Mini-Agent

Turn an unused **Apple Watch SE (1st or 2nd gen, GPS)** into a dedicated **Meta Muse / Muse Charm-style personal AI agent** powered by **Google Gemini** on your Mac.

## What's Included (Meta Muse Parity)

| Feature | How WatchMuse Implements It |
| :--- | :--- |
| **Living Muse Charm Avatar** | Animated SwiftUI watchOS face with blinking eyes, breathing glow, customizable color themes & accessories, Digital Crown fidget spinner, charging sparkles, and flip/shake dizzy reactions (`CoreMotion`). |
| **Voice-First Interaction** | Tap the avatar to record voice → Gemini natively transcribes & reasons → replies aloud via **Gemini TTS** (`gemini-3.8-flash-lite-tts`) with on-watch `AVSpeechSynthesizer` fallback. Long-press for dictation/scribble. |
| **Persistent Inspectable Memory & Goals** | Auto-synced `backend/data/MEMORY.md` and `backend/data/GOALS.md` + SQLite history. Ask Muse to remember or forget anything — or inspect/edit from the Watch or Web Dashboard. |
| **Background Tasks & Proactive Monitors** | Long-running async tasks and recurring `APScheduler` cron/interval monitors (price watches, morning weather, email alerts) keep running after the Watch sleeps and buzz your Watch when triggered. |
| **Sentinel Approval Gate** | Per-tool policy (`auto` / `ask` / `deny`). Sensitive actions (sending Gmail, sending iMessages, filling/clicking web forms, running Python, creating custom tools) pause and send an **Approve / Deny** prompt directly to your Watch SE. |
| **Shared Web Browser (Playwright)** | Browse websites, extract info, and fill forms. Set `BROWSER_HEADLESS=false` in `.env` on your Mac to watch and intervene live, or inspect screenshots in the Web Dashboard. |
| **Sandboxed Workspace & Self-Built Tools** | Dedicated `backend/workspace/` where Muse can read/write files, run Python scripts, and write & register reusable custom tools for itself (`create_custom_tool`). |
| **Google Workspace + Mac-Native Apps** | Gmail (search/read/draft/send), Google Calendar (list/create), plus macOS Apple Notes, Reminders, Calendar, and Messages via AppleScript. |

---

## Step 1: Strip Down Your Old Apple Watch SE

Since you don't use it as a regular watch anymore, make it behave like a dedicated pocket/desk AI gadget:
1. Pair it to your iPhone (or a spare iPhone) and uninstall unneeded apps.
2. In the iPhone **Watch app → Passcode**: turn **OFF Passcode** and **OFF Wrist Detection** (so it never locks when sitting on a desk dock or carried as a keychain charm).
3. In **Notifications**: mute all apps except WatchMuse.
4. In **General → Return to Clock**: set to **After 1 Hour** (and enable **Return to App** for WatchMuse).
5. In **Display & Brightness**: set **Wake Duration → Wake for 70 Seconds**.
6. Optional: put it on a small desktop magnetic charger stand or in a strapless keychain fob case.

---

## Step 2: Run the Gemini Agent Backend on Your Mac

```bash
chmod +x scripts/setup_mac.sh
./scripts/setup_mac.sh
```

1. Open `backend/.env` and set your `GEMINI_API_KEY` (get one from Google AI Studio).
2. Start the server:
```bash
cd backend
source .venv/bin/activate
uvicorn app.main:app --host 0.0.0.0 --port 8765
```
3. Open the **Companion Web Dashboard** at `http://localhost:8765` to test chat, inspect `MEMORY.md` / `GOALS.md`, view browser screenshots, and tune Sentinel permissions.

---

## Step 3: Install WatchMuse on Your Apple Watch SE

Targeting **watchOS 10.0+** so it works on **both SE 1st Gen (watchOS 10.6) and SE 2nd Gen (watchOS 26)**:

1. Install XcodeGen if you don't have it (`brew install xcodegen`), then generate the project:
   ```bash
   cd watchos
   xcodegen generate
   open WatchMuse.xcodeproj
   ```
2. In Xcode:
   - Select the **WatchMuse** target → **Signing & Capabilities** → choose your Apple ID **Team** and customize the Bundle Identifier (e.g., `com.yourname.watchmuse`).
   - Connect your paired iPhone to your Mac (with your Watch SE nearby on the same Wi-Fi), enable **Developer Mode** on both iPhone & Watch (`Settings → Privacy & Security → Developer Mode`), pick your **Apple Watch SE** as the run destination, and press **Run (⌘R)**.
3. On your Apple Watch SE:
   - Swipe left to the **Settings** tab, enter `http://<YOUR_MAC_LAN_IP>:8765`, and tap **Connect & Test**.
   - Swipe back to the Avatar Face and tap to talk!

> **Note on Apple signing:** A free Apple ID works immediately, but Apple expires sideloaded apps every 7 days (just hit Run in Xcode again). A paid Apple Developer membership (\$99/yr) removes the 7-day limit.

---

## Step 4: Optional Connectors & Away-from-Home Access

- **Google Workspace (Gmail & Calendar):**
  1. Create an OAuth 2.0 **Desktop App** credential in Google Cloud Console with Gmail API and Google Calendar API enabled.
  2. Save the file as `backend/credentials.json`.
  3. Run once to sign in: `cd backend && source .venv/bin/activate && python -m app.tools.google_workspace`.
- **Mac-Native Apps (Notes, Reminders, Calendar, Messages):**
  Works automatically when running on macOS — approve the macOS Automation permission prompt the first time Muse accesses each app.
- **Use Away From Home (GPS Watch on other Wi-Fi / hotspot):**
  Install **Tailscale** on your Mac and set `API_TOKEN` in `backend/.env`, or expose port `8765` through a private Cloudflare Tunnel and enter that HTTPS URL + token in the WatchMuse Settings tab.
