# Privacy Protection Documentation

**Purpose**: Define privacy protections for conversation data collection and dataset creation.

---

## Core Privacy Principles

### 1. Conversation Data is Private
- All conversation data is private and belongs to the user
- No automatic uploading to third-party services
- No sharing without explicit consent
- Local storage only by default

### 2. Explicit Consent Required
- Dataset logging must be explicitly enabled
- User must opt-in to data collection
- Clear disclosure of data usage
- Easy opt-out mechanism

### 3. Local-First Approach
- Dataset logs stored locally by default
- No external API calls for dataset collection
- User controls data location
- Manual export process

### 4. Data Minimization
- Only collect necessary metadata
- No unnecessary personal information
- No sensitive data in logs
- Minimal data retention

---

## Data Collection Policies

### What is Collected

When dataset logging is enabled, the following is collected:

**Conversation Data**:
- User message content
- Assistant response content
- Timestamp
- Conversation ID

**Metadata**:
- Context metadata (memory count, history count, etc.)
- Emotion metadata (emotional state, intensity)
- Memory metadata (memory IDs, memories used)
- Optional quality labels
- Optional category classifications
- Optional notes

**What is NOT Collected**:
- Real names (except "Taha")
- Real locations
- Personal identifiers
- Contact information
- Financial information
- Health information
- API keys
- Tokens
- Passwords
- Any sensitive personal data

---

## Data Storage

### Local Storage
- Dataset logs stored in `logs/dataset_logs/` directory
- JSONL format (one JSON object per line)
- Daily rotation (separate file per day)
- No automatic cloud sync

### File Naming
- Format: `conversations_YYYY-MM-DD.jsonl`
- Example: `conversations_2024-01-15.jsonl`
- ISO 8601 date format
- No identifying information in filenames

### Access Control
- Logs stored in project directory
- Same access controls as project files
- No special permissions required
- User responsible for file system security

---

## Data Retention

### Default Retention
- No automatic deletion
- Manual deletion required
- User controls retention period
- No data expiration by default

### Recommended Retention
- Review logs monthly
- Delete low-quality examples
- Export high-quality examples
- Delete raw logs after export

### Data Deletion
- Manual file deletion
- No recovery mechanism
- Permanent deletion
- User responsibility

---

## Data Export

### Manual Export Process
- Export function available in `ConversationLogger`
- Filtering by quality and category
- Manual output file selection
- No automatic exports

### Exported Data Format
- JSONL format
- Same structure as logs
- Filtered by criteria
- No additional metadata added

### Exported Data Usage
- Exported data can be used for:
  - Fine-tuning dataset creation
  - Analysis and review
  - Quality assessment
  - Model evaluation

---

## Data Sharing

### No Automatic Sharing
- No automatic upload to any service
- No third-party API integration
- No cloud storage sync
- No telemetry or analytics

### Manual Sharing
- If user chooses to share:
  - Must be manual action
  - User selects destination
  - User reviews content first
  - No forced sharing

### Sharing Guidelines
Before sharing any data:
1. Review all content
2. Remove any sensitive information
3. Sanitize personal details
4. Replace with fictional equivalents if needed
5. Obtain explicit consent if sharing with others

---

## Data Sanitization

### Automatic Sanitization
- No automatic sanitization by default
- User responsible for review
- Manual sanitization recommended
- No PII detection by default

### Recommended Sanitization Steps
Before export or sharing:
1. Remove real names (except "Taha")
2. Remove real locations
3. Remove personal identifiers
4. Remove contact information
5. Remove any sensitive information
6. Replace with fictional equivalents if needed

### Sanitization Tools
- Manual review
- Text search and replace
- Regular expressions for patterns
- No automated PII detection (future enhancement)

---

## Configuration

### Default Configuration
```python
# In .env or settings
DATASET_LOGGING_ENABLED=false  # Disabled by default
DATASET_LOG_DIR=logs/dataset_logs
```

