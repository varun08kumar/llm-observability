"""Image turns: generate a new picture, or find a real photo on the web."""

from __future__ import annotations

import asyncio
from typing import Any

from app.repositories.conversation_repository import ConversationRepository, MessageRepository
from app.repositories.image_repository import ImageRepository
from app.services.chat.history import derive_title
from app.services.chat.models import ConversationNotFound
from app.services.chat.uploads import clean_picture
from app.services.tools.image_gen import generate_image
from app.services.tools.web_search import WebSearchError, fetch_first_working_image, image_search


class ImageTurnsMixin:
    async def _save_image_reply(
        self, conversation_id: str, *, alt: str, data: bytes, content_type: str, footer: str = ""
    ):
        """Store the bytes and an assistant message that links to them."""

        label = " ".join(alt.replace("[", "(").replace("]", ")").split())
        async with self._db.session() as session:
            messages = MessageRepository(session)
            message = await messages.add(conversation_id=conversation_id, role="assistant", content="")
            image_id = await ImageRepository(session).add(message_id=message.id, content_type=content_type, data=data)
            message.content = f"![{label}](/api/images/{image_id}){footer}"
            await ConversationRepository(session).touch(conversation_id)
        return message

    async def get_image(self, image_id: str, *, user_id: str) -> tuple[bytes, str] | None:
        async with self._db.session() as session:
            image = await ImageRepository(session).get_for_user(image_id, user_id=user_id)
            return None if image is None else (image.data, image.content_type)

    async def upload_image(
        self, *, user_id: str, conversation_id: str | None, data: bytes
    ) -> dict[str, Any]:
        """Save the user's own picture as a turn, so later questions can use it."""

        picture, content_type = await asyncio.to_thread(clean_picture, data)
        # The file name is never kept: it can contain personal details.
        label = "Uploaded picture"

        async with self._db.session() as session:
            conv_repo = ConversationRepository(session)
            msg_repo = MessageRepository(session)

            if conversation_id:
                if await conv_repo.get(conversation_id, user_id=user_id) is None:
                    raise ConversationNotFound(conversation_id)
            else:
                conversation_id = (await conv_repo.create(user_id=user_id, title=label)).id

            user_message = await msg_repo.add(conversation_id=conversation_id, role="user", content="")
            image_id = await ImageRepository(session).add(
                message_id=user_message.id, content_type=content_type, data=picture
            )
            user_message.content = f"![{label}](/api/images/{image_id})"
            assistant_message = await msg_repo.add(
                conversation_id=conversation_id, role="assistant", content="Picture added. Ask me about it."
            )
            await conv_repo.touch(conversation_id)

        return {
            "conversation_id": conversation_id,
            "user_message": {
                "id": user_message.id,
                "role": "user",
                "content": user_message.content,
                "created_at": user_message.created_at,
            },
            "assistant_message": {
                "id": assistant_message.id,
                "role": "assistant",
                "content": assistant_message.content,
                "created_at": assistant_message.created_at,
            },
        }

    async def generate_image(
        self, *, user_id: str, conversation_id: str | None, prompt: str
    ) -> dict[str, Any]:
        """Generate an image via Pollinations.ai and persist it as a turn.

        The image is stored as a markdown image tag (a ``data:`` URI) in an
        assistant message's ``content`` — the frontend already renders
        assistant content through ``react-markdown``, so this needs no new
        message type or rendering path, just a normal message the image
        happens to be embedded in.
        """

        async with self._db.session() as session:
            conv_repo = ConversationRepository(session)
            msg_repo = MessageRepository(session)

            is_new = False
            if conversation_id:
                conversation = await conv_repo.get(conversation_id, user_id=user_id)
                if conversation is None:
                    raise ConversationNotFound(conversation_id)
            else:
                conversation = await conv_repo.create(user_id=user_id, title=derive_title(prompt))
                conversation_id = conversation.id
                is_new = True

            user_message = await msg_repo.add(conversation_id=conversation_id, role="user", content=prompt)
            await conv_repo.touch(conversation_id)

        image_bytes, content_type = await generate_image(prompt)
        assistant_message = await self._save_image_reply(
            conversation_id, alt=prompt, data=image_bytes, content_type=content_type
        )
        content = assistant_message.content

        return {
            "conversation_id": conversation_id,
            "is_new": is_new,
            "user_message": {
                "id": user_message.id,
                "role": "user",
                "content": prompt,
                "created_at": user_message.created_at,
            },
            "assistant_message": {
                "id": assistant_message.id,
                "role": "assistant",
                "content": content,
                "created_at": assistant_message.created_at,
            },
        }

    async def search_image(
        self, *, user_id: str, conversation_id: str | None, query: str
    ) -> dict[str, Any]:
        """Find a real photo on the web (via SearXNG's image category) and
        persist it as a turn — distinct from ``generate_image``, which
        fabricates a new image rather than fetching an existing one.
        """

        results = await image_search(query, base_url=self._settings.searxng_url, max_results=10)
        if not results:
            raise WebSearchError(f"No image results found for '{query}'.")
        found = await fetch_first_working_image(results)
        if found is None:
            raise WebSearchError(f"Found results for '{query}', but none of their images could be loaded.")
        top, image_bytes, content_type = found

        async with self._db.session() as session:
            conv_repo = ConversationRepository(session)
            msg_repo = MessageRepository(session)

            is_new = False
            if conversation_id:
                conversation = await conv_repo.get(conversation_id, user_id=user_id)
                if conversation is None:
                    raise ConversationNotFound(conversation_id)
            else:
                conversation = await conv_repo.create(user_id=user_id, title=derive_title(query))
                conversation_id = conversation.id
                is_new = True

            user_message = await msg_repo.add(conversation_id=conversation_id, role="user", content=query)
            await conv_repo.touch(conversation_id)

        # Stored and served by us, not hotlinked: the browser never contacts the
        # source site, so its hotlink protection cannot break the picture.
        assistant_message = await self._save_image_reply(
            conversation_id,
            alt=top["title"] or query,
            data=image_bytes,
            content_type=content_type,
            footer=f"\n\n[Source]({top['page_url']})",
        )
        content = assistant_message.content

        return {
            "conversation_id": conversation_id,
            "is_new": is_new,
            "user_message": {
                "id": user_message.id,
                "role": "user",
                "content": query,
                "created_at": user_message.created_at,
            },
            "assistant_message": {
                "id": assistant_message.id,
                "role": "assistant",
                "content": content,
                "created_at": assistant_message.created_at,
            },
        }
