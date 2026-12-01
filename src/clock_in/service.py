"""Orchestration service for running status providers and assembling a DailyReport."""

import logging
import time
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

from clock_in.config import AppConfig
from clock_in.models import (
    DailyReport,
    ProviderResult,
    ProviderStatus,
    SourceName,
    StatusItem,
    UpdateCategory,
)
from clock_in.providers import (
    ConfigurationError,
    ProviderError,
    StatusProvider,
    build_providers,
)
from clock_in.providers.demo import build_demo_results

logger = logging.getLogger(__name__)

VALID_SOURCES: tuple[str, ...] = tuple(source.value for source in SourceName)


class ClockInService:
    """Coordinates status providers and produces a deduplicated DailyReport."""

    def __init__(
        self,
        config: AppConfig,
        *,
        providers: Sequence[StatusProvider] | None = None,
    ) -> None:
        self._config = config
        self._providers = list(providers) if providers is not None else build_providers(config)

    def collect_report(
        self,
        *,
        since: datetime,
        since_reason: str,
        now: datetime | None = None,
        selected_sources: set[str] | None = None,
        demo: bool = False,
    ) -> DailyReport:
        """Query all selected providers and aggregate results."""
        generated_at = (now or datetime.now(UTC)).astimezone(UTC)

        if demo:
            results = build_demo_results(now=generated_at, selected_sources=selected_sources)
        else:
            results = self._run_live_providers(since, selected_sources=selected_sources)

        deduplicated = _deduplicate_results(results)
        return DailyReport(
            generated_at=generated_at,
            since=since.astimezone(UTC),
            since_reason=since_reason,
            demo_mode=demo,
            results=deduplicated,
        )

    def _run_live_providers(
        self,
        since: datetime,
        *,
        selected_sources: set[str] | None,
    ) -> list[ProviderResult]:
        filtered = [
            provider
            for provider in self._providers
            if selected_sources is None or provider.name in selected_sources
        ]

        results_by_name: dict[str, ProviderResult] = {}
        active: list[StatusProvider] = []

        for provider in filtered:
            if not provider.is_enabled():
                results_by_name[provider.name] = ProviderResult(
                    provider=provider.name,
                    status=ProviderStatus.SKIPPED,
                    message="disabled in config",
                )
            elif not provider.is_configured():
                results_by_name[provider.name] = ProviderResult(
                    provider=provider.name,
                    status=ProviderStatus.SKIPPED,
                    message=provider.configuration_hint(),
                )
            else:
                active.append(provider)

        if active:
            with ThreadPoolExecutor(max_workers=len(active)) as pool:
                futures = {
                    pool.submit(self._execute_provider, provider, since): provider.name
                    for provider in active
                }
                for future, name in futures.items():
                    results_by_name[name] = future.result()

        return [results_by_name[provider.name] for provider in filtered]

    def _execute_provider(self, provider: StatusProvider, since: datetime) -> ProviderResult:
        started = time.monotonic()
        try:
            items = provider.fetch_updates(since)
            elapsed_ms = int((time.monotonic() - started) * 1000)
            return ProviderResult(
                provider=provider.name,
                status=ProviderStatus.OK,
                items=items,
                elapsed_ms=elapsed_ms,
            )
        except ConfigurationError as exc:
            elapsed_ms = int((time.monotonic() - started) * 1000)
            return ProviderResult(
                provider=provider.name,
                status=ProviderStatus.SKIPPED,
                message=str(exc),
                elapsed_ms=elapsed_ms,
            )
        except ProviderError as exc:
            elapsed_ms = int((time.monotonic() - started) * 1000)
            return ProviderResult(
                provider=provider.name,
                status=ProviderStatus.ERROR,
                message=str(exc),
                elapsed_ms=elapsed_ms,
            )
        except Exception as exc:  # pragma: no cover - defensive guard
            elapsed_ms = int((time.monotonic() - started) * 1000)
            logger.exception("Unexpected error in provider %s", provider.name)
            return ProviderResult(
                provider=provider.name,
                status=ProviderStatus.ERROR,
                message=f"Unexpected error: {exc}",
                elapsed_ms=elapsed_ms,
            )


def _deduplicate_results(results: list[ProviderResult]) -> list[ProviderResult]:
    """Remove duplicate items across providers (e.g. GitHub mention via API + Outlook).

    Direct sources take precedence over `via=outlook` duplicates when sharing the
    same `(category, external_id)`.
    """
    seen_keys: set[tuple[UpdateCategory, str]] = set()

    # Sort direct providers before Outlook so direct API items win deduplication.
    ordered_indices = sorted(
        range(len(results)),
        key=lambda idx: 1 if results[idx].provider == SourceName.OUTLOOK.value else 0,
    )

    filtered_items_by_index: dict[int, list[StatusItem]] = {}
    for idx in ordered_indices:
        kept: list[StatusItem] = []
        for item in results[idx].items:
            if item.external_id:
                dedup_key = (item.category, item.external_id)
                if dedup_key in seen_keys:
                    continue
                seen_keys.add(dedup_key)
            kept.append(item)
        filtered_items_by_index[idx] = kept

    return [
        ProviderResult(
            provider=result.provider,
            status=result.status,
            items=filtered_items_by_index[idx],
            message=result.message,
            elapsed_ms=result.elapsed_ms,
        )
        for idx, result in enumerate(results)
    ]