### Enabling Dataset Logging
To enable dataset logging:
1. Set `DATASET_LOGGING_ENABLED=true` in configuration
2. Restart the application
3. Monitor log directory for generated files
4. Review logs regularly

### Disabling Dataset Logging
To disable dataset logging:
1. Set `DATASET_LOGGING_ENABLED=false` in configuration
2. Restart the application
3. Existing logs remain on disk
4. Manually delete logs if desired

---

## User Rights

### Right to Access
- User can access all logged data
- Logs stored in readable JSONL format
- No encryption by default
- Easy to review and export

### Right to Delete
- User can delete logs at any time
- Manual file deletion
- No retention requirements
- No backup unless user creates one

### Right to Opt-Out
- User can disable logging at any time
- Configuration change only
- No data loss on disable
- Existing logs remain until deleted

### Right to Export
- User can export logs at any time
- Filtering options available
- Manual export process
- No automatic exports

---

## Security Considerations

### File System Security
- Logs stored in project directory
- Same security as project files
- No special encryption
- User responsible for file system security

### Network Security
- No network transmission by default
- No external API calls
- No cloud storage
- Local-only operation

### Access Control
- Same as project file access
- No additional authentication
- No role-based access
- File system permissions only

### Encryption
- No encryption by default
- Plain text JSONL format
- User can encrypt manually if needed
- Future enhancement: optional encryption

---

## Compliance Considerations

### GDPR Considerations
- User consent required for collection
- Right to access and delete
- Data minimization
- Purpose limitation
- Local storage preferred

### Data Classification
- **Personal Data**: Conversation content
- **Metadata**: Context, emotion, memory info
- **No Sensitive Data**: No health, financial, or highly sensitive information

### Transparency
- Clear documentation of data collection
- Configuration is explicit (disabled by default)
- User controls all aspects
- No hidden collection

---

## Best Practices

### For Users
1. Review dataset logs regularly
2. Delete unnecessary logs
3. Sanitize before sharing
4. Keep backups of important data
5. Disable logging when not needed

### For Developers
1. Keep logging disabled by default
2. Document data collection clearly
3. Implement easy opt-out
4. Provide export functionality
5. Avoid collecting unnecessary data

### For Dataset Creators
1. Review all examples before use
2. Sanitize personal information
3. Apply quality guidelines
4. Obtain consent for sharing
5. Document data sources

---

## Audit Trail

### Logging Metadata
Each log entry includes:
- Timestamp
- Conversation ID
- Metadata about context, emotion, memory
- No modification history

### No Audit Trail
- No modification tracking
- No access logging
- No change history
- User responsible for tracking

---

## Incident Response

### Data Breach (Local)
- If file system is compromised:
  - Logs may be exposed
  - No encryption by default
  - User responsible for file system security
  - No automated breach detection

### Data Loss
- If logs are accidentally deleted:
  - No recovery mechanism
  - No automatic backups
  - User responsible for backups
  - No undelete functionality

### Misconfiguration
- If logging is accidentally enabled:
  - Logs will be generated
  - User must disable manually
  - Existing logs remain
  - No automatic cleanup

---

## Future Enhancements

### Potential Future Features
- Optional encryption for logs
- PII detection and masking
- Automatic data retention policies
- Secure export mechanisms
- Consent management UI

### No Current Implementation
These features are NOT currently implemented:
- Encryption
- PII detection
- Automatic retention
- Secure export
- Consent UI

---

## Summary

The privacy protection framework ensures:
- **Default Privacy**: Logging disabled by default
- **Explicit Consent**: User must opt-in
- **Local Storage**: No cloud or external services
- **User Control**: Full control over data
- **Data Minimization**: Only necessary data collected
- **Manual Processes**: No automatic sharing or export
- **Clear Documentation**: Transparent data policies
- **Easy Opt-Out**: Simple disable mechanism

Privacy is prioritized over convenience. The system is designed to be privacy-first by default with explicit user control over all data collection and usage.
