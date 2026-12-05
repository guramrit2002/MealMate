"""Text commands for ACTIVE users.

Plain words, case-insensitive, `/command` also accepted. Multi-step commands (edit, delete) keep
their pending state in `User.onboarding_step` (`edit:<key>` / `confirm_delete`) while ACTIVE.
"""

import re
from typing import Callable

from .formatting import format_day
from .meals import local_now, todays_meals
from .messages import Button, IncomingMessage, OutgoingMessage
from .models import User
from .onboarding import QUESTION_BY_KEY, InvalidAnswer, apply_values, ask, parse_answer

HELP_TEXT = (
    "*How to use me*\n"
    "📸 Send a photo of any meal to get a review (caption _breakfast/lunch/snack/dinner_ to label it).\n\n"
    "*Commands*\n"
    "• *today* — what you've logged today\n"
    "• *profile* — your saved details\n"
    "• *edit* _field_ — change an answer (e.g. _edit goal_)\n"
    "• *reminders on* / *reminders off*\n"
    "• *delete my data* — erase everything\n"
    "• *help* — this message\n\n"
    "_Estimates are approximate. Not medical advice._"
)

EDITABLE = ("name", "goal", "diet", "avoid", "body", "activity", "conditions")
FIELD_ALIASES = {
    "age": "body", "height": "body", "weight": "body", "stats": "body",
    "allergy": "avoid", "allergies": "avoid", "avoids": "avoid",
    "condition": "conditions", "health": "conditions", "activity level": "activity",
}
EDIT_PREFIX = "edit:"
CONFIRM_DELETE = "confirm_delete"
DELETE_YES = Button("Yes, delete everything", "delete_yes")
DELETE_NO = Button("Cancel", "delete_no")
CANCEL_WORDS = {"cancel", "stop", "never mind", "nevermind"}

DELETED_TEXT = "All your data has been deleted. 👋 Send any message if you ever want to start again."
DELETE_KEPT_TEXT = "Okay, nothing was deleted."
EDIT_CANCELLED_TEXT = "Okay, nothing changed."


def normalize(text: str | None) -> str:
    return " ".join((text or "").lower().lstrip("/").split()).rstrip(".!?")


def option_label(key: str, value: str) -> str:
    for option in QUESTION_BY_KEY[key].options:
        if option.value == value:
            return option.label
    return value


