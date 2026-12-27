#!/usr/bin/env python3
"""Talk to the marketing assistant from a terminal, for development.

    python main.py          a conversation, with the accounts named in .env
    python main.py serve    the service the site uses, on port 8000

Nothing here reaches customers: they use the assistant on ilmariai.com.
"""
from __future__ import annotations

import asyncio
import os
import sys

from dotenv import load_dotenv

load_dotenv()

import agent  # noqa: E402
import platforms  # noqa: E402
import workspace  # noqa: E402


async def talk() -> None:
    ws = workspace.Workspace(
        session_id="terminal",
        plan="max",
        language=os.getenv("ASSISTANT_LANGUAGE", "he"),
        platforms=platforms.from_environment(),
    )
    workspace.enter(ws)
    print("Connected:", ", ".join(platforms.LABELS[n] for n in ws.platforms) or "no networks")
    print("Posts sent to a connected network are real. Write 'exit' to stop.\n")
    while True:
        try:
            message = input("> ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if message.lower() in ("exit", "quit"):
            break
        if not message:
            continue
        waiting = len(ws.new_jobs)
        try:
            answer = await agent.reply(message)
        except agent.Unavailable as exc:
            print(f"\nThe model could not answer: {exc.__cause__}\n")
            continue
        ws.history += [{"role": "user", "content": message}, {"role": "assistant", "content": answer}]
        print(f"\n{answer}\n")
        if len(ws.new_jobs) > waiting:
            print("(Scheduled posts are published by the site. From here they are only listed.)\n")


def main() -> None:
    command = sys.argv[1] if len(sys.argv) > 1 else "start"
    if command == "serve":
        import uvicorn

        uvicorn.run("api.main:app", host="0.0.0.0", port=int(os.getenv("PORT", "8000")))
    elif command == "start":
        asyncio.run(talk())
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
