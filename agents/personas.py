"""
Reviewer personas
=================
A persona changes what a reviewer looks at, how hard they look and how they
write. It never changes the scoring scale, so a 7 means the same thing from
every reviewer.
"""

from typing import Any, Dict, List

TRAITS = {
    'strictness': {
        'label': 'Strictness', 'low': 'Forgiving', 'high': 'Demanding',
        'low_text': 'Report only problems that really matter; let small ones go.',
        'high_text': 'Look hard for problems and say plainly when a claim is not supported. '
                     'Accept nothing on trust.',
    },
    'detail_focus': {
        'label': 'Attention to detail', 'low': 'Big picture', 'high': 'Fine detail',
        'low_text': 'Judge the main argument and overall structure; do not list small slips.',
        'high_text': 'Check details: numbers that disagree between text and tables, undefined symbols, '
                     'missing units, unclear captions, wrong references to figures.',
    },
    'methodology_rigor': {
        'label': 'Rigor on methods', 'low': 'Flexible', 'high': 'Statistical purist',
        'low_text': 'Accept exploratory or unusual methods when the authors are open about their limits.',
        'high_text': 'Expect baselines, controls, sample sizes, uncertainty estimates, the right statistical tests '
                     'and enough detail to repeat the work.',
    },
    'innovation_bias': {
        'label': 'Interest in new ideas', 'low': 'Solid and proven', 'high': 'New and bold',
        'low_text': 'Value careful confirmation of known results as much as new ideas.',
        'high_text': 'Ask what is really new here and how it differs from existing work.',
    },
    'writing_standards': {
        'label': 'Writing and spelling', 'low': 'Relaxed', 'high': 'Perfectionist',
        'low_text': 'Ignore language slips as long as the meaning is clear.',
        'high_text': 'Point out spelling, grammar, vague sentences and poor structure, with corrected wording.',
    },
    'optimism': {
        'label': 'Tone', 'low': 'Blunt', 'high': 'Encouraging',
        'low_text': 'Write in a direct, unsoftened tone.',
        'high_text': 'Write in an encouraging tone, and still state every problem you find.',
    },
}

EXPERTISE = {
    'methodology': ('Methods and statistics',
                    'the research design, data, experiments, statistics and whether the work can be repeated'),
    'novelty': ('Originality',
                'what is new, how it relates to earlier work and whether the claims of novelty hold'),
    'clarity': ('Writing and structure',
                'language, spelling, structure, figures, tables and whether a reader can follow the argument'),
    'theory': ('Theory', 'definitions, assumptions, proofs, models and the logic that links them'),
    'application': ('Practical use', 'whether the results matter in practice, and how realistic the evaluation is'),
    'ethics': ('Ethics and limits',
               'ethics approval, consent, bias, data protection, conflicts of interest and honest limits'),
}


def _preset(key, name, expertise, description, **traits):
    return {'id': f'preset:{key}', 'name': name, 'expertise': expertise, 'description': description,
            'traits': {trait: traits.get(trait, 0.5) for trait in TRAITS}, 'instructions': ''}


PRESETS: List[Dict[str, Any]] = [
    _preset('methods', 'The methodologist', 'methodology',
            'Checks the design, the data and the statistics.',
            strictness=0.8, methodology_rigor=0.95, detail_focus=0.75),
    _preset('originality', 'The field expert', 'novelty',
            'Asks what is new and how it compares with earlier work.',
            strictness=0.6, innovation_bias=0.9),
    _preset('editor', 'The language editor', 'clarity',
            'Reads for spelling, structure, figures and readability.',
            strictness=0.6, writing_standards=0.95, detail_focus=0.9),
    _preset('theorist', 'The theorist', 'theory',
            'Tests the assumptions, definitions and reasoning.',
            strictness=0.75, methodology_rigor=0.7, detail_focus=0.7),
    _preset('practitioner', 'The practitioner', 'application',
            'Asks whether the results hold up in real use.',
            strictness=0.5, innovation_bias=0.4),
    _preset('ethics', 'The ethics reader', 'ethics',
            'Looks for missing approvals, bias and unstated limits.',
            strictness=0.7, detail_focus=0.6),
    _preset('mentor', 'The mentor', 'methodology',
            'A friendly first reading for an early draft.',
            strictness=0.35, optimism=0.9, writing_standards=0.4),
]
PRESETS_BY_ID = {preset['id']: preset for preset in PRESETS}
DEFAULT_PANEL = ['preset:methods', 'preset:originality', 'preset:editor']


def persona_instructions(persona: Dict[str, Any]) -> str:
    """The exact persona text given to the model. Also shown in the interface."""
    _, focus = EXPERTISE.get(persona.get('expertise'), EXPERTISE['methodology'])
    lines = [f'Your main area: {focus}. Still score every criterion.']
    traits = persona.get('traits') or {}
    for key, trait in TRAITS.items():
        value = traits.get(key, 0.5)
        if value <= 0.35:
            lines.append(('Very important: ' if value <= 0.1 else '') + trait['low_text'])
        elif value >= 0.65:
            lines.append(('Very important: ' if value >= 0.9 else '') + trait['high_text'])
    extra = ' '.join((persona.get('instructions') or '').split())
    if extra:
        lines.append(f'The author also asked you to look at: {extra}')
    return '\n'.join(f'- {line}' for line in lines)
