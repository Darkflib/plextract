# plextract

Extract text or HTML from macOS `.textClipping` files (the files Finder creates when you drag
selected text onto the desktop).

A clipping stores its content in one or more *flavours*, keyed by UTI. Which ones you get depends
on the source app: browsers often save only `public.html`, while plain-text sources save
`public.utf8-plain-text`. plextract lists the flavours a file holds and lets you pick one.

Requires Python 3.12+ and [uv](https://docs.astral.sh/uv/). Standard library only.

## Usage

```sh
uv run plextract -l one.textClipping            # list flavours in the file
uv run plextract -t one.textClipping            # plain text
uv run plextract -H one.textClipping > out.html # raw HTML
uv run plextract -u public.rtf one.textClipping # any flavour by UTI, raw
uv run plextract *.textClipping                 # several files, each under a ==> name <== header
```

| Flag | Output |
|---|---|
| `-l`, `--list` | Each flavour's UTI, short alias, and size, then exit |
| `-t`, `--text` | Plain text; if there's no text flavour, converted from the HTML |
| `--strict` | With `-t`, fail instead of converting from HTML |
| `-H`, `--html` | Raw `public.html` |
| `-u`, `--uti UTI` | Raw payload of the named UTI |
| *(none)* | Plain text, then HTML converted to text, then the first flavour found |

Notes, such as `derived from public.html`, go to stderr, so stdout carries only the content.
If a requested flavour is missing, the error lists the ones the file does have and the exit
status is 2.

## Development

```sh
uv sync
uv run ruff check . && uv run ruff format --check . && uv run mypy
```
