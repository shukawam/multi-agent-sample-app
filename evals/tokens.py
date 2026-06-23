def estimate_tokens(text: str) -> int:
    """Rough token estimate (~4 chars/token). For deterministic eval only;
    the live system uses real provider token counts from the LLM response."""
    return max(1, len(text) // 4)
