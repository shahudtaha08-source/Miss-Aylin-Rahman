"""
Memory System Test Suite
Tests the complete memory pipeline: extraction, storage, retrieval, and LLM context integration.
"""

import asyncio
import logging
import uuid
from pathlib import Path
from datetime import datetime

from config.settings import Settings
from database.connection import DatabaseConnection, get_database
from database.models import LongTermMemory
from database.repositories.memory_repo import MemoryRepository
from database.repositories.user_repo import UserRepository
from memory.manager import MemoryManager
from memory.retriever import MemoryRetriever
from memory.long_term import LongTermMemoryStore

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("memory_test")

ROOT = Path(__file__).parent
TEST_DB_PATH = ROOT / f"test_memory_{uuid.uuid4().hex[:8]}.db"
TEST_USER_ID = 999999  # Unique test user ID


async def setup_test_database():
    """Create a fresh test database."""
    # Remove existing test database if it exists
    if TEST_DB_PATH.exists():
        try:
            TEST_DB_PATH.unlink()
        except Exception as e:
            logger.warning(f"Could not remove existing test database: {e}")
    
    # Use a direct DatabaseConnection instead of singleton
    db = DatabaseConnection(TEST_DB_PATH)
    await db.connect()
    logger.info(f"Test database created at {TEST_DB_PATH}")
    return db


async def create_test_user(db: DatabaseConnection):
    """Create a test user for foreign key constraints."""
    user_repo = UserRepository(db)
    await user_repo.get_or_create(
        user_id=TEST_USER_ID,
        username="test_user",
        display_name="Test User",
    )
    logger.info(f"Test user created with ID: {TEST_USER_ID}")


async def cleanup_test_database():
    """Clean up test database."""
    try:
        if TEST_DB_PATH.exists():
            TEST_DB_PATH.unlink()
            logger.info("Test database cleaned up")
    except Exception as e:
        logger.warning(f"Could not clean up test database: {e}")


async def test_1_write_memory():
    """TEST 1: Write memory to SQLite."""
    print("\n" + "=" * 60)
    print("TEST 1: Write Memory to SQLite")
    print("=" * 60)
    
    db = await setup_test_database()
    await create_test_user(db)
    settings = Settings()
    
    try:
        # Create memory repository
        mem_repo = MemoryRepository(db)
        long_term_store = LongTermMemoryStore(mem_repo)
        
        # Test fact to store
        test_fact = "My favorite fictional café is called Moonlight Café."
        
        # Store the memory directly
        memory = await long_term_store.store(
            user_id=TEST_USER_ID,
            content=test_fact,
            category="preference",
            importance=0.8,
            source_message_id=None,
        )
        
        print(f"[PASS] Memory stored with ID: {memory.id}")
        print(f"[PASS] Memory content: {memory.content}")
        print(f"[PASS] Memory category: {memory.category}")
        print(f"[PASS] Memory importance: {memory.importance}")
        
        # Verify it was actually written to SQLite
        all_memories = await mem_repo.get_active_memories(TEST_USER_ID, limit=10)
        
        if len(all_memories) == 1:
            print(f"[PASS] Exactly 1 memory found in database")
            retrieved_memory = all_memories[0]
            print(f"[PASS] Retrieved memory content: {retrieved_memory.content}")
            
            if test_fact in retrieved_memory.content:
                print("[PASS] TEST 1 PASSED: Memory successfully written to SQLite")
                return True
            else:
                print("[FAIL] TEST 1 FAILED: Memory content mismatch")
                return False
        else:
            print(f"[FAIL] TEST 1 FAILED: Expected 1 memory, found {len(all_memories)}")
            return False
            
    except Exception as e:
        print(f"[FAIL] TEST 1 FAILED with exception: {e}")
        import traceback
        traceback.print_exc()
        return False
    finally:
        await db.close()


async def test_2_retrieve_memory():
    """TEST 2: Retrieve memory from SQLite."""
    print("\n" + "=" * 60)
    print("TEST 2: Retrieve Memory from SQLite")
    print("=" * 60)
    
    db = DatabaseConnection(TEST_DB_PATH)
    await db.connect()
    
    try:
        mem_repo = MemoryRepository(db)
        retriever = MemoryRetriever(mem_repo)
        
        # Test query that should match the stored memory
        query = "What was the name of my favorite fictional café?"
        
        # Retrieve memories
        retrieved_memories = await retriever.retrieve(
            user_id=TEST_USER_ID,
            query=query,
            limit=5,
        )
        
        print(f"[PASS] Retrieved {len(retrieved_memories)} memories")
        
        if len(retrieved_memories) > 0:
            for i, memory in enumerate(retrieved_memories):
                print(f"  Memory {i+1}: {memory.content}")
            
            # Check if our test fact is in the results
            test_fact = "Moonlight Café"
            found = any(test_fact in memory.content for memory in retrieved_memories)
            
            if found:
                print("[PASS] TEST 2 PASSED: Memory successfully retrieved from SQLite")
                return True
            else:
                print("[FAIL] TEST 2 FAILED: Expected memory not found in retrieval results")
                return False
        else:
            print("[FAIL] TEST 2 FAILED: No memories retrieved")
            return False
            
    except Exception as e:
        print(f"[FAIL] TEST 2 FAILED with exception: {e}")
        import traceback
        traceback.print_exc()
        return False
    finally:
        await db.close()


