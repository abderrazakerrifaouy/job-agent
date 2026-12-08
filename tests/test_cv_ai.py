import json
import os
import unittest
from unittest.mock import MagicMock, Mock, patch

from google.genai import errors

import cv_ai


class CVAITests(unittest.TestCase):
    def test_503_switches_model_and_validates_content(self):
        output = dict(headline="Développeur IA junior", summary="Projet Python appliqué aux images.",
                      skill_indices=[0], projects=[{"index": 0, "bullets": ["Analyse des images avec OpenCV."]}],
                      letter=["Je propose ma candidature.", "J’ai travaillé sur un projet de vision."],
                      email="Veuillez trouver mon dossier en pièce jointe.")
        client = MagicMock()
        unavailable = errors.ServerError(503, {"error": {"message": "Unavailable"}})
        generate = client.__enter__.return_value.models.generate_content
        generate.side_effect = [unavailable, unavailable, Mock(text=json.dumps(output))]
        profile = {"projects": [{"name": "Vision", "stack": ["Python"]}], "phone": "PRIVATE-PHONE"}
        with patch.dict(os.environ, {"GEMINI_API_KEY": "test", "GEMINI_MODEL": "primary", "GEMINI_FALLBACK_MODEL": "backup"}), \
             patch("cv_ai.genai.Client", return_value=client), patch("cv_ai.time.sleep"):
            content, model = cv_ai.generate(profile, {"title": "Stage IA"}, ["Python"])
        self.assertEqual(model, "backup")
        self.assertEqual([call.kwargs["model"] for call in generate.call_args_list], ["primary", "primary", "backup"])
        self.assertEqual(content["skills"], ["Python"])
        self.assertNotIn("PRIVATE-PHONE", generate.call_args.kwargs["contents"])

    def test_rejects_nonexistent_profile_skills(self):
        content = cv_ai.CVContent(headline="Développeur", summary="Profil.", skill_indices=[99], projects=[],
                                  letter=["A", "B"], email="Message")
        with self.assertRaisesRegex(ValueError, "Compétence hors profil"):
            cv_ai._normalize(content, ["Python"], [])
