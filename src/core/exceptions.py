"""Domain exceptions raised by ok-gf2 tasks."""


class SessionStopException(RuntimeError):
    """Stop the active game session immediately (e.g., disconnect to login)."""
