import json

import pytest

from guide.storage.corpus import import_sources, read_sources


def test_import_and_read_local_corpus(tmp_path):
    fixture = [{'title': 'The Council of Elrond', 'revision': 123, 'text': 'Example council text.'}, {'title': 'Fellowship of the Ring', 'revision': 456, 'text': 'Example fellowship text.'}]
    input_path, database_path = tmp_path / 'input.json', tmp_path / 'corpus.db'
    input_path.write_text(json.dumps(fixture), encoding='utf-8')
    import_sources(input_path, database_path)
    sources = read_sources(database_path)
    assert {source.title for source in sources} == {item['title'] for item in fixture}
    assert {source.revision for source in sources} == {123, 456}


def test_incomplete_corpus_is_not_imported(tmp_path):
    input_path, database_path = tmp_path / 'input.json', tmp_path / 'corpus.db'
    input_path.write_text('[]', encoding='utf-8')
    with pytest.raises(ValueError):
        import_sources(input_path, database_path)
    assert not database_path.exists()


def test_import_accepts_additional_sources_and_preserves_revision_links(tmp_path):
    fixture = [{'title': 'The Council of Elrond', 'revision': 123, 'text': 'Council.'},
               {'title': 'Fellowship of the Ring', 'revision': 456, 'text': 'Fellowship.'},
               {'title': 'Aulë & Yavanna', 'revision': 789, 'text': 'A new source.'}]
    input_path, database_path = tmp_path / 'input.json', tmp_path / 'corpus.db'
    input_path.write_text(json.dumps(fixture), encoding='utf-8')
    import_sources(input_path, database_path)
    sources = read_sources(database_path)
    assert len(sources) == 3
    source = next(source for source in sources if source.title == 'Aulë & Yavanna')
    assert source.url == 'https://tolkiengateway.net/w/index.php?title=Aul%C3%AB_%26_Yavanna&oldid=789'


def test_duplicate_sources_rejected_without_changing_existing_corpus(tmp_path):
    original = [{'title': 'The Council of Elrond', 'revision': 123, 'text': 'Council.'},
                {'title': 'Fellowship of the Ring', 'revision': 456, 'text': 'Fellowship.'}]
    path, database = tmp_path / 'sources.json', tmp_path / 'corpus.db'
    path.write_text(json.dumps(original), encoding='utf-8')
    import_sources(path, database)
    path.write_text(json.dumps(original + [original[0]]), encoding='utf-8')
    with pytest.raises(ValueError):
        import_sources(path, database)
    assert {source.title for source in read_sources(database)} == {item['title'] for item in original}
