"""Serializers for the REST API."""

from __future__ import annotations

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from apps.courses.access import can_read

from apps.ai_engine.models import GeneratedArtifact, Note
from apps.chat.models import ChatSession, Citation, Message, MessageFeedback
from apps.courses.models import Course
from apps.documents.models import Chunk, Document, DocumentPage
from apps.quizzes.models import Flashcard, FlashcardDeck, Question, Quiz, QuizAttempt

User = get_user_model()


# --------------------------------------------------------------------------
# Users
# --------------------------------------------------------------------------
class UserSerializer(serializers.ModelSerializer):
    display_name = serializers.CharField(read_only=True)
    course_count = serializers.SerializerMethodField()
    avatar = serializers.SerializerMethodField()
    timezone = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = (
            "id",
            "username",
            "email",
            "full_name",
            "display_name",
            "role",
            "institution",
            "preferred_language",
            "streak_days",
            "course_count",
            "date_joined",
            "avatar",
            "is_staff",
            "is_superuser",
            "timezone",
            "show_on_leaderboards",
        )
        read_only_fields = ("id", "role", "streak_days", "date_joined", "is_staff", "is_superuser", "timezone")

    def get_avatar(self, obj) -> str | None:
        """The picture's URL: an authenticated view, since uploads are private.

        The ``v`` parameter changes with every new picture, so browsers do not
        keep showing a cached old one.
        """
        if not obj.avatar:
            return None
        import hashlib

        version = hashlib.sha1(obj.avatar.name.encode("utf-8"), usedforsecurity=False).hexdigest()[:10]
        return f"/api/auth/avatar/{obj.pk}/?v={version}"

    def get_timezone(self, obj) -> str:
        """The zone dates and quotas use (set via notification preferences)."""
        from apps.core.timezones import user_timezone

        return user_timezone(obj).key

    def get_course_count(self, obj) -> int:
        """How many courses the user owns.

        The list endpoints annotate ``course_count`` on the queryset; fall
        back to a query (cached on the instance) only when it is absent.
        """
        annotated = getattr(obj, "course_count", None)
        if annotated is not None and not callable(annotated):
            return int(annotated)
        cached = getattr(obj, "_course_count_cache", None)
        if cached is not None:
            return int(cached)
        count = obj.courses.count()
        try:
            obj._course_count_cache = count
        except Exception:  # noqa: BLE001
            pass
        return count


class RegistrationSerializer(serializers.ModelSerializer):
    password = serializers.CharField(write_only=True, validators=[validate_password])
    password_confirm = serializers.CharField(write_only=True)

    class Meta:
        model = User
        fields = (
            "id",
            "username",
            "email",
            "full_name",
            "password",
            "password_confirm",
            "institution",
            "preferred_language",
        )
        read_only_fields = ("id",)

    def validate(self, attrs):
        if attrs.get("password") != attrs.get("password_confirm"):
            raise serializers.ValidationError(
                {"password_confirm": "The two password fields do not match."}
            )
        return attrs

    def validate_username(self, value):
        if User.objects.filter(username__iexact=value).exists():
            raise serializers.ValidationError("A user with that username already exists.")
        return value

    def validate_email(self, value):
        if User.objects.filter(email__iexact=value).exists():
            raise serializers.ValidationError("A user with that email already exists.")
        return value

    def create(self, validated_data):
        validated_data.pop("password_confirm", None)
        password = validated_data.pop("password")
        user = User(**validated_data)
        user.set_password(password)
        user.save()
        return user


#: Profile pictures are stored at most this many pixels wide and high.
AVATAR_SIZE = 256


class ProfileUpdateSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ("full_name", "email", "institution", "preferred_language", "avatar", "show_on_leaderboards")

    def validate_avatar(self, value):
        """Store a small copy: a phone photo is several megabytes and the
        picture is shown at 40 px on every page."""
        if not value:
            return value
        import io
        import uuid

        from django.core.files.uploadedfile import SimpleUploadedFile
        from PIL import Image, ImageOps, UnidentifiedImageError

        try:
            image = Image.open(value)
            image = ImageOps.exif_transpose(image)
            image.thumbnail((AVATAR_SIZE, AVATAR_SIZE))
        except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
            raise serializers.ValidationError("Upload a JPEG, PNG or WebP picture.") from exc
        buffer = io.BytesIO()
        if image.mode in ("RGBA", "LA", "P"):
            image.convert("RGBA").save(buffer, format="PNG", optimize=True)
            extension, content_type = "png", "image/png"
        else:
            image.convert("RGB").save(buffer, format="JPEG", quality=88, optimize=True)
            extension, content_type = "jpg", "image/jpeg"
        return SimpleUploadedFile(f"{uuid.uuid4().hex[:12]}.{extension}", buffer.getvalue(), content_type=content_type)

    def update(self, instance, validated_data):
        old = instance.avatar.name if instance.avatar else ""
        listed = instance.show_on_leaderboards
        instance = super().update(instance, validated_data)
        if old and "avatar" in validated_data and (not instance.avatar or instance.avatar.name != old):
            instance.avatar.storage.delete(old)  # the replaced picture
        if instance.show_on_leaderboards != listed:
            # Hiding (or showing) yourself takes effect on every cached board at once.
            from apps.quizzes.leaderboard import invalidate

            invalidate()
        return instance


class ChangePasswordSerializer(serializers.Serializer):
    current_password = serializers.CharField(write_only=True)
    new_password = serializers.CharField(write_only=True, validators=[validate_password])

    def validate_current_password(self, value):
        user = self.context["request"].user
        if not user.check_password(value):
            raise serializers.ValidationError("Your current password is incorrect.")
        return value

    def save(self, **kwargs):
        user = self.context["request"].user
        user.set_password(self.validated_data["new_password"])
        user.save(update_fields=["password"])
        return user


# --------------------------------------------------------------------------
# Courses
# --------------------------------------------------------------------------
class CourseSerializer(serializers.ModelSerializer):
    document_count = serializers.IntegerField(read_only=True)
    quiz_count = serializers.IntegerField(read_only=True)
    display_name = serializers.CharField(read_only=True)
    # Class mode (apps/courses/access.py): the requester's role, whose course it is, how many joined;
    # the join code only for the owner.
    role = serializers.SerializerMethodField()
    owner_name = serializers.SerializerMethodField()
    member_count = serializers.SerializerMethodField()
    join_code = serializers.SerializerMethodField()

    class Meta:
        model = Course
        fields = (
            "id",
            "code",
            "title",
            "description",
            "semester",
            "instructor",
            "color",
            "is_archived",
            "document_count",
            "quiz_count",
            "display_name",
            "role",
            "owner_name",
            "member_count",
            "join_code",
            "created_at",
            "updated_at",
        )
        read_only_fields = ("id", "created_at", "updated_at")

    def _user(self):
        request = self.context.get("request")
        return getattr(request, "user", None)

    def get_role(self, obj):
        user = self._user()
        return "owner" if user is not None and obj.owner_id == user.pk else "member"

    def get_owner_name(self, obj):
        owner = obj.owner
        return (getattr(owner, "full_name", "") or owner.username) if owner else ""

    def get_member_count(self, obj):
        count = getattr(obj, "member_total", None)
        return count if count is not None else obj.memberships.count()

    def get_join_code(self, obj):
        return obj.join_code if self.get_role(obj) == "owner" else None

    def validate_code(self, value):
        request = self.context.get("request")
        queryset = Course.objects.filter(owner=request.user, code__iexact=value)
        if self.instance:
            queryset = queryset.exclude(pk=self.instance.pk)
        if queryset.exists():
            raise serializers.ValidationError(
                "You already have a course with this code."
            )
        return value.strip().upper()


