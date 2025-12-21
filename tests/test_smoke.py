def test_imports():
    import importlib
    modules = (
        "src.settings",
        "src.cache_db",
        "src.sauce_direct",
        "src.gelbooru_client",
        "src.yandere_client",
        "src.danbooru_client",
        "src.discord_notify",
        "src.checker",
        "src.filter_core",
    )
    for m in modules:
        importlib.import_module(m)
