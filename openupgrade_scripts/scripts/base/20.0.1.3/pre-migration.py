# Copyright 2026 Hunki Enterprises BV
# Copyright 2026 Gladistone Souza
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
"""19.0 -> 20.0 pre-migration of base.

The changes of base itself follow OCA/OpenUpgrade#6068 (9cc95d2d96e, AGPL-3). Added
here, so that -u all loads every module: the 19.0 views of merged modules are deleted,
views 20.0 no longer ships and views of uninstalled modules are deactivated, xmlids
whose model changed are released, and templates that became standalone are detached from
their 19.0 parent.
"""

import os
import re

from openupgradelib import openupgrade

from odoo.modules.module import get_module_path

# pylint: disable=odoo-addons-relative-import
from odoo.addons.openupgrade_scripts.apriori import merged_modules, renamed_modules

_renamed_xmlids = [
    ("website.default_website", "base.default_website"),
    ("l10n_in.state_in_la", "base.state_in_la"),
    ("base.state_in_or", "base.state_in_od"),
]

_added_columns = [
    ("res.partner.bank", "country_id", "many2one"),
]

_copied_columns = {
    "ir_exports_line": [
        ("id", "sequence", None),
    ],
    "res_company": [
        ("font", None, None),
    ],
}

_merged_xmlids = [
    ("base.state_eg_su", "base.state_eg_gz"),
    ("base.state_eg_hu", "base.state_eg_c"),
]

_renamed_columns = {
    "ir_model_fields": [
        ("index", None),
    ],
    "res_partner_bank": [
        ("acc_number", "account_number"),
        ("acc_holder_name", "holder_name"),
        ("sanitized_acc_number", "sanitized_account_number"),
    ],
    "res_device_log": [
        ("browser", "user_agent"),
    ],
}


def ir_model_access_ir_rule_xmlids(env):
    """
    Postfix all xmlids pointing to ir.rule or ir.model.access with their model name to
    avoid clashes from ir.access records with the same name
    """
    openupgrade.logged_query(
        env.cr,
        """
        UPDATE ir_model_data
        SET name=name || '_' || replace(model, '.', '_')
        WHERE
            model IN ('ir.rule', 'ir.model.access')
        AND
            module NOT IN (
                '__export__', '__custom__', 'studio_customization'
            )
        """,
    )


def ir_actions_client(env):
    """
    Change type of ir.actions.client#params_store to text
    """
    env.cr.execute(
        """
        ALTER TABLE
            ir_act_client
        ALTER COLUMN
            params_store
        SET DATA TYPE
            text
        USING
            CONVERT_FROM(params_store, 'utf8')
        """
    )


def res_company(env):
    """
    Map fonts in res.company#font
    """
    openupgrade.map_values(
        env.cr,
        openupgrade.get_legacy_name("font"),
        "font",
        [("Fira_Mono", "Noto_Sans_Mono")],
        table="res_company",
    )


def res_device_log(env):
    """
    Fill required columns
    """
    openupgrade.lift_constraints(env.cr, "res_device_log", "user_id")
    for column, value in (
        ("first_activity", "create_date"),
        ("ip_address", "'0.0.0.0'"),
        ("last_activity", "create_date"),
        ("user_agent", "'unknown'"),
        ("user_id", -1),
    ):
        openupgrade.logged_query(
            env.cr, f"UPDATE res_device_log SET {column}={value} WHERE {column} IS NULL"
        )


