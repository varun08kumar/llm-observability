"""Redis key names shared by the service, relay and worker."""

def event_channel(request_id: str) -> str:
    return f"chat:events:{request_id}"


def cancel_key(request_id: str) -> str:
    return f"chat:cancel:{request_id}"


def partial_key(request_id: str) -> str:
    return f"chat:partial:{request_id}"
