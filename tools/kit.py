"""What tools/setup.py and tools/check.py both need: the kit's files, where they go in a Hermes folder, and the
lines Hermes' config.yaml files need."""
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
PLUGIN = REPO / "hermes" / "admin-profile" / "plugins" / "wa-admin"
sys.path.insert(0, str(PLUGIN))
import bizconfig                                             # noqa: E402  (the plugin's own business.yaml schema)

try:
    import yaml
except ImportError:
    raise SystemExit("PyYAML is missing: run this with Hermes' Python, or pip install pyyaml")


def kit_files(profile):
    """(source, path in the Hermes folder) of the files the kit owns and keeps up to date."""
    folders = [(PLUGIN, f"profiles/{profile}/plugins/wa-admin"),
               (REPO / "hermes" / "plugins" / "owner-guard", "plugins/owner-guard")]
    files = [(f, f"{to}/{f.name}") for source, to in folders
             for f in sorted([*source.glob("*.py"), source / "plugin.yaml"])]
    return files + [(REPO / "hermes" / "skills" / s / "SKILL.md", f"skills/{s}/SKILL.md") for s in ("admin", "back")]


def owner_files(profile):
    """(source, path in the Hermes folder) of the files the owner edits: only ever created."""
    persona = REPO / "personas" / "rental-example"
    files = [(REPO / "business.example.yaml", "business.yaml"), (persona / "SOUL.md", "SOUL.md"),
             (persona / "VOICE.md", "VOICE.md"), (persona / "STYLE.md", "STYLE.md"),
             (REPO / "hermes" / "admin-profile" / ".env.example", ".env"),
             (REPO / "hermes" / "admin-profile" / "config.yaml", "config.yaml")]
    return [(source, f"profiles/{profile}/{name}") for source, name in files]


def same(a, b):
    """Equal apart from line endings, which git and editors change on their own."""
    return a.read_bytes().replace(b"\r\n", b"\n") == b.read_bytes().replace(b"\r\n", b"\n")


def read_config(path):
    """(the YAML mapping at `path`, problem). A missing file is an empty one."""
    if not path.exists():
        return {}, ""
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as e:
        mark = getattr(e, "problem_mark", None)          # the full message quotes the file
        return {}, "not valid YAML" + (f", see line {mark.line + 1}" if mark else "")
    return (data, "") if isinstance(data, dict) else ({}, "not a list of keys and values")


def _at(data, *keys):
    for k in keys:
        data = data.get(k) if isinstance(data, dict) else None
    return data


def _put(tree, keys, value):
    for k in keys[:-1]:
        tree = tree.setdefault(k, {})
    tree[keys[-1]] = value


def _setting_items(have, missing, wanted):
    for keys, value, item in wanted:
        ok = _at(have, *keys) == value and type(_at(have, *keys)) is type(value)
        if not ok:
            _put(missing, keys, value)
        yield item, "" if ok else f"set {'.'.join(keys)}"


def _enabled(have, missing, name):
    enabled = _at(have, "plugins", "enabled")
    enabled = enabled if isinstance(enabled, list) else []
    if name not in enabled:
        _put(missing, ("plugins", "enabled"), [name])
    return enabled


def default_config(have, profile, biz):
    """([(item, what to do or "")], the lines that are missing) for the default profile's config.yaml."""
    missing, items = {}, []
    items += _setting_items(have, missing, [
        (("gateway", "multiplex_profiles"), True, "several profiles in one gateway"),
        (("platforms", "whatsapp", "enabled"), True, "WhatsApp enabled"),
        (("platforms", "whatsapp", "gateway_restart_notification"), False, "no restart notices to customers"),
        (("platforms", "whatsapp", "reply_to_mode"), "off", "no quoted reply (reply_to_mode: 'off', with the quotes)"),
        (("display", "platforms", "whatsapp", "streaming"), False, "replies sent as bubbles, not streamed")])
    routes = _at(have, "gateway", "profile_routes")
    routes = [r for r in routes if isinstance(r, dict) and r.get("platform") == "whatsapp"] if isinstance(routes, list) else []
    catch_all = next((i for i, r in enumerate(routes) if not r.get("chat_id") and r.get("profile") == profile), None)
    people = [(f"owner {i}", f"owner-{i}", o["phone"]) for i, o in enumerate(biz.get("owners") or [], 1)]
    if biz.get("bot_phone"):
        people.append(("the bot's own number", "bot-self-chat", biz["bot_phone"]))
    new = []
    for who, name, phone in people:
        at = next((i for i, r in enumerate(routes) if str(r.get("chat_id")) == phone and r.get("profile") == "default"), None)
        todo = ""
        if at is None:
            new.append({"name": name, "platform": "whatsapp", "chat_id": phone, "profile": "default"})
            todo = "add it above the catch-all route"
        elif catch_all is not None and at > catch_all:
            todo = "move it above the catch-all route, the first match wins"
        items.append((f"route for {who}", todo))
    if catch_all is None:
        new.append({"name": "admin-everyone-else", "platform": "whatsapp", "profile": profile})
    items.append(("catch-all route to the admin profile", "" if catch_all is not None else "add it as the last route"))
    if new:
        _put(missing, ("gateway", "profile_routes"), new)
    enabled = _enabled(have, missing, "owner-guard")
    items.append(("plugin owner-guard enabled and last",
                  "add it to plugins.enabled" if "owner-guard" not in enabled
                  else "move it to the end of plugins.enabled" if enabled[-1] != "owner-guard" else ""))
    return items, missing


def profile_config(have):
    """The same for the admin profile's config.yaml."""
    missing = {}
    items = list(_setting_items(have, missing, [
        (("platform_toolsets", "whatsapp"), [], "admin profile has no WhatsApp tools"),
        (("memory", "memory_enabled"), False, "admin profile has no memory")]))
    enabled = _enabled(have, missing, "wa-admin")
    items.append(("plugin wa-admin enabled", "" if "wa-admin" in enabled else "add it to plugins.enabled"))
    return items, missing


def patched(home):
    """Is the no-quoted-reply patch in Hermes' WhatsApp adapter? None when the adapter is not where expected."""
    adapter = home / "hermes-agent" / "plugins" / "platforms" / "whatsapp" / "adapter.py"
    if not adapter.exists():
        return None
    return "reply_to_mode" in adapter.read_text(encoding="utf-8", errors="replace")
