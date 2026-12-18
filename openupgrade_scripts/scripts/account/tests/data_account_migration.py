# Copyright 2026 Gladistone Souza
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
env = locals().get("env")
company = env.company
journal = env["account.journal"].search(
    [("type", "=", "general"), ("company_id", "=", company.id)], limit=1
)
accounts = env["account.account"].search([("company_ids", "in", company.id)], limit=2)
assert journal and len(accounts) == 2, (
    "the 19.0 test database needs a chart of accounts"
)


def entry(ref):
    return env["account.move"].create(
        {
            "move_type": "entry",
            "journal_id": journal.id,
            "ref": ref,
            "line_ids": [
                (
                    0,
                    0,
                    {
                        "account_id": accounts[0].id,
                        "debit": 10.0,
                        "credit": 0.0,
                        "name": ref,
                    },
                ),
                (
                    0,
                    0,
                    {
                        "account_id": accounts[1].id,
                        "debit": 0.0,
                        "credit": 10.0,
                        "name": ref,
                    },
                ),
            ],
        }
    )


posted_checked = entry("OU20 review posted checked")
posted_unchecked = entry("OU20 review posted unchecked")
draft_checked = entry("OU20 review draft checked")
cancel_checked = entry("OU20 review cancel checked")
(posted_checked | posted_unchecked | cancel_checked).action_post()
cancel_checked.button_draft()
cancel_checked.button_cancel()
posted_checked.checked = True
posted_unchecked.checked = False
env.flush_all()
# draft / cancelled entries are never `checked` through the 19.0 UI (compute: posted
# only); stored data can be
env.cr.execute(
    "UPDATE account_move SET checked = true WHERE id IN %s",
    [(draft_checked.id, cancel_checked.id)],
)
env.cr.execute(
    "SELECT ref, state, checked FROM account_move WHERE ref LIKE 'OU20 review %%' "
    "ORDER BY ref"
)
assert env.cr.fetchall() == [
    ("OU20 review cancel checked", "cancel", True),
    ("OU20 review draft checked", "draft", True),
    ("OU20 review posted checked", "posted", True),
    ("OU20 review posted unchecked", "posted", False),
], "seed did not produce the expected 19.0 rows"
env.cr.commit()
