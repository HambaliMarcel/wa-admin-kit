"""Copy the kit into a Hermes installation.

    python tools/setup.py --hermes-home PATH [--profile admin] [--dry-run]

The kit's own files are added or updated, and a file that differs is first saved next to itself. Files the owner
edits (business.yaml, SOUL.md, VOICE.md, STYLE.md, .env and the admin profile's config.yaml) are only created when
missing. Hermes' config.yaml is never edited: the lines it lacks are printed.
"""
import argparse
import shutil
import sys
import time
from pathlib import Path

sys.dont_write_bytecode = True
import kit                                                   # noqa: E402


def install(home, profile, dry_run=False):
    """Copy the files and return one (what was done, path) per file."""
    done = []
    stamp = time.strftime("%Y%m%d-%H%M%S")
    for owned_by_kit, files in ((True, kit.kit_files(profile)), (False, kit.owner_files(profile))):
        for source, name in files:
            target = home / name
            if not target.exists():
                word = "added" if owned_by_kit else "created"
            elif not owned_by_kit:
                word = "kept"
            elif kit.same(source, target):
                word = "unchanged"
            else:
                word = "updated"
                backup = target.with_name(f"{target.name}.bak-{stamp}")
                name += f"  (old file saved as {backup.name})"
                if not dry_run:
                    shutil.copy2(target, backup)
            if word in ("added", "created", "updated") and not dry_run:
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, target)
            done.append((word, name))
    return done


def left_to_do(home, profile, done):
    """What a person still has to do, as lines of text."""
    todo = []
    biz_file = home / "profiles" / profile / "business.yaml"
    # in a dry run on an empty folder, show the example's lines
    biz = kit.bizconfig.load(biz_file if biz_file.exists() else kit.REPO / "business.example.yaml")[0]
    created = {Path(name.split()[0]).name for word, name in done if word == "created"}
    if ".env" in created:
        todo.append(f"Paste the Anthropic API key into profiles/{profile}/.env")
    if "business.yaml" in created:
        todo.append(f"Fill in profiles/{profile}/business.yaml (owners and bot_phone first, then run this again)")
    if "SOUL.md" in created:
        todo.append("SOUL.md, VOICE.md and STYLE.md are the rental example: replace them with your business, see "
                    "personas/ for the seller and customer service starters")
    configs = [("Hermes' config.yaml", home / "config.yaml", lambda have: kit.default_config(have, profile, biz))]
    if "config.yaml" not in created:             # the admin profile's own, when it was there before this run
        configs.append((f"profiles/{profile}/config.yaml", home / "profiles" / profile / "config.yaml", kit.profile_config))
    for label, path, compare in configs:
        have, problem = kit.read_config(path)
        if problem:
            todo.append(f"{label} is {problem}")
            continue
        items, missing = compare(have)
        if missing:
            todo.append(f"Add to {label} (merge into keys that exist, never write a key twice):\n\n"
                        + kit.yaml.safe_dump(missing, sort_keys=False, allow_unicode=True))
        todo += [f"In {label}, {item}: {what}" for item, what in items if what.startswith("move")]
    todo.append("Make sure .env next to Hermes' config.yaml has:\n\n"
                "WHATSAPP_ENABLED=true\nWHATSAPP_MODE=bot\nWHATSAPP_ALLOWED_USERS=*\n"
                "WHATSAPP_DM_POLICY=allowlist\nWHATSAPP_GROUP_POLICY=disabled\n")
    if not kit.patched(home):
        todo.append("Apply hermes/patches/whatsapp-reply-to-mode.patch in the hermes-agent folder")
    if profile != "admin":
        todo.append(f"Set WA_ADMIN_PROFILE={profile} for the gateway, and WA_ADMIN_HOME for the leads page")
    todo.append(f'Run python tools/check.py --hermes-home "{home}" --profile {profile}, then restart the gateway')
    return todo


def main(argv=None):
    ap = argparse.ArgumentParser(description="Copy the kit into a Hermes installation.")
    ap.add_argument("--hermes-home", required=True, type=Path)
    ap.add_argument("--profile", default="admin")
    ap.add_argument("--dry-run", action="store_true", help="only say what would happen")
    a = ap.parse_args(argv)
    if not a.hermes_home.is_dir():
        print(f"{a.hermes_home} is not a folder. Install Hermes first and pass its home folder.")
        return 1
    done = install(a.hermes_home, a.profile, a.dry_run)
    if a.dry_run:
        print("Dry run, nothing was written.")
    for word, name in done:
        print(f"{word:10}{name}")
    print("\nLeft to do by hand:")
    for i, line in enumerate(left_to_do(a.hermes_home, a.profile, done), 1):
        print(f"{i}. {line}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
