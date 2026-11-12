"""Management command: AI spend, calls and tokens for today, 7 and 30 days."""

from __future__ import annotations

from datetime import timedelta

from django.core.management.base import BaseCommand
from django.db.models import Count, Q, Sum

from apps.core.models import UsageEvent
from apps.core.usage import day_window, platform_ai_totals


class Command(BaseCommand):
    help = "Report AI model cost, calls and tokens (today / 7 days / 30 days) and the top users."

    def add_arguments(self, parser):
        parser.add_argument("--top", type=int, default=10, help="How many users to list (default 10).")

    def handle(self, *args, **options):
        top_n = max(1, options["top"])
        today_start, _ = day_window()
        windows = (
            ("Today", today_start),
            ("Last 7 days", today_start - timedelta(days=6)),
            ("Last 30 days", today_start - timedelta(days=29)),
        )

        self.stdout.write(self.style.MIGRATE_HEADING("AI usage report"))
        self.stdout.write(f"{'Window':<14}{'Cost (USD)':>14}{'Calls':>10}{'Tokens in':>14}{'Tokens out':>14}")
        for label, since in windows:
            totals = platform_ai_totals(since)
            self.stdout.write(
                f"{label:<14}{'$' + format(totals['cost_usd'], '.4f'):>14}{totals['calls']:>10}"
                f"{totals['tokens_in']:>14}{totals['tokens_out']:>14}"
            )

        since_30 = windows[-1][1]
        rows = (
            UsageEvent.objects.filter(created_at__gte=since_30)
            .values("user__username")
            .annotate(
                cost=Sum("cost_usd"),
                calls=Count("id", filter=~Q(ai_model="")),
                tokens=Sum("tokens_in") + Sum("tokens_out"),
            )
            .filter(calls__gt=0)
            .order_by("-cost", "user__username")[:top_n]
        )
        self.stdout.write("")
        self.stdout.write(self.style.MIGRATE_HEADING(f"Top {top_n} users (last 30 days)"))
        if not rows:
            self.stdout.write("  No AI usage recorded.")
            return
        for rank, row in enumerate(rows, start=1):
            self.stdout.write(
                f"{rank:>3}. {row['user__username']:<24}${row['cost']:.4f}"
                f"  {row['calls']} calls  {row['tokens'] or 0} tokens"
            )
