"""Find (and with --write, fix) text that was UTF-8, read as Windows-1252, and saved again.

    python tools/dev/fix_mojibake.py app/web/static/index.html [--write]

"â€”" becomes "—", "â€¦" becomes "…", "â—" becomes "●". A lone accented
letter that was meant to be there ("é", "×") is left alone: only sequences
that decode to real UTF-8 are changed. Line endings and everything else stay
byte-for-byte the same.
"""
import re
import sys

# Characters Windows-1252 decoding produces: Latin-1, the C1 controls it can't map,
# and its own extras (€ ‚ ƒ „ … † ‡ ˆ ‰ Š ‹ Œ Ž ‘ ’ “ ” • – — ˜ ™ š › œ ž Ÿ).
CP1252_EXTRA = "€‚ƒ„…†‡ˆ‰Š‹ŒŽ‘’“”•–—˜™š›œžŸ"
RUN = re.compile("[\u0080-ÿ" + re.escape(CP1252_EXTRA) + "]+")


def to_byte(ch: str):
    o = ord(ch)
    if 0x80 <= o <= 0x9F:
        return o
    try:
        b = ch.encode("cp1252")
    except UnicodeEncodeError:
        return None
    return b[0] if len(b) == 1 else None


def fix_run(run: str) -> str:
    out, i = [], 0
    while i < len(run):
        b = to_byte(run[i])
        need = 1 if b is not None and 0xC2 <= b <= 0xDF else 2 if b is not None and 0xE0 <= b <= 0xEF \
            else 3 if b is not None and 0xF0 <= b <= 0xF4 else 0
        if need and i + need < len(run) + 0 and i + need <= len(run) - 1 + 1:
            chunk = run[i:i + need + 1]
            bs = [to_byte(c) for c in chunk]
            if len(chunk) == need + 1 and None not in bs:
                try:
                    out.append(bytes(bs).decode("utf-8"))
                    i += need + 1
                    continue
                except UnicodeDecodeError:
                    pass
        out.append(run[i])
        i += 1
    return "".join(out)


def fix(text: str) -> tuple[str, int]:
    count = 0

    def sub(m):
        nonlocal count
        new = fix_run(m.group(0))
        if new != m.group(0):
            count += 1
        return new

    return RUN.sub(sub, text), count


def main() -> None:
    write = "--write" in sys.argv
    for path in [a for a in sys.argv[1:] if not a.startswith("--")]:
        raw = open(path, "rb").read()
        text = raw.decode("utf-8")
        new, n = fix(text)
        lines = [i + 1 for i, (a, b) in enumerate(zip(text.split("\n"), new.split("\n"))) if a != b]
        print(f"{path}: {n} fixes on {len(lines)} lines {lines[:40]}")
        if write and n:
            open(path, "wb").write(new.encode("utf-8"))


if __name__ == "__main__":
    main()
