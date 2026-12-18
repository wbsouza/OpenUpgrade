# Copyright 2026 Hunki Enterprises BV
# Copyright 2026 Gladistone Souza
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
"""19.0 -> 20.0 end-migration of base.

The conversion of hand-made ACLs and record rules to ir.access follows
OCA/OpenUpgrade#6068 (9cc95d2d96e, AGPL-3). Added here: t-raw in stored QWeb views,
views 20.0 loads under a new xmlid, Apps entries of modules whose code is gone, and the
country of bank accounts the post-migration left without one.
"""

import logging
from collections import namedtuple
from pathlib import Path

from markupsafe import Markup
from openupgradelib import openupgrade, openupgrade_200

from odoo.modules.module import get_module_path
from odoo.tools.misc import file_path

_logger = logging.getLogger(__name__)


class SetOfDomainWithOrigin(dict):
    """
    Store domains for some permission/restriction with the ir.model.access id that
    enables the operation
    """

    def __init__(self, origin):
        self.origin = origin

    def add(self, domain, origin):
        if domain in self:
            self[domain].add(origin)
        else:
            self[domain] = {origin}


AccessTuple = namedtuple("AccessTuple", ("group", "model", "operation"))


def _ir_access_get_v19_permissions(env):
    """
    Return custom permission domains per operation as seen in v19.

    Only consider custom records, not changed module records as we don't know their
    original value at this point.
    """
    IrModel = env["ir.model"]
    ResGroups = env["res.groups"]
    accesstuple2domains = {}
    accesstuples_manual = set()

    operation_field_mapping = {
        "c": "perm_create",
        "r": "perm_read",
        "u": "perm_write",
        "d": "perm_unlink",
    }

    def custom_record(column, model):
        return f"""
        {column} NOT IN (
            SELECT res_id
            FROM ir_model_data
            WHERE model='{model}'
            AND module NOT IN (
                '__export__', '__custom__', 'studio_customization'
            )
        )
        """

    env.cr.execute(
        f"""
        SELECT
            name, perm_create, perm_read, perm_write, perm_unlink, model_id, group_id,
            NOT {custom_record("id", "ir.model.access")} AS has_xmlid
        FROM
            ir_model_access
        WHERE
            active
        """
    )
    for row in env.cr.dictfetchall():
        for operation, field_name in operation_field_mapping.items():
            if not row[field_name]:
                continue
            group = ResGroups.browse(row["group_id"])
            model = IrModel.browse(row["model_id"])
            accesstuple = AccessTuple(group, model, operation)
            if not row["has_xmlid"]:
                accesstuples_manual.add(accesstuple)
            for implied_by_group in group.all_implied_by_ids or [group]:
                key = AccessTuple(implied_by_group, model, operation)
                accesstuple2domains[key] = SetOfDomainWithOrigin(row["name"])

    env.cr.execute(
        f"""
        SELECT
            COALESCE(name, 'ir.rule,'||id) name, perm_create, perm_read, perm_write,
            perm_unlink, domain_force, model_id, group_id
        FROM
            ir_rule
        LEFT JOIN
            rule_group_rel
        ON
            rule_group_rel.rule_group_id=ir_rule.id
        WHERE
            ir_rule.active
        AND (
            perm_create OR
            perm_read OR
            perm_write OR
            perm_unlink
        )
        AND
            {custom_record("ir_rule.id", "ir.rule")}
        """
    )

    for row in env.cr.dictfetchall():
        for operation, field_name in operation_field_mapping.items():
            if not row[field_name]:
                continue
            key = AccessTuple(
                ResGroups.browse(row["group_id"]),
                IrModel.browse(row["model_id"]),
                operation,
            )
            # in general, don't consider domains for operations that aren't allowed
            if key not in accesstuple2domains:
                global_key = (ResGroups,) + key[1:]
                if global_key in accesstuple2domains:
                    # but if there's a blanket permission, consider the domain
                    accesstuple2domains[key] = SetOfDomainWithOrigin(
                        accesstuple2domains[global_key].origin
                    )
                elif not key.group:
                    for accesstuple, domains in accesstuple2domains.items():
                        if (
                            accesstuple.model == key.model
                            and accesstuple.operation == key.operation
                        ):
                            # also consider domains of restrictions if there are
                            # permissions for it
                            accesstuple2domains[key] = SetOfDomainWithOrigin(
                                domains.origin
                            )
                            break
                    else:
                        continue
                else:
                    continue
            accesstuple2domains[key].add(row["domain_force"], row["name"])

    return accesstuples_manual, accesstuple2domains


