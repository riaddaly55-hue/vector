"""Application services for conversations, messages and projects.

Services own validation, timestamps, optimistic concurrency and the op-log; repositories
only move rows. Every mutation and its ``change_log`` entry commit in one transaction.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from vector.kernel.events import EventBus
from vector.persistence.errors import ConflictError, NotFoundError
from vector.persistence.models import (
    Conversation,
    ConversationCreate,
    ConversationUpdate,
    Message,
    MessageCreate,
    Project,
    ProjectCreate,
    ProjectUpdate,
)
from vector.persistence.ports import Store, UnitOfWork
from vector.persistence.sqlite import new_id

MAX_PAGE = 200


def _page(limit: int, offset: int) -> tuple[int, int]:
    return max(1, min(limit, MAX_PAGE)), max(0, offset)


class ConversationService:
    def __init__(self, store: Store, bus: EventBus | None = None) -> None:
        self._store = store
        self._bus = bus

    def _emit(self, topic: str, payload: dict[str, Any]) -> None:
        if self._bus is not None:
            self._bus.emit(topic, payload, "persistence")

    # ---- projects -------------------------------------------------------------------

    def create_project(self, data: ProjectCreate) -> Project:
        now = datetime.now(UTC)
        project = Project(
            id=new_id(),
            name=data.name,
            description=data.description,
            status="active",
            metadata=data.metadata,
            created_at=now,
            updated_at=now,
            version=1,
        )
        with self._store.transaction() as uow:
            uow.projects.insert(project)
            uow.changes.append(
                entity="project",
                entity_id=project.id,
                op="insert",
                payload=project.model_dump(mode="json"),
            )
        self._emit("data.project", {"op": "insert", "id": project.id})
        return project

    def get_project(self, project_id: str) -> Project:
        with self._store.read() as uow:
            project = uow.projects.get(project_id)
        if project is None:
            raise NotFoundError(f"project {project_id} not found")
        return project

    def list_projects(
        self, *, status: str | None = None, limit: int = 50, offset: int = 0
    ) -> Sequence[Project]:
        limit, offset = _page(limit, offset)
        with self._store.read() as uow:
            return uow.projects.list(status=status, limit=limit, offset=offset)

    def update_project(self, project_id: str, data: ProjectUpdate) -> Project:
        changes = data.model_dump(exclude_unset=True, exclude={"expected_version"})
        with self._store.transaction() as uow:
            current = uow.projects.get(project_id)
            if current is None:
                raise NotFoundError(f"project {project_id} not found")
            self._check_version(current.version, data.expected_version, "project")
            updated = current.model_copy(
                update={**changes, "updated_at": datetime.now(UTC), "version": current.version + 1}
            )
            if not uow.projects.update(updated, data.expected_version):
                raise ConflictError("project changed concurrently")
            uow.changes.append(
                entity="project",
                entity_id=project_id,
                op="update",
                payload={**changes, "version": updated.version},
            )
        self._emit("data.project", {"op": "update", "id": project_id})
        return updated

    def delete_project(self, project_id: str) -> None:
        """Delete a project. Its conversations are kept and detached (project_id = NULL)."""
        with self._store.transaction() as uow:
            if uow.projects.get(project_id) is None:
                raise NotFoundError(f"project {project_id} not found")
            uow.projects.delete(project_id)
            uow.changes.append(entity="project", entity_id=project_id, op="delete", payload={})
        self._emit("data.project", {"op": "delete", "id": project_id})

    # ---- conversations --------------------------------------------------------------

    def create_conversation(self, data: ConversationCreate) -> Conversation:
        with self._store.transaction() as uow:
            conversation = insert_conversation(uow, data)
        self._emit("data.conversation", {"op": "insert", "id": conversation.id})
        return conversation

    def get_conversation(self, conversation_id: str) -> Conversation:
        with self._store.read() as uow:
            conversation = uow.conversations.get(conversation_id)
        if conversation is None:
            raise NotFoundError(f"conversation {conversation_id} not found")
        return conversation

    def list_conversations(
        self,
        *,
        project_id: str | None = None,
        status: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> Sequence[Conversation]:
        limit, offset = _page(limit, offset)
        with self._store.read() as uow:
            return uow.conversations.list(
                project_id=project_id, status=status, limit=limit, offset=offset
            )

    def update_conversation(self, conversation_id: str, data: ConversationUpdate) -> Conversation:
        changes = data.model_dump(exclude_unset=True, exclude={"expected_version"})
        with self._store.transaction() as uow:
            current = uow.conversations.get(conversation_id)
            if current is None:
                raise NotFoundError(f"conversation {conversation_id} not found")
            self._check_version(current.version, data.expected_version, "conversation")
            if "project_id" in changes:
                self._require_project(uow, changes["project_id"])
            updated = current.model_copy(
                update={**changes, "updated_at": datetime.now(UTC), "version": current.version + 1}
            )
            if not uow.conversations.update(updated, data.expected_version):
                raise ConflictError("conversation changed concurrently")
            uow.changes.append(
                entity="conversation",
                entity_id=conversation_id,
                op="update",
                payload={**changes, "version": updated.version},
            )
        self._emit("data.conversation", {"op": "update", "id": conversation_id})
        return updated

    def delete_conversation(self, conversation_id: str) -> None:
        """Delete a conversation and its messages (cascade)."""
        with self._store.transaction() as uow:
            if uow.conversations.get(conversation_id) is None:
                raise NotFoundError(f"conversation {conversation_id} not found")
            uow.conversations.delete(conversation_id)
            uow.changes.append(
                entity="conversation", entity_id=conversation_id, op="delete", payload={}
            )
        self._emit("data.conversation", {"op": "delete", "id": conversation_id})

    # ---- messages -------------------------------------------------------------------

    def append_message(self, conversation_id: str, data: MessageCreate) -> Message:
        with self._store.transaction() as uow:
            message = insert_message(uow, conversation_id, data)
        self.announce(message)
        return message

    def announce(self, message: Message) -> None:
        """Publish a committed message on the event bus (ids and role only, no content)."""
        self._emit(
            "data.message",
            {
                "op": "insert",
                "id": message.id,
                "conversation_id": message.conversation_id,
                "seq": message.seq,
                "role": message.role,
            },
        )

    def list_messages(
        self, conversation_id: str, *, after_seq: int = 0, limit: int = 100
    ) -> Sequence[Message]:
        limit, _ = _page(limit, 0)
        with self._store.read() as uow:
            if uow.conversations.get(conversation_id) is None:
                raise NotFoundError(f"conversation {conversation_id} not found")
            return uow.messages.list(conversation_id, after_seq=max(0, after_seq), limit=limit)

    # ---- helpers --------------------------------------------------------------------

    @staticmethod
    def _check_version(current: int, expected: int, kind: str) -> None:
        if current != expected:
            raise ConflictError(f"{kind} is at version {current}, not {expected}; reload it")

    @staticmethod
    def _require_project(uow: UnitOfWork, project_id: str | None) -> None:
        if project_id is not None and uow.projects.get(project_id) is None:
            raise NotFoundError(f"project {project_id} not found")


def insert_message(uow: UnitOfWork, conversation_id: str, data: MessageCreate) -> Message:
    """Insert a message (and its op-log entry) inside the caller's transaction."""
    conversation = uow.conversations.get(conversation_id)
    if conversation is None:
        raise NotFoundError(f"conversation {conversation_id} not found")
    if conversation.status == "archived":
        raise ConflictError("conversation is archived; unarchive it to add messages")
    now = datetime.now(UTC)
    message = Message(
        id=new_id(),
        conversation_id=conversation_id,
        seq=uow.messages.next_seq(conversation_id),
        role=data.role,
        content=data.content,
        metadata=data.metadata,
        created_at=now,
    )
    uow.messages.insert(message)
    uow.conversations.touch(conversation_id, now.isoformat())
    uow.changes.append(
        entity="message",
        entity_id=message.id,
        op="insert",
        payload=message.model_dump(mode="json"),
    )
    return message


def insert_conversation(uow: UnitOfWork, data: ConversationCreate) -> Conversation:
    now = datetime.now(UTC)
    conversation = Conversation(
        id=new_id(),
        project_id=data.project_id,
        title=data.title,
        status="active",
        metadata=data.metadata,
        created_at=now,
        updated_at=now,
        version=1,
    )
    ConversationService._require_project(uow, data.project_id)
    uow.conversations.insert(conversation)
    uow.changes.append(
        entity="conversation",
        entity_id=conversation.id,
        op="insert",
        payload=conversation.model_dump(mode="json", exclude={"message_count"}),
    )
    return conversation
