"""Extract content from macOS .textClipping files.

A clipping is a plist whose ``UTI-Data`` dict maps UTIs (flavours) to payloads.
Which flavours are present depends on the source app: Safari/Chrome drags often
carry only ``public.html``, while plain-text sources carry
``public.utf8-plain-text``.
"""

import argparse
import plistlib
import re
import sys
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, ClassVar, cast

TEXT_UTIS = ("public.utf8-plain-text", "public.plain-text", "public.utf16-plain-text")
HTML_UTI = "public.html"
RTF_UTI = "public.rtf"

ALIASES: dict[str, str] = {uti: "text" for uti in TEXT_UTIS}
ALIASES[HTML_UTI] = "html"
ALIASES[RTF_UTI] = "rtf"

type Flavours = dict[str, bytes | str]


class ClippingError(Exception):
    """Raised for an unreadable clipping or a missing flavour."""


def load_flavours(path: Path) -> Flavours:
    try:
        with path.open("rb") as fh:
            plist = plistlib.load(fh)
    except (OSError, plistlib.InvalidFileException, ValueError) as exc:
        raise ClippingError(f"{path}: not a readable clipping plist ({exc})") from exc
    data = cast(dict[str, Any], plist).get("UTI-Data") if isinstance(plist, dict) else None
    if not isinstance(data, dict):
        raise ClippingError(f"{path}: no UTI-Data dictionary")
    return cast(Flavours, data)


def decode(uti: str, payload: bytes | str) -> str:
    if isinstance(payload, str):
        return payload
    if uti == "public.utf16-plain-text":
        if payload[:2] in (b"\xff\xfe", b"\xfe\xff"):
            return payload.decode("utf-16")
        return payload.decode("utf-16-le")  # macOS writes LE without a BOM
    return payload.decode("utf-8", errors="replace")


def raw_bytes(payload: bytes | str) -> bytes:
    return payload.encode() if isinstance(payload, str) else payload


class _TextExtractor(HTMLParser):
    # fmt: off
    BLOCK: ClassVar[frozenset[str]] = frozenset({
        "p", "br", "li", "div", "tr", "pre", "blockquote",
        "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol", "table", "hr",
    })
    # fmt: on
    SKIP: ClassVar[frozenset[str]] = frozenset({"head", "script", "style", "title"})

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.skip_depth = 0
        self.pre_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self.SKIP:
            self.skip_depth += 1
        elif tag == "pre":
            self.pre_depth += 1
        if tag in self.BLOCK:
            self.parts.append("\n")
        if tag == "li":
            self.parts.append("- ")

    def handle_endtag(self, tag: str) -> None:
        if tag in self.SKIP:
            self.skip_depth = max(0, self.skip_depth - 1)
        elif tag == "pre":
            self.pre_depth = max(0, self.pre_depth - 1)
        if tag in self.BLOCK:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self.skip_depth:
            return
        if not self.pre_depth:
            data = re.sub(r"\s+", " ", data)
            # Drop collapsed whitespace at line starts / after "- "; <pre> keeps its indent.
            if not self.parts or self.parts[-1].endswith(("\n", " ")):
                data = data.lstrip(" ")
        self.parts.append(data)


def html_to_text(html: str) -> str:
    parser = _TextExtractor()
    parser.feed(html)
    parser.close()
    text = "".join(parser.parts)
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip() + "\n"


def describe(flavours: Flavours) -> str:
    return ", ".join(flavours) or "(none)"


def get_text(flavours: Flavours, *, strict: bool) -> tuple[str, str | None]:
    """Return (text, note); note says where derived text came from."""
    for uti in TEXT_UTIS:
        if uti in flavours:
            return decode(uti, flavours[uti]), None
    if not strict and HTML_UTI in flavours:
        return html_to_text(decode(HTML_UTI, flavours[HTML_UTI])), f"derived from {HTML_UTI}"
    raise ClippingError(f"no plain-text flavour (available: {describe(flavours)})")


def get_uti(flavours: Flavours, uti: str) -> bytes:
    if uti not in flavours:
        raise ClippingError(f"no {uti} flavour (available: {describe(flavours)})")
    return raw_bytes(flavours[uti])


def extract(
    flavours: Flavours, mode: str, uti: str | None, strict: bool
) -> tuple[bytes, str | None]:
    if mode == "text":
        text, note = get_text(flavours, strict=strict)
        return text.encode(), note
    if mode == "html":
        return get_uti(flavours, HTML_UTI), None
    if mode == "uti":
        assert uti is not None
        return get_uti(flavours, uti), None
    # auto: native text, then HTML->text, then whatever is first
    try:
        text, note = get_text(flavours, strict=False)
        return text.encode(), note
    except ClippingError:
        if not flavours:
            raise
        first = next(iter(flavours))
        return raw_bytes(flavours[first]), f"raw {first}"


def list_flavours(path: Path, flavours: Flavours) -> None:
    print(f"{path}:")
    if not flavours:
        print("  (none)")
    for uti, payload in flavours.items():
        alias = ALIASES.get(uti, "-")
        print(f"  {uti:<28} {alias:<5} {len(raw_bytes(payload)):>8} bytes")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Extract text or HTML from macOS .textClipping files.")
    p.add_argument("files", nargs="+", type=Path, metavar="FILE")
    sel = p.add_mutually_exclusive_group()
    sel.add_argument(
        "-l",
        "--list",
        action="store_const",
        const="list",
        dest="mode",
        help="list available flavours and exit",
    )
    sel.add_argument(
        "-t",
        "--text",
        action="store_const",
        const="text",
        dest="mode",
        help="plain text (derived from HTML if no text flavour, unless --strict)",
    )
    sel.add_argument(
        "-H",
        "--html",
        action="store_const",
        const="html",
        dest="mode",
        help="raw HTML (public.html)",
    )
    sel.add_argument("-u", "--uti", metavar="UTI", help="raw payload of the given UTI")
    p.add_argument(
        "--strict", action="store_true", help="with --text, fail rather than derive text from HTML"
    )
    p.set_defaults(mode="auto")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    mode = "uti" if args.uti else args.mode
    multi = len(args.files) > 1
    status = 0
    out = sys.stdout.buffer

    for i, path in enumerate(args.files):
        try:
            flavours = load_flavours(path)
            if mode == "list":
                list_flavours(path, flavours)
                continue
            data, note = extract(flavours, mode, args.uti, args.strict)
        except ClippingError as exc:
            msg = str(exc)
            print(
                f"plextract: {msg if msg.startswith(str(path)) else f'{path}: {msg}'}",
                file=sys.stderr,
            )
            status = 2
            continue
        if note:
            print(f"plextract: {path}: {note}", file=sys.stderr)
        if multi:
            sep = "\n" if i else ""
            out.write(f"{sep}==> {path} <==\n".encode())
        out.write(data)
        if not data.endswith(b"\n"):
            out.write(b"\n")
        out.flush()
    return status


if __name__ == "__main__":
    sys.exit(main())