def _ir_access_postprocess_accesstuple2domains(
    env, accesstuples_manual, accesstuple2domains
):
    """
    Reduce accesstuple2domains to keep minimal group/domain assignments per operation,
    and remove global permissions that haven't been manually added by the user
    """
    v19_keys = set(accesstuple2domains)
    for key in list(accesstuple2domains.keys()):
        if not accesstuple2domains[key] and key not in accesstuples_manual:
            accesstuple2domains.pop(key)
            continue

        # as _ir_access_get_v19_permissions has expanded all groups, move domains up
        # the group inheritance tree to get the minimal set of permissions to add
        for group in key.group.all_implied_ids - key.group:
            group_key = (group,) + key[1:]
            if group_key not in accesstuple2domains:
                continue
            for domain in accesstuple2domains[group_key]:
                accesstuple2domains[key].pop(domain, False)

        if not accesstuple2domains[key]:
            # keep empty (=allow all) permissions only if they were added manually
            if key in accesstuples_manual:
                # set group_everyone for former ir.model.access records without group
                # if no other v19 access or rule applies to this model and operation
                if not key.group and not any(
                    model_key
                    for model_key in v19_keys
                    if model_key.model == key.model
                    and model_key.operation == key.operation
                    and model_key != key
                ):
                    group_everyone = env.ref("base.group_everyone")
                    accesstuple2domains[AccessTuple(*((group_everyone,) + key[1:]))] = (
                        accesstuple2domains.pop(key)
                    )
            else:
                accesstuple2domains.pop(key)


def ir_access(env):
    """
    Create ir.access records for manually created ir.model.access and ir.rule records

    This needs evaluating all pre-migration access rules in order to not create too wide
    permissions for ir.model.access records with accompanying ir.rules and not too
    narrow ones for ir.model.access records without for some group(s).

    Do not consider interactions between v19 provisioned rules and custom rules, as the
    goal here is to just migrate the custom v19 rules, not to restore the exact
    permissions existing in v19.
    """
    accesstuples_manual, accesstuple2domains = _ir_access_get_v19_permissions(env)
    _ir_access_postprocess_accesstuple2domains(
        env, accesstuples_manual, accesstuple2domains
    )

    DomainTuple = namedtuple("DomainTuple", ["group", "model", "domain"])
    domaintuple2operation = {}

    for accesstuple, domains in accesstuple2domains.items():
        for domain in domains or [None]:
            key = DomainTuple(accesstuple.group, accesstuple.model, domain)
            existing_operation = domaintuple2operation.get(key, "")
            domaintuple2operation[key] = "".join(
                o
                for o in "crud"
                if o == accesstuple.operation or o in existing_operation
            )

    IrAccess = env["ir.access"]

    custom_access_active = IrAccess.browse()
    custom_access_inactive = IrAccess.browse()

    for domaintuple, operation in domaintuple2operation.items():
        origins = set()
        for operation_char in operation:
            accesstuple = (domaintuple.group, domaintuple.model, operation_char)
            origins.add(accesstuple2domains[accesstuple].origin)
            origins |= accesstuple2domains[accesstuple].get(domaintuple.domain, set())
        vals = {
            "name": f"Migrated from v19 ({', '.join(origins)})",
            "operation": operation,
            "group_id": domaintuple.group.id,
            "model_id": domaintuple.model.id,
            "domain": domaintuple.domain,
        }

        try:
            with env.cr.savepoint():
                custom_access_active += IrAccess.create(vals)
        except Exception as e:  # noqa: BLE001
            openupgrade.message(
                env.cr,
                "base",
                None,
                None,
                "Creating inactive rule for %s[%s]: %s because it fails with %s",
                domaintuple.model.model,
                operation,
                domaintuple.domain,
                e,
            )
            custom_access_inactive += IrAccess.create(dict(vals, active=False, note=e))

    admin_channel = "discuss.channel" in env and env.ref(
        "mail.channel_admin", raise_if_not_found=False
    )

    if (custom_access_active or custom_access_inactive) and admin_channel:
        model_list = ""
        for access_model in (custom_access_active + custom_access_inactive).model_id:
            model_list += (
                f'<li><a href="/odoo/ir.model/{access_model.id}">'
                f"{access_model.name}</a></li>"
            )
        inactive_access_list = ""
        for access in custom_access_inactive:
            inactive_access_list += (
                f'<li><a href="/odoo/ir.access/{access.id}">{access.name}</a></li>'
            )
        admin_channel.message_post(
            body=Markup(
                """
            <div class="alert alert-warning">Custom record rules and model access</div>
            <p>You have customized your model access rules.
            Note the v19 approach does not map exactly to v20, so you need to
            review and test carefully that the migrated access records for the
            following models do what you expect.</p>
            <p>Be especially cautious with group based restrictions, those will
            most likely not work the way they used to.</p>
            <p>If for example you added extra permissions with a custom ir.model.access
            record, but relied on standard ir.rules to restrict this access, this
            restriction will be gone.</p>
            <p>Also ir.model.access records without a group work as restrictions in v20.
            If you really want to grant everyone some access, you'll have to set group
            <em>Everyone</em> there. The migration only did this for models that do not
            have access restrictions set in v19.</p>
            """
                + (
                    f"""
                <p>Models with custom access:</p>
                <ul>{model_list}</ul>
                """
                    if model_list
                    else ""
                )
                + (
                    f"""
                <p>Some migrated custom access records could not be activated, those
                have been created as inactive. Review the exception in the notes field
                and fix them accordingly before activating:
                </p>
                <ul>{inactive_access_list}</ul>
                """
                    if inactive_access_list
                    else ""
                )
            ),
            message_type="comment",
        )


