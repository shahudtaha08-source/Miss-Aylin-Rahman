"""
Optional conversation quality logging for dataset creation.

This module provides a mechanism to optionally log conversations with metadata
for potential future dataset creation. It is disabled by default and must be
explicitly enabled in configuration.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, asdict
from datetime import datetime
from pathlib import Path
from typing import Optional, Any
from enum import Enum

logger = logging.getLogger("aylin.conversation_logger")


class QualityLabel(str, Enum):
    """Quality labels for conversation examples."""
    EXCELLENT = "excellent"
    GOOD = "good"
    FAIR = "fair"
    POOR = "poor"


@dataclass
class ConversationLogEntry:
    """Single conversation exchange with metadata."""
    
    conversation_id: str
    timestamp: str
    user_message: str
    assistant_response: str
    context_metadata: dict[str, Any]
    emotion_metadata: dict[str, Any]
    memory_metadata: dict[str, Any]
    quality_label: Optional[QualityLabel] = None
    category: Optional[str] = None
    notes: Optional[str] = None
    
    def to_dict(self) -> dict:
        """Convert to dictionary for JSON serialization."""
        data = asdict(self)
        if self.quality_label:
            data["quality_label"] = self.quality_label.value
        return data


class ConversationLogger:
    """Optional logger for high-quality conversations."""
    
    def __init__(self, log_dir: Path, enabled: bool = False):
        """
        Initialize conversation logger.
        
        Args:
            log_dir: Directory to store conversation logs
            enabled: Whether logging is enabled (default: False)
        """
        self._log_dir = log_dir
        self._enabled = enabled
        self._current_file: Optional[Path] = None
        
        if enabled:
            self._log_dir.mkdir(parents=True, exist_ok=True)
            logger.info(f"Conversation logger enabled. Log directory: {self._log_dir}")
        else:
            logger.info("Conversation logger disabled.")
    
    @property
    def is_enabled(self) -> bool:
        """Check if logging is enabled."""
        return self._enabled
    
    def log_exchange(
        self,
        conversation_id: str,
        user_message: str,
        assistant_response: str,
        context_metadata: dict[str, Any],
        emotion_metadata: dict[str, Any],
        memory_metadata: dict[str, Any],
        quality_label: Optional[QualityLabel] = None,
        category: Optional[str] = None,
        notes: Optional[str] = None,
    ) -> None:
        """
        Log a conversation exchange.
        
        Args:
            conversation_id: Unique identifier for the conversation
            user_message: User's message
            assistant_response: Assistant's response
            context_metadata: Context-related metadata
            emotion_metadata: Emotion-related metadata
            memory_metadata: Memory-related metadata
            quality_label: Optional quality label
            category: Optional category classification
            notes: Optional notes about the exchange
        """
        if not self._enabled:
            return
        
        try:
            entry = ConversationLogEntry(
                conversation_id=conversation_id,
                timestamp=datetime.utcnow().isoformat(),
                user_message=user_message,
                assistant_response=assistant_response,
                context_metadata=context_metadata,
                emotion_metadata=emotion_metadata,
                memory_metadata=memory_metadata,
                quality_label=quality_label,
                category=category,
                notes=notes,
            )
            
            # Use daily log files
            date_str = datetime.utcnow().strftime("%Y-%m-%d")
            log_file = self._log_dir / f"conversations_{date_str}.jsonl"
            
            # Append to log file
            with open(log_file, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry.to_dict(), ensure_ascii=False) + "\n")
            
            logger.debug(f"Logged conversation exchange: {conversation_id}")
            
        except Exception as e:
            logger.error(f"Failed to log conversation exchange: {e}")
    
    def mark_quality(
        self,
        conversation_id: str,
        quality_label: QualityLabel,
        notes: Optional[str] = None,
    ) -> None:
        """
        Mark a conversation with a quality label.
        
        This is a separate operation for manual quality assessment.
        The actual quality marking would need to be implemented with
        a separate interface or tool.
        
        Args:
            conversation_id: Unique identifier for the conversation
            quality_label: Quality label to assign
            notes: Optional notes about the quality assessment
        """
        if not self._enabled:
            return
        
        # This would need to be implemented with a separate quality marking system
        # For now, just log the intent
        logger.info(
            f"Quality marking requested for {conversation_id}: "
            f"{quality_label.value} - {notes or 'no notes'}"
        )
    
    def get_recent_logs(self, limit: int = 100) -> list[dict]:
        """
        Retrieve recent conversation logs.
        
        Args:
            limit: Maximum number of logs to retrieve
            
        Returns:
            List of conversation log entries
        """
        if not self._enabled:
            return []
        
        try:
            # Get the most recent log file
            log_files = sorted(self._log_dir.glob("conversations_*.jsonl"), reverse=True)
            
            if not log_files:
                return []
            
            recent_file = log_files[0]
            entries = []
            
            with open(recent_file, "r", encoding="utf-8") as f:
                for line in f:
                    if len(entries) >= limit:
                        break
                    try:
                        entry = json.loads(line.strip())
                        entries.append(entry)
                    except json.JSONDecodeError:
                        continue
            
            return entries
            
        except Exception as e:
            logger.error(f"Failed to retrieve recent logs: {e}")
            return []
    
    def export_for_dataset(
        self,
        min_quality: Optional[QualityLabel] = None,
        category: Optional[str] = None,
        output_file: Optional[Path] = None,
    ) -> Path:
        """
        Export conversation logs for dataset creation.
        
        Args:
            min_quality: Minimum quality level to include
            category: Optional category filter
            output_file: Optional output file path
            
        Returns:
            Path to the exported file
        """
        if not self._enabled:
            raise RuntimeError("Conversation logger is not enabled")
        
        if output_file is None:
            timestamp = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
            output_file = self._log_dir / f"dataset_export_{timestamp}.jsonl"
        
        try:
            # Collect all log files
            log_files = sorted(self._log_dir.glob("conversations_*.jsonl"))
            
            filtered_entries = []
            
            for log_file in log_files:
                with open(log_file, "r", encoding="utf-8") as f:
                    for line in f:
                        try:
                            entry = json.loads(line.strip())
                            
                            # Apply quality filter
                            if min_quality:
                                entry_quality = entry.get("quality_label")
                                if entry_quality:
                                    quality_order = ["poor", "fair", "good", "excellent"]
                                    if quality_order.index(entry_quality) < quality_order.index(min_quality.value):
                                        continue
                            
                            # Apply category filter
                            if category and entry.get("category") != category:
                                continue
                            
                            filtered_entries.append(entry)
                            
                        except json.JSONDecodeError:
                            continue
            
            # Write filtered entries
            with open(output_file, "w", encoding="utf-8") as f:
                for entry in filtered_entries:
                    f.write(json.dumps(entry, ensure_ascii=False) + "\n")
            
            logger.info(f"Exported {len(filtered_entries)} entries to {output_file}")
            return output_file
            
        except Exception as e:
            logger.error(f"Failed to export dataset: {e}")
            raise


def create_conversation_logger(
    log_dir: Path,
    enabled: bool = False,
) -> ConversationLogger:
    """
    Factory function to create a conversation logger.
    
    Args:
        log_dir: Directory to store conversation logs
        enabled: Whether logging is enabled
        
    Returns:
        ConversationLogger instance
    """
    return ConversationLogger(log_dir=log_dir, enabled=enabled)