# --------------------------------------------------------------------------
# Documents
# --------------------------------------------------------------------------
class DocumentSerializer(serializers.ModelSerializer):
    status_display = serializers.CharField(source="get_status_display", read_only=True)
    file_type_display = serializers.CharField(source="get_file_type_display", read_only=True)
    course_code = serializers.CharField(source="course.code", read_only=True)
    size_kb = serializers.SerializerMethodField()
    #: False for a shared course's material (class mode): read it, never delete it.
    is_mine = serializers.SerializerMethodField()

    class Meta:
        model = Document
        fields = (
            "id",
            "course",
            "course_code",
            "is_mine",
            "title",
            "original_filename",
            "file_type",
            "file_type_display",
            "file_size",
            "size_kb",
            "status",
            "status_display",
            "status_message",
            "progress",
            "page_count",
            "chunk_count",
            "word_count",
            "embedded",
            "summary",
            "key_terms",
            "metadata",
            "processed_at",
            "created_at",
            "updated_at",
        )
        read_only_fields = (
            "id",
            "status",
            "status_display",
            "status_message",
            "progress",
            "page_count",
            "chunk_count",
            "word_count",
            "embedded",
            "processed_at",
            "file_size",
            "created_at",
            "updated_at",
        )

    def get_is_mine(self, obj):
        request = self.context.get("request")
        return bool(request is None or obj.owner_id == request.user.pk)

    def get_size_kb(self, obj) -> float:
        return round((obj.file_size or 0) / 1024, 1)

    def validate_course(self, value):
        request = self.context.get("request")
        if value.owner_id != request.user.id:
            raise serializers.ValidationError("That course does not exist.")  # same as a missing one: no existence leak
        return value


class DocumentUploadSerializer(serializers.Serializer):
    """Validates a multipart upload before the file is stored."""

    course = serializers.UUIDField()
    title = serializers.CharField(max_length=255, required=False, allow_blank=True)
    file = serializers.FileField()

    def validate_file(self, value):
        from apps.documents.validators import (
            UploadValidationError,
            validate_extension,
            validate_size,
        )

        name = getattr(value, "name", "") or ""
        try:
            validate_extension(name)
            validate_size(getattr(value, "size", 0))
        except UploadValidationError as exc:
            raise serializers.ValidationError(str(exc)) from exc
        return value

    def validate_course(self, value):
        request = self.context.get("request")
        from apps.courses.models import Course as CourseModel

        try:
            course = CourseModel.objects.get(pk=value)
        except (CourseModel.DoesNotExist, ValueError, TypeError) as exc:
            raise serializers.ValidationError("That course does not exist.") from exc
        if course.owner_id != request.user.id:
            raise serializers.ValidationError("That course does not exist.")  # same as a missing one: no existence leak
        return course


class ChunkSerializer(serializers.ModelSerializer):
    citation_label = serializers.CharField(read_only=True)
    document_title = serializers.CharField(source="document.title", read_only=True)

    class Meta:
        model = Chunk
        fields = (
            "id",
            "document",
            "document_title",
            "index",
            "text",
            "page_number",
            "citation_label",
            "char_start",
            "char_end",
            "token_estimate",
        )


class DocumentPageSerializer(serializers.ModelSerializer):
    class Meta:
        model = DocumentPage
        fields = ("id", "document", "page_number", "text", "char_count")


# --------------------------------------------------------------------------
# Chat
# --------------------------------------------------------------------------
class CitationSerializer(serializers.ModelSerializer):
    reference = serializers.CharField(read_only=True)

    class Meta:
        model = Citation
        fields = (
            "id",
            "document",
            "document_title",
            "page_number",
            "page_label",
            "snippet",
            "similarity",
            "order",
            "reference",
        )


class MessageSerializer(serializers.ModelSerializer):
    citations = CitationSerializer(many=True, read_only=True)
    feedback = serializers.SerializerMethodField()

    class Meta:
        model = Message
        fields = (
            "id",
            "session",
            "role",
            "content",
            "answer_status",
            "answer_style",
            "language",
            "top_similarity",
            "latency_ms",
            "web_results",
            "metadata",
            "citations",
            "feedback",
            "model_used",
            "prompt_tokens",
            "response_tokens",
            "created_at",
        )

    def get_feedback(self, obj) -> dict | None:
        feedback = getattr(obj, "feedback", None)
        if feedback is None:
            return None
        return {"rating": feedback.rating, "comment": feedback.comment}


