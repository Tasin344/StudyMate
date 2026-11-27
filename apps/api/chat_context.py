"""Follow-up turns: the chat's previous answer and the question that stands on its own.

"Explain it more simply", "and NADPH?", "আরও সহজ করে বলো" (apps/ai_engine/followup.py) are
rewritten with the previous turn into a question that is searched and answered as usual - and a
follow-up to a worked solution ("explain the second step again") goes back to the paper and that
solution (apps/api/chat_solve.py). The student sees what the tutor understood ("Understood as: ...").
"""

from __future__ import annotations

from dataclasses import dataclass, field

from apps.ai_engine.followup import is_follow_up, standalone_question
from apps.chat.models import Message


@dataclass
class FollowUp:
    question: str
    standalone: str
    method: str
    previous_question: str = ""
    previous_answer: str = ""
    previous_status: str = ""
    previous_meta: dict = field(default_factory=dict)

    @property
    def after_solution(self) -> bool:
        return self.previous_status == Message.AnswerStatus.SOLUTION

    @property
    def solved_document(self) -> str:
        return str((self.previous_meta.get("solve") or {}).get("document") or "")

    def query_info(self, language: str) -> dict:
        """The ``retrieval_query`` event/metadata: "Understood as: ..."."""
        return {"text": self.standalone, "language": language, "method": "follow_up"}

    def metadata(self) -> dict:
        return {"follow_up": {"standalone": self.standalone, "method": self.method}}


def previous_turn(session) -> tuple[Message | None, str]:
    """The chat's last real answer (small talk skipped) and the question it answered.

    The question is the standalone form when that answer was itself a follow-up, so "why is it
    important?" after "explain it more simply" still knows what "it" is.
    """
    answer = (session.messages.filter(role=Message.Role.ASSISTANT)
              .exclude(answer_status__in=[Message.AnswerStatus.CONVERSATION, Message.AnswerStatus.ERROR])
              .order_by("-created_at").first())
    if answer is None:
        return None, ""
    standalone = ((answer.metadata or {}).get("follow_up") or {}).get("standalone")
    if standalone:
        return answer, standalone
    asked = (session.messages.filter(role=Message.Role.USER, created_at__lte=answer.created_at)
             .order_by("-created_at").first())
    return answer, (asked.content if asked else "")


def resolve(session, question: str, *, client) -> FollowUp | None:
    """The follow-up this message is, or None (not a follow-up, or nothing to follow)."""
    if not is_follow_up(question):
        return None
    answer, previous_question = previous_turn(session)
    if answer is None or not previous_question:
        return None
    standalone, method = standalone_question(question, previous_question, answer.content or "", client=client)
    return FollowUp(question=question, standalone=standalone, method=method, previous_question=previous_question,
                    previous_answer=answer.content or "", previous_status=answer.answer_status or "",
                    previous_meta=answer.metadata or {})
