# Copyright 2026 Gladistone Souza
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
env = locals().get("env")
product = env["product.product"].create({"name": "OU20 purchased"})
env["purchase.order"].create(
    {
        "partner_id": env["res.partner"].create({"name": "OU20 vendor of dozens"}).id,
        "partner_ref": "OU20 dozen",
        "order_line": [
            (
                0,
                0,
                {
                    "product_id": product.id,
                    "product_qty": 2,
                    "product_uom_id": env.ref("uom.product_uom_dozen").id,
                    "price_unit": 120,
                },
            )
        ],
    }
)
env.cr.commit()
