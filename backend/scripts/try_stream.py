import asyncio
import logging

from app.llm import LLM

logging.basicConfig(level=logging.INFO)


async def main():
    async for piece in LLM().stream_text(
        system="You are the user's future self from 2031. Be warm and brief.",
        prompt="I'm scared about my interview tomorrow.",
        temperature=0.8,
        max_tokens=300,
    ):
        print(piece, end="", flush=True)   # print each piece on the same line, immediately
    print()


asyncio.run(main())