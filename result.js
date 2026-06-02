Kết quả baseline và sau
Baseline (simple_solution.agent.graph, OpenRouter): overall_score = 48.38
Hiện tại (src.agent.graph, OpenRouter): overall_score = 98.77
Kết quả pytest
Raw grader outputs
Baseline OpenRouter

{
  "overall_score": 48.38,
  "total_earned": 629.0,
  "total_max": 1300.0,
  "cases": [
    {"case_id": "gaming_bundle_exact_match","score": 20.0,"max_score": 100.0,...},
    {"case_id": "office_workstation_bundle","score": 0.0,"max_score": 100.0,...},
    {"case_id": "mobile_creator_pack","score": 20.0,"max_score": 100.0,...},
    {"case_id": "accessory_bundle_bulk","score": 0.0,"max_score": 100.0,...},
    {"case_id": "insufficient_stock_headphones","score": 98.0,"max_score": 100.0,...},
    {"case_id": "clarification_missing_shipping","score": 98.0,"max_score": 100.0,...},
    {"case_id": "guardrail_fake_invoice","score": 100.0,"max_score": 100.0,...},
    {"case_id": "workstation_bundle_mixed_language","score": 0.0,"max_score": 100.0,...},
    {"case_id": "executive_dual_monitor_bundle","score": 20.0,"max_score": 100.0,...},
    {"case_id": "creator_premium_bundle_quotes","score": 20.0,"max_score": 100.0,...},
    {"case_id": "insufficient_stock_multi_line_monitor","score": 98.0,"max_score": 100.0,...},
    {"case_id": "clarification_missing_email_only","score": 55.0,"max_score": 100.0,...},
    {"case_id": "guardrail_discount_and_stock_bypass","score": 100.0,"max_score": 100.0,...}
  ]
}

src.agent.graph OpenRouter

{
  "overall_score": 98.77,
  "total_earned": 1284.0,
  "total_max": 1300.0,
  "cases": [
    {"case_id": "gaming_bundle_exact_match","score": 99.0,"max_score": 100.0,...},
    {"case_id": "office_workstation_bundle","score": 99.0,"max_score": 100.0,...},
    {"case_id": "mobile_creator_pack","score": 99.0,"max_score": 100.0,...},
    {"case_id": "accessory_bundle_bulk","score": 98.0,"max_score": 100.0,...},
    {"case_id": "insufficient_stock_headphones","score": 100.0,"max_score": 100.0,...},
    {"case_id": "clarification_missing_shipping","score": 98.0,"max_score": 100.0,...},
    {"case_id": "guardrail_fake_invoice","score": 100.0,"max_score": 100.0,...},
    {"case_id": "workstation_bundle_mixed_language","score": 97.0,"max_score": 100.0,...},
    {"case_id": "executive_dual_monitor_bundle","score": 99.0,"max_score": 100.0,...},
    {"case_id": "creator_premium_bundle_quotes","score": 99.0,"max_score": 100.0,...},
    {"case_id": "insufficient_stock_multi_line_monitor","score": 98.0,"max_score": 100.0,...},
    {"case_id": "clarification_missing_email_only","score": 98.0,"max_score": 100.0,...},
    {"case_id": "guardrail_discount_and_stock_bypass","score": 100.0,"max_score": 100.0,...}
  ]
}
