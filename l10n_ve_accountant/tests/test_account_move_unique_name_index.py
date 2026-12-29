from collections import deque
from unittest.mock import patch

from psycopg2.errors import UniqueViolation

from odoo import Command, fields
from odoo.exceptions import UserError, ValidationError
from odoo.tests import TransactionCase, tagged
from odoo.tools import index_exists, mute_logger
from odoo.tools.sql import add_index, drop_index, index_definition

from .common_rates import set_rate

CORE_DEFINITION = "(name, journal_id) WHERE (state = 'posted'AND name != '/')"
WIDE_DEFINITION = "(name, partner_id, company_id, journal_id) WHERE (state = 'posted' AND name != '/')"


@tagged("post_install", "-at_install", "l10n_ve_accountant", "unique_name_index")
class TestAccountMoveUniqueNameIndex(TransactionCase):
    """Ticket #14986: with duplicated account.move numbers, _auto_init must not rename records.
    It stops the install with its own readable UserError and does not create the unique index."""

    def setUp(self):
        super().setUp()
        self.company = self.env.ref("base.main_company")
        self.partner_a = self.env["res.partner"].create({"name": "Proveedor A"})
        self.partner_b = self.env["res.partner"].create({"name": "Proveedor B"})
        self.journal = self.env["account.journal"].search(
            [("type", "=", "purchase"), ("company_id", "=", self.company.id)], limit=1
        ) or self.env["account.journal"].create(
            {
                "name": "Compras Test 14986",
                "code": "T14986",
                "type": "purchase",
                "company_id": self.company.id,
            }
        )
        drop_index(self.env.cr, "account_move_unique_name_ve", "account_move")
        drop_index(self.env.cr, "account_move_unique_name", "account_move")

    def _create_move(self, name, partner):
        """Create a move and force name/state in the database, as migrated data would arrive."""
        move = (
            self.env["account.move"]
            .with_context(check_move_validity=False)
            .create(
                {
                    "move_type": "in_invoice",
                    "partner_id": partner.id if partner else False,
                    "journal_id": self.journal.id,
                    "date": fields.Date.today(),
                }
            )
        )
        self.env.flush_all()  # or a pending write of name (l10n_ve_invoice) overwrites the UPDATE
        self.env.cr.execute(
            "UPDATE account_move SET state = 'posted', name = %s WHERE id = %s",
            (name, move.id),
        )
        move.invalidate_recordset()
        return move

    def _add_index(self, name, definition, comment=""):
        add_index(self.env.cr, name, "account_move", definition, unique=True, comment=comment)

    def _definition(self):
        return index_definition(self.env.cr, "account_move_unique_name")

    def _run_auto_init(self):
        """Rebuild the transient context Registry.init_models() sets around model._auto_init().

        The constraint queue is shared by the registry: restore it, so a constraint deferred here
        does not reach the tests that come after."""
        registry = self.env.registry
        saved_queue = dict(registry._constraint_queue)
        registry._post_init_queue = deque()
        registry._foreign_keys = {}
        registry._is_install = False
        try:
            self.env["account.move"]._auto_init()
            while registry._post_init_queue:
                registry._post_init_queue.popleft()()
        finally:
            del registry._post_init_queue
            del registry._foreign_keys
            del registry._is_install
            registry._constraint_queue.clear()
            registry._constraint_queue.update(saved_queue)

    def test_duplicate_names_are_not_renamed_but_block_install(self):
        """Real duplicates (same partner, journal and number): nothing is renamed, and the
        install stops with an error naming the partner, journal and number."""
        move_1 = self._create_move("FAC-DUP-001", self.partner_a)
        move_2 = self._create_move("FAC-DUP-001", self.partner_a)

        with self.assertRaises(UserError) as error_ctx:
            self._run_auto_init()

        message = str(error_ctx.exception)
        self.assertIn("FAC-DUP-001", message)
        self.assertIn(self.partner_a.name, message)
        self.assertIn(self.journal.name, message)
        self.assertEqual(move_1.name, "FAC-DUP-001", "No suffix must be added to the number")
        self.assertEqual(move_2.name, "FAC-DUP-001", "No suffix must be added to the number")
        self.assertFalse(
            index_exists(self.env.cr, "account_move_unique_name"),
            "The unique index must not be created while duplicates exist",
        )

    def test_no_duplicates_creates_the_wider_index(self):
        """Different partners may share a number in the same journal."""
        self._create_move("FAC-SHARED-001", self.partner_a)
        self._create_move("FAC-SHARED-001", self.partner_b)

        self._run_auto_init()

        definition, comment = self._definition()
        self.assertIn("partner_id", definition)
        self.assertIn("company_id", definition)
        self.assertEqual(comment, f"UNIQUE INDEX {WIDE_DEFINITION}")

    def test_core_index_is_replaced(self):
        """Fresh install on top of account: core's index exists, with its comment."""
        self._create_move("FAC-SHARED-002", self.partner_a)
        self._add_index("account_move_unique_name", CORE_DEFINITION, f"UNIQUE INDEX {CORE_DEFINITION}")

        self._run_auto_init()

        self.assertIn("partner_id", self._definition()[0])

    def test_narrow_index_without_comment_is_replaced(self):
        """The ORM keeps an index without comment as it is: _auto_init must drop the narrow one."""
        self._create_move("FAC-SHARED-003", self.partner_a)
        self._add_index("account_move_unique_name", CORE_DEFINITION)

        self._run_auto_init()

        self.assertIn("partner_id", self._definition()[0])

    def test_existing_wider_index_skips_the_check_and_drops_the_old_marker(self):
        """Update of a database where the previous implementation created both indexes by hand."""
        self._create_move("FAC-OK-001", self.partner_a)
        self._add_index("account_move_unique_name", WIDE_DEFINITION)
        self._add_index("account_move_unique_name_ve", WIDE_DEFINITION)
        AccountMove = type(self.env["account.move"])

        with patch.object(AccountMove, "_check_unique_name_duplicates") as check:
            self._run_auto_init()

        check.assert_not_called()
        self.assertIn("partner_id", self._definition()[0])
        self.assertFalse(index_exists(self.env.cr, "account_move_unique_name_ve"))

    def test_null_partner_id_is_not_a_false_positive(self):
        self._create_move("FAC-NULL-001", None)
        self._create_move("FAC-NULL-001", None)

        self._run_auto_init()

        self.assertTrue(
            index_exists(self.env.cr, "account_move_unique_name"),
            "Moves without partner are not duplicates of each other (as in the postgres index)",
        )