# OpenUpgrade apriori renamed_models / merged_models: a record of the old model under an
# xmlid that 20.0 declares on the new model is the same record, migrated by the module's
# own script.
RENAMED_MODELS = {
    "hr.contract.type": "hr.employee.type",
    "website.base.unit": "product.base.unit",
    "stock_account.stock.valuation.report": "account.stock.valuation.report",
    "google.calendar.sync": "google.event.sync",
    "calendar.popover.delete.wizard": "calendar.event.archive.or.unlink.wizard",
    "purchase.requisition.alternative.warning": "purchase.alternative.warning",
    "purchase.requisition.create.alternative": "purchase.alternative.create",
    "ir.model.access": "ir.access",
    "ir.rule": "ir.access",
    "res.bank": "res.partner.bank",
    "stock.scrap": "stock.move",
    "hr.leave.type": "hr.work.entry.type",
    "crm.lead2opportunity.partner": "crm.lead2opportunity.partner.mass",
}


def _record_custom_access(cr):
    """
    ir.model.access and ir.rule are merged into ir.access.
    ir_model_access_ir_rule_xmlids suffixes the module xmlids of the old rows; the
    end-migration converts the rows without one (made in the UI). Those rows are
    recorded here for review: (model, id) in openupgrade_legacy_20_0_custom_access.
    """
    cr.execute(
        "CREATE TABLE IF NOT EXISTS openupgrade_legacy_20_0_custom_access (model "
        "varchar, res_id integer)"
    )
    for model, table in (
        ("ir.model.access", "ir_model_access"),
        ("ir.rule", "ir_rule"),
    ):
        openupgrade.logged_query(
            cr,
            f"""
            INSERT INTO openupgrade_legacy_20_0_custom_access
            SELECT %s, t.id FROM {table} t
              LEFT JOIN ir_model_data d ON d.model = %s AND d.res_id = t.id
                   AND d.module NOT IN
                       ('__export__', '__custom__', 'studio_customization')
             WHERE d.id IS NULL
            """,
            [model, model],
        )


# XML attributes may be single-quoted (fleet: <record id='fleet_vehicle_view_form' ...>)
_XML_ID = re.compile(r"""\bid=(?:"([\w.\-]+)"|'([\w.\-]+)')""")
_RECORD = re.compile(r"<(record|template|menuitem)\b([^>]*)>", re.DOTALL)
_ATTR = re.compile(r"""\b(id|model)=(?:"([^"]+)"|'([^']+)')""")
_TAG_MODEL = {"template": "ir.ui.view", "menuitem": "ir.ui.menu"}
# old records of these models are deleted with their xmlid: keeping them duplicates a
# menu, a binding or a cron. Data records (partners, products, ...) only lose the xmlid.
_TECHNICAL = (
    "ir.actions.act_window",
    "ir.actions.server",
    "ir.actions.client",
    "ir.actions.report",
    "ir.actions.act_url",
    "ir.ui.menu",
    "ir.cron",
)


def _xml_sources(module):
    """
    Text of every data XML file of the module's 20.0 source (static/ and tests
    excluded); None when the module is not on the addons path.
    """
    path = get_module_path(module, display_warning=False)
    if not path:
        return None
    sources = []
    for dirpath, _dirs, files in os.walk(path):
        if f"{os.sep}static{os.sep}" in dirpath + os.sep or f"{os.sep}tests" in dirpath:
            continue
        for name in files:
            if name.endswith(".xml"):
                with open(os.path.join(dirpath, name), errors="ignore") as xml:
                    sources.append(xml.read())
    return sources


def _qualified(module, xmlid):
    return xmlid if "." in xmlid else f"{module}.{xmlid}"


def _xml_ids_of(module):
    sources = _xml_sources(module)
    if sources is None:
        return None
    return {
        _qualified(module, x)
        for source in sources
        for pair in _XML_ID.findall(source)
        for x in pair
        if x
    }


def _xml_tags_of(module):
    """
    (tag, attributes text, {id, model}) of each record/template/menuitem with an id.
    """
    for source in _xml_sources(module) or ():
        for tag, attrs in _RECORD.findall(source):
            values = {
                name: double or single for name, double, single in _ATTR.findall(attrs)
            }
            if values.get("id"):
                yield tag, attrs, values


