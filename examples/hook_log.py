"""A CueCut hook that appends every event it is given to a file.

In ~/.cuecut/config.json:

    {"hooks": [{"on": ["*"], "run": ["python", "/path/to/hook_log.py", "/path/to/events.txt"]}]}

The event arrives on stdin as one JSON line (docs/INTEGRATIONS.md). Replace the write with whatever should happen:
wake your agent, post to a chat, start a render.
"""
import json
import sys


def main() -> int:
    ev = json.loads(sys.stdin.read())
    out = sys.argv[1] if len(sys.argv) > 1 else "cuecut_events.txt"
    with open(out, "a", encoding="utf-8") as f:
        f.write(f"{ev['at']}  {ev['folder']}  #{ev['seq']}  {ev['kind']}  round {ev['round']}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