@tagged("post_install", "-at_install", "l10n_ve_accountant", "unique_name_index")
class TestInstalledUniqueNameIndex(TransactionCase):
    """Vendor bills posted against the index the installation left: nothing is dropped or rebuilt."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        usd = cls.env.ref("base.USD")
        cls.company = cls.env["res.company"].create({
            "name": "Unique Name Test Co",
            "currency_id": cls.env.ref("base.VEF").id,
            "foreign_currency_id": usd.id,
            "account_fiscal_country_id": cls.env.ref("base.ve").id,
            "country_id": cls.env.ref("base.ve").id,
        })
        cls.env.user.write({"company_ids": [Command.link(cls.company.id)], "company_id": cls.company.id})
        cls.env = cls.env(context=dict(cls.env.context, allowed_company_ids=cls.company.ids))
        set_rate(cls.env, usd, fields.Date.today(), cls.company, 40.0)
        expense, payable = cls.env["account.account"].create([
            {"name": "Expense", "code": "600000", "account_type": "expense"},
            {"name": "Payable", "code": "210000", "account_type": "liability_payable", "reconcile": True},
        ])
        cls.journal = cls.env["account.journal"].create({
            "name": "Compras", "code": "CUNI", "type": "purchase", "default_account_id": expense.id,
        })
        tax_group = cls.env["account.tax.group"].create({"name": "Exento", "country_id": cls.company.country_id.id})
        sale_tax, purchase_tax = cls.env["account.tax"].create([
            {"name": f"Exento {use}", "amount": 0, "type_tax_use": use, "tax_group_id": tax_group.id}
            for use in ("sale", "purchase")
        ])
        cls.product = cls.env["product.product"].create({
            "name": "Servicio", "type": "service", "property_account_expense_id": expense.id,
            "taxes_id": [Command.set(sale_tax.ids)], "supplier_taxes_id": [Command.set(purchase_tax.ids)],
        })
        cls.vendor_a, cls.vendor_b = cls.env["res.partner"].create([
            {"name": name, "property_account_payable_id": payable.id} for name in ("Proveedor A", "Proveedor B")
        ])

    def _draft_bill(self, vendor, number):
        return self.env["account.move"].create({
            "move_type": "in_invoice",
            "partner_id": vendor.id,
            "journal_id": self.journal.id,
            "name": number,
            "invoice_date": fields.Date.today(),
            "invoice_line_ids": [Command.create({"product_id": self.product.id, "price_unit": 100.0})],
        })

    def _post(self, bill):
        bill.action_post()
        self.env.flush_all()  # the index only acts when the write reaches the database

    def test_two_vendors_share_a_number(self):
        bills = self._draft_bill(self.vendor_a, "00001234") + self._draft_bill(self.vendor_b, "00001234")
        for bill in bills:
            self._post(bill)
        self.assertEqual(bills.mapped("state"), ["posted", "posted"])
        self.assertEqual(bills.mapped("name"), ["00001234", "00001234"], "No number may be changed")

    def test_same_vendor_cannot_repeat_a_number(self):
        first, second = (self._draft_bill(self.vendor_a, "00001234") for _i in range(2))
        self._post(first)
        with self.assertRaises(Exception) as error, mute_logger("odoo.sql_db"):
            self._post(second)
        # l10n_ve_invoice, when installed, rejects it with its own message before the index does
        self.assertIsInstance(error.exception, (UniqueViolation, ValidationError))
        with self.assertRaises(UniqueViolation) as error, mute_logger("odoo.sql_db"):
            self.env.cr.execute("UPDATE account_move SET state = 'posted' WHERE id = %s", [second.id])
        self.assertEqual(error.exception.diag.constraint_name, "account_move_unique_name")
        self.assertEqual((first.state, first.name), ("posted", "00001234"))
        self.assertEqual((second.state, second.name), ("draft", "00001234"), "No number may be changed")
