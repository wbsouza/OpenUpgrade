# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from openupgradelib import openupgrade


def res_company_sale_invoice_policy(env):
    """
    The default invoicing policy was an ir.default of
    product.template#invoice_policy (setting of sale) and is the company field
    sale_invoice_policy in v20, which feeds the policy of new products. Take
    over the default of each company (or the global one) and drop these
    defaults, else they would keep overriding the company field. Defaults of
    single users or with a condition stay.
    """
    field = env["ir.model.fields"]._get("product.template", "invoice_policy")
    openupgrade.logged_query(
        env.cr,
        """
        UPDATE res_company rc
        SET sale_invoice_policy = d.json_value::jsonb #>> '{}'
        FROM (
            SELECT rc2.id AS company_id, (
                SELECT d2.json_value FROM ir_default d2
                WHERE d2.field_id = %(field)s
                    AND d2.user_id IS NULL
                    AND (d2.company_id = rc2.id OR d2.company_id IS NULL)
                    AND d2.condition IS NULL
                ORDER BY d2.company_id IS NULL, d2.id
                LIMIT 1
            ) AS json_value
            FROM res_company rc2
        ) d
        WHERE d.company_id = rc.id
            AND d.json_value::jsonb #>> '{}' IN ('order', 'delivery')
        """,
        {"field": field.id},
    )
    env["res.company"].invalidate_model(["sale_invoice_policy"])
    env["ir.default"].search(
        [
            ("field_id", "=", field.id),
            ("user_id", "=", False),
            ("condition", "=", False),
        ]
    ).unlink()


def res_company_sale_automatic_invoice(env):
    """
    The automatic invoicing was the system parameter sale.automatic_invoice,
    valid for all companies, and is the company field sale_automatic_invoice
    in v20. The parameter isn't read anymore, remove it.
    """
    IrConfigParameter = env["ir.config_parameter"].sudo()
    if IrConfigParameter.get_bool("sale.automatic_invoice"):
        openupgrade.logged_query(
            env.cr, "UPDATE res_company SET sale_automatic_invoice = TRUE"
        )
        env["res.company"].invalidate_model(["sale_automatic_invoice"])
        env["res.company"]._sync_automatic_invoice_cron()
    IrConfigParameter.search([("key", "=", "sale.automatic_invoice")]).unlink()


def sale_duplicate_cron(env):
    """
    sale.cron is noupdate data of an earlier version that runs the same code as
    sale.send_pending_emails_cron, so pending emails are processed twice. Delete
    it, the remaining cron is active if one of both was
    """
    stale = env.ref("sale.cron", raise_if_not_found=False)
    kept = env.ref("sale.send_pending_emails_cron", raise_if_not_found=False)
    if not stale or not kept or stale.model_id != kept.model_id:
        return
    if (stale.code or "").strip() != (kept.code or "").strip():
        return
    if stale.active and not kept.active:
        kept.active = True
    openupgrade.delete_records_safely_by_xml_id(
        env, ["sale.cron", "sale.cron_ir_actions_server"]
    )


@openupgrade.migrate()
def migrate(env, version):
    # the transformation leaves out the texts of the mail templates, which can be
    # customized: the end-migration of mail takes care of them
    openupgrade.load_data(
        env,
        "sale",
        "20.0.1.2/noupdate_changes.xml",
        xml_transformation_filename="20.0.1.2/noupdate_changes-transformation.xml",
    )
    res_company_sale_invoice_policy(env)
    res_company_sale_automatic_invoice(env)
    sale_duplicate_cron(env)
