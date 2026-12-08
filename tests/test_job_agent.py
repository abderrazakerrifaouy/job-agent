import unittest
from unittest.mock import Mock

from src.limits import RequestBudget
from src.offers import validate_offer


class OfferValidationTests(unittest.TestCase):
    def test_missing_email_with_application_link_is_valid(self):
        result = validate_offer({
            "url": "https://example.test/jobs/1",
            "application_url": "https://example.test/apply/1",
            "snippet": "Développeur Python - Postuler via le formulaire officiel de l'entreprise.",
        })
        self.assertEqual(result["status"], "valid")

    def test_invalid_url_and_duplicate_are_reported(self):
        invalid = validate_offer({"url": "not-a-url", "snippet": "Postuler développeur"})
        duplicate = validate_offer({
            "url": "https://example.test/jobs/1",
            "snippet": "Postuler développeur Python avec description complète.",
        }, seen_urls=["https://example.test/jobs/1"])
        self.assertEqual(invalid["status"], "invalid")
        self.assertEqual(duplicate["status"], "duplicate")

    def test_expired_offer_is_excluded(self):
        result = validate_offer({
            "url": "https://example.test/jobs/2",
            "snippet": "Offre expirée. Postuler par formulaire pour ce poste.",
        })
        self.assertEqual(result["status"], "expired")


class RequestBudgetTests(unittest.TestCase):
    def test_budget_stops_requests(self):
        session = Mock()
        response = Mock(status_code=200)
        session.request.return_value = response
        budget = RequestBudget(maximum=1, delay=0, retries=0, session=session)
        self.assertIs(response, budget.request("GET", "https://example.test"))
        self.assertIsNone(budget.request("GET", "https://example.test/second"))
        self.assertEqual(budget.used, 1)


if __name__ == "__main__":
    unittest.main()
