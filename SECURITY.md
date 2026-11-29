# Security policy

Marquee holds the keys to your Jellyfin server, so security problems get fixed first. Thank you for
reporting them privately.

## 🔒 Report a problem privately

> [!CAUTION]
> **Please don't open a public issue for a security problem.** Anyone can read issues. Use the
> private report below, so it can be fixed before anyone else knows about it.

1. Open the **Security** tab of this repository and click
   **[Report a vulnerability](https://github.com/DesyncStudios/Marquee/security/advisories/new)**. Only
   Desync Studios can see it.
2. Say what you found, how to make it happen, and which version and platform: Windows app, Docker or
   Android.
3. Leave out real tokens, passwords and addresses. Made-up ones are fine.

### What happens next

- You get a reply within **7 days**.
- You hear how the fix is going, and when it will ship.
- The release notes credit you, if you'd like that.
- Please wait until the fix is out, or 90 days, before sharing details in public.

## 📦 Which versions get fixes

| Version | Security fixes |
|---|---|
| Latest release | ✅ Yes |
| Anything older | ❌ No. Update to the [latest release](https://github.com/DesyncStudios/Marquee/releases/latest). |

## 🎯 What to report here

| Report here | Report somewhere else |
|---|---|
| The Marquee console and its sign-in | Jellyfin, Discord, Seerr, Tailscale or Cloudflare themselves: report to them |
| The Discord bot | Problems that need someone to already control your computer or your Jellyfin admin account |
| The Windows app, installer and updater | A Marquee you put on the internet with no password |
| The Android app | |
| The Docker image | |

## 🛡️ How Marquee protects your server

- **Sign-in.** The console asks for a password of at least 10 characters. After 5 wrong tries, that
  device has to wait, and the wait doubles each time, up to an hour.
- **Only the Marquee apps open the console.** A web browser gets a page that says where to get them.
  Each app signs in with its own token, which you can remove in Settings → API keys.
- **Your Jellyfin password is never saved.** Setup signs in once, makes Marquee's own Jellyfin API
  key, and signs out again.
- **Secrets stay on your machine.** Keys and tokens are kept in Marquee's database, in your data
  folder. The Windows app also encrypts the Discord bot token with Windows' own protection. Backups
  hold these secrets too, so keep backups private.
- **Your Discord bot is yours.** It runs inside your own Marquee with only the permissions it needs.
  No outside service sits in between.
- **Away from home without opening ports.** The Windows app sets up Tailscale, which only your own
  devices can reach, or a Cloudflare Tunnel, which only turns on once you've set a password.
- **Safe updates.** The Windows app checks each download against the checksum on the release before
  it installs anything.
- **Nothing phones home.** No telemetry and no account. See "Does it send my data anywhere?" in the
  [README](README.md#faq).

The technical details are in [docs/reference.md](docs/reference.md#security).

## ✅ Keep your own server safe

- Don't forward port `8099` on your router. Use Tailscale or a Cloudflare Tunnel to reach Marquee from
  outside.
- Set a password, even if Marquee is only on your home network.
- Keep Marquee up to date. The Windows app tells you when there's a new version.
- Treat your Discord bot's token like a password. If it leaks, press **Reset Token** in the Developer
  Portal and paste the new one into Marquee.
