# Helping with Marquee

Marquee is built and tested by Desync Studios only, so code changes from outside aren't accepted and
pull requests are turned off. You can still help a lot, and it shapes what gets built.

| You can | How |
|---|---|
| 🐞 Report a bug | [Open an issue](https://github.com/DesyncStudios/Marquee/issues/new/choose) and pick **Bug report**. |
| 💡 Suggest an idea | [Open an issue](https://github.com/DesyncStudios/Marquee/issues/new/choose) and pick **Feature idea**. |
| 👍 Vote on ideas | Add a 👍 to the first post of an issue. Please don't comment "+1": the 👍 count is what gets used to pick what's next. |
| 🙋 Help someone | Answer a question in [Issues](https://github.com/DesyncStudios/Marquee/issues) if you know the fix. |

## 🤔 Why no pull requests?

One team designs, builds, tests and supports every part of Marquee. That keeps it consistent, and
every change runs on a real server before it ships. The [license](LICENSE) also doesn't allow
changed copies.

Know how to fix something? Describe the fix in the issue. Desync Studios writes and tests the change.

## 🔍 Before you open an issue

1. **Update** to the [latest release](https://github.com/DesyncStudios/Marquee/releases/latest). It may
   already be fixed.
2. **Search** [open and closed issues](https://github.com/DesyncStudios/Marquee/issues?q=is%3Aissue). If
   yours is there, add a 👍 or your details.
3. **Check the [FAQ](README.md#faq)** in the README, and the guides in [docs](docs/).

## 🧾 What a good bug report has

- Your Marquee version (**Help → About** in the console) and how you run it: Windows app, Docker or
  Android.
- Your Jellyfin version.
- What you did, what you expected, and what happened instead.
- A screenshot, if you can see the problem.
- The log, if something failed:

  | Setup | Where the log is |
  |---|---|
  | Any setup | **Settings → Logs** in the console |
  | Windows app | `%LOCALAPPDATA%\Marquee\logs\marquee.log` |
  | Docker | run `docker compose logs marquee` |

> [!WARNING]
> **Check the log before you paste it.** Remove tokens, passwords, API keys and your public address.
> Made-up ones are fine.

## 💡 What makes a good idea

Start with the problem, then the idea. "I want to know before a drive fills up" helps more than "add
a button", because there may be a simpler way to solve it.

## 🔒 Security problems

Don't post them in Issues. See [SECURITY.md](SECURITY.md) for how to report them privately.
