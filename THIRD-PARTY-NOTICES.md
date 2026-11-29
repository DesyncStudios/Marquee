# Third-party notices

Marquee is made by Desync Studios (© 2026 Desync Studios) and licensed under the
[PolyForm Strict License 1.0.0](LICENSE). It is built on the work of others, listed below with
their licences. Those licences apply to those parts, and nothing in Marquee's licence changes
them.

## Python packages

The Docker image installs these, at the versions pinned in `requirements.lock`. The Windows app
bundles the same ones. Each package's own licence files come with it:
- **Docker:** in its `*.dist-info` folder;
- **Windows app:** in `_internal\licenses\<package>`, which the app's **About**, **Notices and
  licence texts** opens.

| Package | Version | Licence | Source |
|---|---|---|---|
| aiohappyeyeballs | 2.7.1 | PSF-2.0 | https://github.com/aio-libs/aiohappyeyeballs |
| aiohttp | 3.14.3 | Apache-2.0 AND MIT | https://github.com/aio-libs/aiohttp |
| aiosignal | 1.4.0 | Apache-2.0 | https://github.com/aio-libs/aiosignal |
| aiosqlite | 0.22.1 | MIT | https://github.com/omnilib/aiosqlite |
| annotated-doc | 0.0.5 | MIT | https://github.com/fastapi/annotated-doc |
| annotated-types | 0.8.0 | MIT | https://github.com/annotated-types/annotated-types |
| anyio | 4.15.1 | MIT | https://github.com/agronholm/anyio |
| attrs | 26.1.0 | MIT | https://github.com/python-attrs/attrs |
| certifi | 2026.7.22 | MPL-2.0 | https://github.com/certifi/python-certifi |
| click | 8.5.0 | BSD-3-Clause | https://github.com/pallets/click |
| discord.py | 2.7.1 | MIT | https://github.com/Rapptz/discord.py |
| fastapi | 0.141.1 | MIT | https://github.com/fastapi/fastapi |
| frozenlist | 1.8.0 | Apache-2.0 | https://github.com/aio-libs/frozenlist |
| h11 | 0.16.0 | MIT | https://github.com/python-hyper/h11 |
| httpcore | 1.0.9 | BSD-3-Clause | https://github.com/encode/httpcore |
| httptools | 0.8.0 | MIT | https://github.com/MagicStack/httptools |
| httpx | 0.28.1 | BSD-3-Clause | https://github.com/encode/httpx |
| idna | 3.19 | BSD-3-Clause | https://github.com/kjd/idna |
| maxminddb | 3.2.0 | Apache-2.0 | https://github.com/maxmind/MaxMind-DB-Reader-python |
| multidict | 6.8.0 | Apache-2.0 | https://github.com/aio-libs/multidict |
| pillow | 12.3.0 | MIT-CMU | https://github.com/python-pillow/Pillow |
| propcache | 0.5.2 | Apache-2.0 | https://github.com/aio-libs/propcache |
| pydantic | 2.13.5 | MIT | https://github.com/pydantic/pydantic |
| pydantic_core | 2.46.5 | MIT | https://github.com/pydantic/pydantic-core |
| python-dotenv | 1.2.3 | BSD-3-Clause | https://github.com/theskumar/python-dotenv |
| python-multipart | 0.0.32 | Apache-2.0 | https://github.com/Kludex/python-multipart |
| PyYAML | 6.0.3 | MIT | https://github.com/yaml/pyyaml |
| starlette | 1.6.0 | BSD-3-Clause | https://github.com/Kludex/starlette |
| typing-inspection | 0.4.4 | MIT | https://github.com/pydantic/typing-inspection |
| typing_extensions | 4.16.0 | PSF-2.0 | https://github.com/python/typing_extensions |
| uvicorn | 0.52.4 | BSD-3-Clause | https://github.com/Kludex/uvicorn |
| uvloop | 0.22.1 | MIT OR Apache-2.0 | https://github.com/MagicStack/uvloop |
| watchfiles | 1.2.0 | MIT | https://github.com/samuelcolvin/watchfiles |
| websockets | 17.1 | BSD-3-Clause | https://github.com/python-websockets/websockets |
| yarl | 1.24.5 | Apache-2.0 | https://github.com/aio-libs/yarl |

