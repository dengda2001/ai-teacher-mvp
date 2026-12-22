import sqlite3
import unittest
from unittest.mock import patch

from app.bank_classify import _RULES, suggest_skills


class BankClassifyTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.executescript("""
            CREATE TABLE skill (chapter_id, anchor, id, title);
            CREATE TABLE candidate (id, chapter_id, stem, skill_id, answer, payload);
            INSERT INTO skill VALUES
                ('heat', 'latent-heat', 'latent', 'Latent heat'),
                ('heat', 'specific-heat', 'specific', 'Specific heat'),
                ('heat', 'heat-transfer', 'transfer', 'Heat transfer'),
                ('heat', 'review', 'worksheet', 'Review'),
                ('other', 'latent-heat', 'foreign', 'Latent heat');
        """)

    def suggest(self, stem):
        self.db.execute("DELETE FROM candidate")
        self.db.execute("""
            INSERT INTO candidate VALUES
                ('q', 'heat', ?, NULL, 'latent heat', 'conduction'),
                ('assigned', 'heat', 'latent heat', 'latent', NULL, NULL)
        """, (stem,))
        before = self.db.total_changes
        result = suggest_skills(self.db)
        self.assertEqual(before, self.db.total_changes)
        self.assertEqual(list(result), ['q'])
        return result['q']

    def test_answer_and_payload_are_ignored(self):
        for marker in ('[0]', 'Check answer', 'Show solution', 'Answer:', 'Solution:'):
            with self.subTest(marker=marker):
                self.assertEqual(self.suggest(f'Calculate Q. {marker} latent heat'), [])

    def test_collection_is_never_a_skill(self):
        with patch.dict(_RULES['heat'], {'review': 'worksheet'}):
            self.assertEqual(self.suggest('Worksheet'), [])

    def test_chapter_scope_and_missing_local_skill(self):
        self.assertEqual(self.suggest('Find LATENT HEAT')[0]['skill_id'], 'latent')
        self.db.execute("DELETE FROM skill WHERE id='latent'")
        self.assertEqual(self.suggest('Find latent heat'), [])

    def test_weak_evidence(self):
        for prompt in (None, '', 'Calculate the temperature.'):
            self.assertEqual(self.suggest(prompt), [])

    def test_ranked_suggestions_are_bounded(self):
        rows = self.suggest('Conduction, specific heat capacity and latent heat')
        self.assertEqual([row['skill_id'] for row in rows], ['transfer', 'specific'])
        self.assertGreater(rows[0]['score'], rows[1]['score'])
        self.assertIn('Conduction', rows[0]['reason'])
