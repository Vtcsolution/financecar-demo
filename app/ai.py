"""Claude, for everything the demo writes or judges: chat, call summaries, lead scores, owner emails.

The key is read from .env (ANTHROPIC_API_KEY) and only ever handed to the SDK. It is never printed or logged.
"""

from .config import settings


def on() -> bool:
    return bool(settings().anthropic_api_key)


def client():
    import anthropic

    return anthropic.Anthropic(api_key=settings().anthropic_api_key, max_retries=2, timeout=90)


def fill(form: dict, system: str, text: str, model=None, max_tokens: int = 1500) -> dict:  # noqa: ANN001
    """Ask Claude to fill in a form (a tool with a schema) and return what it filled in. Empty when it did not."""
    model = model or client()
    tool = {"name": form["name"], "description": form["description"],
            "input_schema": {"type": "object", "properties": form["properties"], "required": form["required"]}}
    system = f"{system}\n\nGive your answer only by calling the {form['name']} tool, once."
    for _ in range(2):
        r = model.messages.create(model=settings().chat_model, max_tokens=max_tokens, system=system, tools=[tool],
                                  messages=[{"role": "user", "content": text}])
        for block in r.content:
            if block.type == "tool_use" and isinstance(block.input, dict):
                return dict(block.input)
    return {}