class ChatSessionSerializer(serializers.ModelSerializer):
    message_count = serializers.SerializerMethodField()
    course_code = serializers.CharField(source="course.code", read_only=True)
    # Read with the tutor: set only by POST /api/chats/reading/, which checks the document.
    document = serializers.PrimaryKeyRelatedField(read_only=True)
    document_title = serializers.CharField(source="document.title", read_only=True, default=None)

    class Meta:
        model = ChatSession
        fields = (
            "id",
            "course",
            "course_code",
            "document",
            "document_title",
            "title",
            "answer_style",
            "language",
            "strict_mode",
            "is_archived",
            "message_count",
            "created_at",
            "updated_at",
        )
        read_only_fields = ("id", "created_at", "updated_at")

    def get_message_count(self, obj) -> int:
        """The number of questions asked, without a query per session.

        The list endpoint annotates the count on the queryset; a session
        that was loaded on its own falls back to the model's own property.
        """
        annotated = getattr(obj, "questions_annotated", None)
        if annotated is not None:
            return annotated
        return obj.messages.filter(role=Message.Role.USER).count()

    def validate_course(self, value):
        request = self.context.get("request")
        if not can_read(request.user, value):  # own data in an own or joined course
            raise serializers.ValidationError("That course does not exist.")  # same as a missing one: no existence leak
        return value

    def create(self, validated_data):
        # A new chat answers in the user's language unless the client picked one.
        user = validated_data.get("user")
        if "language" not in validated_data and user is not None:
            validated_data["language"] = user.preferred_language or "en"
        return super().create(validated_data)


class ChatSessionDetailSerializer(ChatSessionSerializer):
    messages = MessageSerializer(many=True, read_only=True)

    class Meta(ChatSessionSerializer.Meta):
        fields = ChatSessionSerializer.Meta.fields + ("messages",)


class AskQuestionSerializer(serializers.Serializer):
    """Input for a tutor turn."""

    question = serializers.CharField(max_length=2000, trim_whitespace=True)
    course = serializers.UUIDField()
    session = serializers.UUIDField(required=False, allow_null=True)
    answer_style = serializers.ChoiceField(
        choices=["simple", "detailed", "exam", "hint"], default="simple"
    )
    # "auto": answer in the question's language (Bangla/Banglish -> Bangla).
    language = serializers.ChoiceField(choices=["en", "bn", "auto"], default="en")
    allow_web_search = serializers.BooleanField(default=False)
    # The "Search the web" button: answer this question from the web now.
    web_search = serializers.BooleanField(default=False)
    # Read with the tutor: the document and page open in the reader (apps/api/chat_reading.py
    # checks the document's access and the page's range).
    document = serializers.UUIDField(required=False, allow_null=True)
    page = serializers.IntegerField(required=False, allow_null=True, min_value=1)

    def validate_question(self, value):
        if not value.strip():
            raise serializers.ValidationError("Please enter a question.")
        return value.strip()

    def validate_course(self, value):
        request = self.context.get("request")
        from apps.courses.models import Course as CourseModel

        try:
            course = CourseModel.objects.get(pk=value)
        except (CourseModel.DoesNotExist, ValueError, TypeError) as exc:
            raise serializers.ValidationError("That course does not exist.") from exc
        if not can_read(request.user, course):  # own data in an own or joined course
            raise serializers.ValidationError("That course does not exist.")  # same as a missing one: no existence leak
        return course

    def validate_session(self, value):
        if value is None:
            return value
        request = self.context.get("request")
        try:
            session = ChatSession.objects.get(pk=value)
        except (ChatSession.DoesNotExist, ValueError, TypeError) as exc:
            raise serializers.ValidationError("That chat session does not exist.") from exc
        if session.user_id != request.user.id:
            raise serializers.ValidationError("You do not own this chat session.")
        return session


class MessageFeedbackSerializer(serializers.ModelSerializer):
    class Meta:
        model = MessageFeedback
        fields = ("id", "message", "rating", "comment", "created_at")
        read_only_fields = ("id", "message", "created_at")


