import logging
from typing import Any

from .sources.justjoinit import JustJoinIT
from .sources.nofluffjobs import NoFluffJobs
from .sources.theprotocolit import TheProtocolIT

logger = logging.getLogger(__name__)


class ScraperManager:
    def __init__(self):
        """
        Register all available scrapers here.
        Each scraper should be a subclass of BaseScraper and implement the required methods.
        """
        self._scrapers = {
            "justjoinit": JustJoinIT,
            "theprotocolit": TheProtocolIT,
            "nofluffjobs": NoFluffJobs,
        }

    def run_all(
        self, experience_levels: str = "junior,mid,senior", sources: list[str] | None = None
    ) -> list[dict[str, Any]]:
        """
        Runs the registered scrapers and aggregates their results.

        Args:
            experience_levels: Comma-separated experience levels to filter by
                (default: "junior,mid,senior"). Allowed values: trainee, junior, mid, senior.
            sources: Names of the scrapers to run (e.g. ["theprotocolit"]); None or an
                empty list runs all of them.

        Returns:
            List of all job offers collected from the selected scrapers.

        Raises:
            ValueError: If a source name is not registered.
        """
        unknown = set(sources or []) - set(self._scrapers)
        if unknown:
            raise ValueError(f"Nie znaleziono scrapera dla źródła: {', '.join(sorted(unknown))}")

        all_results = []

        for name, scraper_class in self._scrapers.items():
            if sources and name not in sources:
                continue
            logger.info(f"Starting scraper for: {name}")
            instance = scraper_class()
            data = instance.run(experience_levels=experience_levels)
            all_results.extend(data)

        return all_results

    def run_single(self, source_name: str, **kwargs) -> list[dict[str, Any]]:
        """
        Runs a single scraper based on the source name.

        Args:
            source_name: The key name of the scraper to run (e.g., "justjoinit")
            **kwargs: Additional arguments to pass to the scraper's run method

        Returns:
            List of job offers collected from the specified scraper.
        """
        scraper_class = self._scrapers.get(source_name)
        if not scraper_class:
            raise ValueError(f"Nie znaleziono scrapera dla źródła: {source_name}")

        return scraper_class().run(**kwargs)
