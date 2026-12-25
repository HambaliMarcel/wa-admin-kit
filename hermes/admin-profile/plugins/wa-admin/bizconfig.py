"""business.yaml: its keys, their types and the business time zone. Read by both plugins, the leads page and tools/."""
import re
from datetime import timedelta, timezone
from zoneinfo import ZoneInfo

DEFAULT_ZONE = "Asia/Jakarta"
# Indonesia has no daylight saving time, so these work without time zone data (the tzdata package on Windows).
FIXED_ZONES = {"Asia/Jakarta": 7, "Asia/Pontianak": 7, "Asia/Makassar": 8, "Asia/Jayapura": 9}
EFFORTS = ("low", "medium", "high", "xhigh", "max")
IDR_PER_USD = 16500
DEAL_FIELDS = {"bk_dates": ["Tanggal", "dates / time agreed"], "bk_people": ["Jumlah", "quantity / people"],
               "bk_price": ["Harga", "the agreed total price"]}

# A dict is a section with those keys, [x] a list of x, anything else the kind of one value (see _value).
SCHEMA = {
    "admin_name": "text", "brand": "text", "offer": "text", "customer_word": "text", "country_code": "digits",
    "owners": [{"name": "text", "phone": "phone"}],
    "bot_phone": "phone", "business_phone": "phone", "bridge_url": "url", "page_url": "url",
    "timezone": "zone", "timezone_label": "text", "idr_per_usd": "number", "prices": "prices",
    "models": {"admin": "model", "admin_effort": "effort", "helper": "model"},
    "human_delay": "bool", "funnel": "text",
    "deal": {"title": "text", "when": "text", "fields": "fields"},
    "follow_up": {"text_id": "text", "text_en": "text"},
    "peak_calendar": {"enabled": "bool", "note": "text"},
    "page": {"name": "text", "where": "text", "price": "text", "listing": "text"},
    "calendars": [{"name": "text", "url": "text"}],
}


def zone(name=None):
    name = name or DEFAULT_ZONE
    try:
        return ZoneInfo(name)
    except Exception:
        if name in FIXED_ZONES:
            return timezone(timedelta(hours=FIXED_ZONES[name]), name)
        raise


def _number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _value(v, kind, at, errors, warnings):
    """The usable value, or None after noting why not. Messages name the key and never repeat the value."""
    if kind == "bool":
        if isinstance(v, bool):
            return v
        errors.append(f"{at}: must be true or false")
    elif kind == "number":
        if _number(v) and v > 0:
            return v
        errors.append(f"{at}: must be a number above 0")
    elif kind == "prices":
        if isinstance(v, dict) and all(isinstance(p, list) and len(p) == 4 and all(map(_number, p)) for p in v.values()):
            return {str(k): p for k, p in v.items()}
        errors.append(f"{at}: each model needs 4 numbers [input, output, cache read, cache write]")
    elif kind == "fields":
        if isinstance(v, dict) and v and all(isinstance(x, list) and len(x) == 2 for x in v.values()):
            return {str(k): [str(x[0]), str(x[1])] for k, x in v.items()}
        errors.append(f"{at}: each field needs [label, description]")
    elif not (isinstance(v, str) or _number(v)):
        errors.append(f"{at}: must be text")
    else:
        v = str(v)
        if kind == "zone":
            try:
                zone(v)
            except Exception:
                errors.append(f"{at}: unknown time zone (other than the Indonesian ones, Windows needs the tzdata package)")
                return None
        elif kind == "phone" and not re.fullmatch(r"[1-9]\d{7,14}", v):
            warnings.append(f"{at}: use digits with the country code, no +, spaces or leading 0")
        elif kind == "digits" and not v.isdigit():
            warnings.append(f"{at}: digits only")
        elif kind == "url" and v and not re.match(r"https?://", v):
            warnings.append(f"{at}: must start with http:// or https://")
        elif kind == "model" and not re.fullmatch(r"claude-[a-z0-9.-]+", v):
            warnings.append(f"{at}: not a Claude model name")
        elif kind == "effort" and v not in EFFORTS:
            warnings.append(f"{at}: use one of {', '.join(EFFORTS)}")
        return v
    return None


def _walk(v, spec, at, errors, warnings):
    if isinstance(spec, dict):
        if not isinstance(v, dict):
            errors.append(f"{at or 'business.yaml'}: must be a list of keys and values")
            return None
        out = {}
        for key, x in v.items():
            name = f"{at}.{key}" if at else str(key)
            if key not in spec:
                warnings.append(f"{name}: unknown key")
            elif x is not None:
                x = _walk(x, spec[key], name, errors, warnings)
                if x is not None:
                    out[key] = x
        return out
    if isinstance(spec, list):
        if not isinstance(v, list):
            errors.append(f"{at}: must be a list")
            return None
        items = [_walk(x, spec[0], f"{at}[{i}]", errors, warnings) for i, x in enumerate(v, 1)]
        return [x for x in items if x is not None]
    return _value(v, spec, at, errors, warnings)


def validate(data):
    """(config with the unusable values left out, errors, warnings). With an error the admin does not serve."""
    errors, warnings = [], []
    cfg = _walk(data if data is not None else {}, SCHEMA, "", errors, warnings) or {}
    if not cfg.get("owners") or not all(o.get("phone") for o in cfg["owners"]):
        errors.append("owners: list at least one owner, each with a phone")
    cfg["owners"] = [o for o in cfg.get("owners") or [] if o.get("phone")]
    named, seen = [], set()
    for i, cal in enumerate(cfg.get("calendars") or [], 1):
        if not cal.get("name") or cal["name"] in seen:
            warnings.append(f"calendars[{i}]: needs a name of its own, ignored")
            continue
        cal.setdefault("url", "")          # kept, so that the leads page shows the error and its bookings stay
        if not cal["url"].startswith("https://"):
            warnings.append(f"calendars[{i}].url: must start with https://")
        seen.add(cal["name"])
        named.append(cal)
    cfg["calendars"] = named
    return cfg, errors, warnings


def load(path):
    """validate() for the file at `path`."""
    try:
        import yaml
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except ImportError:
        return {}, ["the yaml package is not installed"], []
    except FileNotFoundError:
        return {}, ["business.yaml not found"], []
    except (OSError, UnicodeError) as e:
        return {}, [f"business.yaml can't be read ({type(e).__name__})"], []
    except yaml.YAMLError as e:
        mark = getattr(e, "problem_mark", None)          # the full message quotes the file, phone numbers included
        return {}, ["business.yaml is not valid YAML" + (f", see line {mark.line + 1}" if mark else "")], []
    return validate(data)
