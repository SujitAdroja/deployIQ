"""A scripted stand-in for the model, for tests."""
from types import SimpleNamespace


def tool_use(name, args, id_=None):
    return SimpleNamespace(type="tool_use", name=name, input=args, id=id_ or f"tu_{name}_{len(str(args))}")


def submit(result):
    return tool_use("submit_result", result, "tu_submit")


def text(t):
    return SimpleNamespace(type="text", text=t)


class ScriptedClient:
    model = "stub-model"

    def __init__(self, turns):
        self.turns = list(turns)
        self.requests = []

    def create(self, *, system, messages, tools, max_tokens):
        self.requests.append({"system": system, "messages": [dict(m) for m in messages], "tools": tools})
        if not self.turns:
            raise RuntimeError("script exhausted")
        blocks = self.turns.pop(0)
        stop = "tool_use" if any(b.type == "tool_use" for b in blocks) else "end_turn"
        return SimpleNamespace(content=blocks, stop_reason=stop, usage=SimpleNamespace(input_tokens=100, output_tokens=20))


class FailingClient:
    model = "stub-failing"

    def create(self, **_kw):
        raise ConnectionError("model endpoint unreachable")