def reactivate_views_still_shipped(env):
    """
    The pre-migration deactivates the views 20.0 no longer ships under their 19.0 xmlid.
    Some move to another module in a later pre-migration (mail:
    mail.view_mail_tracking_value_* -> mail_tracking.*), and 20.0 loads them under the
    new xmlid without writing `active`. A deactivated view whose xmlid this upgrade
    loaded (not noupdate) is reactivated; the others stay off, listed for review.
    """
    cr = env.cr
    if not openupgrade.table_exists(cr, "openupgrade_legacy_20_0_deactivated_view"):
        return
    cr.execute("""SELECT v.id, d.module || '.' || d.name
        FROM openupgrade_legacy_20_0_deactivated_view q
             JOIN ir_ui_view v ON v.id = q.view_id AND NOT v.active
             JOIN ir_model_data d ON d.model = 'ir.ui.view' AND d.res_id = v.id
                 AND NOT d.noupdate""")
    loaded = env.registry.loaded_xmlids
    ids = [(view_id, xmlid) for view_id, xmlid in cr.fetchall() if xmlid in loaded]
    if ids:
        cr.execute(
            "UPDATE ir_ui_view SET active = TRUE WHERE id = ANY(%s)",
            [[i for i, _x in ids]],
        )
        cr.execute(
            "DELETE FROM openupgrade_legacy_20_0_deactivated_view WHERE view_id = "
            "ANY(%s)",
            [[i for i, _x in ids]],
        )
        env["ir.ui.view"].invalidate_model(["active"])
    for view_id, xmlid in ids:
        _logger.info(
            "UPGRADE20 view %s (%s) reactivated: deactivated as obsolete, loaded by "
            "20.0 under its new xmlid",
            view_id,
            xmlid,
        )


def replace_removed_qweb_output(cr):
    """
    20.0 server QWeb no longer knows t-esc and t-raw (aliases of t-out deprecated since
    15.0): such a node renders nothing ("Unknown directives"). Module files are
    reloaded, but noupdate views (mail body templates) and website copies of a view keep
    their 19.0 arch. Every language of their arch_db gets t-out; t-raw content is
    escaped from now on unless it is Markup, as Odoo's own deprecation message advises.

    openupgradelib's migrate_qweb_fields runs first and converts t-esc (also inside
    inherited views) and FontAwesome classes; it ignores t-raw, which this converts.
    """
    openupgrade.logged_query(
        cr,
        r"""
        UPDATE ir_ui_view v
           SET arch_db = (SELECT jsonb_object_agg(a.key,
                           regexp_replace(a.value, '(\s)t-(esc|raw)=', '\1t-out=', 'g'))
                            FROM jsonb_each_text(v.arch_db) a)
         WHERE v.type = 'qweb'
           AND EXISTS (SELECT 1 FROM jsonb_each_text(v.arch_db) a
               WHERE a.value ~ '\st-(esc|raw)=')
        """,
    )


# The repository root: openupgrade_framework / openupgrade_scripts are on the addons
# path only while upgrading, never in normal operation, so their Apps entries would be
# left behind.
UPGRADE_ADDONS = Path(__file__).resolve().parents[4]


def _icon_exists(icon):
    try:
        return bool(icon) and bool(file_path(icon.lstrip("/")))
    except (FileNotFoundError, ValueError):
        return False


def _vanished(module):
    path = get_module_path(module.name, display_warning=False)
    if path and Path(path).resolve().parent == UPGRADE_ADDONS:
        return True
    return not path and (not module.to_buy or not _icon_exists(module.icon))


