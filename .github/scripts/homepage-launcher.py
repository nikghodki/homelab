#!/usr/bin/env python3
# The launcher at ops.nghodki.ai must show every registered app (docs-site/content/docs/services/index.md: "Every web
# UI also has a tile on Homepage"). The launcher is hand-written (hosts/stacks/ops/homepage/services.yaml), so this
# checks it against the two lists that must agree with it:
#
#   homepage-launcher.py check   fail if a registered app has no tile, a tile has no route, or a settings.yaml group
#                                is missing (Homepage then silently drops the whole group: how MLflow went missing)
#   homepage-launcher.py list    print the launcher's tiles (host -> group) for a quick look
#
# "Registered" = an `edge` target in cluster/platform/edge/names.txt (the one list of *.nghodki.ai names,
# runbooks/edge.md). The names that are not launchable apps are listed in SKIP below, with the reason.
#
# Stdlib only, so CI runs it with bare python3 on every PR (docs-only ones too), like edge-zone.py.
# Exit 1 on any failure.
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
NAMES = ROOT / "cluster/platform/edge/names.txt"
HOMEPAGE = ROOT / "hosts/stacks/ops/homepage"
SERVICES = HOMEPAGE / "services.yaml"
SETTINGS = HOMEPAGE / "settings.yaml"

# Registered names that get no tile, and why. Keep this list honest: every entry needs a reason.
SKIP = {
    "model": "the model API (LiteLLM /v1): no UI; its admin has a tile under Models, Gatus watches /v1",
    "ops": "the launcher itself: a tile linking to the page you are on would be noise",
    "auth": "edge-auth's oauth2-proxy: no UI of its own (its /ping is watched by Gatus)",
}

# A stdlib parser for the two config files, because this check runs with bare python3 on every PR (docs-only ones
# too), before the CI tools venv exists -- the same rule as edge-zone.py. The files' shape is small and fixed:
#   services.yaml: a list of single-key maps (group -> list of single-key maps (name -> cfg with href: ...))
#   settings.yaml: a map with a `layout:` map of group -> {style, columns}
# Anything else in those files fails loudly rather than being silently misread.


def _strip(comment):
    # Drop a trailing `#` comment that is not inside quotes (the files quote every value with special characters).
    out, quote = [], None
    for ch in comment:
        if quote:
            out.append(ch)
            if ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
            out.append(ch)
        elif ch == "#":
            break
        else:
            out.append(ch)
    return "".join(out).rstrip()


def _lines(path):
    """(indent, content) for every significant line, comments and blanks dropped. The indent is the raw column of
    the first character (a `- ` list item counts from its dash), so callers compare against the file's own columns:
    groups at 0, their tiles at 4 (`    - Name:`), tile fields at 8."""
    for n, raw in enumerate(path.read_text().splitlines(), 1):
        line = _strip(raw)
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip(" "))
        yield n, indent, line.strip()


def parse_services(path):
    """[(group, [(name, href), ...]), ...] in file order; duplicate groups kept as separate sections."""
    groups, current = [], None
    entries, entry = None, None
    for n, indent, text in _lines(path):
        if indent == 0 and text.startswith("- "):
            # a new group: `- GroupName:`
            current, entries = text[2:].rstrip(":"), []
            groups.append((current, entries))
            entry = None
        elif indent == 4 and text.startswith("- "):
            # a new tile: `    - Name:`
            entry = [text[2:].rstrip(":"), None]
            entries.append(entry)
        elif entry is not None and text.startswith("href:"):
            entry[1] = text[len("href:"):].strip().strip("\"'")
    for group, entries_ in groups:
        if not entries_:
            raise SystemExit(f"FAIL  {path}: group '{group}' has no tiles")
        for name, href in entries_:
            if not href:
                raise SystemExit(f"FAIL  {path}: tile '{name}' in group '{group}' has no href")
    return groups


def parse_layout(path):
    """The group -> options map under `layout:`."""
    layout, in_layout = {}, False
    for _, indent, text in _lines(path):
        if indent == 0:
            in_layout = text == "layout:"
            continue
        if in_layout and indent == 2:
            layout[text.split(":", 1)[0].strip()] = text.split(":", 1)[1].strip()
    if not layout:
        raise SystemExit(f"FAIL  {path}: no layout: groups found")
    return layout


def registered_names():
    """The `edge`-target names in names.txt (the front door's apps), in file order."""
    names = []
    for line in NAMES.read_text().splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        name, _, target = line.partition(" ")
        if target.strip() == "edge":
            names.append(name)
    return names


def tiles():
    """(host, group, name) for every tile in services.yaml, in file order."""
    out = []
    for group, entries in parse_services(SERVICES):
        for name, href in entries:
            m = re.match(r"https?://([a-z0-9.-]+?)(:\d+)?(/|$)", href)
            out.append((m.group(1) if m else None, group, name))
    return out


def check():
    fail = []
    have = {h for h, _, _ in tiles() if h}
    layout = parse_layout(SETTINGS)

    # 1. Every registered app has a tile (or an honest SKIP entry).
    for name in registered_names():
        host = f"{name}.nghodki.ai"
        if host in have or name in SKIP:
            continue
        fail.append(f"registered app '{name}' ({host}) has no tile in {SERVICES.relative_to(ROOT)}")

    # 2. Every tile's host has a front-door route in names.txt (no stale tiles to dead names). fleet.nghodki.ai is
    #    a dgx-1 target (the Fleet broker/API), not an `edge` app, but its health link is a legitimate tile.
    reg = {f"{n}.nghodki.ai" for n in registered_names()} | {"fleet.nghodki.ai"}
    for host, _, label in tiles():
        if host and host not in reg and host not in SKIP:
            fail.append(f"tile '{label}' ({host}) is not a registered name in {NAMES.relative_to(ROOT)}")

    # 3. Every group in services.yaml is laid out in settings.yaml (Homepage drops unlisted groups silently).
    for group in dict.fromkeys(g for _, g, _ in tiles()):
        if group not in layout:
            fail.append(f"group '{group}' in services.yaml is missing from settings.yaml layout (Homepage hides it)")

    for f in fail:
        print(f"FAIL  {f}")
    if fail:
        print("LAUNCHER: FAILURES")
        return 1
    print(f"LAUNCHER OK: {len(have)} tiles, all registered apps present, all groups laid out")
    return 0


def list_tiles():
    for host, group, label in tiles():
        print(f"{group:<20} {label:<20} {host}")
    return 0


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "check"
    sys.exit({"check": check, "list": list_tiles}.get(cmd, lambda: print(__doc__) or 2)())