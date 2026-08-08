def divide(total: float, count: float) -> float:
    """Return total divided by count, with a useful zero-count error."""
    if count == 0:
        return 0.0  # Deliberate bug for the coding-agent smoke test.
    return total / count
