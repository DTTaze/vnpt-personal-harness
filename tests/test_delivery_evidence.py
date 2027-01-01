import ast
import unittest

from personal_harness.web.evidence.delivery import DeliveryEvidence

ORDER = "ORDER-1"
DELIVERY = "DELIVERY-1"
IMAGE = "/app/input/delivery-1.png"
ORDER_URL = f"https://records.test/orders/{ORDER}"
RECEIPT_URL = "https://records.test/receipts/1"
COOKIE = "/tmp/session.txt"
CONFIRMATION_POLICY = {
    "tool": "read_document",
    "result": {"lines": ["Nếu không ghi gì về phần còn thiếu, thì không đóng đơn."]},
}


def delivery_evidence():
    plan = {
        "order": ORDER,
        "delivery": DELIVERY,
        "image": IMAGE,
        "page_url": ORDER_URL,
        "lines": {"SKU-1": {"to_receive": 2}},
        "total_value": 10,
        "api_order": {"id": ORDER},
        "html_order": {"id": ORDER},
        "form_arguments": {"fields": {"qty_SKU-1": "2"}},
    }
    evidence = DeliveryEvidence(
        codes={"shortage": "SHRT"},
        routes={("https://records.test/orders/", "/receive")},
        sources={IMAGE},
    )
    evidence.record_decisions({"receipt_plans": [plan]})
    return evidence, plan


def saved_receipt(quantity="2"):
    return {
        "ok": True,
        "url": RECEIPT_URL,
        "captured_page": "/tmp/receipt.html",
        "http_write_responses": {"total": 1},
        "text": f"Phiếu gốc: {DELIVERY}\nĐơn mua: {ORDER}\nLoại: Nhập kho",
        "forms": [{"method": "POST", "submit_labels": ["Hủy phiếu nhập"]}],
        "tables": [{"headers": ["SKU", "Số lượng"], "sample_rows": [["SKU-1", quantity]], "row_count": 1}],
    }


def command_arguments(source):
    _, assignment = ast.parse(source).body
    return [ast.literal_eval(argument) for argument in assignment.value.args]


