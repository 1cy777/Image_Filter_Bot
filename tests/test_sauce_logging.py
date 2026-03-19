import pytest
from src.filter_core import _log_quota

def test_log_quota(mocker):
    # Mock loguru logger so it doesn't print
    mocker.patch("src.filter_core.log.info")
    
    class FakeClient:
        def get_quota_snapshot(self):
            return {
                "short_remaining": 5,
                "short_limit": 10,
                "long_remaining": 100,
                "long_limit": 200,
                "minimum_similarity": 75,
                "status": 0,
                "hide": 0,
                "dedupe": 1,
                "numres": 5,
                "testmode": 0,
                "retry_after": 0
            }
            
    _log_quota(FakeClient(), "test_where")
    
