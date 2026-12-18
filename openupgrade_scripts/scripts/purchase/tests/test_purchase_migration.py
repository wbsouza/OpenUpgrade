# Copyright 2026 Gladistone Souza
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
from odoo.tests import TransactionCase

from odoo.addons.openupgrade_framework import openupgrade_test


@openupgrade_test
class TestPurchaseMigration(TransactionCase):
    def test_line_keeps_its_unit(self):
        order = self.env["purchase.order"].search([("partner_ref", "=", "OU20 dozen")])
        line = order.order_line
        self.assertEqual(line.uom_id, self.env.ref("uom.product_uom_dozen"))
        self.assertEqual((line.product_qty, line.price_unit), (2, 120))
        self.assertEqual(line.product_uom_qty, 24)
