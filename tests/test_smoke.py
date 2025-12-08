def test_imports():
    import importlib
    for m in ("settings", "checker", "cache_db", "saucenao_wrapper", "gelbooru_client"):
        importlib.import_module(m)
