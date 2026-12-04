"""A stand-in agent: wait for a hand-back, answer every open note, return the turn; stop when the cut is approved.

    python examples/agent_loop.py demo

Open the folder in the browser (`cuecut serve demo --open`), add a note, press Hand back, and watch the note get an
answer. A real agent would change the cut where this one only replies. See docs/INTEGRATIONS.md.
"""
import sys

from cuecut import api


def main(folder: str) -> int:
    f = api.open_folder(folder)
    print(f"waiting on {f.title} (Ctrl+C to stop)")
    while True:
        what, state = f.wait()
        if what == "approved":
            print(f"approved in round {state['round']}; done")
            return 0
        notes = f.notes("open,doing")
        for n in notes:
            f.start(n["id"])
            f.reply(n["id"], f"Seen: {n['text'][:60]}", done=True)
            print(f"  answered {n['id']} at {n['t']:.1f} s")
        try:
            f.ready(f"answered {len(notes)} note(s)")
        except api.GateRefused as e:
            print(f"a gate refused: {e}")
            return 4


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "demo"))
    except KeyboardInterrupt:
        sys.exit(130)
