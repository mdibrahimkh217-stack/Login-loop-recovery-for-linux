"""Command Book: ready-made commands stored as data (data/commands.json)."""
import json
import os
import re
import shlex

from . import common as C

_PLACEHOLDER = re.compile(r"\{(\w+)\}")


def load():
    with open(os.path.join(C.DATA_DIR, "commands.json"), encoding="utf-8") as f:
        return json.load(f)


def applicable(entries, env):
    out = []
    for e in entries:
        m = e.get("match") or {}
        if "pm" in m and env["pm"] not in m["pm"]:
            continue
        if "dm" in m and env["dm"] not in m["dm"]:
            continue
        out.append(e)
    return out


def categories(entries):
    seen = []
    for e in entries:
        if e["category"] not in seen:
            seen.append(e["category"])
    return seen


def needs(cmd):
    return set(_PLACEHOLDER.findall(cmd))


def fill(cmd, ctx):
    def sub(m):
        key = m.group(1)
        if key not in ctx:
            raise KeyError(key)
        return shlex.quote(ctx[key])
    return _PLACEHOLDER.sub(sub, cmd)
