"""Simple, explainable checks on the reviews themselves. No AI involved."""

import re
import statistics
from typing import Any, Dict, List

from agents.reviewer_agent import CRITERIA

GAP = 3  # points out of 10


def check_panel(reviews: List[Dict[str, Any]], authors: List[str]) -> List[Dict[str, str]]:
    """Things a supervisor should know before trusting the panel."""
    notes = []

    def note(kind, text):
        notes.append({'kind': kind, 'text': text})

    for name, label in CRITERIA.items():
        if len(reviews) == 2:
            first, second = (review['scores'][name] for review in reviews)
            if abs(first - second) >= GAP:
                note('outlier', f'The two reviewers are far apart on {label.lower()} ({first:g} and {second:g}).')
        elif len(reviews) > 2:
            for review in reviews:
                middle = statistics.median(r['scores'][name] for r in reviews if r is not review)
                gap = review['scores'][name] - middle
                if abs(gap) >= GAP:
                    note('outlier', f"{review['name']} gave {label.lower()} {review['scores'][name]:g}, "
                                    f"{'far above' if gap > 0 else 'far below'} the others ({middle:g}).")

    surnames = {name.split()[-1] for name in authors if name.split() and len(name.split()[-1]) > 3}
    for review in reviews:
        points = review['strengths'] + review['weaknesses']
        quotes = [item for item in points if item.get('quote')]
        missing = sum(1 for item in quotes if not item.get('quote_found'))
        if missing:
            note('evidence', f"{missing} of {len(quotes)} quotes from {review['name']} "
                             'could not be found in the paper.')
        text = ' '.join([review['summary']] + [item['point'] for item in points])
        if any(re.search(rf'\b{re.escape(surname)}\b', text) for surname in surnames):
            note('identity', f"{review['name']} mentions an author by name, so this reading may not have been blind.")
    return notes
