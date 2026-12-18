# Copyright 2026 Gladistone Souza
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
"""19.0 -> 20.0 pre-migration of stock: renamed fields and selection values.

- ``stock.move.product_uom`` and ``stock.move.line.product_uom_id`` are ``uom_id`` in
  20.0, computed from the product when empty: without the rename a move of 1 dozen
  became a move of 1 unit.
- ``product.template.tracking``: 19.0 stored ``'none'`` ("By Quantity"); 20.0 has only
  ``lot`` and ``serial`` and stores False, ``store_by`` deriving quantity/untracked from
  ``is_storable``. Left as ``'none'``, every product read crashed: ``_compute_store_by``
  assigns it to ``store_by`` ("Wrong value for product.template.store_by: 'none'").
- ``stock.picking.type.product_label_format``: 20.0 prefixes the barcode kind
  (``barcode_``/``qr_``) and renamed the price suffix (``2x7xprice`` ->
  ``barcode_2x7_price``).
- ``ir.sequence`` ``stock.seq_package``: 20.0 renamed ``stock.quant.package`` to
  ``stock.package`` and numbers packages with ``next_by_code('stock.package')``. The
  sequence is ``noupdate`` data, so it kept its 19.0 code: no sequence matched, the
  package name stayed empty and creating any package without a typed name failed
  ("Missing required field 'Package Reference'").
"""

import logging

from openupgradelib import openupgrade

_logger = logging.getLogger(__name__)

_renamed_fields = [
    ("stock.move", "stock_move", "product_uom", "uom_id"),
    ("stock.move.line", "stock_move_line", "product_uom_id", "uom_id"),
]

PRODUCT_LABEL_FORMATS = {
    "dymo": "barcode_dymo",
    "2x7xprice": "barcode_2x7_price",
    "4x7xprice": "barcode_4x7_price",
    "4x12": "barcode_4x12",
    "4x12xprice": "barcode_4x12_price",
    "zpl": "barcode_zpl_normal",
    "zplxprice": "barcode_zpl_normal_price",
}


@openupgrade.migrate()
def migrate(env, version):
    cr = env.cr
    openupgrade.rename_fields(env, _renamed_fields)
    # required in 19.0 but not in 20.0
    cr.execute("ALTER TABLE product_template ALTER COLUMN tracking DROP NOT NULL")
    cr.execute("UPDATE product_template SET tracking = NULL WHERE tracking = 'none'")
    _logger.info(
        "UPGRADE20 product tracking 'none' -> NULL on %s templates", cr.rowcount
    )
    for old, new in PRODUCT_LABEL_FORMATS.items():
        cr.execute(
            "UPDATE stock_picking_type SET product_label_format = %s WHERE "
            "product_label_format = %s",
            (new, old),
        )
        if cr.rowcount:
            _logger.info(
                "UPGRADE20 picking type label format %s -> %s on %s rows",
                old,
                new,
                cr.rowcount,
            )
    cr.execute(
        "UPDATE ir_sequence SET code = 'stock.package' WHERE code = "
        "'stock.quant.package'"
    )
    _logger.info(
        "UPGRADE20 package sequence code stock.quant.package -> stock.package on %s "
        "rows",
        cr.rowcount,
    )
