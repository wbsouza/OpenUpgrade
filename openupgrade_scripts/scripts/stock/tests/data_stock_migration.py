# Copyright 2026 Gladistone Souza
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
env = locals().get("env")
warehouse = env["stock.warehouse"].search([], limit=1)
product = env["product.product"].create({"name": "OU20 moved", "type": "consu"})
move = env["stock.move"].create(
    {
        "product_id": product.id,
        "product_uom": env.ref("uom.product_uom_dozen").id,
        "product_uom_qty": 2,
        "location_id": env.ref("stock.stock_location_suppliers").id,
        "location_dest_id": warehouse.lot_stock_id.id,
        "origin": "OU20 dozen",
    }
)
move._action_confirm()
move.quantity = 2
assert move.move_line_ids.product_uom_id == env.ref("uom.product_uom_dozen")
env.cr.commit()
