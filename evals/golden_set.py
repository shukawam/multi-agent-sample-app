# Golden routing set: inquiry -> the specialist route that should handle it.
ROUTING_GOLDEN = [
    {"inquiry": "I can't log in, password reset isn't working", "expected_route": "tech"},
    {"inquiry": "My webhook returns a 500 error", "expected_route": "tech"},
    {"inquiry": "How do I configure the API rate limit?", "expected_route": "tech"},
    {"inquiry": "Why was I charged twice this month?", "expected_route": "billing"},
    {"inquiry": "I need a copy of invoice inv-1002", "expected_route": "billing"},
    {"inquiry": "Cancel my subscription and refund the last payment", "expected_route": "billing"},
    {"inquiry": "I want to return order ord-100", "expected_route": "returns"},
    {"inquiry": "The item I received is damaged, how do I send it back?",
     "expected_route": "returns"},
    {"inquiry": "Where is my refund for the returned gadget?", "expected_route": "returns"},
]