`uvloop` is used only on Linux (the Docker image). discord.py also carries the Opus audio codec's
Windows files (`libopus-0.x64.dll` and `libopus-0.x86.dll`, BSD-3-Clause, Xiph.Org), with their
`COPYING` file next to them.

## Fonts

All three are under the [SIL Open Font License 1.1](https://openfontlicense.org). The full licence
text ships next to the font files, in `app/web/static/fonts/` and `app/render/fonts/` (the
`OFL-*.txt` files).

| Font | Copyright | Source |
|---|---|---|
| Geist | Copyright 2024 The Geist Project Authors | https://github.com/vercel/geist-font |
| Geist Mono | Copyright 2024 The Geist Project Authors | https://github.com/vercel/geist-font |
| Instrument Serif | Copyright 2022 The Instrument Serif Project Authors | https://github.com/Instrument/instrument-serif |

## The Docker image

The image is built on the official `python:3.12-slim` image (Debian), with Python itself under the
PSF-2.0 licence. It adds the Debian package `fonts-dejavu-core` (the DejaVu fonts, under their own
free licence) for the storage pictures. Each Debian package's licence is in the image, under
`/usr/share/doc/<package>/copyright`.

## The Windows app

The Windows app bundles the packages above, plus:

| Package | Version | Licence | What for |
|---|---|---|---|
| pywebview | 6.2.1 | BSD-3-Clause | the app window |
| pythonnet | 3.2.1 | MIT | the app window (.NET) |
| clr-loader | 0.3.1 | MIT | the app window (.NET) |
| proxy_tools | 0.1.0 | MIT | the app window |
| bottle | 0.13.4 | MIT | the app window |
| pystray | 0.19.5 | LGPL-3.0 | the tray icon |
| tzdata | 2026.6 | Apache-2.0 | time zones |
| tzlocal | 5.4.5 | MIT | time zones |
| cffi | 2.1.1 | MIT-0 | needed by the above |
| pycparser | 3.12 | BSD-3-Clause | needed by the above |
| six | 1.17.0 | MIT | needed by the above |
| Pygments | 2.21.0 | BSD-2-Clause | needed by the above |
| packaging | 26.4 | Apache-2.0 OR BSD-2-Clause | needed by the above |
| setuptools | 84.2.1 | MIT | PyInstaller's runtime |

proxy_tools ships no licence file of its own. Its project declares the MIT licence, and this line
is its notice.

**pystray** ships as plain source files in the app folder (`_internal\pystray`), so it can be
replaced. Its licence texts (`COPYING` and `COPYING.LGPL`) are in `_internal\licenses\pystray`.

**Native files it bundles:**
- `python312.dll`, the Python runtime (PSF-2.0). Python's `LICENSE.txt`, in
  `_internal\licenses`, also covers the libraries that come with it: OpenSSL 3 (`libssl-3.dll`
  and `libcrypto-3.dll`, Apache-2.0), libffi (`libffi-8.dll`, MIT) and SQLite (`sqlite3.dll`,
  public domain).
- Microsoft's Visual C++ and Universal C runtimes (`VCRUNTIME140.dll`, `VCRUNTIME140_1.dll`,
  `ucrtbase.dll` and the `api-ms-win-*.dll` files), which Microsoft lets apps redistribute.
- Microsoft's WebView2 SDK files (`Microsoft.Web.WebView2.Core.dll`,
  `Microsoft.Web.WebView2.WinForms.dll` and `WebView2Loader.dll`), redistributed under the
  Microsoft WebView2 SDK licence.
- pywebview's `WebBrowserInterop.x64.dll` and `WebBrowserInterop.x86.dll` (BSD-3-Clause).
- `ClrLoader.dll` and `Python.Runtime.dll`, from clr-loader and pythonnet (MIT).
- The Opus files that come with discord.py (see above).

The WebView2 runtime itself, which draws the window, is part of Windows and isn't bundled.

It is built with PyInstaller, whose bootloader is under the GPL-2.0-or-later with an exception
that allows building and distributing programs under any licence.

This file is in `_internal\licenses` too, with every bundled package's licence files and
Python's `LICENSE.txt`. The app's **About**, **Notices and licence texts** opens that folder.

## Acknowledgements

Marquee's statistics follow the features of [Jellystat](https://github.com/CyferShepard/Jellystat)
(MIT), and it can import a Jellystat backup. No Jellystat code is included.
