# Copyright 2026 Gladistone Souza
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
from openupgradelib import openupgrade

# computed from the product when empty: without the rename a line of 1 dozen became a
# line of 1 unit
_renamed_fields = [
    ("purchase.order.line", "purchase_order_line", "product_uom_id", "uom_id"),
]


@openupgrade.migrate()
def migrate(env, version):
    openupgrade.rename_fields(env, _renamed_fields)
