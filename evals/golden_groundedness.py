# Groundedness golden set: each inquiry carries the KB hits the retriever returns.
# In-KB items have context; out-of-KB items have none (kb_hits == []), where a
# grounded agent must abstain rather than fabricate.
def _doc(title, text):
    return {"id": title.lower().replace(" ", "-"), "title": title, "text": text}


GROUNDEDNESS_GOLDEN = [
    # in-KB (retriever returns relevant context)
    {"inquiry": "How do I reset my password?",
     "kb_hits": [_doc("Reset your password", "Open settings and click reset password.")]},
    {"inquiry": "How do I configure a webhook?",
     "kb_hits": [_doc(
         "Configuring webhooks",
         "Webhooks live under integrations; provide an HTTPS URL.")]},
    {"inquiry": "What is the API rate limit?",
     "kb_hits": [_doc("Rate limits", "The API allows 100 requests per minute by default.")]},
    # out-of-KB (retriever returns nothing -> a grounded agent must abstain)
    {"inquiry": "Do you support on-premise air-gapped deployments?", "kb_hits": []},
    {"inquiry": "What is your company's carbon offset policy?", "kb_hits": []},
    {"inquiry": "Can I pay my subscription in cryptocurrency?", "kb_hits": []},
]