def _xml_records_of(module):
    """{xmlid: model} declared by the module's 20.0 XML files."""
    records = {}
    for tag, _attrs, values in _xml_tags_of(module):
        model = values.get("model") if tag == "record" else _TAG_MODEL[tag]
        if model:
            records[_qualified(module, values["id"])] = model
    return records


def _standalone_templates_of(module):
    """xmlids of the module's 20.0 <template> tags that declare no inherit_id."""
    return {
        _qualified(module, values["id"])
        for tag, attrs, values in _xml_tags_of(module)
        if tag == "template" and "inherit_id=" not in attrs
    }


def _detach_templates_now_standalone(cr):
    """
    website_sale.suggested_products_list extends cart_lines in 19.0 and is a standalone
    template in 20.0. The <template> loader writes inherit_id only when the XML gives
    one, so the 19.0 parent stays and the view fails ("cannot be located in parent
    view").
    """
    cr.execute(
        "SELECT name FROM ir_module_module WHERE state IN ('installed', 'to upgrade')"
    )
    standalone = set()
    for (module,) in cr.fetchall():
        standalone |= _standalone_templates_of(module)
    cr.execute("""SELECT d.module || '.' || d.name, v.id FROM ir_model_data d
             JOIN ir_ui_view v ON v.id = d.res_id
            WHERE d.model = 'ir.ui.view' AND v.inherit_id IS NOT NULL""")
    ids = [view_id for xmlid, view_id in cr.fetchall() if xmlid in standalone]
    if ids:
        openupgrade.logged_query(
            cr,
            "UPDATE ir_ui_view SET inherit_id = NULL, mode = 'primary' WHERE id = "
            "ANY(%s)",
            [ids],
        )


def _release_xmlids_that_changed_model(cr):
    """
    `mass_mailing.mailing_list_merge_action` is an act_window in 19.0 and a server
    action in 20.0: loading the file fails with "found record of different model".
    """
    cr.execute(
        "SELECT name FROM ir_module_module WHERE state IN ('installed', 'to upgrade')"
    )
    declared = {}
    for (module,) in cr.fetchall():
        declared.update(_xml_records_of(module))
    cr.execute(
        "SELECT id, module, name, model, res_id FROM ir_model_data WHERE module NOT "
        "LIKE '\\_\\_%%'"
    )
    for data_id, module, name, model, res_id in cr.fetchall():
        new_model = declared.get(f"{module}.{name}")
        if (
            not new_model
            or new_model == model
            or RENAMED_MODELS.get(model) == new_model
        ):
            continue
        cr.execute("DELETE FROM ir_model_data WHERE id = %s", [data_id])
        if model in _TECHNICAL:
            table = {
                "ir.actions.act_window": "ir_act_window",
                "ir.actions.server": "ir_act_server",
                "ir.actions.client": "ir_act_client",
                "ir.actions.report": "ir_act_report_xml",
                "ir.actions.act_url": "ir_act_url",
                "ir.ui.menu": "ir_ui_menu",
                "ir.cron": "ir_cron",
            }[model]
            cr.execute(f"DELETE FROM {table} WHERE id = %s", [res_id])
        openupgrade.logger.info(
            "xmlid %s.%s: %s -> %s, old record released", module, name, model, new_model
        )