# --------------------------------------------------------------------------
# Quizzes
# --------------------------------------------------------------------------
class QuestionSerializer(serializers.ModelSerializer):
    source_citation = serializers.CharField(read_only=True)

    class Meta:
        model = Question
        fields = (
            "id",
            "question_type",
            "text",
            "options",
            "correct_index",
            "explanation",
            "topic",
            "source_document",
            "source_page",
            "source_citation",
            "points",
            "order",
        )


class QuizSerializer(serializers.ModelSerializer):
    question_count = serializers.SerializerMethodField()
    total_points = serializers.SerializerMethodField()
    course_code = serializers.CharField(source="course.code", read_only=True)
    best_score = serializers.SerializerMethodField()

    class Meta:
        model = Quiz
        fields = (
            "id",
            "course",
            "course_code",
            "title",
            "description",
            "difficulty",
            "source",
            "time_limit_seconds",
            "topic_tags",
            "is_published",
            "question_count",
            "total_points",
            "best_score",
            "generation_settings",
            "created_at",
        )
        read_only_fields = ("id", "created_at", "generation_settings")

    def get_question_count(self, obj) -> int:
        """The number of questions, without a query per quiz.

        The list endpoint annotates the count on the queryset; a quiz that
        was loaded on its own falls back to the model's own property.
        """
        annotated = getattr(obj, "questions_annotated", None)
        if annotated is not None:
            return annotated
        return obj.questions.count()

    def get_total_points(self, obj) -> float:
        """The sum of the question points, without a query per quiz."""
        annotated = getattr(obj, "points_annotated", None)
        if annotated is not None:
            return float(annotated)
        return float(sum(question.points for question in obj.questions.all()))

    def get_best_score(self, obj) -> float | None:
        """The user's best percentage on this quiz, without a query per quiz."""
        annotated = getattr(obj, "best_percentage_annotated", None)
        if annotated is not None:
            return annotated
        request = self.context.get("request")
        if not request:
            return None
        attempt = (
            QuizAttempt.objects.filter(quiz=obj, user=request.user)
            .order_by("-percentage")
            .first()
        )
        return attempt.percentage if attempt else None

    def validate_course(self, value):
        """Only an own course, or a shared course the user joined (their own quiz in it)."""
        if value is None:
            raise serializers.ValidationError("This field is required.")
        request = self.context.get("request")
        if request is not None and not can_read(request.user, value):
            raise serializers.ValidationError("That course does not exist.")  # same as a missing one: no existence leak
        return value


class QuizDetailSerializer(QuizSerializer):
    questions = QuestionSerializer(many=True, read_only=True)

    class Meta(QuizSerializer.Meta):
        fields = QuizSerializer.Meta.fields + ("questions",)


class QuestionTakeSerializer(QuestionSerializer):
    """Question payload shown while a quiz is being taken.

    The answer key (``correct_index``, ``explanation`` and the derived
    ``correct_answer``) is deliberately omitted so a student cannot read
    the answers out of the page source before submitting.
    """

    class Meta(QuestionSerializer.Meta):
        fields = tuple(
            field
            for field in QuestionSerializer.Meta.fields
            if field not in {"correct_index", "explanation", "correct_answer"}
        )


class QuizTakeSerializer(QuizSerializer):
    """Quiz payload used at take time: questions without answer keys."""

    questions = QuestionTakeSerializer(many=True, read_only=True)

    class Meta(QuizSerializer.Meta):
        fields = QuizSerializer.Meta.fields + ("questions",)


# Backwards/alternative names kept as aliases so callers and tests that use
# any of the common spellings reach the same take-time serializer.
QuizTakeDetailSerializer = QuizTakeSerializer
TakeQuestionSerializer = QuestionTakeSerializer
TakeQuizSerializer = QuizTakeSerializer
QuestionTakeDetailSerializer = QuestionTakeSerializer


class QuizAttemptSerializer(serializers.ModelSerializer):
    quiz_title = serializers.CharField(source="quiz.title", read_only=True)

    class Meta:
        model = QuizAttempt
        fields = (
            "id",
            "quiz",
            "quiz_title",
            "answers",
            "score",
            "total_points",
            "correct_count",
            "question_count",
            "percentage",
            "time_taken_seconds",
            "incorrect_topics",
            "completed_at",
        )
        read_only_fields = ("id", "completed_at")


