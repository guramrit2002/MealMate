"""ConversationEngine: the single entry point adapters call for every incoming message."""

import logging
from typing import Protocol

from django.db import IntegrityError, transaction

from .commands import CommandHandler
from .messages import IncomingMessage, OutgoingMessage
from .models import ChannelIdentity, ProcessedMessage, User
from .onboarding import OnboardingFlow

logger = logging.getLogger(__name__)

MEALS_NOT_READY = "Meal reviews aren't switched on yet — check back soon!"


class MealHandler(Protocol):
    def handle(self, user: User, msg: IncomingMessage) -> list[OutgoingMessage]: ...

    def relabel(self, user: User, msg: IncomingMessage) -> list[OutgoingMessage] | None: ...


class ConversationEngine:
    def __init__(
        self,
        onboarding: OnboardingFlow,
        commands: CommandHandler,
        meals: MealHandler | None = None,
    ) -> None:
        self.onboarding = onboarding
        self.commands = commands
        self.meals = meals

    def handle(self, msg: IncomingMessage) -> list[OutgoingMessage]:
        logger.debug("incoming %r", msg)
        if not self._mark_processed(msg):
            logger.info("duplicate %s:%s ignored", msg.channel, msg.message_id)
            return []
        try:
            user = self._get_or_create_user(msg)
            return self._route(user, msg)
        except Exception:
            # Let the platform's retry reach us again.
            ProcessedMessage.objects.filter(channel=msg.channel, message_id=msg.message_id).delete()
            raise

    def _mark_processed(self, msg: IncomingMessage) -> bool:
        try:
            with transaction.atomic():
                ProcessedMessage.objects.create(channel=msg.channel, message_id=msg.message_id)
        except IntegrityError:
            return False
        return True

    def _get_or_create_user(self, msg: IncomingMessage) -> User:
        with transaction.atomic():
            identity = (
                ChannelIdentity.objects.select_related("user")
                .filter(channel=msg.channel, channel_user_id=msg.channel_user_id)
                .first()
            )
            if identity is None:
                user = User.objects.create()
                ChannelIdentity.objects.create(
                    user=user, channel=msg.channel, channel_user_id=msg.channel_user_id
                )
            else:
                user = identity.user
            user.last_message_at = msg.received_at
            user.save(update_fields=["last_message_at"])
        return user

    def _route(self, user: User, msg: IncomingMessage) -> list[OutgoingMessage]:
        if user.state != User.State.ACTIVE:
            return self.onboarding.handle(user, msg)
        if msg.image_bytes:
            if self.meals is None:
                return [OutgoingMessage(MEALS_NOT_READY)]
            return self.meals.handle(user, msg)
        pending = bool(user.onboarding_step)  # a command (edit/delete) is waiting for an answer
        if not pending and self.meals is not None and (replies := self.meals.relabel(user, msg)) is not None:
            return replies
        return self.commands.handle(user, msg)
