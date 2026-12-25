"""Check an installation without changing it, one line per item. Exit code 1 when something needs fixing.

    python tools/check.py --hermes-home PATH [--profile admin]

Never prints a phone number, key or token.
"""
import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

sys.dont_write_bytecode = True
import kit                                                   # noqa: E402

# {nama} is how the personas write "the customer's name", and a quote inside braces is a JSON example
PLACEHOLDER = re.compile(r'\{(?!nama\})[^{}"\n]+\}|\bTODO\b')
PROBE = """
import json, sys
from zoneinfo import ZoneInfo
found = {}
for name in ("yaml", "tzdata"):
    try:
        __import__(name)
        found[name] = True
    except ImportError:
        found[name] = False
try:
    ZoneInfo(sys.argv[1])
    found["zone"] = True
except Exception:
    found["zone"] = False
print(json.dumps(found))
"""


def probe(home, zone):
    """What Hermes' own Python can import, or None when it can't be run."""
    for path in (home / "hermes-agent" / venv / exe for venv in ("venv", ".venv")
                 for exe in ("Scripts/python.exe", "bin/python")):
        if path.exists():
            try:
                out = subprocess.run([str(path), "-I", "-B", "-c", PROBE, zone], capture_output=True, text=True, timeout=30)
                return json.loads(out.stdout)
            except (OSError, ValueError, subprocess.TimeoutExpired):
                return None
    return None


def files(home, profile):
    for source, name in kit.kit_files(profile):
        target = home / name
        yield name, "" if target.exists() and kit.same(source, target) else \
            ("differs from the kit" if target.exists() else "missing") + ", run tools/setup.py"
    for _, name in kit.owner_files(profile):
        yield name, "" if (home / name).exists() else "missing, run tools/setup.py"


def business(home, profile):
    folder = home / "profiles" / profile
    cfg, errors, warnings = kit.bizconfig.load(folder / "business.yaml")
    for problem in errors + warnings:
        yield "business.yaml", problem
    if not errors + warnings:
        yield "business.yaml", ""
    if (folder / "business.yaml").exists() and kit.same(folder / "business.yaml", kit.REPO / "business.example.yaml"):
        yield "business.yaml filled in", "it is still the kit's example"
    for name in ("business.yaml", "SOUL.md", "VOICE.md", "STYLE.md"):
        if not (folder / name).exists():
            continue
        text = (folder / name).read_text(encoding="utf-8", errors="replace")
        lines = [str(i) for i, line in enumerate(text.splitlines(), 1)
                 if PLACEHOLDER.search(line.split("#")[0] if name.endswith(".yaml") else line)]
        yield f"{name} has no placeholders", f"fill in line {', '.join(lines[:10])}" if lines else ""
    soul = folder / "SOUL.md"
    if soul.exists():
        example = kit.same(soul, kit.REPO / "personas" / "rental-example" / "SOUL.md")
        yield "SOUL.md is about your business", "it is still the rental example" if example else ""
    if (cfg.get("peak_calendar") or {}).get("enabled"):
        yield "peak calendar", "" if (folder / "plugins" / "wa-admin" / "peak.json").exists() else \
            f"run profiles/{profile}/plugins/wa-admin/holidays.py, and schedule it monthly"


def hermes(home, profile):
    biz = kit.bizconfig.load(home / "profiles" / profile / "business.yaml")[0]
    for label, path, items in (("config.yaml", home / "config.yaml", lambda have: kit.default_config(have, profile, biz)),
                               (f"profiles/{profile}/config.yaml", home / "profiles" / profile / "config.yaml",
                                kit.profile_config)):
        have, problem = kit.read_config(path)
        if problem or not path.exists():
            yield label, problem or "missing"
            continue
        for item, todo in items(have)[0]:
            yield f"{label}: {item}", todo
    patched = kit.patched(home)
    yield "bridge patch (no quoted reply)", "" if patched else (
        "hermes-agent/plugins/platforms/whatsapp/adapter.py not found, can't check" if patched is None
        else "apply hermes/patches/whatsapp-reply-to-mode.patch in hermes-agent")


def python_packages(home, profile, probe):
    zone = kit.bizconfig.load(home / "profiles" / profile / "business.yaml")[0].get("timezone") or kit.bizconfig.DEFAULT_ZONE
    found = probe(home, zone)
    if found is None:
        yield "Hermes' Python", "not found or not working under hermes-agent/venv"
        return
    yield "yaml in Hermes' Python", "" if found["yaml"] else "pip install pyyaml in Hermes' venv"
    # without the package the Indonesian zones still work, and macOS and Linux bring their own zone data
    needed = not found["tzdata"] and not found["zone"] and zone not in kit.bizconfig.FIXED_ZONES
    yield "tzdata in Hermes' Python", "pip install tzdata in Hermes' venv" if needed else ""


def page(home, profile, env):
    cfg = kit.bizconfig.load(home / "profiles" / profile / "business.yaml")[0]
    host = urlsplit(cfg.get("page_url") or "").hostname
    elsewhere = bool(env.get("WA_ADMIN_HOSTS")) or host not in (None, "localhost", "127.0.0.1", "::1")
    long_enough = len(env.get("WA_ADMIN_TOKEN", "").strip()) >= 16
    yield "leads page token", "" if not elsewhere or long_enough else \
        "the page is used from elsewhere: set WA_ADMIN_TOKEN for web/server.py, 16 characters or more (it is not here)"


def check(home, profile="admin", env=os.environ, probe=probe):
    """[(item, what to fix or "")]"""
    return [*files(home, profile), *business(home, profile), *hermes(home, profile),
            *python_packages(home, profile, probe), *page(home, profile, env)]


def main(argv=None, **kwargs):
    ap = argparse.ArgumentParser(description="Check a Hermes installation of the kit, without changing it.")
    ap.add_argument("--hermes-home", required=True, type=Path)
    ap.add_argument("--profile", default="admin")
    a = ap.parse_args(argv)
    results = check(a.hermes_home, a.profile, **kwargs)
    for item, fix in results:
        print(f"FIX  {item}: {fix}" if fix else f"OK   {item}")
    bad = sum(1 for _, fix in results if fix)
    print(f"{bad} to fix" if bad else "All OK")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
