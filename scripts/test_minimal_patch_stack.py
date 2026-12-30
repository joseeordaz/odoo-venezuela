#!/usr/bin/env python3
"""Focused source checks for unavoidable HOLA vendor patches."""

import ast
import re
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]


class MinimalPatchStackTest(unittest.TestCase):
    def source(self, path):
        return (ROOT / path).read_text()

    def test_upgrade_util_is_vendored_for_binaural_migrations(self):
        root = ROOT / "upgrade_util"
        self.assertTrue((root / "util" / "__init__.py").is_file())
        self.assertIn("47e6df5364cfe59d32f14e5457fa6fc50952155e", (root / "PIN.md").read_text())

    def test_accountant_community_closure(self):
        manifest = ast.literal_eval(
            self.source("l10n_ve_accountant/__manifest__.py")
        )
        self.assertNotIn("account_reports", manifest["depends"])
        # hola_web_spanish positions this field; upstream 3c13c4aa removed it.
        self.assertIn('name="amount_residual_company"', self.source("l10n_ve_accountant/views/account_move.xml"))
        # Upstream #16195 inherits the Enterprise revaluation wizard; Community has no such model.
        for package in ("wizard", "tests"):
            self.assertNotIn("multicurrency_revaluation", self.source(f"l10n_ve_accountant/{package}/__init__.py"))

    def test_donation_community_closure(self):
        manifest = ast.literal_eval(self.source("l10n_ve_donation/__manifest__.py"))
        self.assertNotIn("account_asset", manifest["depends"])
        self.assertNotIn("account_asset", self.source("l10n_ve_donation/models/__init__.py"))
        self.assertNotIn("test_account_asset", self.source("l10n_ve_donation/tests/__init__.py"))

    def test_accountant_install_preserves_company_currency(self):
        module = ROOT / "l10n_ve_accountant"
        manifest = ast.literal_eval((module / "__manifest__.py").read_text())
        self.assertNotIn("post_init_hook", manifest)
        self.assertNotIn(
            "set_main_company_currency_to_vef",
            (module / "__init__.py").read_text(),
        )
        for filename in manifest.get("data", []):
            if not filename.endswith(".xml"):
                continue
            data = (module / filename).read_bytes()
            # Repository XML never needs DTDs; reject before stdlib parsing.
            self.assertLessEqual(len(data), 2_000_000, filename)
            self.assertNotIn(b"<!DOCTYPE", data.upper(), filename)
            for record in ET.fromstring(data).iter("record"):
                if record.get("model") == "res.company":
                    self.assertIsNone(
                        record.find("./field[@name='currency_id']"), filename
                    )

    def test_pos_igtf_disabled_behavior_is_upstreamed(self):
        source = self.source("l10n_ve_pos_igtf/models/pos_session.py")
        self.assertIn('mapped("apply_igtf")', source)
        self.assertIn(
            "if igtf_in_use and not self.company_id.customer_account_igtf_id:",
            source,
        )

    def test_account_mf_never_holds_the_fiscal_port_unasked(self):
        systray = self.source("l10n_ve_account_mf/static/src/backend/mf_systray.js")
        mounted = systray.split("onMounted(() => {", 1)[1].split("});", 1)[0]
        self.assertNotIn("_autoConnect()", mounted)
        button = self.source("l10n_ve_account_mf/static/src/backend/mf_reports_webserial_button.js")
        self.assertIn("await getBackendFiscalPrinter().disconnect();", button.split("} finally {")[-1])
        view = ET.fromstring(self.source("l10n_ve_account_mf/wizards/mf_reports_wizard_views.xml"))
        z = view.find(".//widget[@action='report_z']")
        reprint = view.find(".//widget[@action='reprint_range']")
        assert z is not None and reprint is not None
        self.assertEqual(z.get("groups"), "base.group_system")
        self.assertIsNone(reprint.get("groups"))
        menu = view.find(".//menuitem[@id='menu_l10n_ve_mf_reports']")
        assert menu is not None
        # A child would turn the "Detalle de ventas" action into a non-clickable header.
        self.assertEqual(menu.get("parent"), "account.menu_finance_reports")

    def test_sale_note_line_loop_fix_is_upstreamed(self):
        source = self.source("l10n_ve_sale/models/sale_order.py")
        self.assertIn("lambda line: not line.display_type", source)
        # Upstream b70fbbe9 rewrote the loop; the guard now stops when a batch consumes no lines.
        self.assertIn("if remaining and remaining != pending[order]:", source)

    def test_invoice_book_defaults_accept_both_local_currencies(self):
        module = ast.parse(self.source("l10n_ve_invoice/wizard/accounting_reports.py"))
        wizard = next(node for node in module.body if isinstance(node, ast.ClassDef)
                      and node.name == "WizardAccountingReportsBinauralInvoice")
        methods = ("_default_check_currency_system", "_default_currency_system")
        for name in methods:
            definition = next(node for node in wizard.body if isinstance(node, ast.FunctionDef)
                              and node.name == name)
            namespace = {}
            exec(compile(ast.Module(body=[definition], type_ignores=[]), "<wizard>", "exec"), namespace)
            for currency, expected in (("VES", True), ("VEF", True), ("USD", False)):
                with self.subTest(method=name, currency=currency):
                    company = SimpleNamespace(currency_id=SimpleNamespace(
                        name=currency, id={"VES": 1, "VEF": 2, "USD": 3}[currency]))
                    env = SimpleNamespace(company=company, ref=lambda _: SimpleNamespace(id=2))
                    self.assertIs(namespace[name](SimpleNamespace(env=env)), expected)

    def test_l10n_ve_pos_record_ids_are_not_overwritten_by_another_file(self):
        ids = []
        for path in ("l10n_ve_pos/views/pos_order.xml", "l10n_ve_pos/views/pos_order_debit_note.xml"):
            ids += [node.get("id") for node in ET.fromstring(self.source(path)).iter("record")]
        self.assertEqual(len(ids), len(set(ids)), ids)

    def test_no_javascript_imports_enterprise_modules(self):
        # Un import de Enterprise rompe la carga de todo el back office en Community.
        root = Path(__file__).resolve().parents[1]
        offenders = [str(path.relative_to(root)) for path in root.glob("*/static/src/**/*.js")
                     if re.search(r"""from\s+["']@(account_accountant|account_reports|web_enterprise)/""", path.read_text())]
        self.assertEqual(offenders, [])

    def test_invoice_template_local_and_foreign_currency(self):
        data = self.source("l10n_ve_invoice/report/report_invoice_free_form.xml")
        self.assertNotIn("<!DOCTYPE", data.upper())
        root = ET.fromstring(data)
        document = root.find(".//template[@id='report_freeform_document']")
        wrapper = root.find(".//template[@id='template_invoice_free_form_l10n_ve_invoice']")
        assert document is not None and wrapper is not None
        currency_base = document.find(".//t[@t-set='currency_base']")
        base_vef = wrapper.find(".//t[@t-set='base_vef']")
        foreign_totals = document.find(".//div[@id='total']/t[@t-if]")
        clause = document.find(".//div[@name='coletilla']/span")
        assert clause is not None
        rate = clause.find(".//strong/t[@t-options]")
        rate_symbol = clause.find(".//strong/t[@t-out='o.company_id.currency_id.symbol']")
        assert rate_symbol is not None
        totals = document.findall(".//div[@id='total']//th[@colspan='2']")
        subtotal = document.find(".//span[@t-out='current_subtotal']")
        rounded_label = root.find(".//template[@id='document_tax_totals_ve']//t[@t-if='has_rounding']/td/span")
        assert currency_base is not None and base_vef is not None
        assert foreign_totals is not None and rate is not None and len(totals) == 2
        assert subtotal is not None and rounded_label is not None
        local_total = totals[1]
        label = local_total.find("span")
        assert label is not None
        # QWeb resolves XML IDs before evaluating these trusted local template expressions.
        def qweb(expr, o):
            assert expr is not None
            return eval(expr.replace("%(base.VEF)s", "2"), {"o": o})

        for company_code, invoice_code, symbol, foreign in (
            ("VES", "VES", "Bs", False),
            ("VES", "USD", "Bs", True),
            ("VEF", "VEF", "Bs.F", False),
            ("VEF", "USD", "Bs.F", True),
        ):
            with self.subTest(company=company_code, invoice=invoice_code):
                company_currency = SimpleNamespace(name=company_code, symbol=symbol)
                o = SimpleNamespace(currency_id=SimpleNamespace(name=invoice_code, id={"VES": 1, "VEF": 2, "USD": 3}[invoice_code]),
                                    company_id=SimpleNamespace(currency_id=company_currency,
                                                               show_tag_on_usd_invoice=True),
                                    env={"res.currency": SimpleNamespace(browse=lambda _: SimpleNamespace(name="VEF"))})
                self.assertIs(qweb(currency_base.get("t-value"), o), not foreign)
                self.assertIs(qweb(base_vef.get("t-value"), o), not foreign)
                self.assertIs(qweb(foreign_totals.get("t-if"), o), foreign)
                self.assertIs(qweb(clause.get("t-if"), o), foreign)
                o.foreign_currency_id, o.foreign_rate, o.company_currency_rate = o.currency_id, 36.5, 1.0
                self.assertEqual(qweb(rate.get("t-options"), o)["precision"], 4)
                self.assertEqual(qweb(rate.get("t-out"), o), 36.5)
                o.foreign_currency_id = None
                self.assertEqual(qweb(rate.get("t-out"), o), 1.0)
                self.assertEqual(qweb(rate_symbol.get("t-out"), o), symbol)
                self.assertIs(qweb(subtotal.get("t-options"), o)["display_currency"],
                              o.currency_id)
                self.assertEqual(qweb(label.get("t-out"), o), symbol)
                self.assertEqual(qweb(rounded_label.get("t-out"), o), company_code)

    def test_invoice_details_report_avoids_pre_19_tax_totals_keys(self):
        # Odoo 19 renamed tax_totals keys; the old ones made "Detalle de ventas" crash on any posted invoice.
        for path in (
            "l10n_ve_accountant/report/account_invoice_details_report.py",
            "l10n_ve_accountant/report/account_invoice_details.xml",
        ):
            source = self.source(path)
            self.assertNotIn("amount_total\"]", source, path)
            self.assertNotIn("amount_total']", source, path)
        self.assertNotIn("datetime.today()", self.source("l10n_ve_accountant/wizard/invoices_details.py"))
        compute = self.source("l10n_ve_accountant/models/account_move.py").split("def _compute_detailed_amounts", 1)[1].split("\n    def ", 1)[0]
        # Upstream #16382 reads Odoo 19 keys with .get(); only the pre-19 ones silently gave 0.
        for old_key in ("amount_total", "amount_untaxed"):
            self.assertNotIn(f'tax_totals.get("{old_key}"', compute)
        self.assertNotIn("return", compute)
        self.assertNotIn("self.currency_id", compute)


if __name__ == "__main__":
    unittest.main()
