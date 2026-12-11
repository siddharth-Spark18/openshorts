from types import SimpleNamespace

import pytest

import factory_story


def test_selects_candidate_less_like_recent_ideas():
    choices = ['The boss schedules another pointless meeting', 'An intern misreads the lunch menu']
    assert factory_story.choose_fresh_idea(choices, ['The boss schedules another pointless meeting']) == choices[1]


def test_automatic_script_requires_enough_dialogue_and_two_speakers():
    with pytest.raises(ValueError):
        factory_story.validate_automatic_script('Boss: Hello.\nWorker: Hello.')
    factory_story.validate_automatic_script(
        'Boss: This meeting could have been an email to the team.\n'
        'Worker: Then why did you book the room all afternoon?\n'
        'Boss: I need a meeting to write that email.\n'
        'Worker: I will put that in the meeting notes.')


def test_automatic_script_rejects_repeated_long_dialogue():
    with pytest.raises(ValueError, match='repeat'):
        factory_story.validate_automatic_script(
            'Boss: We need to discuss this very important deadline today.\n'
            'Worker: I have already finished all of the work.\n'
            'Boss: We need to discuss this very important deadline today.\n'
            'Worker: Then why did you tell me to hurry?')


@pytest.mark.parametrize('output', [
    'not json',
    '["Only one idea"]',
    '["Same funny idea", "Same funny idea", "Another funny idea"]',
    '["A", "Second funny idea", "Third funny idea"]',
])
def test_idea_generation_rejects_invalid_model_output(monkeypatch, output):
    closed = []
    client = SimpleNamespace(models=SimpleNamespace(generate_content=lambda **kwargs: SimpleNamespace(text=output)),
                             close=lambda: closed.append(True))
    monkeypatch.setattr(factory_story.genai, 'Client', lambda **kwargs: client)
    with pytest.raises(ValueError):
        factory_story.generate_ideas('Dry office humor', 3, 'key')
    assert closed == [True]


def test_idea_generation_uses_style_and_closes_client(monkeypatch):
    calls, closed = [], []
    def generate_content(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(text='["A chaotic staff meeting", "A lunch break mixup", "An unexpected promotion"]')
    client = SimpleNamespace(models=SimpleNamespace(generate_content=generate_content), close=lambda: closed.append(True))
    monkeypatch.setattr(factory_story.genai, 'Client', lambda **kwargs: client)
    assert len(factory_story.generate_ideas('Dry humor', 3, 'key')) == 3
    assert 'Dry humor' in calls[0]['contents']
    assert closed == [True]


def test_story_generation_retries_transient_server_errors(monkeypatch):
    from google.genai import errors
    calls, delays, closed = [], [], []
    def generate_content(**kwargs):
        calls.append(kwargs)
        if len(calls) < 3:
            raise errors.ServerError(503, {'error': {'message': 'unavailable'}})
        return SimpleNamespace(text='["A chaotic staff meeting"]')
    client = SimpleNamespace(models=SimpleNamespace(generate_content=generate_content), close=lambda: closed.append(True))
    monkeypatch.setattr(factory_story.genai, 'Client', lambda **kwargs: client)
    monkeypatch.setattr(factory_story.time, 'sleep', delays.append)
    assert factory_story.generate_ideas('Dry humor', 1, 'key') == ['A chaotic staff meeting']
    assert len(calls) == 3 and delays == [2, 4] and closed == [True]


def test_story_generation_stops_after_bounded_server_retries(monkeypatch):
    from google.genai import errors
    calls, closed = [], []
    def fail(**kwargs):
        calls.append(1)
        raise errors.ServerError(503, {'error': {'message': 'unavailable'}})
    client = SimpleNamespace(models=SimpleNamespace(generate_content=fail), close=lambda: closed.append(True))
    monkeypatch.setattr(factory_story.genai, 'Client', lambda **kwargs: client)
    monkeypatch.setattr(factory_story.time, 'sleep', lambda delay: None)
    with pytest.raises(errors.ServerError):
        factory_story.generate_script('A staff meeting', 'key')
    assert len(calls) == 4 and closed == [True]


def test_mystery_generation_requests_grounded_opening_and_resolved_clues(monkeypatch):
    calls = []
    def generate_content(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(text='Title: Mystery\nA: The door is open.\nB: It was locked.')
    client = SimpleNamespace(models=SimpleNamespace(generate_content=generate_content), close=lambda: None)
    monkeypatch.setattr(factory_story.genai, 'Client', lambda **kwargs: client)
    factory_story.generate_script('A locked room with a clue', 'key', content_type='mystery_stories')
    prompt = calls[0]['contents']
    assert 'first spoken line' in prompt
    assert 'two distinct concrete clues' in prompt
    assert 'resolution supported by those clues' in prompt


def test_workplace_story_prompts_keep_short_conflict_and_payoff_guidance(monkeypatch):
    calls = []
    def generate_content(**kwargs):
        calls.append(kwargs)
        if kwargs['config'].response_mime_type == 'application/json':
            return SimpleNamespace(text='["A manager cancels a raise and the employee changes the schedule"]')
        return SimpleNamespace(text='Title: The raise\nBoss: No raise this year.\nWorker: Then no overtime either.')
    client = SimpleNamespace(models=SimpleNamespace(generate_content=generate_content), close=lambda: None)
    monkeypatch.setattr(factory_story.genai, 'Client', lambda **kwargs: client)

    factory_story.generate_ideas('Dry humor', 1, 'key')
    factory_story.generate_script('A denied raise', 'key')
    assert 'concrete request, decision, or consequence' in calls[0]['contents']
    assert 'first spoken line' in calls[1]['contents']
    assert 'without the title or backstory' in calls[1]['contents']
    assert 'without explaining the joke or adding a spoken request' in calls[1]['contents']