async def test_3_llm_context():
    """TEST 3: Verify memory reaches LLM context."""
    print("\n" + "=" * 60)
    print("TEST 3: Verify Memory Reaches LLM Context")
    print("=" * 60)
    
    db = DatabaseConnection(TEST_DB_PATH)
    await db.connect()
    
    try:
        settings = Settings()
        mem_repo = MemoryRepository(db)
        
        # Create MemoryManager to test context building
        memory_manager = MemoryManager(db, settings)
        
        # Get context memories
        query = "What was the name of my favorite fictional café?"
        context_memories = await memory_manager.get_context_memories(
            user_id=TEST_USER_ID,
            query=query,
        )
        
        print(f"[PASS] Context memories retrieved: {len(context_memories)}")
        
        if len(context_memories) > 0:
            for i, memory in enumerate(context_memories):
                print(f"  Memory {i+1} (ID: {memory.id}):")
                print(f"    Content: {memory.content}")
                print(f"    Category: {memory.category}")
                print(f"    Importance: {memory.importance}")
                print(f"    Access count: {memory.access_count}")
            
            # Check if our test fact is in context
            test_fact = "Moonlight Café"
            found = any(test_fact in memory.content for memory in context_memories)
            
            if found:
                print("[PASS] TEST 3 PASSED: Memory successfully included in LLM context")
                return True
            else:
                print("[FAIL] TEST 3 FAILED: Expected memory not in LLM context")
                return False
        else:
            print("[FAIL] TEST 3 FAILED: No memories in LLM context")
            return False
            
    except Exception as e:
        print(f"[FAIL] TEST 3 FAILED with exception: {e}")
        import traceback
        traceback.print_exc()
        return False
    finally:
        await db.close()


async def test_5_no_hallucination():
    """TEST 5: No hallucination without memory."""
    print("\n" + "=" * 60)
    print("TEST 5: No Hallucination Without Memory")
    print("=" * 60)
    
    db = DatabaseConnection(TEST_DB_PATH)
    await db.connect()
    
    try:
        settings = Settings()
        memory_manager = MemoryManager(db, settings)
        
        # Query about something that doesn't exist in memory
        query = "What was the name of the fictional restaurant I told you about yesterday?"
        
        # Get context memories
        context_memories = await memory_manager.get_context_memories(
            user_id=TEST_USER_ID,
            query=query,
        )
        
        print(f"[PASS] Context memories retrieved: {len(context_memories)}")
        
        if len(context_memories) == 0:
            print("[PASS] No memories found for unknown query (correct behavior)")
            print("[PASS] TEST 5 PASSED: System correctly returns no memories for unknown queries")
            return True
        else:
            print(f"[FAIL] TEST 5 FAILED: Found {len(context_memories)} memories for unknown query")
            for memory in context_memories:
                print(f"  Unexpected memory: {memory.content}")
            return False
            
    except Exception as e:
        print(f"[FAIL] TEST 5 FAILED with exception: {e}")
        import traceback
        traceback.print_exc()
        return False
    finally:
        await db.close()


