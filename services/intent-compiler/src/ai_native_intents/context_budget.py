"""Conservative, model-independent input-size estimates, never tokenizer counts."""
import json


def estimate_input_tokens(value: object) -> int:
    """Estimate using UTF-8 bytes plus framing allowance; exact tokenizers vary."""
    encoded = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return len(encoded.encode("utf-8")) + 256
