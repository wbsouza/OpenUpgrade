# Copyright 2026 Gladistone Souza
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
from odoo.tests import TransactionCase

from odoo.addons.openupgrade_framework import openupgrade_test


@openupgrade_test
class TestStockMigration(TransactionCase):
    def test_move_and_line_keep_their_unit(self):
        dozen = self.env.ref("uom.product_uom_dozen")
        move = self.env["stock.move"].search([("origin", "=", "OU20 dozen")])
        self.assertEqual(move.uom_id, dozen)
        self.assertEqual((move.product_uom_qty, move.product_qty), (2, 24))
        self.assertEqual(move.move_line_ids.uom_id, dozen)
        self.assertEqual(move.move_line_ids.quantity, 2)