def remove_vanished_modules(env):
    """
    Apps entries of modules whose code is gone: 19.0 addons left out of the 20.0 addons
    path, and Enterprise "buy" entries (no code by design) 20.0 dropped, recognised by
    their missing icon. Updating the module list never deletes a row, so the Apps screen
    kept them and asked for their icon (404). A module installed on 19.0 is not loaded
    either: Odoo marks it uninstalled only after the end-migrations, so it is matched
    here too; its leftover data stays. The upgrade's own tooling addons are removed too.
    Idempotent: a second run finds nothing.
    """
    vanished = env["ir.module.module"].search([]).filtered(_vanished)
    _uninstall_vanished(vanished.filtered(lambda m: m.state in INSTALLED_STATES))
    _logger.info(
        "removed %s vanished modules: %s",
        len(vanished),
        ", ".join(sorted(vanished.mapped("name"))),
    )
    vanished.write({"state": "uninstalled"})  # unlink refuses an installed module
    vanished.unlink()


INSTALLED_STATES = ("installed", "to upgrade", "to remove")


def _data_at_risk(env, module):
    """
    What uninstalling `module` would destroy: stored models and stored columns of models
    that are not transient, owned by this module alone. Views, actions, menus, wizards
    and settings fields hold no business data.
    """
    data = env["ir.model.data"].search(
        [("module", "=", module.name), ("model", "in", ("ir.model", "ir.model.fields"))]
    )
    shared = env["ir.model.data"].search(
        [
            ("module", "!=", module.name),
            ("model", "in", ("ir.model", "ir.model.fields")),
            ("res_id", "in", data.mapped("res_id")),
        ]
    )
    owned_alone = data.filtered(
        lambda d: (d.model, d.res_id) not in {(s.model, s.res_id) for s in shared}
    )
    risk = []
    for record in owned_alone:
        if record.model == "ir.model":
            model = env["ir.model"].browse(record.res_id).exists()
            if (
                model
                and not model.transient
                and _table_has_rows(env, model.model.replace(".", "_"))
            ):
                risk.append(f"model {model.model}")
        else:
            field = env["ir.model.fields"].browse(record.res_id).exists()
            if (
                field
                and field.store
                and not env["ir.model"]._get(field.model).transient
            ):
                risk.append(f"field {field.model}.{field.name}")
    return risk


def _table_has_rows(env, table):
    if not openupgrade.table_exists(env.cr, table):
        return False
    env.cr.execute(
        f'SELECT 1 FROM "{table}" LIMIT 1'
    )  # table name from ir.model, not user input
    return bool(env.cr.rowcount)


def _uninstall_vanished(modules):
    """
    A module installed on 19.0 whose code is gone left its views, actions, menus and
    fields behind; a leftover view breaks the screen it extends (Settings: "field is
    undefined"). Remove them with Odoo's own uninstall when nothing but configuration
    would go. When the module owns business data, stop: logged as ERROR, so the upgrade
    run fails and a person decides.
    """
    for module in modules:
        risk = _data_at_risk(module.env, module)
        if risk:
            _logger.error(
                "vanished module %s still owns data, not uninstalled: %s",
                module.name,
                ", ".join(risk[:10]),
            )
            continue
        module._remove_copied_views()
        _remove_views_extending(module)
        module.module_uninstall()
        _logger.info("uninstalled vanished module %s (configuration only)", module.name)


def _remove_views_extending(module):
    """
    Views of other modules that extend this module's views cannot work once it is gone,
    and the foreign key on inherit_id stops the uninstall from deleting the parents.
    Odoo deletes the obsolete ones only after the end-migrations. Delete them first,
    deepest first.
    """
    View = module.env["ir.ui.view"].with_context(active_test=False, force_delete=True)
    owned = module.env["ir.model.data"].search(
        [("module", "=", module.name), ("model", "=", "ir.ui.view")]
    )
    parents = View.browse(owned.mapped("res_id")).exists()
    children = View.search([("inherit_id", "in", parents.ids)]) - parents
    if children:
        _logger.info(
            "removing views %s: they extend views of vanished module %s",
            children.ids,
            module.name,
        )
        _unlink_deepest_first(View, children)


def _unlink_deepest_first(View, views):
    descendants = View.search([("inherit_id", "in", views.ids)]) - views
    if descendants:
        _unlink_deepest_first(View, descendants)
    views.unlink()


def bank_account_country(env):
    """
    The post-migration skips the accounts without a company; core's own compute fills
    them.
    """
    banks = (
        env["res.partner.bank"]
        .with_context(active_test=False)
        .search([("country_id", "=", False)])
    )
    banks._compute_country_id()
    banks.flush_recordset(["country_id"])


@openupgrade.migrate()
def migrate(env, version):
    openupgrade.disable_invalid_filters(env)
    ir_access(env)
    openupgrade_200.migrate_qweb_fields(env, "ir.ui.view", "arch_db", "arch_prev")
    reactivate_views_still_shipped(env)
    replace_removed_qweb_output(env.cr)
    remove_vanished_modules(env)
    bank_account_country(env)