class CommandHandler:
    def __init__(self) -> None:
        self._commands: dict[str, Callable[[User, IncomingMessage], list[OutgoingMessage]]] = {
            "help": self.help, "start": self.help, "menu": self.help,
            "today": self.today,
            "profile": self.profile, "me": self.profile,
            "delete my data": self.ask_delete, "delete": self.ask_delete,
        }

    def handle(self, user: User, msg: IncomingMessage) -> list[OutgoingMessage]:
        if user.onboarding_step == CONFIRM_DELETE:
            return self.confirm_delete(user, msg)
        if user.onboarding_step.startswith(EDIT_PREFIX):
            return self.finish_edit(user, msg, user.onboarding_step.removeprefix(EDIT_PREFIX))

        text = normalize(msg.button_value or msg.text)
        if text in self._commands:
            return self._commands[text](user, msg)
        if text == "edit" or text.startswith("edit "):
            return self.start_edit(user, text.removeprefix("edit").strip())
        if match := re.fullmatch(r"reminders?(?: (on|off))?", text):
            return self.reminders(user, match.group(1))
        return self.help(user, msg)

    # --- simple commands ---------------------------------------------------

    def help(self, user: User, msg: IncomingMessage) -> list[OutgoingMessage]:
        return [OutgoingMessage(HELP_TEXT)]

    def today(self, user: User, msg: IncomingMessage) -> list[OutgoingMessage]:
        meals = todays_meals(user, msg.received_at)
        if not meals:
            return [OutgoingMessage("Nothing logged yet today — send a photo of your next meal 📸")]
        return [OutgoingMessage(format_day("Today", meals, local_now(user, msg.received_at)))]

    def profile(self, user: User, msg: IncomingMessage) -> list[OutgoingMessage]:
        body = "—"
        if user.age and user.height_cm and user.weight_kg:
            body = f"{user.age} y · {user.height_cm} cm · {user.weight_kg.normalize():f} kg"
        lines = [
            "*Your profile*",
            f"• Name: {user.name or '—'}",
            f"• Goal: {option_label('goal', user.goal) if user.goal else '—'}",
            f"• Diet: {option_label('diet', user.diet) if user.diet else '—'}",
            f"• Avoids: {user.avoid or '—'}",
            f"• Age, height, weight: {body}",
            f"• Activity: {option_label('activity', user.activity) if user.activity else '—'}",
            f"• Health conditions: {user.conditions or '—'}",
            f"• Reminders: {'on' if user.reminders_on else 'off'}",
            "",
            "_Change anything with_ *edit* _field, e.g._ *edit diet*",
        ]
        return [OutgoingMessage("\n".join(lines))]

    def reminders(self, user: User, setting: str | None) -> list[OutgoingMessage]:
        if setting is None:
            state = "on" if user.reminders_on else "off"
            return [
                OutgoingMessage(
                    f"Reminders are *{state}*.",
                    buttons=[Button("Turn on", "reminders on"), Button("Turn off", "reminders off")],
                )
            ]
        user.reminders_on = setting == "on"
        user.save(update_fields=["reminders_on"])
        if user.reminders_on:
            return [OutgoingMessage("Reminders are *on* 🔔 I'll nudge you about lunch and dinner and send a nightly summary.")]
        return [OutgoingMessage("Reminders are *off* 🔕 Turn them back on any time with *reminders on*.")]

    # --- edit ----------------------------------------------------------------

    def start_edit(self, user: User, field: str) -> list[OutgoingMessage]:
        key = FIELD_ALIASES.get(field, field)
        if key not in EDITABLE:
            prefix = f"I can't edit “{field}”. " if field else ""
            return [
                OutgoingMessage(
                    f"{prefix}What would you like to change?",
                    buttons=[Button(k.capitalize(), f"edit {k}") for k in EDITABLE],
                )
            ]
        user.onboarding_step = EDIT_PREFIX + key
        user.save(update_fields=["onboarding_step"])
        reply = ask(QUESTION_BY_KEY[key])
        reply.text += "\n_(or type cancel)_"
        return [reply]

    def finish_edit(self, user: User, msg: IncomingMessage, key: str) -> list[OutgoingMessage]:
        question = QUESTION_BY_KEY[key]
        if normalize(msg.button_value or msg.text) in CANCEL_WORDS:
            self._clear_pending(user)
            return [OutgoingMessage(EDIT_CANCELLED_TEXT)]
        try:
            values = parse_answer(question, msg)
        except InvalidAnswer as err:
            return [ask(question, prefix=str(err))]
        apply_values(user, values)
        user.onboarding_step = ""
        user.save()
        return [OutgoingMessage("Updated ✅"), *self.profile(user, msg)]

    # --- delete my data ------------------------------------------------------

    def ask_delete(self, user: User, msg: IncomingMessage) -> list[OutgoingMessage]:
        user.onboarding_step = CONFIRM_DELETE
        user.save(update_fields=["onboarding_step"])
        return [
            OutgoingMessage(
                "This permanently deletes your profile and all meal reviews. Are you sure?",
                buttons=[DELETE_YES, DELETE_NO],
            )
        ]

    def confirm_delete(self, user: User, msg: IncomingMessage) -> list[OutgoingMessage]:
        answer = normalize(msg.button_value or msg.text)
        if answer in {DELETE_YES.value, "yes", "yes, delete everything", "delete"}:
            user.delete()  # cascades to identities, meals and reminder logs
            return [OutgoingMessage(DELETED_TEXT)]
        self._clear_pending(user)
        return [OutgoingMessage(DELETE_KEPT_TEXT)]

    def _clear_pending(self, user: User) -> None:
        user.onboarding_step = ""
        user.save(update_fields=["onboarding_step"])

