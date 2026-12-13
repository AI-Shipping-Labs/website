"""AI Engineering Buildcamp Cohort 2 showcase projects (part 1: Demo Day)."""
from .models import Fact, StudentProject

_DEMO_DAY_URL = 'https://www.youtube.com/watch?v=4k_3vOINbgM'

COHORT_2_PART_1 = (
    StudentProject(
        slug='baikpacking-agent',
        title='bAIpacking Agent',
        tagline=(
            'Find proven tire, drivetrain and bag setups for long-distance '
            'bikepacking races from real rider reports.'
        ),
        author='Edu Gonzalo Almorox',
        problem=(
            'Bikepacking gear advice is scattered across race recaps, rider '
            'interviews and equipment lists, making it hard to see what '
            'actually worked on a given terrain or event.'
        ),
        built=(
            'A scraping and ingestion pipeline over DotWatcher race reports '
            'stored in PostgreSQL with pgvector.',
            'A FastAPI recommendation backend and Reflex web UI live at '
            'bikepackscout.fyi.',
            'Offline evaluation that logs every recommendation call and '
            'scores it with a judge script.',
        ),
        how=(
            'Scrapes DotWatcher event and rig reports, embeds them with '
            'Ollama and stores vectors in PostgreSQL with pgvector.',
            'Resolves the requested race, finds similar events when exact '
            'data is sparse and retrieves matching rider setups.',
            'Synthesizes evidence-backed gear recommendations through a '
            'FastAPI service and Reflex UI.',
            'Deploys across Google Cloud Run and Cloud SQL with Docker '
            'Compose parity for local runs.',
        ),
        stack=('FastAPI', 'Reflex', 'PostgreSQL', 'pgvector', 'Ollama',
               'Docker Compose', 'Google Cloud Run'),
        facts=(
            Fact('Live', 'hosted at bikepackscout.fyi'),
            Fact('Cloud Run', '4-service GCP deployment'),
            Fact('Offline', 'logged LLM judge evaluation'),
        ),
        standout=(
            'Shipped to a real domain on Google Cloud Run with a clean '
            'fallback to similar races when direct event data is limited.'
        ),
        repo_url='https://github.com/edugonzaloalmorox/baikpacking-agent',
        demo_url='https://bikepackscout.fyi',
        tags=('agents', 'rag', 'deployed'),
        cohort='Cohort 2',
        source=(
            'AI Shipping Blog Cohort 2; GitHub README; Cohort 2 Demo Day'
        ),
    ),
    StudentProject(
        slug='meal-map',
        title='Meal-Map',
        tagline=(
            'A family meal planner that respects allergies and preferences, '
            'enforces cost caps and generates grocery lists.'
        ),
        author='Pavlo Skorodziievskyi',
        problem=(
            'Planning weekly meals for an entire family while balancing '
            'dietary restrictions, allergies, nutrition and shopping lists '
            'takes hours every week.'
        ),
        built=(
            'A 9-tool meal-planning agent over a curated public-domain '
            'nutrition knowledge base.',
            'Weekly recipe plans paired with structured grocery lists '
            'tailored to family preferences and allergies.',
            'Hard session and daily cost limits that gracefully downgrade '
            'to deterministic logic when budgets are reached.',
        ),
        how=(
            'Chunks 4 public-domain nutrition sources into 28 structured '
            'documents for retrieval.',
            'Exposes 9 tools including nutrition lookup, recipe search and '
            'meal-plan generation.',
            'Tunes retrieval via a search parameter sweep against a '
            'hand-crafted ground-truth set and an LLM judge.',
            'Caps usage at 20 LLM requests per session and $0.50 per day '
            'before falling back to deterministic planning.',
        ),
        stack=('Python', 'OpenAI', 'Streamlit', 'RAG', 'LLM Judge'),
        facts=(
            Fact('9', 'agent tools'),
            Fact('28', 'curated nutrition documents'),
            Fact('$0.50/d', 'hard cost cap with fallback'),
        ),
        standout=(
            'Production-minded cost control: explicit request and dollar '
            'caps with a deterministic fallback instead of silent failure.'
        ),
        repo_url='https://github.com/elgrassa/CapstoneMealMapSimplified',
        demo_url='https://meal-map.app',
        tags=('agents', 'tools', 'evaluation'),
        cohort='Cohort 2',
        source=(
            'CMP ai-buildcamp-2; AI Shipping Blog Cohort 2; '
            'GitHub README; Cohort 2 Demo Day'
        ),
    ),
    StudentProject(
        slug='engineering-decision-memory-agent',
        title='Engineering Decision Memory Agent',
        tagline=(
            'Recover the context, tradeoffs and alternatives behind past '
            'engineering decisions from ADRs, RFCs and postmortems.'
        ),
        author='Camila Gaitán Mosquera',
        problem=(
            'Engineering teams lose institutional memory as people rotate: '
            'answers to "why did we pick Kafka over SQS?" sit buried in old '
            'ADRs, RFCs and postmortem documents.'
        ),
        built=(
            'A RAG pipeline indexing ADRs, RFCs and postmortems into '
            'ChromaDB with Hugging Face embeddings.',
            'Structured JSON answers from Claude rendered as UI cards for '
            'decision, alternatives, tradeoffs, constraints and sources.',
            'A monitoring dashboard tracking daily queries, answer hit '
            'rate, latency distribution, tokens and user feedback.',
        ),
        how=(
            'Splits engineering documents into overlapping chunks, embeds '
            'them with a Hugging Face model and indexes them in ChromaDB.',
            'Retrieves the most relevant chunks for an architecture '
            'question and passes them to Claude.',
            'Enforces structured JSON output mapping directly to decision '
            'cards with cited source documents.',
            'Logs latency, token usage, found-versus-not-found counts and '
            'thumbs-up feedback in a monitoring view.',
        ),
        stack=('Python', 'Anthropic Claude', 'ChromaDB', 'Hugging Face',
               'Monitoring dashboard'),
        facts=(
            Fact('21', 'indexed ADRs, RFCs and postmortems'),
            Fact('5', 'structured card fields per answer'),
            Fact('Tracked', 'latency, tokens and hit rate'),
        ),
        standout=(
            'Maps LLM output straight into structured decision-record cards '
            'and measures answered versus unanswered queries.'
        ),
        demo_url=_DEMO_DAY_URL,
        demo_label='Watch Demo Day',
        tags=('agents', 'rag', 'monitoring'),
        cohort='Cohort 2',
        source='AI Shipping Blog Cohort 2; Cohort 2 Demo Day',
    ),
    StudentProject(
        slug='voiceissue-agent',
        title='VoiceIssue Agent',
        tagline=(
            'Dictate software ideas into Telegram and turn voice notes into '
            'confirmed GitHub issues with full observability.'
        ),
        author='Mladen Marić',
        problem=(
            'Developers juggling multiple repositories lose ideas and bug '
            'reports when away from their keyboard because filing structured '
            'GitHub issues from a phone is tedious.'
        ),
        built=(
            'A Telegram voice bot that transcribes voice notes, classifies '
            'the target GitHub repository and drafts an issue.',
            'Human-in-the-loop confirmation before any GitHub issue is '
            'created.',
            'A Docker Compose stack with secrets management, PostgreSQL '
            'session logs, Grafana dashboards and an LLM judge container.',
        ),
        how=(
            'Receives Telegram voice messages and transcribes them into '
            'text.',
            'Uses RAG across repositories to identify the right project and '
            'structures the issue payload.',
            'Asks the user for explicit approval before calling the GitHub '
            'API.',
            'Logs every session to PostgreSQL, visualizes cost and latency '
            'in Grafana and scores sessions with an LLM-as-judge container.',
        ),
        stack=('Python', 'Telegram Bot', 'Whisper', 'GitHub API',
               'PostgreSQL', 'Grafana', 'Docker Compose'),
        facts=(
            Fact('Voice', 'Telegram audio to GitHub issue'),
            Fact('HITL', 'explicit confirmation before write'),
            Fact('Grafana', 'cost, latency and judge container'),
        ),
        standout=(
            'Treats a personal Telegram bot like a real service: Docker '
            'Compose, Grafana dashboards and automated session judging.'
        ),
        demo_url=_DEMO_DAY_URL,
        demo_label='Watch Demo Day',
        tags=('agents', 'monitoring', 'devtools'),
        cohort='Cohort 2',
        source=(
            'CMP ai-buildcamp-2 (repo private/removed); '
            'AI Shipping Blog Cohort 2; Cohort 2 Demo Day'
        ),
    ),
    StudentProject(
        slug='local-clinical-soap-notes',
        title='Local Clinical SOAP Notes',
        tagline=(
            'Turn doctor-patient recordings into structured clinical SOAP '
            'notes completely offline on standard hardware.'
        ),
        author='Spyros',
        problem=(
            'Clinicians spend hours writing SOAP notes after patient '
            'visits, yet patient audio is too sensitive to send to external '
            'cloud APIs.'
        ),
        built=(
            'A fully offline pipeline that transcribes clinical audio with '
            'a local Whisper model.',
            'Basic speaker diarization to separate clinician and patient '
            'turns.',
            'Local Llama summarization that produces structured SOAP '
            '(Subjective, Objective, Assessment, Plan) notes with zero '
            'internet access.',
        ),
        how=(
            'Runs entirely on local CPU hardware with the machine '
            'disconnected from the network.',
            'Transcribes the doctor-patient recording using local Whisper.',
            'Applies speaker disambiguation to separate dialogue roles.',
            'Summarizes the transcript into a structured clinical SOAP note '
            'using a local Llama model.',
        ),
        stack=('Python', 'Local Whisper', 'Local Llama',
               'Speaker diarization'),
        facts=(
            Fact('100%', 'offline — zero cloud transmission'),
            Fact('CPU', 'runs on regular hardware, no GPU'),
            Fact('SOAP', 'structured clinical note output'),
        ),
        standout=(
            'Designed privacy-first from day one: clinicians can literally '
            'unplug the internet and still generate structured notes.'
        ),
        demo_url=_DEMO_DAY_URL,
        demo_label='Watch Demo Day',
        tags=('agents', 'local-llm', 'healthcare'),
        cohort='Cohort 2',
        source='AI Shipping Blog Cohort 2; Cohort 2 Demo Day',
    ),
)
