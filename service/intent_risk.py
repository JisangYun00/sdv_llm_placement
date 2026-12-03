"""Conservative Korean intent-risk heuristics. No dataset IDs, labels or expected answers."""
import re

# Broad linguistic cues, not exact scenario strings. This is a screening heuristic,
# not calibrated confidence or a proof of semantic correctness.
CUES = (
    ('conditional_intent', r'다면|으면|라면|일 때|할 때|인 경우|할 경우|에 따라|아니면|경우에'),
    ('subjective_or_implicit_intent', r'불편|불쾌|답답|쾌적|선선|시원|따뜻|춥|덥|적당|알아서|편하게|좋아하는|평소|준비|느낌|상태에 맞|맞춰서'),
    ('relative_or_contextual_intent', r'조금|더\s|덜\s|그대로|아까|지난번|원래|이전|다시|그거|저거|이거|만약|빼고|제외|말고|하지\s*마'),
)


def risk_reason(request, response):
    """Only takes observable request and candidate response. Never takes scenario metadata."""
    for reason, pattern in CUES:
        if re.search(pattern, request):
            return reason
    if response.get('response_type') in ('clarify', 'reject', 'no_change'):
        return 'nonexecution_requires_review'
    return None
