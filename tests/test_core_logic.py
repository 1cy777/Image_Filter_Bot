import pytest
from src.filter_core import parse_post_id
from src.policy_utils import split_lists_by_policy

def test_parse_post_id():
    # Gelbooru
    assert parse_post_id("https://gelbooru.com/index.php?page=post&s=view&id=12345", "gelbooru.com") == 12345
    assert parse_post_id("https://gelbooru.com/post/view/123", "gelbooru.com") == 123
    assert parse_post_id("https://danbooru.donmai.us/posts/999", "gelbooru.com") is None
    
    # Danbooru
    assert parse_post_id("https://danbooru.donmai.us/posts/55555", "danbooru.donmai.us") == 55555
    assert parse_post_id("https://danbooru.donmai.us/posts/abc", "danbooru.donmai.us") is None
    
    # Yande.re
    assert parse_post_id("https://yande.re/post/show/333", "yande.re") == 333
    assert parse_post_id("https://yande.re/post?tags=id:777", "yande.re") == 777

def test_split_lists_by_policy(monkeypatch):
    import src.policy_utils as pu
    monkeypatch.setattr(pu, "TAG_BLACKLIST", {"loli", "guro"})
    monkeypatch.setattr(pu, "TAG_GREYLIST", {"nsfw", "questionable"})

    tags_bad = ["Loli", "ok_tag"]
    bad, grey = split_lists_by_policy(tags_bad)
    assert len(bad) == 1
    assert bad[0][0] == "loli"
    assert len(grey) == 0

    tags_grey = ["nsfw", "cat"]
    bad, grey = split_lists_by_policy(tags_grey)
    assert len(bad) == 0
    assert len(grey) == 1
    assert grey[0][0] == "nsfw"

    tags_both = ["guro", "questionable"]
    bad, grey = split_lists_by_policy(tags_both)
    assert len(bad) == 1
    assert len(grey) == 1
