"""llr-config-write: the only privileged entry point used by the GUI.
Reads JSON from stdin, validates it strictly and writes only inside /etc/llr."""
import json
import os
import sys

from . import common as C
from . import profiles, reserve

HINTS = ("top", "bottom", "side")


def validate_config(d):
    if not isinstance(d, dict):
        raise ValueError("config must be an object")
    out = {}
    for k, v in d.items():
        if k not in C.DEFAULT_CONFIG:
            continue
        if k == "theme":
            if v not in list(C.THEMES) + ["custom"]:
                raise ValueError("unknown theme")
        elif k == "custom_theme":
            if not isinstance(v, dict):
                raise ValueError("custom_theme must be an object")
            v = {r: s for r, s in v.items() if r in C.THEME_ROLES and isinstance(s, str)
                 and C.SPEC_RE.match(s)}
        elif k == "hint_pos":
            if v not in HINTS:
                raise ValueError("bad hint position")
        elif k == "align":
            if v not in C.ALIGNS:
                raise ValueError("bad align")
        elif k == "font_size":
            if v not in C.FONT_SIZES:
                raise ValueError("bad font size")
        elif k in ("dark_mode", "advanced_mode", "require_auth_for_files", "log_every_move"):
            if not isinstance(v, bool):
                raise ValueError(k + " must be true/false")
        elif k == "reserve_mb":
            if not isinstance(v, int) or isinstance(v, bool) or not C.MIN_RESERVE_MB <= v <= 2000000:
                raise ValueError("reserve_mb must be at least %d" % C.MIN_RESERVE_MB)
        elif k in ("reserve_path", "reserve_home_path"):
            v = reserve.check_path(v)
        elif k in ("backup_dir", "log_dir"):
            if not isinstance(v, str) or "\x00" in v or "\n" in v or (v and not os.path.isabs(v)):
                raise ValueError(k + " must be an absolute path")
        out[k] = v
    return out


def main(argv):
    if len(argv) < 2:
        print("usage: llr-config-write config|reserve|profile|profile-external|delete-profile [arg]")
        return 2
    if os.geteuid() != 0 and not os.environ.get("LLR_ALLOW_NONROOT"):
        print("must run as root")
        return 1
    kind = argv[1]
    try:
        if kind == "config":
            new = validate_config(json.loads(sys.stdin.read(1_000_000)))
            cfg = C.load_config()
            cfg.update(new)
            C.write_json_atomic(C.CONFIG_PATH, cfg)
            print("saved")
        elif kind == "reserve":
            cfg = C.load_config()
            for path, want, got in reserve.create_for_config(cfg):
                print("%s: wanted %d MB, reserved %d bytes" % (path, want, got))
        elif kind in ("profile", "profile-external"):
            data = json.loads(sys.stdin.read(1_000_000))
            prof = profiles.validate(data, source="external" if kind == "profile-external" else "local")
            C.write_json_atomic(os.path.join(C.PROFILE_DIR, prof["name"] + ".json"), prof)
            print("saved profile " + prof["name"])
        elif kind == "delete-profile":
            name = argv[2] if len(argv) > 2 else ""
            if not profiles.NAME_RE.match(name):
                raise ValueError("bad profile name")
            os.unlink(os.path.join(C.PROFILE_DIR, name + ".json"))
            print("deleted " + name)
        else:
            raise ValueError("unknown action")
    except (ValueError, OSError) as e:
        print("error: %s" % e)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