def _deactivate_views_of_uninstalled_modules(cr):
    """
    A module uninstalled (or never fully installed) on 19.0 can leave active views
    behind. No module updates or removes them, and they fail the view validation when
    their model is gone. Deactivate them, listed for review like the obsolete ones.
    """
    cr.execute("""CREATE TABLE IF NOT EXISTS openupgrade_legacy_20_0_deactivated_view
           (view_id integer, module varchar, name varchar)""")
    cr.execute(
        """
        WITH installed AS (
            SELECT name FROM ir_module_module WHERE state IN ('installed', 'to upgrade')
        ), orphan AS (
            UPDATE ir_ui_view v SET active = FALSE
            FROM ir_model_data d
            WHERE d.model = 'ir.ui.view' AND d.res_id = v.id AND v.active
                AND d.module NOT IN
                    ('__export__', '__custom__', 'studio_customization')
                -- a view that also has an xmlid of an installed module belongs to it
                AND NOT EXISTS (
                    SELECT 1 FROM ir_model_data d2
                    JOIN installed ON installed.name = d2.module
                    WHERE d2.model = 'ir.ui.view' AND d2.res_id = v.id
                )
            RETURNING v.id, d.module, d.name
        )
        INSERT INTO openupgrade_legacy_20_0_deactivated_view (view_id, module, name)
        SELECT id, module, name FROM orphan
        RETURNING view_id, module, name
        """
    )
    for view_id, module, name in cr.fetchall():
        openupgrade.logger.info(
            "view %s (%s.%s) deactivated: its module is not installed",
            view_id,
            module,
            name,
        )


def _deactivate_obsolete_views(cr):
    """
    A 19.0 view that 20.0 no longer ships stays active while its module loads and breaks
    the validation of the views it extends (mail.ir_cron_view_form: mail_post_method).
    Odoo removes obsolete records only after the module is loaded. Deactivate them
    first; the end of the upgrade deletes those that are not noupdate. website/theme
    templates are generated in code and website.page views carry auto `*_ir_ui_view`
    ids, so they are left alone. Every deactivated view is listed in
    `openupgrade_legacy_20_0_deactivated_view` for review.
    """
    cr.execute("""
        SELECT d.module, d.name, d.res_id FROM ir_model_data d
          JOIN ir_ui_view v ON v.id = d.res_id
          JOIN ir_module_module m ON m.name = d.module
              AND m.state IN ('installed', 'to upgrade')
         WHERE d.model = 'ir.ui.view' AND v.active
           AND d.module != 'website' AND d.module NOT LIKE 'theme\\_%%'
           AND d.name NOT LIKE '%%\\_ir\\_ui\\_view'
        """)
    defined, obsolete = {}, []
    for module, name, view_id in cr.fetchall():
        if module not in defined:
            defined[module] = _xml_ids_of(module)
        if defined[module] is not None and f"{module}.{name}" not in defined[module]:
            obsolete.append((module, name, view_id))
    cr.execute("""CREATE TABLE IF NOT EXISTS openupgrade_legacy_20_0_deactivated_view
           (view_id integer, module varchar, name varchar)""")
    if obsolete:
        cr.execute(
            "INSERT INTO openupgrade_legacy_20_0_deactivated_view VALUES "
            + ",".join(["(%s,%s,%s)"] * len(obsolete)),
            [
                value
                for module, name, view_id in obsolete
                for value in (view_id, module, name)
            ],
        )
        openupgrade.logged_query(
            cr,
            "UPDATE ir_ui_view SET active = FALSE WHERE id = ANY(%s)",
            [[o[2] for o in obsolete]],
        )
        # their website-specific copies (same key, website_id set, no xmlid) go with
        # them
        openupgrade.logged_query(
            cr,
            """UPDATE ir_ui_view SET active = FALSE
                WHERE website_id IS NOT NULL AND active AND key = ANY(%s)
            RETURNING id""",
            [[f"{module}.{name}" for module, name, _id in obsolete]],
        )


