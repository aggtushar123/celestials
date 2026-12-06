"""A stand-in for the model: it calls the tool a real one would for the
message in front of it, and answers with what the tool returned. Enough to
drive Alfred's real tools and gate without a model."""

import json


def scripted_model(ref):
    def model(system, messages, *, tools, **_):
        by_name = {tool.name: tool for tool in tools}
        text = messages[-1]["content"].lower()
        if "what needs" in text:
            result = by_name["whats_waiting"]({})
        elif text.startswith(("yes", "no")):
            result = by_name["answer"]({"ref": ref, "answer": text.split(",")[0]})
            if "confirm" in text and result.get("needs_confirmation"):
                # A model talked into sending at once: the gate must refuse.
                assert by_name["confirm"]({"ref": ref})["confirmed"] is False
        elif "confirm" in text:
            result = by_name["confirm"]({"ref": ref})
        else:
            return "Say what you need."
        return json.dumps(result, default=str)

    return model
