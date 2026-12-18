# Copyright 2026 Gladistone Souza
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
from odoo.tests import TransactionCase

from odoo.addons.openupgrade_framework import openupgrade_test


@openupgrade_test
class TestProductMigration(TransactionCase):
    def test_pricelist_gives_the_19_prices(self):
        template = self.env["product.template"].search(
            [("name", "=", "OU20 priced product")]
        )
        pricelist = self.env["product.pricelist"].search(
            [("name", "=", "OU20 pricelist")]
        )
        self.assertEqual(
            set(pricelist.item_ids.mapped("compute_price")), {"discount", "markup"}
        )
        self.assertAlmostEqual(
            pricelist._get_product_price(template.product_variant_id, 1), 90.0
        )
        self.assertAlmostEqual(
            pricelist._get_product_price(template.product_variant_id, 5), 83.0
        )

    def test_vendor_price_keeps_its_unit(self):
        seller = self.env["product.supplierinfo"].search(
            [("partner_id.name", "=", "OU20 vendor")]
        )
        self.assertEqual(seller.uom_id, self.env.ref("uom.product_uom_dozen"))

    def test_excluded_combination(self):
        template = self.env["product.template"].search(
            [("name", "=", "OU20 excluded combination")]
        )
        small = template.attribute_line_ids.product_template_value_ids.filtered(
            lambda v: v.name == "OU20 S"
        )
        self.assertEqual(small.excluded_value_ids.mapped("name"), ["OU20 red"])