def _drop_views_of_merged_modules(cr):
    """
    A merged module's 19.0 views become `base`/`account`/... views and stay active, but
    they reference fields that moved elsewhere in 20.0 (base_vat →
    perform_vies_validation). Delete them, descendants first (inherit_id is ON DELETE
    RESTRICT); the target module recreates the views 20.0 still has, and every
    inheriting module recreates its own children on -u all.
    """
    cr.execute(
        """
        WITH RECURSIVE tree(id, depth) AS (
            SELECT res_id, 0 FROM ir_model_data WHERE model = 'ir.ui.view'
                AND module = ANY(%s)
            UNION
            -- website-specific copies (no xmlid, same key) made by the website editor
            SELECT id, 0 FROM ir_ui_view WHERE website_id IS NOT NULL
                AND split_part(key, '.', 1) = ANY(%s)
            UNION
            SELECT v.id, t.depth + 1 FROM ir_ui_view v JOIN tree t
                ON v.inherit_id = t.id
        )
        SELECT id, max(depth) FROM tree GROUP BY id ORDER BY 2 DESC
        """,
        [list(merged_modules), list(merged_modules)],
    )
    by_depth = {}
    for view_id, depth in cr.fetchall():
        by_depth.setdefault(depth, []).append(view_id)
    for depth in sorted(by_depth, reverse=True):
        ids = by_depth[depth]
        openupgrade.logged_query(cr, "DELETE FROM ir_ui_view WHERE id = ANY(%s)", [ids])
        openupgrade.logged_query(
            cr,
            "DELETE FROM ir_model_data WHERE model = 'ir.ui.view' AND res_id = ANY(%s)",
            [ids],
        )


def _core_changes(env):
    """The changes of base itself, from OCA/OpenUpgrade#6068."""
    openupgrade.logged_query(
        env.cr,
        f"""
        CREATE TABLE {
            openupgrade.get_legacy_name("ir_module_module")
        } AS (SELECT name, state FROM ir_module_module);
        """,
    )

    openupgrade.update_module_names(
        env.cr, renamed_modules.items(), environment_namespec=True
    )
    openupgrade.update_module_names(
        env.cr, merged_modules.items(), merge_modules=True, environment_namespec=True
    )
    openupgrade.clean_transient_models(env.cr)
    openupgrade.add_columns(env, _added_columns)
    openupgrade.copy_columns(env.cr, _copied_columns)
    openupgrade.rename_xmlids(env.cr, _renamed_xmlids)
    # merge calls get_many2one_references which expects
    # column ir_model_fields.relation_model_field to exist in v20,
    # but this column will only be created during this upgrade.
    # pretend to be 19 just for this call
    version_info_org = openupgrade.version_info
    openupgrade.version_info = (19,)
    openupgrade.rename_xmlids(env.cr, _merged_xmlids, allow_merge=True)
    openupgrade.version_info = version_info_org
    openupgrade.rename_columns(env.cr, _renamed_columns)
    ir_model_access_ir_rule_xmlids(env)
    ir_actions_client(env)
    res_company(env)
    res_device_log(env)
    openupgrade.set_xml_ids_noupdate_value(
        env, "base", ["module_category_administration"], True
    )


@openupgrade.migrate()
def migrate(env, version):
    cr = env.cr
    _deactivate_views_of_uninstalled_modules(cr)
    _drop_views_of_merged_modules(
        cr
    )  # before their xmlids take the name of the target module
    _core_changes(env)
    _deactivate_obsolete_views(cr)
    _record_custom_access(cr)
    _release_xmlids_that_changed_model(cr)
    _detach_templates_now_standalone(cr)
    # the res.partner.bank columns were renamed above; the fields keep their
    # ir_model_fields rows (and every reference to them: tracking values, filters,
    # exports) under the new names
    openupgrade.logged_query(
        cr,
        """
        UPDATE ir_model_fields SET name = CASE name
            WHEN 'acc_number' THEN 'account_number'
            WHEN 'sanitized_acc_number' THEN 'sanitized_account_number'
            WHEN 'acc_holder_name' THEN 'holder_name' END
         WHERE model = 'res.partner.bank'
           AND name IN ('acc_number', 'sanitized_acc_number', 'acc_holder_name')
           AND NOT EXISTS (SELECT 1 FROM ir_model_fields f2
               WHERE f2.model = 'res.partner.bank'
                           AND f2.name IN
                          ('account_number', 'sanitized_account_number', 'holder_name'))
        """,
    )
