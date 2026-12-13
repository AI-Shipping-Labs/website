"""AI Engineering Buildcamp Cohort 1 showcase projects (part 2: CMP)."""
from .models import Fact, StudentProject

COHORT_1_PART_2 = (
    StudentProject(
        slug='sec-10q-analyst',
        title='SEC 10-Q Analyst',
        tagline=(
            'Fetch the latest SEC EDGAR 10-Q for any stock ticker and '
            'generate a structured equity-research style report.'
        ),
        author='Naveen Kolluri',
        problem=(
            'Reading quarterly 10-Q filings from SEC EDGAR by hand is slow '
            'and repetitive, making it hard to extract fundamentals, risks '
            'and catalysts consistently across companies.'
        ),
        built=(
            'An automated SEC EDGAR ingestion service that resolves a '
            'ticker to its CIK, downloads the latest 10-Q HTML and chunks '
            'it by section.',
            'A Pydantic AI analyst agent that retrieves relevant filing '
            'sections and produces a structured report with thesis, sector '
            'view, catalysts and summary.',
            'A caching layer and OpenAPI-backed service interface so '
            'repeated ticker queries stay fast.',
        ),
        how=(
            'Resolves ticker symbols to SEC CIK numbers using '
            'company_tickers.json and fetches submissions from data.sec.gov.',
            'Parses 10-Q HTML into sections, chunks text and stores '
            'embeddings in PostgreSQL with pgvector.',
            'Retrieves top chunks for each analyst dimension and runs a '
            'Pydantic-validated LLM prompt.',
            'Returns structured fundamental analysis, catalyst watch and '
            'an investment summary.',
        ),
        stack=('Python', 'Pydantic AI', 'OpenAI', 'PostgreSQL', 'pgvector',
               'FastAPI', 'SEC EDGAR'),
        facts=(
            Fact('10-Q', 'live SEC EDGAR filing fetch'),
            Fact('5', 'structured report sections'),
            Fact('pgvector', 'cached section embeddings'),
        ),
        standout=(
            'Turns raw SEC EDGAR HTML filings into a repeatable, schema-bound '
            'research pipeline with caching and OpenAPI docs.'
        ),
        repo_url='https://github.com/naveengithub89/tenq_data_summarizer',
        tags=('agents', 'rag', 'finance'),
        cohort='Cohort 1',
        source='CMP ai-bootcamp-2025; GitHub README',
    ),
    StudentProject(
        slug='beauty-agent',
        title='Beauty Agent',
        tagline=(
            'A multilingual YouTube beauty research assistant that returns '
            'product recommendations with exact video timestamps.'
        ),
        author='Calvin Chen',
        problem=(
            'Viewers spend hours watching long beauty review videos to find '
            'product names and whether a product suits specific skin tones, '
            'with no centralized way to search across creators.'
        ),
        built=(
            'A creator ingestion pipeline that fetches YouTube uploads, '
            'pulls transcripts and indexes overlapping chunks in '
            'Elasticsearch.',
            'An orchestrator that chains a clarification agent into a '
            'multilingual retrieval agent supporting English and Chinese.',
            'Both a Streamlit web UI and a terminal CLI, backed by an '
            'evaluation harness and Logfire monitoring.',
        ),
        how=(
            'Downloads creator transcripts, summarizes with OpenAI and '
            'caches chunks with SentenceTransformers embeddings in '
            'Elasticsearch.',
            'Routes every user query through a Clarify agent first, then '
            'hands off to the YouTube retrieval agent.',
            'Returns product mentions, reasons for or against each product '
            'and exact video timestamps in English or Chinese.',
            'Evaluates runs against golden answers on instruction '
            'following, answer quality and citation faithfulness.',
        ),
        stack=('Python', 'OpenAI', 'Elasticsearch', 'SentenceTransformers',
               'Streamlit', 'Logfire'),
        facts=(
            Fact('2', 'languages: English and Chinese'),
            Fact('Cited', 'exact YouTube timestamps'),
            Fact('2', 'agents: Clarify + YouTube retrieval'),
        ),
        standout=(
            'Pairs multilingual search with timestamped citations and a '
            'replayable golden-answer evaluation harness.'
        ),
        repo_url='https://github.com/calvin0123/Beauty-Agent',
        tags=('agents', 'rag', 'evaluation'),
        cohort='Cohort 1',
        source='CMP ai-bootcamp-2025; GitHub README',
    ),
    StudentProject(
        slug='water-level-agentic-chart-rag',
        title='Water Level Agentic Chart RAG',
        tagline=(
            'Query USGS streamflow stations across the US Southwest and '
            'reason over live water-level charts with guardrails.'
        ),
        author='Yan A. Nusinovich',
        problem=(
            'The US Southwest faces recurring water scarcity and flood risk, '
            'but checking recent streamflow requires locating the right USGS '
            'station and manually reading interactive Highcharts plots.'
        ),
        built=(
            'A Qdrant station index covering USGS monitoring stations '
            'across AZ, CA, CO, NM, UT and NV.',
            'A LangChain agent with Playwright tools that extract live '
            'Highcharts and Plotly time-series data for requested windows.',
            'Input and output guardrails plus a PostgreSQL, Streamlit and '
            'Grafana monitoring stack.',
        ),
        how=(
            'Ingests Southwest USGS station metadata with OpenAI embeddings '
            'into Qdrant.',
            'Validates station, state and time-window inputs through a '
            'guardrails wrapper before invoking the agent.',
            'Uses Playwright tools to pull chart series from USGS '
            'StreamStats and reasons over trends and statistics.',
            'Streams JSON logs into Postgres for Streamlit and Grafana '
            'monitoring, alongside unit and judge-based tests.',
        ),
        stack=('Python', 'LangChain', 'OpenAI', 'Qdrant', 'Playwright',
               'PostgreSQL', 'Streamlit', 'Grafana', 'Docker Compose'),
        facts=(
            Fact('6', 'US Southwest states indexed'),
            Fact('Live', 'Playwright chart data extraction'),
            Fact('Grafana', 'Postgres + Streamlit monitoring'),
        ),
        standout=(
            'Combines vector search with live browser chart extraction and '
            'a complete Dockerized monitoring stack.'
        ),
        repo_url='https://github.com/ynusinovich/water-level-agentic-chart-rag',
        tags=('agents', 'rag', 'monitoring'),
        cohort='Cohort 1',
        source='CMP ai-bootcamp-2025; GitHub README',
    ),
    StudentProject(
        slug='arxiv-research-assistant',
        title='arXiv Research Assistant',
        tagline=(
            'Search, index and summarize arXiv research papers through a '
            'FastAPI and Streamlit agent interface.'
        ),
        author='Sanjana Srinivasan',
        problem=(
            'Finding and digesting relevant papers from arXiv takes '
            'repeated keyword searches and manual reading across abstracts '
            'and PDFs.'
        ),
        built=(
            'A full-stack application with a Streamlit frontend, FastAPI '
            'backend and Elasticsearch document store.',
            'Agent tools that query the arXiv API, index paper chunks and '
            'return structured summaries.',
            'An evaluation setup separating summarization (gpt-4o-mini) '
            'from automated judging (gpt-5-nano).',
        ),
        how=(
            'Accepts natural-language research queries from the Streamlit '
            'frontend and forwards them to the FastAPI backend.',
            'Fetches matching papers from the arXiv API and indexes '
            'document chunks in Elasticsearch.',
            'Generates structured summaries grounded in the retrieved text '
            'using OpenAI models.',
            'Logs agent runs and evaluates output quality with a dedicated '
            'judge model.',
        ),
        stack=('Python', 'FastAPI', 'Streamlit', 'Elasticsearch', 'OpenAI',
               'arXiv API'),
        facts=(
            Fact('3-tier', 'Streamlit, FastAPI and Elasticsearch'),
            Fact('arXiv', 'live paper search and indexing'),
            Fact('2', 'models: summary and eval judge'),
        ),
        standout=(
            'A clean full-stack split between UI, API backend, search index '
            'and separate evaluation model.'
        ),
        repo_url='https://github.com/sanjana14srini/capstone_project_ai-bootcamp',
        tags=('agents', 'rag', 'research'),
        cohort='Cohort 1',
        source='CMP ai-bootcamp-2025; GitHub README',
    ),
    StudentProject(
        slug='m2-rag',
        title='Macaulay2 Documentation Agent',
        tagline=(
            'Ask natural-language questions about the Macaulay2 algebra '
            'language and get grounded answers with citations.'
        ),
        author='John Portin',
        problem=(
            'Macaulay2 is a specialized system for algebraic geometry and '
            'commutative algebra whose documentation lives in raw .m2 files '
            'that general-purpose LLMs rarely know accurately.'
        ),
        built=(
            'A custom parser for raw Macaulay2 .m2 documentation files '
            'pulled directly from the M2 GitHub repository.',
            'Dual indexing modes supporting both structured doc search and '
            'chunked FAISS embeddings.',
            'A command-line agent that answers M2 programming questions '
            'with citations to the underlying docs.',
        ),
        how=(
            'Downloads documentation from the Macaulay2 repository and '
            'parses custom .m2 syntax into structured records.',
            'Chunks documentation into JSONL and builds searchable FAISS '
            'and minsearch indexes.',
            'Retrieves matching documentation passages via CLI or agent '
            'tool calls.',
            'Answers natural-language algebra coding questions grounded in '
            'the retrieved M2 docs.',
        ),
        stack=('Python', 'FAISS', 'minsearch', 'OpenAI', 'uv'),
        facts=(
            Fact('.m2', 'custom Macaulay2 doc parser'),
            Fact('2', 'index modes: structured and chunked'),
            Fact('Cited', 'grounded in M2 repository docs'),
        ),
        standout=(
            'Solves a genuinely niche scientific documentation problem by '
            'writing a custom parser for a domain format LLMs mishandle.'
        ),
        repo_url='https://github.com/johnportin/m2-rag',
        tags=('agents', 'rag', 'research'),
        cohort='Cohort 1',
        source='CMP ai-bootcamp-2025; GitHub README',
    ),
)
