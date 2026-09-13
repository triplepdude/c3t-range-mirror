"""Turn what a Section Leader typed into a plan file, and refuse anything the range would.

WHY THE COMPOSING HAPPENS HERE and not in the CLI. The CLI collects four or five strings.
If it also assembled the YAML, every quoting bug in it would become a plan file that reads
differently from what the Section Leader saw on screen. So the wizard sends fields, this
writes the file, and then hands the result straight back to the same validator the pull
request will run. What gets stored is by construction a file that validator accepts.

The strings are emitted with json.dumps, which is exact: a JSON string is a valid YAML
double-quoted scalar, and it escapes the quote a drill will sooner or later contain.
"""
import json

try:
    from . import sectionplans
except ImportError:                                   # running from the source tree
    import sectionplans

SECTIONS = ('black', 'gold', 'grey', 'red')


def limits():
    """The numbers the wizard enforces while somebody is typing, from one source."""
    return {'drills': sectionplans.MAX_DRILLS, 'drill_chars': sectionplans.MAX_DRILL_LEN,
            'focus_chars': sectionplans.MAX_FOCUS_LEN, 'notes_chars': sectionplans.MAX_NOTES_LEN,
            'name_chars': sectionplans.MAX_NAME_LEN, 'answer_chars': sectionplans.MAX_ANSWER_LEN,
            'answers': sectionplans.MAX_ANSWERS}


def targets():
    """Every target a plan may name, with the places a flag can go, as the wizard offers them."""
    known = {}
    try:
        import yaml
        from pathlib import Path
        for base in (Path(sectionplans.ROOT), Path(sectionplans.ROOT).parent):
            path = base / 'sections/TARGETS.yml'
            if path.is_file():
                data = yaml.safe_load(path.read_text()) or {}
                for key, entry in (data.get('targets') or {}).items():
                    known[key] = {'summary': (entry or {}).get('summary', ''),
                                  'good_for': (entry or {}).get('good_for', ''),
                                  'ports': (entry or {}).get('ports') or [],
                                  'flag_places': (entry or {}).get('flag_places') or []}
                break
    except Exception:                                 # noqa: BLE001 - a missing list is not an error
        return {}
    return known


def compose(fields):
    """The plan file, as text. Raises ValueError before it raises anything stranger."""
    drills = fields.get('drills')
    if not isinstance(drills, list) or len(drills) != sectionplans.MAX_DRILLS:
        raise ValueError(f'A plan is exactly {sectionplans.MAX_DRILLS} drills')
    target = (fields.get('target') or '').strip() or None
    lines = ['drills:']
    for index, drill in enumerate(drills, 1):
        if isinstance(drill, str):
            drill = {'text': drill, 'verify': 'manual'}
        if not isinstance(drill, dict):
            raise ValueError(f'Drill {index} is not text')
        text = ' '.join(str(drill.get('text', '')).split())
        verify = drill.get('verify', 'manual')
        if verify not in sectionplans.VERIFIERS:
            raise ValueError(f'Drill {index}: a drill is signed off by hand, found as a flag, '
                             'or answered')
        if verify == 'flag' and not target:
            raise ValueError(f'Drill {index} is verified by a flag, so the plan needs a target')
        if verify == 'manual':
            lines.append(f'  - {json.dumps(text)}')
            continue
        lines.append(f'  - text: {json.dumps(text)}')
        lines.append(f'    verify: {verify}')
        if verify == 'flag' and drill.get('where'):
            lines.append(f'    where: {json.dumps(str(drill["where"]))}')
        if verify == 'answer':
            answers = drill.get('answers')
            if isinstance(answers, str):
                answers = [answers]
            if not answers:
                raise ValueError(f'Drill {index} is answered, so it needs at least one answer')
            lines.append('    answers:')
            for answer in answers:
                lines.append(f'      - {json.dumps(str(answer))}')
            if drill.get('exact'):
                lines.append('    exact: true')
    for field in ('focus', 'notes', 'submitted_by'):
        value = ' '.join(str(fields.get(field) or '').split())
        if value:
            lines.append(f'{field}: {json.dumps(value)}')
    if target:
        lines.append(f'target: {json.dumps(target)}')
    if fields.get('range') is False:
        lines.append('range: false')
    return '\n'.join(lines) + '\n'


def validated(fields, section, date):
    """Compose and then prove it: the text stored is text the pull request will accept."""
    body = compose(fields)
    name = f'sections/{date}/{section}.yml'
    try:
        sectionplans.validate_blob(name, body)
    except sectionplans.PlanError as exc:
        raise ValueError(str(exc)) from None
    return body
