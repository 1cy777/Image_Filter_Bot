import pytest
from src.database import DatabaseSession, QueueRepository, HistoryRepository, MetaRepository

@pytest.fixture
def temp_db(tmp_path):
    db_path = tmp_path / "test.db"
    session = DatabaseSession(db_path)
    yield session

def test_queue_repository(temp_db):
    repo = QueueRepository(temp_db)
    
    # Test enqueue
    item_id = repo.enqueue("test/path.jpg")
    assert item_id > 0
    
    # Test pending batch
    batch = repo.get_pending_batch(limit=5)
    assert len(batch) == 1
    assert batch[0]["file_path"] == "test/path.jpg"
    assert batch[0]["status"] == "pending" # Status in the fetched dictionary reflects original state
    
    # Test stats
    stats = repo.get_stats()
    # It was 'pending', but get_pending_batch changes it to 'sending' before returning!
    assert stats.get("sending", 0) == 1
    
    # Test mark sent
    repo.mark_sent(item_id)
    batch2 = repo.get_pending_batch(limit=5)
    assert len(batch2) == 0
    
    # Test mark failed
    item_id2 = repo.enqueue("test/failed.jpg")
    repo.mark_failed(item_id2, "connection error")
    
    batch3 = repo.get_pending_batch(limit=5)
    assert len(batch3) == 0

def test_history_repository(temp_db):
    repo = HistoryRepository(temp_db)
    
    assert not repo.is_processed(123, 456)
    repo.mark_processed(123, 456)
    assert repo.is_processed(123, 456)
    assert repo.get_total_processed() == 1

def test_meta_repository(temp_db):
    repo = MetaRepository(temp_db)
    
    assert repo.get_value("test_key") is None
    repo.set_value("test_key", "test_val")
    assert repo.get_value("test_key") == "test_val"
    
    repo.set_value("test_key", "test_val_2")
    assert repo.get_value("test_key") == "test_val_2"
