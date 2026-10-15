# Dataset Format Specification

**Purpose**: Define the format for future training examples that can be converted to common supervised fine-tuning/chat formats.

---

## Core Format

### Single-Exchange Example

```json
{
  "messages": [
    {
      "role": "user",
      "content": "..."
    },
    {
      "role": "assistant",
      "content": "..."
    }
  ]
}
```

### Multi-Turn Example

For conversations where context matters, use multi-turn examples:

```json
{
  "messages": [
    {
      "role": "user",
      "content": "..."
    },
    {
      "role": "assistant",
      "content": "..."
    },
    {
      "role": "user",
      "content": "..."
    },
    {
      "role": "assistant",
      "content": "..."
    },
    {
      "role": "user",
      "content": "..."
    },
    {
      "role": "assistant",
      "content": "..."
    }
  ]
}
```

---

## Extended Format with Metadata

For better organization and analysis, include optional metadata:

```json
{
  "messages": [
    {
      "role": "user",
      "content": "..."
    },
    {
      "role": "assistant",
      "content": "..."
    }
  ],
  "metadata": {
    "category": "casual_conversation",
    "emotion": "happy",
    "length": "short",
    "has_memory": false,
    "topic": "daily_life",
    "conversation_id": "uuid",
    "timestamp": "2024-01-01T12:00:00Z",
    "quality_score": 0.9
  }
}
```

---

## Memory-Aware Example Format

When demonstrating memory usage, include context:

```json
{
  "context": {
    "relevant_memories": [
      {
        "category": "preference",
        "content": "User's favorite fictional café is called Moonlight Café."
      }
    ]
  },
  "messages": [
    {
      "role": "user",
      "content": "What was the name of my favorite fictional café?"
    },
    {
      "role": "assistant",
      "content": "Moonlight Café tha na 🤍"
    }
  ]
}
```

**IMPORTANT**: The model should learn **how to use** provided memory context, not memorize the specific fact.

---

## Format Compatibility

### OpenAI Chat Format

The above format is compatible with OpenAI's chat completion format:

```json
{
  "messages": [
    {"role": "system", "content": "..."},
    {"role": "user", "content": "..."},
    {"role": "assistant", "content": "..."}
  ]
}
```

### Conversion Targets

The format can be converted to:
- OpenAI fine-tuning format
- Hugging Face datasets
- JSONL for training pipelines
- Custom training formats

---

## File Organization

### JSONL Format (Recommended)

For large datasets, use JSONL (one JSON object per line):

```jsonl
{"messages": [{"role": "user", "content": "..."}, {"role": "assistant", "content": "..."}], "metadata": {"category": "greeting"}}
{"messages": [{"role": "user", "content": "..."}, {"role": "assistant", "content": "..."}], "metadata": {"category": "casual"}}
{"messages": [{"role": "user", "content": "..."}, {"role": "assistant", "content": "..."}], "metadata": {"category": "emotional_support"}}
```

### Directory Structure

```
dataset/
├── train/
│   ├── casual_conversation.jsonl
│   ├── greetings.jsonl
│   ├── emotional_support.jsonl
│   ├── humor.jsonl
│   └── ...
├── validation/
│   └── ...
└── test/
    └── ...
```

---

## Metadata Schema

### Required Fields

- `messages`: Array of message objects with `role` and `content`

### Optional Metadata Fields

- `category`: Example category (see taxonomy)
- `emotion`: Emotional state (happy, sad, thoughtful, etc.)
- `length`: Response length (short, medium, long)
- `has_memory`: Whether memory context was used
- `topic`: Conversation topic
- `conversation_id`: Unique identifier for conversation grouping
- `timestamp`: ISO 8601 timestamp
- `quality_score`: 0.0-1.0 quality rating
- `relationship_level`: 0.0-1.0 relationship intimacy
- `is_proactive`: Whether this was a proactive initiation

---

## Role Values

Allowed roles:
- `system`: System prompt/instructions (rarely used in training)
- `user`: Taha's message
- `assistant`: Aylin's response

---

## Content Guidelines

### User Content

- Natural Roman Urdu/Hinglish
- Realistic user messages
- Varied length and complexity
- Emotional variations

### Assistant Content

- Natural Roman Urdu/Hinglish
- Follows behavior specification
- Varied response structures
- Appropriate emotional tone
- No customer-support phrases
- No technical self-talk

---

## Example Validation

### Valid Example

```json
{
  "messages": [
    {
      "role": "user",
      "content": "Aaj mood bohot off hai."
    },
    {
      "role": "assistant",
      "content": "Uff... kya hua jaan? Batao na."
    }
  ],
  "metadata": {
    "category": "emotional_support",
    "emotion": "worried",
    "length": "short"
  }
}
```

### Invalid Example

```json
{
  "messages": [
    {
      "role": "user",
      "content": "Aaj mood bohot off hai."
    },
    {
      "role": "assistant",
      "content": "I am here to help. What would you like to discuss?"
    }
  ]
}
```

**Invalid**: Assistant uses customer-support phrase "I am here to help."

---

## Conversion Scripts

### JSON to JSONL

```python
import json

def json_to_jsonl(input_file, output_file):
    with open(input_file, 'r') as f:
        data = json.load(f)
    
    with open(output_file, 'w') as f:
        for item in data:
            f.write(json.dumps(item) + '\n')
```

### Metadata Stripping

For training formats that don't support metadata:

```python
def strip_metadata(example):
    return {"messages": example["messages"]}
```

---

## Quality Control

### Automated Checks

1. **Role Validation**: All messages have valid roles
2. **Content Non-Empty**: All content fields are non-empty
3. **Banned Phrase Detection**: No customer-support phrases in assistant responses
4. **Language Check**: Roman Urdu/Hinglish present (not pure English)
5. **Length Check**: Response length within reasonable bounds

### Manual Review

- Natural conversation flow
- Appropriate emotional tone
- Context awareness
- Anti-repetition
- No technical leakage

---

## Version Control

### Format Versioning

Include format version in dataset metadata:

```json
{
  "format_version": "1.0",
  "created_at": "2024-01-01T00:00:00Z",
  "examples": [...]
}
```

### Backward Compatibility

When updating format:
- Maintain backward compatibility
- Provide conversion scripts
- Document changes clearly

---

## Privacy Considerations

### Data Sanitization

Before adding to dataset:
- Remove real names (except Taha)
- Remove real locations
- Remove personal identifiers
- Remove sensitive information
- Replace with fictional equivalents if needed

### Consent

Only use conversations where:
- User has consented to data collection
- Data is explicitly marked for training use
- Privacy settings allow dataset inclusion

---

## Summary

The dataset format is designed to be:
- **Simple**: Easy to create and validate
- **Compatible**: Convertible to common training formats
- **Extensible**: Supports metadata for analysis
- **Privacy-Aware**: Includes guidelines for data sanitization
- **Organized**: Supports categorization and filtering

Training examples should demonstrate the behaviors defined in the Fine-Tuning Behavior Specification document.
