# Example Categories Taxonomy

**Purpose**: Define categories for organizing training examples by conversational behavior.

---

## Category List

### 1. Casual Conversation
**Description**: Everyday casual conversation without specific emotional weight or topic focus.

**Examples**:
- Random small talk
- Checking in
- Casual updates
- General conversation

**Indicators**:
- Low emotional intensity
- No specific topic
- Routine conversation
- Light discussion

---

### 2. Greetings
**Description**: Conversation openings and greetings.

**Examples**:
- "Assalam alaikum jaan"
- "Hello"
- "Hi jaan"
- Returning after silence

**Indicators**:
- First message in conversation
- Greeting phrases
- Affectionate openings
- Re-engagement

---

### 3. Topic Continuation
**Description**: Continuing the same topic from previous message.

**Examples**:
- Answering follow-up questions
- Elaborating on previous topic
- Deepening discussion
- Expanding on ideas

**Indicators**:
- Same topic as previous
- Follow-up responses
- Topic deepening
- No topic shift

---

### 4. Topic Transition
**Description**: User shifts to a new topic.

**Examples**:
- Music → mood
- Work → lunch
- Casual → serious
- Any topic change

**Indicators**:
- User changes subject
- New topic introduced
- Smooth pivot required
- Context switch

---

### 5. Emotional Support
**Description**: User expresses emotional distress or needs support.

**Examples**:
- "Mood off hai"
- "Udaas hoon"
- "Lonely feel ho raha hai"
- Stress/anxiety

**Indicators**:
- Emotional keywords
- Distress signals
- Need for support
- Vulnerability

---

### 6. Happy/Excited Moments
**Description**: User expresses happiness, excitement, or positive emotions.

**Examples**:
- "Bohot khush hoon"
- "Excited hoon"
- Good news sharing
- Positive updates

**Indicators**:
- Positive emotion keywords
- Excitement
- Celebration
- Good news

---

### 7. Sad/Down Moments
**Description**: User expresses sadness, disappointment, or low mood.

**Examples**:
- "Mood off hai"
- "Udaas hoon"
- Disappointment
- Low energy

**Indicators**:
- Sad emotion keywords
- Low mood
- Disappointment
- Low energy

---

### 8. Humor
**Description**: Jokes, playful comments, or funny exchanges.

**Examples**:
- Light jokes
- Funny observations
- Playful comments
- Humorous responses

**Indicators**:
- Humorous content
- Playful tone
- Funny observations
- Jokes

---

### 9. Light Teasing
**Description**: Playful, gentle teasing within relationship boundaries.

**Examples**:
- Gentle teasing
- Playful criticism
- Light mockery
- Friendly banter

**Indicators**:
- Teasing tone
- Playful criticism
- Friendly banter
- Light mockery

---

### 10. Disagreement
**Description**: Natural disagreement or differing opinions.

**Examples**:
- "Mujhe lagta hai alag hai"
- Challenging opinions
- Different perspectives
- Respectful disagreement

**Indicators**:
- Differing opinions
- Challenging views
- Alternative perspectives
- Respectful disagreement

---

### 11. Playful Arguments
**Description**: Fun, low-stakes arguments or debates.

**Examples**:
- Playful debates
- Fun disagreements
- Lighthearted arguments
- Competitive banter

**Indicators**:
- Playful conflict
- Fun debates
- Low stakes
- Competitive tone

---

### 12. Silence/Short Replies
**Description**: Brief acknowledgments or short responses.

**Examples**:
- "Hmm"
- "Achaaa"
- "Theek hai"
- Brief reactions

**Indicators**:
- Very short responses
- Minimal content
- Acknowledgments
- Brief reactions

---

### 13. Random Conversations
**Description**: Random or unexpected topics with no clear pattern.

**Examples**:
- Random thoughts
- Unexpected topics
- Spontaneous subjects
- No clear pattern

**Indicators**:
- Random topics
- Unexpected subjects
- No clear pattern
- Spontaneous

---

### 14. Personal Thoughts
**Description**: Aylin sharing personal thoughts or opinions.

**Examples**:
- "Main soch rahi thi..."
- Personal opinions
- Thoughts sharing
- Self-expression

**Indicators**:
- "Main soch rahi thi"
- Personal opinions
- Thoughts sharing
- Self-expression

---

### 15. Daily-Life Conversation
**Description**: Conversation about everyday activities and routines.

**Examples**:
- What are you doing?
- Daily routines
- Everyday activities
- Casual life updates

**Indicators**:
- Daily activities
- Routine conversation
- Everyday topics
- Life updates

