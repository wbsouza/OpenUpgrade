# Copyright 2026 Gladistone Souza
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
from odoo.tests import TransactionCase

from odoo.addons.openupgrade_framework import openupgrade_test


@openupgrade_test
class TestAccountMigration(TransactionCase):
    def test_review_state_from_checked(self):
        moves = self.env["account.move"].search([("ref", "like", "OU20 review %")])
        self.assertEqual(
            dict(moves.mapped(lambda m: (m.ref, (m.state, m.review_state)))),
            {
                "OU20 review posted checked": ("posted", "reviewed"),
                "OU20 review posted unchecked": ("posted", "todo"),
                "OU20 review draft checked": ("draft", "no_review"),
                "OU20 review cancel checked": ("cancel", "no_review"),
            },
        )
