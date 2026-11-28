"""Install the USB question signal for a local agent on macOS."""
import argparse
import json
import os
from pathlib import Path
import shlex
import stat
import sys
import tempfile


def install(agent, device, python):
    if agent == "claude":
        config = Path.home() / ".claude" / "settings.json"
        events = [("PreToolUse", "^AskUserQuestion$"),
                  ("PermissionRequest", "^(?!AskUserQuestion$).*"), ("Elicitation", None)]
    else:
        config = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "hooks.json"
        events = [("PermissionRequest", None), ("PreToolUse", "^request_user_input(_async)?$")]
    config = config.resolve()
    settings = json.loads(config.read_text(encoding="utf-8")) if config.exists() else {}
    hooks = settings.setdefault("hooks", {})
    command = shlex.join([python, str(device), "signal"]) + " >/dev/null 2>&1 || true"
    changed = False
    for event, matcher in events:
        rules = hooks.setdefault(event, [])
        if agent == "codex" and event == "PreToolUse":
            for rule in rules[:]:
                if rule.get("matcher") != "^request_user_input$":
                    continue
                previous = rule.get("hooks", [])
                remaining = [h for h in previous if h.get("command") != command]
                if len(remaining) == len(previous):
                    continue
                if remaining:
                    rule["hooks"] = remaining
                else:
                    rules.remove(rule)
                changed = True
        if any(rule.get("matcher") == matcher and
               any(h.get("command") == command for h in rule.get("hooks", []))
               for rule in rules):
            continue
        rule = {"hooks": [{"type": "command", "command": command, "timeout": 3}]}
        if matcher is not None:
            rule["matcher"] = matcher
        rules.append(rule)
        changed = True
    if changed:
        config.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=config.parent,
                                         delete=False) as tmp:
            path = Path(tmp.name)
            json.dump(settings, tmp, ensure_ascii=False, indent=2)
            tmp.write("\n")
        try:
            if config.exists():
                path.chmod(stat.S_IMODE(config.stat().st_mode))
            path.replace(config)
        finally:
            path.unlink(missing_ok=True)
    print(config)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("agent", choices=["claude", "codex", "both"])
    args = parser.parse_args()
    if sys.platform != "darwin":
        parser.error("Run on the Mac connected to the USB device")
    device = Path(__file__).resolve().parents[1] / "device.py"
    if not device.is_file():
        parser.error("Keep mac/install_signal_hooks.py next to its parent project's device.py")
    for agent in (["claude", "codex"] if args.agent == "both" else [args.agent]):
        install(agent, device, sys.executable)