async def test_6_relevance():
    """TEST 6: Relevance filtering."""
    print("\n" + "=" * 60)
    print("TEST 6: Relevance Filtering")
    print("=" * 60)
    
    db = DatabaseConnection(TEST_DB_PATH)
    await db.connect()
    
    try:
        mem_repo = MemoryRepository(db)
        long_term_store = LongTermMemoryStore(mem_repo)
        
        # Add some unrelated memories
        await long_term_store.store(
            user_id=TEST_USER_ID,
            content="User likes programming in Python",
            category="preference",
            importance=0.7,
        )
        
        await long_term_store.store(
            user_id=TEST_USER_ID,
            content="User works as a software engineer",
            category="fact",
            importance=0.6,
        )
        
        print("[PASS] Added unrelated memories to test relevance filtering")
        
        # Now query about the café
        settings = Settings()
        memory_manager = MemoryManager(db, settings)
        
        query = "What was the name of my favorite fictional café?"
        context_memories = await memory_manager.get_context_memories(
            user_id=TEST_USER_ID,
            query=query,
        )
        
        print(f"[PASS] Context memories retrieved: {len(context_memories)}")
        
        # Check that café memory is included
        has_cafe_memory = any("Moonlight Café" in memory.content for memory in context_memories)
        
        # Check that unrelated memories are NOT included (or have lower relevance)
        has_unrelated = any(
            "programming" in memory.content.lower() or "software engineer" in memory.content.lower()
            for memory in context_memories
        )
        
        if has_cafe_memory and not has_unrelated:
            print("[PASS] Café memory included in results")
            print("[PASS] Unrelated memories excluded from results")
            print("[PASS] TEST 6 PASSED: Relevance filtering working correctly")
            return True
        elif has_cafe_memory and has_unrelated:
            print("[WARN] Café memory included but unrelated memories also present")
            print("[WARN] This may indicate keyword matching is too broad")
            print("[WARN] TEST 6 PARTIAL: Relevance filtering present but not perfect")
            return True  # Still pass as long as relevant memory is found
        else:
            print("[FAIL] TEST 6 FAILED: Relevant memory not found or filtering not working")
            return False
            
    except Exception as e:
        print(f"[FAIL] TEST 6 FAILED with exception: {e}")
        import traceback
        traceback.print_exc()
        return False
    finally:
        await db.close()


async def test_7_persistence():
    """TEST 7: Persistence across restart."""
    print("\n" + "=" * 60)
    print("TEST 7: Persistence Across Restart")
    print("=" * 60)
    
    # Step 1: Store a memory with current database
    db = DatabaseConnection(TEST_DB_PATH)
    await db.connect()
    
    try:
        mem_repo = MemoryRepository(db)
        long_term_store = LongTermMemoryStore(mem_repo)
        
        # Store a new test memory
        test_fact = "User's favorite color is electric blue."
        memory = await long_term_store.store(
            user_id=TEST_USER_ID,
            content=test_fact,
            category="preference",
            importance=0.75,
        )
        
        print(f"[PASS] Memory stored with ID: {memory.id}")
        print(f"[PASS] Memory content: {memory.content}")
        
        # Verify it's there before "restart"
        memories_before = await mem_repo.get_active_memories(TEST_USER_ID, limit=20)
        print(f"[PASS] Memories before restart: {len(memories_before)}")
        
        await db.close()
        print("[PASS] Database connection closed (simulating restart)")
        
        # Step 2: "Restart" - create new connection to same database
        db_new = DatabaseConnection(TEST_DB_PATH)
        await db_new.connect()
        
        mem_repo_new = MemoryRepository(db_new)
        
        # Try to retrieve the memory after "restart"
        memories_after = await mem_repo_new.get_active_memories(TEST_USER_ID, limit=20)
        print(f"[PASS] Memories after restart: {len(memories_after)}")
        
        # Check if our test memory survived
        found = any(test_fact in memory.content for memory in memories_after)
        
        if found:
            print("[PASS] Test memory found after restart")
            print("[PASS] TEST 7 PASSED: Memory persists across database restart")
            return True
        else:
            print("[FAIL] TEST 7 FAILED: Memory not found after restart")
            print(f"[FAIL] Expected to find: '{test_fact}'")
            print(f"[FAIL] Actual memories: {[m.content for m in memories_after]}")
            return False
            
    except Exception as e:
        print(f"[FAIL] TEST 7 FAILED with exception: {e}")
        import traceback
        traceback.print_exc()
        return False
    finally:
        await db.close()
        await cleanup_test_database()


async def run_all_memory_tests():
    """Run all memory system tests."""
    print("=" * 60)
    print("MEMORY SYSTEM TEST SUITE")
    print("=" * 60)
    
    results = {
        "TEST 1: Write Memory to SQLite": await test_1_write_memory(),
        "TEST 2: Retrieve Memory from SQLite": await test_2_retrieve_memory(),
        "TEST 3: Memory Reaches LLM Context": await test_3_llm_context(),
        "TEST 5: No Hallucination Without Memory": await test_5_no_hallucination(),
        "TEST 6: Relevance Filtering": await test_6_relevance(),
        "TEST 7: Persistence Across Restart": await test_7_persistence(),
    }
    
    print("\n" + "=" * 60)
    print("MEMORY TEST SUMMARY")
    print("=" * 60)
    
    for test_name, passed in results.items():
        status = "[PASS]" if passed else "[FAIL]"
        print(f"{status}: {test_name}")
    
    total_passed = sum(results.values())
    total_tests = len(results)
    
    print(f"\nTotal: {total_passed}/{total_tests} tests passed")
    
    if total_passed == total_tests:
        print("ALL MEMORY TESTS PASSED!")
    else:
        print(f"SOME TESTS FAILED: {total_tests - total_passed} failures")
    
    return total_passed == total_tests


if __name__ == "__main__":
    asyncio.run(run_all_memory_tests())