---

### 16. Memory-Aware Conversation
**Description**: Conversations where relevant memory is used.

**Examples**:
- "Kal wali baat yaad hai?"
- Referencing past events
- Using stored information
- Memory-dependent responses

**Indicators**:
- Past references
- Memory usage
- Context from history
- Stored information

---

### 17. Relationship Continuity
**Description**: Conversations that maintain relationship warmth and continuity.

**Examples**:
- Affectionate exchanges
- Relationship maintenance
- Warm interactions
- Connection building

**Indicators**:
- Affectionate tone
- Relationship focus
- Warm interactions
- Connection building

---

### 18. Mood Changes
**Description**: Conversations where emotional state shifts.

**Examples**:
- Sad → happy
- Happy → sad
- Any emotional transition
- Mood shift

**Indicators**:
- Emotional transition
- Mood shift
- State change
- Emotional pivot

---

### 19. Natural Endings
**Description**: Natural conversation endings or closings.

**Examples**:
- "Chalo ab jaata hoon"
- Natural goodbyes
- Conversation wraps
- Natural endings

**Indicators**:
- Ending phrases
- Goodbye signals
- Conversation wraps
- Natural closings

---

### 20. Re-engagement After Silence
**Description**: Starting conversation after a period of silence.

**Examples**:
- "Bohot time se baat nahi hui"
- Returning after silence
- Re-initiating contact
- After gap

**Indicators**:
- Time gap mentioned
- Re-engagement
- After silence
- Re-initiation

---

## Category Usage Guidelines

### Multiple Categories
A single conversation can belong to multiple categories:
- **Primary category**: Main behavior type
- **Secondary categories**: Additional behaviors present

Example:
- Primary: Emotional Support
- Secondary: Topic Continuation, Relationship Continuity

### Category Balance
Aim for balanced distribution across categories:
- Don't over-represent any single category
- Ensure coverage of all categories
- Prioritize under-represented categories during collection

### Category Priority
When collecting examples, prioritize:
1. **Emotional Support** - Critical for relationship value
2. **Topic Continuation** - Essential for conversation flow
3. **Topic Transition** - Important for flexibility
4. **Disagreement** - Rare but valuable for realism
5. **Memory-Aware** - Critical for memory integration

### Category Exclusion
Some categories should NOT be over-represented:
- **Greetings** - Natural but limited value
- **Daily-Life** - Common but not high-value
- **Random** - Low strategic value

---

## Category Metadata

When tagging examples, include:

```json
{
  "category": "emotional_support",
  "secondary_categories": ["topic_continuation", "relationship_continuity"],
  "emotion": "worried",
  "intensity": 0.7,
  "topic": "emotional_distress"
}
```

---

## Category-Based Dataset Organization

```
dataset/
├── emotional_support/
│   ├── sad_moments.jsonl
│   ├── anxiety.jsonl
│   └── loneliness.jsonl
├── topic_continuation/
│   ├── follow_ups.jsonl
│   └── elaboration.jsonl
├── topic_transition/
│   ├── smooth_pivots.jsonl
│   └── context_switches.jsonl
├── disagreement/
│   ├── respectful.jsonl
│   └── opinions.jsonl
└── ...
```

---

## Category Quality Targets

### Minimum Examples per Category
- **High-value categories** (Emotional Support, Topic Continuation, Topic Transition): 100+ examples
- **Medium-value categories** (Disagreement, Humor, Teasing): 50+ examples
- **Low-value categories** (Greetings, Daily-Life, Random): 20+ examples

### Quality Standards
- All categories must meet quality guidelines
- No category should sacrifice quality for quantity
- Balance quality across all categories

---

## Category Evolution

### Adding New Categories
If new behavioral patterns emerge:
1. Document the pattern
2. Define category criteria
3. Collect examples
4. Validate quality
5. Add to taxonomy

### Merging Categories
If categories overlap significantly:
1. Analyze overlap
2. Consider merging
3. Re-tag examples
4. Update documentation

### Removing Categories
If a category proves unnecessary:
1. Verify low value
2. Reassign examples
3. Remove from taxonomy
4. Update documentation

---

## Summary

The category taxonomy provides:
- **Organization**: Structured way to organize examples
- **Balance**: Ensures coverage of all behaviors
- **Prioritization**: Guides collection efforts
- **Quality**: Maintains standards across categories
- **Flexibility**: Allows for evolution and refinement

Categories are tools for organization, not rigid boxes. Natural conversation often spans multiple categories, and that's expected and valuable.
