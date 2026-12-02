import factory_metadata
import factory_story
from google import genai


def test_fallback_uses_script_title_without_revealing_the_idea(monkeypatch):
    monkeypatch.setattr(factory_metadata.jobs_db, 'get_setting', lambda key: None)
    monkeypatch.delenv('GEMINI_API_KEY', raising=False)
    script = 'Title: The awkward meeting\nBoss: Welcome.\nIntern: The surprise ending.'
    youtube = factory_metadata.generate('The surprise ending', script, 'youtube')
    instagram = factory_metadata.generate('The surprise ending', script, 'instagram')
    assert 'The awkward meeting' in youtube['title']
    assert 'The surprise ending' not in youtube['description']
    assert 'The surprise ending' not in instagram['caption']
    assert '#OfficeComedy' in instagram['caption']


def test_fallback_without_title_is_bounded(monkeypatch):
    monkeypatch.setattr(factory_metadata.jobs_db, 'get_setting', lambda key: None)
    monkeypatch.delenv('GEMINI_API_KEY', raising=False)
    result = factory_metadata.generate('a' * 2000, 'Boss: Hello.', 'youtube')
    assert len(result['title']) <= 100
    assert result['title'] == 'An office comedy skit #Shorts'


def test_model_output_is_used_and_invalid_output_falls_back(monkeypatch):
    monkeypatch.setattr(factory_metadata.jobs_db, 'get_setting', lambda key: 'test-key')
    class Client:
        def close(self):
            pass
    monkeypatch.setattr(genai, 'Client', lambda **kwargs: Client())
    class Result:
        text = '{"title":"The awkward meeting", "description":"Office comedy #WorkplaceHumor"}'
    monkeypatch.setattr(factory_story, '_generate_with_retry', lambda client, **kwargs: Result())
    result = factory_metadata.generate('idea', 'Title: A meeting\nBoss: Hello.', 'youtube')
    assert result['title'] == 'The awkward meeting'
    Result.text = '{"title":"x", "description":"https://example.com"}'
    result = factory_metadata.generate('idea', 'Title: A meeting\nBoss: Hello.', 'youtube')
    assert result['title'] == 'A meeting #Shorts'


def test_mystery_fallback_is_fiction_and_not_office(monkeypatch):
    monkeypatch.setattr(factory_metadata.jobs_db, 'get_setting', lambda key: None)
    monkeypatch.delenv('GEMINI_API_KEY', raising=False)
    result = factory_metadata.generate('A mystery', 'Title: The Locked Room\nA: Hello.', 'youtube', content_type='mystery_stories')
    assert 'fictional' in result['description']
    assert 'Office' not in result['description']
