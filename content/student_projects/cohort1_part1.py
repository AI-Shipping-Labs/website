"""AI Engineering Buildcamp Cohort 1 showcase projects (part 1: Demo Day)."""
from .models import Fact, StudentProject

_DEMO_DAY_URL = 'https://www.youtube.com/watch?v=7RlT8EJH0do'

COHORT_1_PART_1 = (
    StudentProject(
        slug='cybersecurity-disclosure-agent',
        title='Cybersecurity Disclosure Agent',
        tagline=(
            'Track SEC cybersecurity incident filings so supply chain teams '
            'can spot breaches and ransomware disclosures fast.'
        ),
        author='Scott DeGeest',
        problem=(
            'Supply chain professionals need to know quickly whether a vendor '
            'or parent company has disclosed a data breach or ransomware '
            'attack, but SEC filings arrive as messy raw XML and PDF files '
            'with complex corporate subsidiary hierarchies.'
        ),
        built=(
            'An ingestion pipeline that downloads raw SEC cybersecurity '
            'disclosure filings in XML and PDF formats.',
            'A search and reasoning agent backed by Elasticsearch that '
            'answers questions about disclosed incidents by company.',
            'Subsidiary resolution so queries about a brand like Change '
            'Healthcare connect to its parent United Health Group.',
        ),
        how=(
            'Downloads raw SEC filings and applies resilient parsing to '
            'handle both valid and malformed XML structures.',
            'Converts and indexes the extracted disclosures into '
            'Elasticsearch for fast retrieval.',
            'Models parent-subsidiary relationships so the agent links '
            'incidents across corporate entities.',
            'Monitors input and output tokens on every run to track cost '
            'and stay within context limits.',
        ),
        stack=('Python', 'SEC EDGAR', 'XML and PDF parsing', 'Elasticsearch',
               'Token monitoring'),
        facts=(
            Fact('SEC', 'raw XML and PDF filings'),
            Fact('Entity', 'parent-subsidiary mapping'),
            Fact('Tracked', 'input and output token costs'),
        ),
        standout=(
            'Built directly for supply chain risk work, tackling messy '
            'regulatory XML and subsidiary links instead of clean sample data.'
        ),
        demo_url=_DEMO_DAY_URL,
        demo_label='Watch Demo Day',
        tags=('agents', 'security', 'rag'),
        cohort='Cohort 1',
        source=(
            'old /projects/cybersecurity-disclosure-agent; '
            'AI Shipping Blog Cohort 1; Cohort 1 Demo Day'
        ),
    ),
    StudentProject(
        slug='habit-builder-agent',
        title='Habit Builder Agent',
        tagline=(
            'A science-grounded habit coach built from Huberman Lab podcast '
            'transcripts and live web research.'
        ),
        author='Vancesca Dinh',
        problem=(
            'Building lasting habits is hard without understanding the '
            'science behind them, yet useful advice is buried inside hours '
            'of long-form podcast audio and scattered medical publications.'
        ),
        built=(
            'A Streamlit coaching app that helps users define goals and '
            'get actionable habit plans backed by podcast evidence and '
            'current research.',
            'An audio-to-vector pipeline that fetches RSS episodes, '
            'transcribes them with Faster Whisper and indexes embeddings in '
            'Qdrant.',
            'Guardrails that keep the agent on task instead of answering '
            'off-topic requests.',
        ),
        how=(
            'Downloads podcast episodes via RSS, transcribes audio with '
            'Faster Whisper, chunks with a sliding window and embeds with '
            'all-MPNet-base-v2 into Qdrant.',
            'Rewrites user queries in three different ways to improve '
            'retrieval recall.',
            'Uses a Pydantic AI agent on gpt-4o-mini with tools for Qdrant '
            'search, Brave web research and topic summarization.',
            'Evaluates with pytest unit tests and an LLM judge, with '
            'Logfire monitoring.',
        ),
        stack=('Pydantic AI', 'OpenAI', 'Faster Whisper', 'Qdrant',
               'Brave Search', 'Streamlit', 'Logfire', 'Docker'),
        facts=(
            Fact('3x', 'query rewrites per search'),
            Fact('Live', 'deployed on Streamlit Cloud'),
            Fact('Guarded', 'off-topic prompt guardrails'),
        ),
        standout=(
            'Combines an end-to-end audio transcription pipeline with '
            'practical guardrails learned from live failure testing.'
        ),
        repo_url='https://github.com/vtdinh13/habit-builder-ai-agent',
        demo_url='https://habit-builder-ai-agent.streamlit.app/',
        tags=('agents', 'rag', 'guardrails'),
        cohort='Cohort 1',
        source=(
            'old /projects/habit-builder-agent; CMP ai-bootcamp-2025; '
            'GitHub README; Cohort 1 Demo Day'
        ),
    ),
    StudentProject(
        slug='intelligent-email-agent',
        title='Intelligent Email Agent',
        tagline=(
            'Search your Gmail inbox in natural language and surface what '
            'actually matters today.'
        ),
        author='Asia Amodeo',
        problem=(
            'Important messages get buried in busy inboxes, causing email '
            'fatigue when you have to manually scan threads just to find '
            'one detail or decide what needs attention.'
        ),
        built=(
            'A Gmail API connector that fetches inbox messages and indexes '
            'them for fast search.',
            'A Streamlit chat interface where you ask questions to find '
            'specific emails or summarize what is important for the day.',
            'A read-focused workflow that keeps inbox access safe while '
            'cutting down manual triage.',
        ),
        how=(
            'Connects to the Gmail API to pull messages into a structured '
            'index.',
            'Stores and searches email content in Elasticsearch.',
            'Connects a conversational agent to the search index so users '
            'can query their inbox in plain language.',
            'Presents answers through a clean Streamlit chat UI.',
        ),
        stack=('Python', 'Gmail API', 'Elasticsearch', 'Streamlit'),
        facts=(
            Fact('Gmail', 'direct inbox API ingestion'),
            Fact('Search', 'Elasticsearch message index'),
            Fact('Chat', 'Streamlit daily triage UI'),
        ),
        standout=(
            'A focused, practical personal assistant aimed directly at '
            'everyday email fatigue.'
        ),
        demo_url=_DEMO_DAY_URL,
        demo_label='Watch Demo Day',
        tags=('agents', 'rag', 'productivity'),
        cohort='Cohort 1',
        source=(
            'old /projects/intelligent-email-agent; '
            'AI Shipping Blog Cohort 1; Cohort 1 Demo Day'
        ),
    ),
    StudentProject(
        slug='user-satisfaction-analyst-agent',
        title='User Satisfaction Analyst Agent',
        tagline=(
            'Route user-experience questions across MongoDB and Neo4j to '
            'uncover frustration patterns in Stack Exchange discussions.'
        ),
        author='Carlos Pumar-Frohberg',
        problem=(
            'Product teams want to understand where users struggle with '
            'interfaces, but community discussions contain both unstructured '
            'text and relationship patterns that no single database queries '
            'well alone.'
        ),
        built=(
            'A Dockerized ingestion pipeline that pulls Stack Exchange UI '
            'discussions into both MongoDB and Neo4j.',
            'An orchestrator agent that routes "what" and "how" questions '
            'to a MongoDB agent and relationship questions to a Cypher '
            'graph agent.',
            'A combined retrieval path that consults both stores when a '
            'question spans text and graph structure.',
        ),
        how=(
            'Fetches Stack Exchange data in Docker and loads unstructured '
            'documents into MongoDB and entity relationships into Neo4j.',
            'An orchestrator classifies each user question and picks the '
            'right specialist agent.',
            'The Cypher agent translates natural language into Neo4j graph '
            'queries while the MongoDB agent searches discussion text.',
            'When a query is ambiguous, the orchestrator calls both agents '
            'and synthesizes the findings.',
        ),
        stack=('Python', 'Docker', 'MongoDB', 'Neo4j', 'Cypher',
               'Multi-agent orchestration'),
        facts=(
            Fact('2', 'databases: MongoDB and Neo4j'),
            Fact('3', 'agents: orchestrator, text and graph'),
            Fact('NL2Cypher', 'natural language graph queries'),
        ),
        standout=(
            'Pairs document search and graph traversal behind one '
            'orchestrator, showing when multi-store routing actually pays off.'
        ),
        demo_url=_DEMO_DAY_URL,
        demo_label='Watch Demo Day',
        tags=('agents', 'multi-agent', 'graph'),
        cohort='Cohort 1',
        source=(
            'old /projects/user-satisfaction-analyst-agent; '
            'CMP ai-bootcamp-2025 (repo private/removed); '
            'AI Shipping Blog Cohort 1; Cohort 1 Demo Day'
        ),
    ),
)