class QuizSubmissionSerializer(serializers.Serializer):
    """Input for submitting a quiz attempt.

    The answers are a mapping of question id to the chosen option index, which
    is a nested structure, so the request must be sent as JSON.  A
    form-encoded request arrives with an empty mapping and is rejected with a
    message that says so.
    """

    answers = serializers.DictField(
        child=serializers.IntegerField(min_value=0), allow_empty=True
    )
    time_taken_seconds = serializers.IntegerField(min_value=0, required=False, default=0)

    def validate_answers(self, value):
        if not value:
            raise serializers.ValidationError(
                "No answers were received. Submit the quiz as JSON with an "
                "'answers' object mapping each question id to the option index."
            )
        if len(value) > 200:
            raise serializers.ValidationError(
                "Too many answers submitted."
            )
        return value


# --------------------------------------------------------------------------
# Flashcards
# --------------------------------------------------------------------------
class FlashcardSerializer(serializers.ModelSerializer):
    source_citation = serializers.CharField(read_only=True)
    is_due = serializers.BooleanField(read_only=True)

    class Meta:
        model = Flashcard
        fields = (
            "id",
            "deck",
            "front",
            "back",
            "topic",
            "source_document",
            "source_page",
            "source_citation",
            "repetitions",
            "interval_days",
            "ease_factor",
            "lapses",
            "next_review_at",
            "is_due",
        )


class FlashcardDeckSerializer(serializers.ModelSerializer):
    card_count = serializers.SerializerMethodField()
    due_count = serializers.SerializerMethodField()
    course_code = serializers.CharField(source="course.code", read_only=True)

    class Meta:
        model = FlashcardDeck
        fields = (
            "id",
            "course",
            "course_code",
            "title",
            "description",
            "card_count",
            "due_count",
            "created_at",
        )
        read_only_fields = ("id", "created_at")

    def get_card_count(self, obj) -> int:
        # The viewset annotates ``total_cards``; the model property is the
        # fallback for other callers.
        annotated = getattr(obj, "total_cards", None)
        if annotated is not None:
            return annotated
        return obj.cards.count()

    def get_due_count(self, obj) -> int:
        from django.utils import timezone

        annotated = getattr(obj, "cards_due", None)
        if annotated is not None:
            return annotated
        return obj.cards.filter(next_review_at__lte=timezone.now()).count()


class FlashcardReviewSerializer(serializers.Serializer):
    """Input for recording one flashcard review."""

    card = serializers.UUIDField()
    was_correct = serializers.BooleanField(required=False)
    rating = serializers.ChoiceField(
        choices=["again", "hard", "good", "easy"], required=False
    )
    quality = serializers.IntegerField(min_value=0, max_value=5, required=False)
    q = serializers.IntegerField(min_value=0, max_value=5, required=False)


# --------------------------------------------------------------------------
# Generated artifacts and notes
# --------------------------------------------------------------------------
class GeneratedArtifactSerializer(serializers.ModelSerializer):
    kind_display = serializers.CharField(source="get_kind_display", read_only=True)
    course_code = serializers.CharField(source="course.code", read_only=True)

    class Meta:
        model = GeneratedArtifact
        fields = (
            "id",
            "course",
            "course_code",
            "kind",
            "kind_display",
            "detail_level",
            "title",
            "payload",
            "text",
            "language",
            "model_used",
            "created_at",
        )
        read_only_fields = ("id", "created_at")


class NoteSerializer(serializers.ModelSerializer):
    class Meta:
        model = Note
        fields = (
            "id",
            "course",
            "title",
            "body",
            "kind",
            "source_message",
            "source_artifact",
            "tags",
            "created_at",
            "updated_at",
        )
        read_only_fields = ("id", "created_at", "updated_at")

    def validate_course(self, value):
        request = self.context.get("request")
        if not can_read(request.user, value):  # own data in an own or joined course
            raise serializers.ValidationError("That course does not exist.")  # same as a missing one: no existence leak
        return value

    def validate_source_message(self, value):
        """A note may only point at a message in the user's own session."""
        if value is None:
            return value
        request = self.context.get("request")
        if request is None:
            return value
        if value.session.user_id != request.user.id:
            raise serializers.ValidationError("That message does not exist.")
        return value

    def validate_source_artifact(self, value):
        """A note may only point at an artefact the user owns."""
        if value is None:
            return value
        request = self.context.get("request")
        if request is None:
            return value
        if value.user_id != request.user.id:
            raise serializers.ValidationError("That item does not exist.")
        return value


