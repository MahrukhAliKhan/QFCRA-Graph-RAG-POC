"""
Query Classifier for routing to appropriate retrieval strategy.

- RA.XXXX → Graph lookup (rule-specific)
- "define" or "what is" → Definition lookup
- "list rules under" → Graph traversal
- General topic → Hybrid retrieval
"""
#Import necessary libraries
import re
from enum import Enum
from typing import NamedTuple

#QueryType is used to classify the query
class QueryType(str, Enum):
    RULE_SPECIFIC = "rule_specific"
    DEFINITION = "definition"
    LIST_RULES = "list_rules"
    GENERAL = "general"

#ClassificationResult is used to store the classification result
class ClassificationResult(NamedTuple):
    query_type: QueryType
    rule_id: str | None
    definition_term: str | None
    chapter_or_section: str | None


RULE_PATTERN = re.compile(r"\bRA\.(\d+)\b", re.IGNORECASE)
DEFINITION_PATTERNS = [
    re.compile(r"\b(?:define|definition of|what is|what does)\s+[\"']?([A-Za-z][A-Za-z0-9\s\-]+)[\"']?\s*(?:\s+mean)?", re.IGNORECASE),
    re.compile(r"[\"']([A-Za-z][A-Za-z0-9\s\-]+)[\"']\s+means?", re.IGNORECASE),
]
LIST_RULES_PATTERNS = [
    re.compile(r"list\s+(?:all\s+)?rules?\s+(?:under|in)\s+(.+?)(?:\?|$)", re.IGNORECASE),
    re.compile(r"rules?\s+(?:under|in)\s+(.+?)(?:\?|$)", re.IGNORECASE),
    re.compile(r"what\s+rules?\s+(?:are\s+)?(?:under|in)\s+(.+?)(?:\?|$)", re.IGNORECASE),
]

#Classify Query function: Classifies the query and extracts relevant identifiers.
def classify_query(query: str) -> ClassificationResult:
    """
    Classify user query and extract relevant identifiers.
    Returns QueryType and any extracted IDs (rule_id, definition_term, chapter/section).
    """
    query = query.strip()
    q_lower = query.lower()

    # 1. Rule-specific: RA.XXXX
    rule_match = RULE_PATTERN.search(query)
    if rule_match:
        rule_id = f"RA.{rule_match.group(1)}"
        return ClassificationResult(QueryType.RULE_SPECIFIC, rule_id, None, None)

    # 2. Definition lookup
    for pattern in DEFINITION_PATTERNS:
        match = pattern.search(query)
        if match:
            term = match.group(1).strip().strip('"\'')
            if len(term) > 2:
                return ClassificationResult(QueryType.DEFINITION, None, term, None)

    # 3. List rules under chapter/section
    for pattern in LIST_RULES_PATTERNS:
        match = pattern.search(query)
        if match:
            target = match.group(1).strip()
            # Normalize: "Chapter 2" -> "Chapter 2", "Section 3" -> "Section 3"
            if "chapter" in target.lower():
                ch_match = re.search(r"chapter\s+(\d+|[IVXLCDM]+)", target, re.IGNORECASE)
                if ch_match:
                    return ClassificationResult(QueryType.LIST_RULES, None, None, f"Chapter {ch_match.group(1)}")
            if "section" in target.lower():
                sec_match = re.search(r"section\s+(\d+|[IVXLCDM]+)", target, re.IGNORECASE)
                if sec_match:
                    return ClassificationResult(QueryType.LIST_RULES, None, None, f"Section {sec_match.group(1)}")
            return ClassificationResult(QueryType.LIST_RULES, None, None, target)

    # 4. General topic → Hybrid retrieval
    return ClassificationResult(QueryType.GENERAL, None, None, None)
