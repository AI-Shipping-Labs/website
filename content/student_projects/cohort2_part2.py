"""AI Engineering Buildcamp Cohort 2 showcase projects (part 2: CMP)."""
from .models import Fact, StudentProject

COHORT_2_PART_2 = (
    StudentProject(
        slug='cyber-sachet',
        title='Cyber Sachet',
        tagline=(
            'A bilingual English and Nepali cybersecurity awareness '
            'assistant for phishing, scams and legal penalties.'
        ),
        author='Nirajan Acharya',
        problem=(
            'Cybersecurity guidance on phishing, social engineering and '
            'local legal penalties in Nepal is scattered and mostly '
            'available only in English.'
        ),
        built=(
            'A bilingual agent that answers cybersecurity and legal '
            'questions in both English and Nepali with citations.',
            'Intent-based tool selection across semantic search, law search '
            'and penalty lookup over a local knowledge base.',
            'Logfire monitoring and an LLM judge measuring accuracy, '
            'precision and recall, deployed on Streamlit Cloud.',
        ),
        how=(
            'Indexes local cybersecurity and legal documents into a '
            'retrievable knowledge base.',
            'Routes user intent to semantic search, law lookup or penalty '
            'check tools.',
            'Generates cited responses in English or Nepali depending on '
            'the user.',
            'Traces sessions in Logfire and evaluates answers with an LLM '
            'judge.',
        ),
        stack=('Python', 'RAG', 'Streamlit Cloud', 'Logfire', 'LLM Judge'),
        facts=(
            Fact('2', 'languages: English and Nepali'),
            Fact('3', 'tools: search, law and penalties'),
            Fact('Evaluated', 'accuracy, precision and recall'),
        ),
        standout=(
            'Addresses an underserved local-language safety need with '
            'cited legal guidance and quantitative evaluation.'
        ),
        tags=('agents', 'rag', 'security'),
        cohort='Cohort 2',
        source=(
            'CMP ai-buildcamp-2 (repo private/removed); '
            'AI Shipping Blog Cohort 2'
        ),
    ),
    StudentProject(
        slug='kids-science-chatbot',
        title='Kids Science Chatbot',
        tagline=(
            'A child-friendly science tutor grounded in SciShow Kids '
            'transcripts and Simple English Wikipedia.'
        ),
        author='Yunzhu Ma',
        problem=(
            'General chatbots often explain science in language too complex '
            'for elementary-school students or hallucinate facts when '
            'answering curious kids.'
        ),
        built=(
            'A Streamlit chatbot that classifies each question before '
            'choosing transcript search, glossary lookup, clarification or '
            'a safe fallback.',
            'A sentence-chunked vector database built from curated SciShow '
            'Kids transcripts.',
            'A Simple English Wikipedia glossary tool for definition-style '
            'questions.',
        ),
        how=(
            'Downloads SciShow Kids transcripts, applies sentence-aware '
            'chunking and indexes them in a vector store.',
            'Classifies the incoming question type before deciding whether '
            'retrieval is needed.',
            'Calls transcript search for science explanations or Simple '
            'English Wikipedia for definitions, citing sources only when '
            'passages support the answer.',
            'Evaluates behavior using structured outputs to prevent '
            'unsupported claims.',
        ),
        stack=('Python', 'Streamlit', 'Vector DB', 'SciShow Kids',
               'Simple English Wikipedia', 'uv'),
        facts=(
            Fact('2', 'tools: transcripts and glossary'),
            Fact('4', 'routing strategies by question type'),
            Fact('Grounded', 'elementary-level safe explanations'),
        ),
        standout=(
            'Thoughtful routing for a young audience: decides when to '
            'search, define, clarify or decline rather than always retrieving.'
        ),
        repo_url='https://github.com/vccat/2026_ai_engineering_capstone',
        tags=('agents', 'rag', 'education'),
        cohort='Cohort 2',
        source='CMP ai-buildcamp-2; GitHub README',
    ),
    StudentProject(
        slug='amr-awareness-platform',
        title='Antimicrobial Resistance (AMR) Awareness Platform',
        tagline=(
            'Ask questions about antimicrobial resistance and get cited '
            'answers backed by 15 global public health sources.'
        ),
        author='Juan Perez Prim',
        problem=(
            'Authoritative information on antimicrobial resistance causes, '
            'risks and prevention is spread across WHO, CDC, FAO, PubMed '
            'and government PDFs.'
        ),
        built=(
            'A multi-format ingestion pipeline scraping and converting 15 '
            'authoritative API, HTML and PDF sources into Markdown.',
            'Hybrid retrieval combining BM25 keyword search and BioBERT '
            'semantic embeddings via reciprocal rank fusion.',
            'A Gradio 5 interface backed by a Pydantic AI agent running on '
            'Claude with source citations.',
        ),
        how=(
            'Collects data from 5 APIs (PubMed, WHO GLASS, CARD, OWID, '
            'NCBI), 5 HTML sites and 5 policy PDFs via Scrapy and Docling.',
            'Chunks Markdown and embeds passages with BioBERT into '
            'ChromaDB.',
            'Combines BM25 and BioBERT vector results using reciprocal '
            'rank fusion.',
            'Serves cited explanations through Pydantic AI, Claude and '
            'Gradio 5.',
        ),
        stack=('Pydantic AI', 'Anthropic Claude', 'ChromaDB', 'BioBERT',
               'BM25', 'Scrapy', 'Docling', 'Gradio 5'),
        facts=(
            Fact('15', 'authoritative health sources'),
            Fact('BioBERT', 'domain-specific embeddings'),
            Fact('Hybrid', 'BM25 + semantic RRF retrieval'),
        ),
        standout=(
            'Domain-adapted retrieval from end to end: Docling conversion, '
            'BioBERT embeddings and 15 vetted public-health sources.'
        ),
        repo_url='https://github.com/juanpprim/amr_ai',
        tags=('agents', 'rag', 'healthcare'),
        cohort='Cohort 2',
        source='CMP ai-buildcamp-2; AI Shipping Blog Cohort 2; GitHub README',
    ),
    StudentProject(
        slug='ai-regulation-research-assistant',
        title='AI Regulation Research Assistant',
        tagline=(
            'Navigate EU, US and Dutch AI compliance obligations with '
            'local RAG, web research and legal MCP tools.'
        ),
        author='Léonore Tideman',
        problem=(
            'Practitioners researching AI governance and compliance must '
            'cross-check EU AI Act rules, US guidance, national laws and '
            'sector-specific standards without drifting off-topic.'
        ),
        built=(
            'A strict scope guard that rejects irrelevant prompts before '
            'calling tools.',
            'A local RAG corpus of AI regulation transcripts and PDFs '
            'paired with Brave Search and Jina Reader fallback.',
            'MCP-based legal toolsets connected to Ansvar regulatory data, '
            'verified by routing integration tests and an LLM judge.',
        ),
        how=(
            'Filters off-topic questions with a scope guard.',
            'Searches the curated local corpus semantically first, '
            'returning source path and chunk citations.',
            'Falls back to Brave Search and Jina Reader for current '
            'external material and queries Ansvar MCP legal services.',
            'Runs integration tests on tool routing and scores answers '
            'against structured compliance criteria with an LLM judge.',
        ),
        stack=('Python', 'MCP', 'Brave Search', 'Jina Reader', 'Ansvar',
               'RAG', 'LLM Judge'),
        facts=(
            Fact('3', 'jurisdictions: EU, US and Dutch'),
            Fact('MCP', 'specialist legal compliance tools'),
            Fact('Guarded', 'scope guard + routing tests'),
        ),
        standout=(
            'Combines local corpus search, live web reading and specialist '
            'MCP legal tools with disciplined routing tests.'
        ),
        repo_url='https://github.com/LEMTideman/MyAgent',
        tags=('agents', 'mcp', 'compliance'),
        cohort='Cohort 2',
        source='CMP ai-buildcamp-2; AI Shipping Blog Cohort 2; GitHub README',
    ),
)