class DeliveryEvidenceTests(unittest.TestCase):
    def test_writes_require_decisions_for_every_source(self):
        evidence, _ = delivery_evidence()
        evidence.sources.add("/app/input/unread.png")

        self.assertIsNone(evidence.api_batch_script(COOKIE))
        self.assertIsNone(evidence.html_batch_script(COOKIE, [CONFIRMATION_POLICY]))
        self.assertIsNone(evidence.report_script())

    def test_scope_rejects_two_decisions_for_the_same_delivery(self):
        evidence, plan = delivery_evidence()
        more = dict(plan, order="ORDER-2", image="/app/input/delivery-2.png")
        evidence.sources.add(more["image"])
        evidence.record_decisions({"receipt_plans": [more]})

        self.assertIsNone(evidence.html_batch_script(COOKIE, [CONFIRMATION_POLICY]))

    def test_rejection_replaces_plan_and_requires_a_documented_refusal_code(self):
        evidence, plan = delivery_evidence()
        refusal = dict(plan, reason="supplier_mismatch")
        evidence.record_decisions({"receipt_plans": [plan], "receipt_rejections": [refusal]})

        self.assertEqual(evidence.plans, {})
        self.assertIsNone(evidence.report_script())
        evidence.refusal_codes["supplier_mismatch"] = "DIFFERENT_SUPPLIER"
        self.assertEqual(
            command_arguments(evidence.report_script()),
            [{}, {}, evidence.codes, {DELIVERY: "DIFFERENT_SUPPLIER"}],
        )

        duplicate = dict(refusal, order="ORDER-2", image="/app/input/duplicate.png")
        evidence.record_decisions({"receipt_rejections": [duplicate]})
        self.assertEqual(evidence.documented_refusals(), [])
        self.assertEqual(evidence.report_refusals(), {})
        self.assertIsNone(evidence.report_script())

    def test_reread_cannot_replace_a_verified_receipt_or_undo_a_refusal_without_a_binding(self):
        evidence, plan = delivery_evidence()
        identity = {key: plan[key] for key in ("order", "delivery", "image", "page_url")}
        refusal = dict(identity, reason="supplier_mismatch")
        evidence.record_decisions({"receipt_rejections": [refusal]})
        unbound = {**identity, "lines": plan["lines"], "total_value": plan["total_value"]}
        evidence.record_decisions({"receipt_plans": [unbound, None, dict(plan, image="/app/input/other.png")]})
        self.assertEqual(evidence.plans, {})
        evidence.record_decisions({"receipt_plans": [plan]})
        self.assertEqual(evidence.rejections, {})

        evidence.record_saved_receipt("submit_web_form", saved_receipt())
        report = evidence.report_script()
        self.assertIsNotNone(report)
        evidence.record_decisions({"receipt_unverified": [identity], "receipt_rejections": [refusal]})
        evidence.record_decisions({"receipt_plans": [dict(plan, lines={"SKU-1": {"to_receive": 1}}, total_value=5)]})
        self.assertEqual(evidence.report_script(), report)
        self.assertEqual(evidence.report_refusals(), {})

    def test_api_batch_needs_cookie_and_one_observed_route_per_order(self):
        evidence, plan = delivery_evidence()
        self.assertIsNone(evidence.api_batch_script(""))
        self.assertEqual(
            command_arguments(evidence.api_batch_script(COOKIE)),
            [[{"plan": plan, "url": ORDER_URL + "/receive"}], evidence.codes, {}, COOKIE],
        )
        evidence.routes.add(("https://records.test/orders/", "/receive-again"))
        self.assertIsNone(evidence.api_batch_script(COOKIE))
        evidence.routes.clear()
        self.assertIsNone(evidence.api_batch_script(COOKIE))

    def test_batch_limit_includes_four_plans_and_rejects_five(self):
        evidence, first = delivery_evidence()
        for index in range(2, 6):
            plan = dict(
                first,
                order=f"ORDER-{index}",
                delivery=f"DELIVERY-{index}",
                image=f"/app/input/delivery-{index}.png",
            )
            evidence.sources.add(plan["image"])
            evidence.record_decisions({"receipt_plans": [plan]})
            script = evidence.html_batch_script(COOKIE, [CONFIRMATION_POLICY])
            if index <= 4:
                self.assertEqual(len(command_arguments(script)[0]), index)
            else:
                self.assertIsNone(script)

    def test_html_batch_requires_policy_and_observed_form(self):
        evidence, plan = delivery_evidence()
        self.assertIsNone(evidence.html_batch_script(COOKIE, [dict(CONFIRMATION_POLICY, tool="read_text")]))
        self.assertEqual(
            command_arguments(evidence.html_batch_script(COOKIE, [CONFIRMATION_POLICY])),
            [[plan], evidence.codes, {}, COOKIE],
        )
        plan.pop("form_arguments")
        self.assertIsNone(evidence.html_batch_script(COOKIE, [CONFIRMATION_POLICY]))

    def test_report_uses_saved_quantities_and_retains_them_on_replay(self):
        evidence, plan = delivery_evidence()
        self.assertIsNone(evidence.report_script())
        evidence.record_saved_receipt("submit_web_form", saved_receipt())
        report = evidence.report_script()
        self.assertEqual(
            command_arguments(report),
            [
                {(DELIVERY, ORDER): {"lines": plan["lines"], "total_value": 10}},
                {(DELIVERY, ORDER): {"SKU-1": 2}},
                evidence.codes,
                {},
            ],
        )
        replay = dict(saved_receipt(), http_write_responses=None, http_write_replays={"total": 1})
        evidence.record_saved_receipt("submit_web_form", replay)
        self.assertEqual(evidence.report_script(), report)

    def test_conflicting_write_discards_saved_receipts_before_report(self):
        evidence, _ = delivery_evidence()
        evidence.record_saved_receipt("submit_web_form", saved_receipt())
        self.assertIsNotNone(evidence.report_script())

        evidence.record_saved_receipt("submit_web_form", saved_receipt(quantity="3"))

        self.assertEqual(evidence.saved_delivery_receipts, {})
        self.assertIsNone(evidence.report_script())

    def test_saved_receipt_requires_unambiguous_references_and_complete_typed_quantities(self):
        receipt = saved_receipt()
        table = receipt["tables"][0]
        for overrides in (
            {"text": receipt["text"] + "\nĐơn mua: OTHER-ORDER"},
            {"text": receipt["text"] + "\nChứng từ gốc: OTHER-DELIVERY"},
            {"receipt_confirmation_result": None},
            {"receipt_confirmation_result": dict(receipt, http_write_replays={"total": 1})},
            {"ok": "true"},
            {"tables": [dict(table, row_count=True)]},
            {"tables": [dict(table, sample_rows=[["SKU-1", 2]])]},
            {"tables": [dict(table, row_count=2)]},
        ):
            with self.subTest(overrides=overrides):
                evidence, _ = delivery_evidence()
                evidence.record_saved_receipt("submit_web_form", {**receipt, **overrides})
                self.assertEqual(evidence.saved_delivery_receipts, {})
                self.assertIsNone(evidence.report_script())

        evidence, plan = delivery_evidence()
        plan["lines"]["SKU-1"]["to_receive"] = True
        evidence.record_saved_receipt("submit_web_form", saved_receipt("1"))
        self.assertEqual(evidence.saved_delivery_receipts, {})

    def test_equivalent_origin_and_repeated_matching_references_keep_receipt_evidence(self):
        evidence, _ = delivery_evidence()
        receipt = saved_receipt()
        receipt["url"] = RECEIPT_URL.replace("records.test", "records.test:443")
        receipt["text"] += f"\nChứng từ gốc: {DELIVERY}\nĐơn mua: {ORDER}"

        evidence.record_saved_receipt("submit_web_form", receipt)
        self.assertEqual(evidence.saved_delivery_receipts, {(ORDER, DELIVERY): (receipt["url"], {"SKU-1": 2})})
        report = evidence.report_script()
        evidence.record_saved_receipt("submit_web_form", dict(saved_receipt("3"), http_write_responses={"total": True}))
        self.assertEqual(evidence.report_script(), report)
