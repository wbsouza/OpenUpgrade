# Copyright 2026 Gladistone Souza
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
env = locals().get("env")
template = env["product.template"].create(
    {"name": "OU20 priced product", "list_price": 100.0}
)
pricelist = env["product.pricelist"].create({"name": "OU20 pricelist"})
common = {
    "pricelist_id": pricelist.id,
    "applied_on": "1_product",
    "product_tmpl_id": template.id,
}
percentage, _formula = env["product.pricelist.item"].create(
    [
        dict(common, min_quantity=1, compute_price="percentage", percent_price=10.0),
        dict(
            common,
            min_quantity=5,
            compute_price="formula",
            price_discount=20.0,
            price_surcharge=3.0,
        ),
    ]
)
env["product.supplierinfo"].create(
    {
        "partner_id": env["res.partner"].create({"name": "OU20 vendor"}).id,
        "product_tmpl_id": template.id,
        "product_uom_id": env.ref("uom.product_uom_dozen").id,
        "price": 120.0,
    }
)
size, color = env["product.attribute"].create(
    [{"name": "OU20 size"}, {"name": "OU20 color"}]
)
values = env["product.attribute.value"].create(
    [
        {"name": f"OU20 {n}", "attribute_id": a.id}
        for a, n in ((size, "S"), (size, "L"), (color, "red"), (color, "blue"))
    ]
)
variants = env["product.template"].create(
    {
        "name": "OU20 excluded combination",
        "attribute_line_ids": [
            (0, 0, {"attribute_id": size.id, "value_ids": [(6, 0, values[:2].ids)]}),
            (0, 0, {"attribute_id": color.id, "value_ids": [(6, 0, values[2:].ids)]}),
        ],
    }
)
ptav = {v.name: v for v in variants.attribute_line_ids.product_template_value_ids}
env["product.template.attribute.exclusion"].create(
    {
        "product_tmpl_id": variants.id,
        "product_template_attribute_value_id": ptav["OU20 S"].id,
        "value_ids": [(6, 0, ptav["OU20 red"].ids)],
    }
)
env.flush_all()
# an extra fee left by an earlier formula, which 19.0 ignores on a percentage rule
env.cr.execute(
    "UPDATE product_pricelist_item SET price_surcharge = 7 WHERE id = %s",
    [percentage.id],
)
env.invalidate_all()
for quantity, price in ((1, 90.0), (5, 83.0)):
    assert (
        pricelist._get_product_price(template.product_variant_id, quantity) == price
    ), "unexpected 19.0 price"
env.cr.commit()