# --------------------------------------------------------------------------
# Generation requests
# --------------------------------------------------------------------------
class GenerateRequestSerializer(serializers.Serializer):
    """Base input shared by the generation endpoints."""

    course = serializers.UUIDField()
    document_ids = serializers.ListField(
        child=serializers.UUIDField(), required=False, allow_empty=True
    )
    language = serializers.ChoiceField(choices=["en", "bn"], default="en")

    def validate_course(self, value):
        request = self.context.get("request")
        from apps.courses.models import Course as CourseModel

        try:
            course = CourseModel.objects.get(pk=value)
        except (CourseModel.DoesNotExist, ValueError, TypeError) as exc:
            raise serializers.ValidationError("That course does not exist.") from exc
        if not can_read(request.user, course):  # own data in an own or joined course
            raise serializers.ValidationError("That course does not exist.")  # same as a missing one: no existence leak
        return course

    def validate(self, attrs):
        """Restrict the requested documents to the user's own course.

        An id belonging to another user or another course is dropped rather
        than rejected, so the response never reveals that it exists.
        """
        request = self.context.get("request")
        document_ids = attrs.get("document_ids") or []
        if not document_ids:
            attrs["document_ids"] = []
            return attrs

        course = attrs.get("course")
        # The course's documents: validate_course already allowed only an own or a joined course,
        # and a joined course's material is its owner's (class mode).
        allowed = set(
            str(pk)
            for pk in Document.objects.filter(course_id=course.id).values_list("id", flat=True)
        )
        attrs["document_ids"] = [
            doc_id for doc_id in document_ids if str(doc_id) in allowed
        ]
        return attrs


class SummaryRequestSerializer(GenerateRequestSerializer):
    detail = serializers.ChoiceField(choices=["simple", "detailed"], default="simple")


class QuizRequestSerializer(GenerateRequestSerializer):
    count = serializers.IntegerField(min_value=1, max_value=30, default=10)
    difficulty = serializers.ChoiceField(
        choices=["easy", "medium", "hard"], default="medium"
    )
    topic_hint = serializers.CharField(max_length=200, required=False, allow_blank=True)


class FlashcardRequestSerializer(GenerateRequestSerializer):
    count = serializers.IntegerField(min_value=1, max_value=50, default=15)


class VivaRequestSerializer(GenerateRequestSerializer):
    count = serializers.IntegerField(min_value=1, max_value=30, default=10)


class AnswerEvaluationRequestSerializer(GenerateRequestSerializer):
    question = serializers.CharField(max_length=1000, required=False, allow_blank=True)
    student_answer = serializers.CharField(max_length=20000)
    document_ids = serializers.ListField(
        child=serializers.UUIDField(), required=False, allow_empty=True
    )

    def validate_student_answer(self, value):
        if not value.strip():
            raise serializers.ValidationError("Please write an answer to evaluate.")
        if len(value.strip()) < 20:
            raise serializers.ValidationError(
                "Please write a more complete answer so it can be evaluated fairly."
            )
        return value.strip()


class WebSearchRequestSerializer(serializers.Serializer):
    """Input for the optional web-search fallback."""

    question = serializers.CharField(max_length=2000)
    course = serializers.UUIDField()

    def validate_course(self, value):
        request = self.context.get("request")
        from apps.courses.models import Course as CourseModel

        try:
            course = CourseModel.objects.get(pk=value)
        except (CourseModel.DoesNotExist, ValueError, TypeError) as exc:
            raise serializers.ValidationError("That course does not exist.") from exc
        if not can_read(request.user, course):  # own data in an own or joined course
            raise serializers.ValidationError("That course does not exist.")  # same as a missing one: no existence leak
        return course
