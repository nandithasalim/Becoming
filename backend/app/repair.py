import logging

from pydantic import BaseModel, ValidationError
from .llm import LLM
log = logging.getLogger(__name__)

llm=LLM()

def list_problems(e: ValidationError) -> str:
    lines = []
    for err in e.errors():
        where = ".".join(str(part) for part in err["loc"]) or "reply"
        lines.append(f"- {where}: {err['msg']}")
    return "\n".join(lines)


async def generate_valid(llm, system: str, prompt: str, schema: type[BaseModel],
                         temperature: float, max_tokens: int, max_repairs: int = 2) -> BaseModel:
    ask = prompt
    for attempt in range(max_repairs + 1):
        text = await llm.generate_json_text(system, ask, schema, temperature, max_tokens)
        try:
            return schema.model_validate_json(text)
        except ValidationError as e:
            last_error = e
            log.warning("AI reply invalid (try %s): %s problems", attempt + 1, e.error_count())
            ask = (
                prompt
                + "\n\nYour previous reply did not pass the checks.\n\n"
                + f"Your reply:\n{text}\n\n"
                + f"Problems:\n{list_problems(e)}\n\n"
                + "Reply again with the corrected JSON only. Keep the same meaning and fix every problem."
            )
    raise last_error