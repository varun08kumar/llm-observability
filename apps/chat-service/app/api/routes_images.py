"""GET /images/{id}: the bytes behind an image link in a message."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response, status

from app.dependencies import Identity, get_chat_service, get_identity
from app.services.chat.service import ChatService

router = APIRouter(tags=["images"])


@router.get("/images/{image_id}")
async def get_image(
    image_id: str,
    identity: Identity = Depends(get_identity),
    service: ChatService = Depends(get_chat_service),
) -> Response:
    found = await service.get_image(image_id, user_id=identity.user_id)
    if found is None:
        # Same answer for "missing" and "someone else's", so ids reveal nothing.
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Image not found.")
    data, content_type = found
    return Response(
        content=data,
        media_type=content_type,
        headers={
            "Cache-Control": "private, max-age=86400",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; sandbox",
        },
    )
